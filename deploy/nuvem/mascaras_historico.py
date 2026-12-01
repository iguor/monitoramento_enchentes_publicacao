"""Máscaras que faltam no Storage (item 19): histórico de 14 a 21/11 e de 24/11 e análises novas sem mascara_url.

Desde a API do item 19, cada análise da câmera grava mascaras/{d}/{AAAA-MM-DD UTC}/{id}.png. As anteriores (e as
que tiveram falha no upload: evento mascara_nao_gravada) são completadas aqui, reprocessando no PC o original do
Storage com o modelo final (o mesmo da Pi; em 24/11, 101 de 101 deram a mesma % de água).

Etapas, nesta ordem; cada uma grava em runtime/mascaras_historico/<dispositivo>/ e só a última grava na nuvem:
  1. levantar     (.venv)            só leitura: galeria_tempos, analises (fatias diárias), listagem de originais/ e
                                     mascaras/ (nome e tamanho). Nada é baixado do Storage. Gera plano.json e
                                     relatorio.md com volume e custo estimados.
  2. baixar       (.venv)            só leitura: baixa os originais dos candidatos (reaproveita cópias locais) e
                                     confere o SHA-256 com o original_sha256 da análise.
  3. reprocessar  (.venv-otimizar)   sem rede: modelo final; máscara PNG igual à da prévia da Pi
                                     (segmentation_media); compara a % de água com a gravada pela Pi.
  4. gravar       (.venv)            simulação sem --executar. Com --executar (só com aprovação do Igor): cria o
                                     objeto com if_generation_match=0 e grava mascara_url e mascara_sha256 em
                                     analises/{d}/{id}, só para quem bateu a % de água e ainda não tem mascara_url.

Exemplo (PowerShell, na raiz do repositório):
  .venv\\Scripts\\python.exe deploy\\nuvem\\mascaras_historico.py levantar --dispositivo pi-campo-01
"""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
BRASILIA = ZoneInfo('America/Sao_Paulo')
BUCKET = 'iarah-c569a.firebasestorage.app'   # bucket padrão do projeto (docs/NUVEM.md)
ID = re.compile(r'^[A-Za-z0-9_-]{1,100}$')
TOLERANCIA = 1e-9          # diferença máxima aceita na fração de água (0 a 1) entre a Pi e o PC
MASCARA_MEDIA = 1_250      # bytes de um PNG de máscara (prévia medida: 1.682 B em base64)
INFERENCIA_PC_S = 0.76     # modelo final no PC, 2 threads (ALTERACOES, 28/10/2026)
# Cotas sem custo do bucket (Blaze, us-central1), conferidas em firebase.google.com/pricing em 23/11/2026.
COTA = dict(downloads_mes=50_000, uploads_mes=5_000, gb_baixados_mes=100)
PRECO_CLASSE_A_POR_MIL = 0.005   # US$, acima da cota (tabela do Cloud Storage, mesma conferência)


def dia_utc(ts_ms):
    return datetime.fromtimestamp(ts_ms/1000, timezone.utc).strftime('%Y-%m-%d')


def caminhos(dispositivo, nome, ts_ms):
    dia = dia_utc(ts_ms)
    return f'originais/{dispositivo}/{dia}/{nome}.jpg', f'mascaras/{dispositivo}/{dia}/{nome}.png'


def ler_dias(texto):
    """'14/11/2026-21/11/2026,24/11/2026' -> conjunto de datas (Brasília). Vazio: todos os dias."""
    dias = set()
    for parte in filter(None, (t.strip() for t in (texto or '').split(','))):
        inicio, _, fim = parte.partition('-')
        a = datetime.strptime(inicio.strip(), '%d/%m/%Y').date()
        b = datetime.strptime((fim or inicio).strip(), '%d/%m/%Y').date()
        if b < a:
            raise ValueError(f'Intervalo invertido: {parte}')
        while a <= b:
            dias.add(a)
            a += timedelta(days=1)
    return dias


def pasta(args):
    p = Path(args.dados)/args.dispositivo
    p.mkdir(parents=True, exist_ok=True)
    return p


def ler_json(caminho, padrao=None):
    return json.loads(Path(caminho).read_text(encoding='utf-8')) if Path(caminho).exists() else padrao


