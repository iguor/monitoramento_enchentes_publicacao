"""Manutenção dos bancos SQLite da Raspberry, com os quatro serviços PARADOS.

Uso na Pi, em ~/monitoramento_enchentes:
  .venv/bin/python deploy/manutencao_banco.py verificar            # só leitura: integrity_check, filas, índice
  .venv/bin/python deploy/manutencao_banco.py indice [--executar]  # cria o índice da fila no banco atual
  .venv/bin/python deploy/manutencao_banco.py arquivar [--executar] [--sha256]
                                                                   # dia 0: renomeia (não apaga) e começa banco novo

Sem --executar, "indice" e "arquivar" só mostram o que fariam. Nada é apagado: o arquivamento é um
rename para runtime/arquivo/ no mesmo cartão (instantâneo, sem cópia de 860 MB).

Recusas (opção conservadora): algum serviço enchentes-* ativo; arquivo -journal ao lado do banco
(transação interrompida: abrir o banco uma vez com os serviços para desfazê-la antes); análises ou
originais ainda pendentes de envio (use --aceitar-pendentes só se quiser deixá-los no arquivo)."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SERVICOS = ('enchentes-api', 'enchentes-coletor', 'enchentes-firebase', 'enchentes-painel')
BANCOS = {'analises': ROOT/'runtime/analyses.sqlite3', 'nuvem': ROOT/'runtime/nuvem.sqlite3',
          'medicoes': ROOT/'backend/runtime/received.sqlite3', 'coletor': ROOT/'raspberry/runtime/monitoramento.sqlite3'}
ARQUIVO = ROOT/'runtime/arquivo'


def servicos_ativos(executar=subprocess.run):
    ativos = []
    for nome in SERVICOS:
        try:
            saida = executar(['systemctl', 'is-active', nome], capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            saida = 'desconhecido'
        if saida not in ('inactive', 'failed', 'unknown'):
            ativos.append(f'{nome}={saida}')
    return ativos


def somente_leitura(caminho):
    return sqlite3.connect(f'file:{caminho}?mode=ro', uri=True, timeout=10)


def dispositivo_local():
    try:
        return json.loads((ROOT/'raspberry/config.json').read_text(encoding='utf-8'))['device_id']
    except (OSError, ValueError, KeyError):
        return 'desconhecido'


def pendentes():
    """Análises 'pending' (todas as linhas) e originais 'pendente' do sincronizador."""
    resultado = {}
    if BANCOS['analises'].exists():
        with closing(somente_leitura(BANCOS['analises'])) as db:
            resultado['analises'] = db.execute("SELECT COUNT(*) FROM analyses WHERE status='pending'").fetchone()[0]
    if BANCOS['nuvem'].exists():
        with closing(somente_leitura(BANCOS['nuvem'])) as db:
            for tabela, status in (('originais', 'pendente'), ('eventos', 'pendente')):
                try:
                    resultado[tabela] = db.execute(f"SELECT COUNT(*) FROM {tabela} WHERE status=?", (status,)).fetchone()[0]
                except sqlite3.OperationalError:
                    resultado[tabela] = 0
    return resultado


def verificar():
    """Só leitura. Devolve True se todos os bancos verificados passaram no integrity_check.

    Com serviços ativos, o banco de análises (centenas de MB) é pulado: a leitura inteira seguraria o
    lock por mais que os 10 s de espera do coletor e faria um ciclo falhar. Os bancos pequenos são lidos."""
    ok = True
    ativos = servicos_ativos()
    print('Serviços ativos:', ', '.join(ativos) or 'nenhum')
    for nome, caminho in BANCOS.items():
        if not caminho.exists():
            print(f'- {nome}: {caminho.relative_to(ROOT)} não existe')
            continue
        journal = caminho.with_name(caminho.name + '-journal')
        if nome == 'analises' and ativos:
            print(f'- {nome}: {caminho.stat().st_size/2**20:.1f} MiB | integrity_check pulado (serviços ativos)'
                  + (' | -journal presente' if journal.exists() else ''))
            continue
        inicio = time.monotonic()
        try:
            with closing(somente_leitura(caminho)) as db:
                resultado = db.execute('PRAGMA integrity_check').fetchall()
                modo = db.execute('PRAGMA journal_mode').fetchone()[0]
                indices = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL")]
        except sqlite3.Error as exc:
            # Ex.: -journal quente num banco aberto só para leitura: o SQLite não pode desfazê-lo assim.
            print(f'- {nome}: não verificado ({type(exc).__name__}: {exc})')
            ok = False
            continue
        bom = resultado == [('ok',)]
        ok &= bom
        print(f"- {nome}: {caminho.relative_to(ROOT)} | {caminho.stat().st_size/2**20:.1f} MiB | journal_mode={modo} | "
              f"integrity_check={'ok' if bom else resultado[:5]} ({time.monotonic()-inicio:.1f} s) | índices: {', '.join(indices) or 'nenhum'}"
              + (' | ATENÇÃO: -journal presente (transação interrompida)' if journal.exists() else ''))
    print('Pendentes de envio:', pendentes())
    return ok


def exigir_parado(executar):
    ativos = servicos_ativos()
    if ativos and executar:
        raise SystemExit(f'Recusado: pare os serviços antes ({", ".join(ativos)}).')
    if ativos:
        print('Aviso: serviços ativos', ativos, '— com --executar a operação seria recusada.')


def indice(executar):
    exigir_parado(executar)
    caminho = BANCOS['analises']
    print(f'Criar analyses_fila em {caminho.relative_to(ROOT)} ({caminho.stat().st_size/2**20:.1f} MiB).')
    if not executar:
        print('Simulação: nada alterado. Rode de novo com --executar.')
        return
    inicio = time.monotonic()
    import analysis_store
    with analysis_store.connection(caminho) as db:
        plano = db.execute("EXPLAIN QUERY PLAN SELECT COUNT(*) FROM analyses WHERE project_id='x' AND device_id='y' AND status='pending'").fetchall()
    print(f'Índice criado em {time.monotonic()-inicio:.1f} s. Plano: {plano[0][-1]}')


def sha256(caminho):
    soma = hashlib.sha256()
    with open(caminho, 'rb') as arquivo:
        for bloco in iter(lambda: arquivo.read(1 << 20), b''):
            soma.update(bloco)
    return soma.hexdigest()


def arquivar(executar, aceitar_pendentes=False, com_sha=False):
    exigir_parado(executar)
    dispositivo = dispositivo_local()
    carimbo = datetime.now(timezone.utc).strftime('%Y%m%dT%H%MZ')
    planos = []
    for nome in ('analises', 'nuvem'):
        origem = BANCOS[nome]
        if not origem.exists():
            continue
        if origem.with_name(origem.name + '-journal').exists():
            raise SystemExit(f'Recusado: {origem.name}-journal presente (transação interrompida). '
                             'Religue os serviços uma vez para o SQLite desfazê-la e pare de novo.')
        planos.append((origem, ARQUIVO/f'{origem.stem}-{dispositivo}-{carimbo}{origem.suffix}'))
    fila = pendentes()
    if (fila.get('analises') or fila.get('originais')) and not aceitar_pendentes:
        raise SystemExit(f'Recusado: há envios pendentes {fila}. Espere a fila zerar com os serviços ligados '
                         'ou use --aceitar-pendentes para deixá-los no arquivo.')
    for origem, destino in planos:
        print(f'{origem.relative_to(ROOT)} ({origem.stat().st_size/2**20:.1f} MiB) -> {destino.relative_to(ROOT)}')
    print('Banco novo: runtime/analyses.sqlite3 vazio, já com o índice analyses_fila; o sincronizador recria nuvem.sqlite3.')
    if not executar:
        print('Simulação: nada alterado. Rode de novo com --executar.')
        return
    ARQUIVO.mkdir(parents=True, exist_ok=True)
    registro = dict(arquivado_em=datetime.now(timezone.utc).isoformat(), dispositivo=dispositivo, pendentes=fila, arquivos=[])
    for origem, destino in planos:
        if destino.exists():
            raise SystemExit(f'Recusado: {destino} já existe')
        origem.rename(destino)    # mesmo sistema de arquivos: atômico, sem cópia
        item = dict(origem=str(origem.relative_to(ROOT)), destino=str(destino.relative_to(ROOT)), bytes=destino.stat().st_size)
        if com_sha:
            item['sha256'] = sha256(destino)
        registro['arquivos'].append(item)
        print('Arquivado:', item)
    import analysis_store
    with analysis_store.connection(BANCOS['analises']) as db:
        assert db.execute("SELECT COUNT(*) FROM analyses").fetchone()[0] == 0
    (ARQUIVO/f'arquivamento-{carimbo}.json').write_text(json.dumps(registro, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'Registro em runtime/arquivo/arquivamento-{carimbo}.json. Confira com "verificar" antes de religar os serviços.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('acao', choices=('verificar', 'indice', 'arquivar'))
    parser.add_argument('--executar', action='store_true', help='aplica a mudança (sem isso, só simula)')
    parser.add_argument('--aceitar-pendentes', action='store_true')
    parser.add_argument('--sha256', action='store_true', help='SHA-256 dos arquivos arquivados (~10 s por GB)')
    args = parser.parse_args(argv)
    if args.acao == 'verificar':
        return 0 if verificar() else 1
    if args.acao == 'indice':
        indice(args.executar)
    else:
        arquivar(args.executar, args.aceitar_pendentes, args.sha256)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