def gravar_json(caminho, valor):
    Path(caminho).write_text(json.dumps(valor, ensure_ascii=False, indent=1), encoding='utf-8')


def registrar(base, **campos):
    with open(base/'operacoes.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict(quando=datetime.now(timezone.utc).isoformat(), **campos), ensure_ascii=False) + '\n')


def firebase():
    from firebase_support import Settings, app
    from firebase_admin import db, storage
    aplicacao = app(Settings.load())
    return db, storage, aplicacao


def tamanho_json(valor):
    return len(json.dumps(valor, separators=(',', ':'), ensure_ascii=False).encode())


# ---------------------------------------------------------------- 1. levantar (só leitura)

def levantar(args):
    base = pasta(args)
    db, storage, aplicacao = firebase()
    d = args.dispositivo
    ref = lambda caminho: db.reference(caminho, app=aplicacao)
    lidos = dict(rtdb_bytes=0, listagens=0)
    tempos = ref(f'galeria_tempos/{d}').order_by_value().get() or {}
    lidos['rtdb_bytes'] += tamanho_json(tempos)
    capturas = {n: int(ts) for n, ts in tempos.items() if isinstance(ts, (int, float)) and ID.match(n)}
    if not capturas:
        print('Nenhuma captura da câmera em galeria_tempos.')
        return
    primeira, ultima = min(capturas.values()), max(capturas.values())
    analises, dia = {}, datetime.fromtimestamp(primeira/1000, BRASILIA).date()
    while dia <= datetime.fromtimestamp(ultima/1000, BRASILIA).date():
        inicio = int(datetime(dia.year, dia.month, dia.day, tzinfo=BRASILIA).timestamp()*1000)
        fim = int(datetime.combine(dia + timedelta(days=1), datetime.min.time(), BRASILIA).timestamp()*1000) - 1
        fatia = ref(f'analises/{d}').order_by_child('timestamp_ms').start_at(inicio).end_at(fim).get() or {}
        lidos['rtdb_bytes'] += tamanho_json(fatia)
        for n, r in fatia.items():
            analises[n] = {k: r.get(k) for k in ('timestamp_ms', 'timestamp', 'water_fraction', 'acquisition', 'mascara_url',
                                                 'mascara_sha256', 'original_sha256', 'imagem_url', 'model_sha256')}
        dia += timedelta(days=1)
    bucket = storage.bucket(args.bucket, app=aplicacao)
    objetos = {}
    for prefixo in (f'originais/{d}/', f'mascaras/{d}/'):
        paginas = bucket.list_blobs(prefix=prefixo, fields='items(name,size),nextPageToken')
        for pagina in paginas.pages:
            lidos['listagens'] += 1
            for blob in pagina:
                objetos[blob.name] = int(blob.size or 0)
    locais = Path(args.originais_locais) if args.originais_locais else None
    dias = ler_dias(args.dias)
    candidatos, contagem = [], dict(fora_dos_dias=0, capturas=len(capturas), analises_lidas=len(analises), com_mascara_url=0,
                                    mascara_no_storage_sem_url=0, sem_analise=0, sem_original=0, candidatos=0,
                                    originais_locais=0)
    for nome, ts in sorted(capturas.items(), key=lambda item: item[1]):
        a = analises.get(nome)
        original, mascara = caminhos(d, nome, ts)
        if a is None:
            contagem['sem_analise'] += 1
            continue
        if a.get('mascara_url'):
            contagem['com_mascara_url'] += 1
            continue
        if mascara in objetos:
            contagem['mascara_no_storage_sem_url'] += 1   # gravar completa a URL depois de conferir o SHA
        if original not in objetos:
            contagem['sem_original'] += 1
            continue
        if dias and datetime.fromtimestamp(ts/1000, BRASILIA).date() not in dias:
            contagem['fora_dos_dias'] += 1
            continue
        local = bool(locais and (locais/f'{nome}.jpg').exists())
        contagem['originais_locais'] += local
        candidatos.append(dict(id=nome, timestamp_ms=ts, original=original, mascara=mascara,
                               original_bytes=objetos[original], local=local, water_fraction=a.get('water_fraction'),
                               original_sha256=a.get('original_sha256'), model_sha256=a.get('model_sha256'),
                               mascara_existe=mascara in objetos))
    contagem['candidatos'] = len(candidatos)
    baixar_bytes = sum(c['original_bytes'] for c in candidatos if not c['local'])
    baixar_n = sum(1 for c in candidatos if not c['local'])
    estimativa = dict(
        download_originais_bytes=baixar_bytes, download_originais_operacoes=baixar_n,
        upload_mascaras_operacoes=len(candidatos), upload_mascaras_bytes=len(candidatos)*MASCARA_MEDIA,
        rtdb_atualizacoes=len(candidatos), rtdb_atualizacoes_bytes=len(candidatos)*200,
        cpu_min=round(len(candidatos)*INFERENCIA_PC_S/60, 1),
        custo_classe_a_usd_se_cota_esgotada=round(len(candidatos)*PRECO_CLASSE_A_POR_MIL/1000, 4))
    plano = dict(dispositivo=d, gerado_em=datetime.now(timezone.utc).isoformat(), bucket=args.bucket, dias=args.dias or '',
                 periodo=[primeira, ultima], lidos=lidos, contagem=contagem, estimativa=estimativa, candidatos=candidatos)
    gravar_json(base/'plano.json', plano)
    registrar(base, etapa='levantar', **lidos)
    relatorio(base, plano)


def mb(n):
    return f'{n/1024/1024:.1f} MB'.replace('.', ',')


def num(n):
    return f'{n:,}'.replace(',', '.')


def relatorio(base, plano):
    c, e, l = plano['contagem'], plano['estimativa'], plano['lidos']
    h = lambda ms: datetime.fromtimestamp(ms/1000, BRASILIA).strftime('%d/%m/%Y %H:%M')
    por_dia = {}
    for item in plano['candidatos']:
        dia = datetime.fromtimestamp(item['timestamp_ms']/1000, BRASILIA).strftime('%d/%m')
        por_dia[dia] = por_dia.get(dia, 0) + 1
    linhas = [
        f"# Máscaras que faltam — {plano['dispositivo']} (levantamento só de leitura, {plano['gerado_em'][:19]} UTC)", '',
        f"Capturas da câmera em galeria_tempos: {c['capturas']} ({h(plano['periodo'][0])} a {h(plano['periodo'][1])}, Brasília).", '',
        '| Situação | Capturas |', '|---|---|',
        f"| Já com mascara_url | {c['com_mascara_url']} |",
        f"| Sem registro em analises | {c['sem_analise']} |",
        f"| Sem original no Storage (não dá para reprocessar) | {c['sem_original']} |",
        f"| Sem mascara_url e com original, fora dos dias pedidos ({plano['dias'] or 'nenhum filtro'}) | {c['fora_dos_dias']} |",
        f"| **Candidatas (sem mascara_url, com original, nos dias pedidos)** | **{c['candidatos']}** |",
        f"| … das quais com máscara já no Storage, sem URL | {c['mascara_no_storage_sem_url']} |",
        f"| … das quais com original já no PC | {c['originais_locais']} |", '',
        'Candidatas por dia (Brasília): ' + ', '.join(f'{d}: {n}' for d, n in por_dia.items()), '',
        '## Leituras feitas neste levantamento', '',
        f"- RTDB: {mb(l['rtdb_bytes'])} (galeria_tempos e analises em fatias diárias; nada gravado).",
        f"- Storage: {l['listagens']} página(s) de listagem (nome e tamanho, classe A); nenhum download.", '',
        '## Estimativa das próximas etapas (nada disto rodou)', '',
        f"- baixar: {num(e['download_originais_operacoes'])} originais, {mb(e['download_originais_bytes'])} "
        f"(cota sem custo: {num(COTA['downloads_mes'])} downloads e {COTA['gb_baixados_mes']} GB por mês).",
        f"- reprocessar: ~{str(e['cpu_min']).replace('.', ',')} min de CPU no PC (sem rede).",
        f"- gravar: {num(e['upload_mascaras_operacoes'])} uploads de ~1,2 KB ({mb(e['upload_mascaras_bytes'])}; cota sem "
        f"custo: {num(COTA['uploads_mes'])} por mês, que a Pi também usa com os originais) e "
        f"{num(e['rtdb_atualizacoes'])} atualizações em analises (~{mb(e['rtdb_atualizacoes_bytes'])}). Se a cota de "
        f"uploads do mês já estiver esgotada: ~US$ " + f"{e['custo_classe_a_usd_se_cota_esgotada']:.4f}".replace('.', ',') + '.',
        '', 'Cotas e preço: firebase.google.com/pricing e tabela do Cloud Storage, conferidas em 23/11/2026.']
    (base/'relatorio.md').write_text('\n'.join(linhas) + '\n', encoding='utf-8')
    print('\n'.join(linhas))


# ---------------------------------------------------------------- 2. baixar (só leitura)

def baixar(args):
    base = pasta(args)
    plano = ler_json(base/'plano.json')
    destino = base/'originais'
    destino.mkdir(exist_ok=True)
    _, storage, aplicacao = firebase()
    bucket = storage.bucket(plano['bucket'], app=aplicacao)
    locais = Path(args.originais_locais) if args.originais_locais else None
    estado = ler_json(base/'baixados.json', {})
    n = total = 0
    for item in plano['candidatos']:
        nome, arquivo = item['id'], destino/f"{item['id']}.jpg"
        if nome in estado and arquivo.exists():
            continue
        if locais and (locais/f'{nome}.jpg').exists():
            conteudo = (locais/f'{nome}.jpg').read_bytes()
        else:
            conteudo = bucket.blob(item['original']).download_as_bytes(timeout=30, retry=None)
            n, total = n + 1, total + len(conteudo)
        sha = hashlib.sha256(conteudo).hexdigest()
        ok = not item.get('original_sha256') or sha == item['original_sha256']
        arquivo.write_bytes(conteudo)
        estado[nome] = dict(sha256=sha, confere=ok, bytes=len(conteudo))
        if (n and n % 100 == 0) or not ok:
            gravar_json(base/'baixados.json', estado)
            print(f'{len(estado)}/{len(plano["candidatos"])} ({mb(total)} baixados)' + ('' if ok else f' SHA diferente: {nome}'),
                  flush=True)
    gravar_json(base/'baixados.json', estado)
    registrar(base, etapa='baixar', downloads=n, bytes=total)
    print(f'Pronto: {len(estado)} originais no PC; {n} baixados ({mb(total)}); '
          f'{sum(1 for v in estado.values() if not v["confere"])} com SHA diferente do declarado.')


# ---------------------------------------------------------------- 3. reprocessar (sem rede)

def reprocessar(args):
    base = pasta(args)
    plano = ler_json(base/'plano.json')
    baixados = ler_json(base/'baixados.json', {})
    os.environ.setdefault('IARAH_MODEL', str(RAIZ/'ia'/'unet_iarah_resnet_final.tflite'))
    from ia.calibration import DEFAULT
    from ia.inference import Segmenter
    from segmentation_media import encode, layers, open_image
    segmentador = Segmenter()
    saida = base/'mascaras'
    saida.mkdir(exist_ok=True)
    resultado = ler_json(base/'reprocessado.json', {})
    inicio = time.time()
    for k, item in enumerate(plano['candidatos'], 1):
        nome = item['id']
        if nome in resultado:
            continue
        info = baixados.get(nome)
        if not info or not info['confere']:
            resultado[nome] = dict(status='sem_original_conferido')
            continue
        r = segmentador.analyze((base/'originais'/f'{nome}.jpg').read_bytes(), DEFAULT)
        # Mesma codificação da prévia da Pi (segmentation_media.previews): é o PNG que a API grava.
        png = base64.b64decode(encode(open_image(base64.b64decode(r['mask_base64'])), optimize=True))
        (saida/f'{nome}.png').write_bytes(png)
        pc, pi = r['analysis']['water_fraction'], item.get('water_fraction')
        modelo_igual = not item.get('model_sha256') or item['model_sha256'] == segmentador.sha256
        bate = isinstance(pi, (int, float)) and abs(pc - pi) <= TOLERANCIA and modelo_igual
        resultado[nome] = dict(status='confere' if bate else 'diverge', agua_pc=pc, agua_pi=pi, modelo_igual=modelo_igual,
                               sha256=hashlib.sha256(png).hexdigest(), bytes=len(png),
                               camadas={n: round(p, 3) for n, _, p in layers(png)})
        if k % 100 == 0:
            gravar_json(base/'reprocessado.json', resultado)
            print(f'{k}/{len(plano["candidatos"])} em {time.time()-inicio:.0f} s', flush=True)
    gravar_json(base/'reprocessado.json', resultado)
    estados = {}
    for v in resultado.values():
        estados[v['status']] = estados.get(v['status'], 0) + 1
    difs = [abs(v['agua_pc']-v['agua_pi']) for v in resultado.values() if v.get('agua_pi') is not None and 'agua_pc' in v]
    registrar(base, etapa='reprocessar', **estados)
    print(f'Pronto: {estados}; maior diferença da fração de água: {max(difs, default=0):.2e}; '
          f'{sum(v.get("bytes", 0) for v in resultado.values())} bytes de PNG.')


# ---------------------------------------------------------------- 4. gravar (simulação; --executar grava)

def gravar(args):
    base = pasta(args)
    plano = ler_json(base/'plano.json')
    resultado = ler_json(base/'reprocessado.json', {})
    itens = [i for i in plano['candidatos'] if resultado.get(i['id'], {}).get('status') == 'confere']
    print(f"{len(itens)} máscara(s) conferidas para gravar; {len(plano['candidatos'])-len(itens)} fora "
          '(divergentes, sem original conferido ou não reprocessadas).')
    if not args.executar:
        print('Simulação: nada gravado. Para gravar (só com aprovação do Igor), repita com --executar.')
        for item in itens[:5]:
            print('  ', item['mascara'], '-> analises/{}/{} (mascara_url, mascara_sha256)'.format(plano['dispositivo'], item['id']))
        return
    from google.api_core.exceptions import PreconditionFailed
    db, storage, aplicacao = firebase()
    bucket = storage.bucket(plano['bucket'], app=aplicacao)
    feitos = ler_json(base/'gravados.json', {})
    for item in itens:
        nome = item['id']
        if nome in feitos:
            continue
        png = (base/'mascaras'/f'{nome}.png').read_bytes()
        sha = hashlib.sha256(png).hexdigest()
        registro = db.reference(f"analises/{plano['dispositivo']}/{nome}", app=aplicacao)
        if registro.child('mascara_url').get():
            feitos[nome] = 'ja_tinha_url'
            continue
        try:
            bucket.blob(item['mascara']).upload_from_string(png, content_type='image/png', if_generation_match=0,
                                                            timeout=30, retry=None)
        except PreconditionFailed:   # já existe (ex.: a API gravou): usa o que está lá, com o SHA dele
            sha = hashlib.sha256(bucket.blob(item['mascara']).download_as_bytes(timeout=30, retry=None)).hexdigest()
        registro.update(dict(mascara_url=f"gs://{plano['bucket']}/{item['mascara']}", mascara_sha256=sha))
        feitos[nome] = 'gravado'
        registrar(base, etapa='gravar', id=nome, objeto=item['mascara'], sha256=sha)
        if len(feitos) % 100 == 0:
            gravar_json(base/'gravados.json', feitos)
            print(f'{len(feitos)}/{len(itens)}', flush=True)
    gravar_json(base/'gravados.json', feitos)
    print(f"Pronto: {sum(1 for v in feitos.values() if v == 'gravado')} gravadas.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('etapa', choices=('levantar', 'baixar', 'reprocessar', 'gravar'))
    parser.add_argument('--dispositivo', default='pi-campo-01')
    parser.add_argument('--bucket', default=BUCKET)
    parser.add_argument('--dados', default=str(RAIZ/'runtime'/'mascaras_historico'))
    parser.add_argument('--originais-locais', default=str(RAIZ/'runtime'/'campo_2411'/'originais'),
                        help='pasta com <id>.jpg já baixados (ex.: análise de 24/11), para não baixar de novo')
    parser.add_argument('--dias', default='', help="só estes dias de Brasília no levantar, ex.: "
                        "'14/11/2026-21/11/2026,24/11/2026'; vazio: todos")
    parser.add_argument('--executar', action='store_true', help='só em gravar: grava de fato no Storage e no RTDB')
    args = parser.parse_args(argv)
    if not ID.match(args.dispositivo):
        parser.error('dispositivo inválido')
    dict(levantar=levantar, baixar=baixar, reprocessar=reprocessar, gravar=gravar)[args.etapa](args)


if __name__ == '__main__':
    main()
