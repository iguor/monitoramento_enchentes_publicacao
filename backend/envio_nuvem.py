"""Envio pela API na nuvem (sync_mode "cloud_run", fase B4). Roda só no enchentes-firebase.

O coletor e a API local não mudam: as filas continuam as mesmas (analyses.sqlite3 e received.sqlite3)
e a agenda de 120 s não depende do envio. Ordem de cada ciclo (a cada 15 s):
  1. configuração (a cada 5 min, If-None-Match; 404 -> semeia com a local);
  2. análises e medições pendentes, na ordem de chegada;
  3. eventos do sincronizador;
  4. heartbeat (a cada 60 s, só se o coletor informou há até 150 s);
  5. segunda passada: originais JPEG, só quando não sobrou análise nem medição pendente.

Falhas:
  - rede, timeout, 5xx e 429: espera crescente (15 s até 10 min), nada é descartado nem conta tentativa;
  - 401 e 403: a fila inteira pausa (nada é descartado), evento envio_bloqueado_autenticacao e estado
    em fila_nuvem; a cada 5 min tenta renovar o token e retoma (evento envio_retomado);
  - 400, 409, 413, 415 e 422 (e 404 no original): o item é rejeitado depois de 3 tentativas
    (evento envio_rejeitado) e a fila segue.

Credencial: runtime/dispositivo-nuvem.json (permissão 600), criada por deploy/nuvem/credencial_dispositivo.py.
Guarda o refresh token do Firebase Auth, nunca a senha. O token não é registrado em log.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CREDENCIAL = Path(__file__).resolve().parents[1]/'runtime/dispositivo-nuvem.json'
TIMEOUT = (10, 40)   # conexão, leitura
ESPERA_MIN_S, ESPERA_MAX_S = 15, 600
CONFIG_A_CADA_S, HEARTBEAT_A_CADA_S, BLOQUEIO_A_CADA_S = 300, 60, 300
HEARTBEAT_FRESCO_S = 150
TENTATIVAS_REJEICAO = 3
REJEITAVEIS = {400, 409, 413, 415, 422}
LOTE = 20                 # análises e medições por ciclo
ORIGINAIS_POR_CICLO = 5   # segunda passada
LIMITE_ORIGINAL = 1_000_000
CAMPOS_HEARTBEAT = ('device_id', 'interval_seconds', 'critical_level_cm', 'hysteresis_cm', 'pending', 'sampled_at',
                    'source_mode', 'calibration', 'last_success', 'last_error', 'camera_status', 'camera_failures',
                    'camera_last_error', 'model', 'model_error', 'last_analysis', 'analysis_pending',
                    'disk_free_bytes', 'disk_total_bytes', 'cpu_c', 'horario_confiavel', 'throttled',
                    'tensao_baixa_agora', 'tensao_baixa_desde_boot', 'camera_failures_total', 'camera_ultima_falha',
                    'camera_ultima_falha_erro')


class ErroTransitorio(Exception):
    """Rede, timeout, 5xx ou 429: tentar de novo mais tarde, sem descartar."""


class ErroAutenticacao(Exception):
    """401/403 ou refresh token recusado: pausa a fila inteira."""


class Rejeitado(Exception):
    def __init__(self, status, mensagem=''):
        super().__init__(f'HTTP {status}')
        self.status, self.mensagem = status, mensagem[:200]


def agora_iso():
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------- credencial e token

def carregar_credencial(caminho=CREDENCIAL):
    caminho = Path(caminho)
    if not caminho.exists():
        raise FileNotFoundError(f'Credencial ausente: {caminho}. Rode deploy/nuvem/credencial_dispositivo.py na Pi.')
    if os.name == 'posix' and stat.S_IMODE(caminho.stat().st_mode) & 0o077:
        raise PermissionError(f'{caminho} precisa de permissão 600 (chmod 600).')
    dados = json.loads(caminho.read_text(encoding='utf-8'))
    for campo in ('api_url', 'api_key', 'device_id', 'refresh_token'):
        if not dados.get(campo):
            raise ValueError(f'Credencial sem o campo {campo}')
    return dados


def gravar_credencial(caminho, dados):
    """Gravação atômica com permissão 600 desde a criação do arquivo temporário."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    descritor, temporario = tempfile.mkstemp(dir=caminho.parent, prefix='.dispositivo-nuvem-')
    try:
        if os.name == 'posix':
            os.fchmod(descritor, 0o600)
        with os.fdopen(descritor, 'w', encoding='utf-8') as saida:
            json.dump(dados, saida, indent=2)
            saida.flush()
            os.fsync(saida.fileno())
        os.replace(temporario, caminho)
    except BaseException:
        Path(temporario).unlink(missing_ok=True)
        raise


class Tokens:
    """ID token do Firebase Auth renovado pelo refresh token (válido por 1 h; renova com 10 min de folga)."""
    URL = 'https://securetoken.googleapis.com/v1/token?key='

    def __init__(self, credencial, sessao, caminho=CREDENCIAL, relogio=time.time):
        self.credencial, self.sessao, self.caminho, self.relogio = credencial, sessao, Path(caminho), relogio
        self.token, self.expira = None, 0

    def obter(self, renovar=False):
        if renovar or self.token is None or self.relogio() >= self.expira - 600:
            self._renovar()
        return self.token

    def _renovar(self):
        try:
            resposta = self.sessao.request('POST', self.URL + self.credencial['api_key'], timeout=TIMEOUT,
                                           data={'grant_type': 'refresh_token', 'refresh_token': self.credencial['refresh_token']})
        except Exception as exc:
            raise ErroTransitorio(f'Renovação do token sem rede ({type(exc).__name__})') from None
        if resposta.status_code >= 500 or resposta.status_code == 429:
            raise ErroTransitorio(f'Renovação do token: HTTP {resposta.status_code}')
        if resposta.status_code != 200:
            # TOKEN_EXPIRED, USER_DISABLED, INVALID_REFRESH_TOKEN...: precisa de ação humana.
            raise ErroAutenticacao(f'Renovação do token recusada (HTTP {resposta.status_code})')
        dados = resposta.json()
        self.token, self.expira = dados['id_token'], self.relogio() + int(dados.get('expires_in', 3600))
        if dados.get('refresh_token') and dados['refresh_token'] != self.credencial['refresh_token']:
            self.credencial = dict(self.credencial, refresh_token=dados['refresh_token'])
            gravar_credencial(self.caminho, self.credencial)


class Cliente:
    """HTTP para a API: um 401 renova o token e repete uma vez; classifica as respostas."""

    def __init__(self, credencial, sessao, tokens):
        self.base, self.sessao, self.tokens = credencial['api_url'].rstrip('/'), sessao, tokens

    def chamar(self, metodo, caminho, corpo=None, tipo='application/json', cabecalhos=None, aceitar=()):
        dados = json.dumps(corpo, allow_nan=False).encode() if isinstance(corpo, (dict, list)) else corpo
        for tentativa in (0, 1):
            headers = dict(cabecalhos or {}, Authorization='Bearer ' + self.tokens.obter(renovar=tentativa == 1))
            if dados is not None:
                headers['Content-Type'] = tipo
            try:
                resposta = self.sessao.request(metodo, self.base + caminho, headers=headers, data=dados, timeout=TIMEOUT)
            except Exception as exc:
                raise ErroTransitorio(f'{metodo} {caminho} sem rede ({type(exc).__name__})') from None
            if resposta.status_code == 401 and tentativa == 0:
                continue
            break
        codigo = resposta.status_code
        if codigo < 300 or codigo == 304 or codigo in aceitar:
            return resposta
        if codigo in (401, 403):
            raise ErroAutenticacao(f'{metodo} {caminho}: HTTP {codigo}')
        if codigo in REJEITAVEIS:
            try:
                mensagem = resposta.json().get('erro', '')
            except Exception:
                mensagem = ''
            raise Rejeitado(codigo, mensagem)
        raise ErroTransitorio(f'{metodo} {caminho}: HTTP {codigo}')


# ---------------------------------------------------------------- estado local

@contextmanager
def conexao(caminho):
    db = sqlite3.connect(caminho, timeout=10)
    try:
        with db:
            yield db
    finally:
        db.close()


def preparar_estado(caminho):
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    with conexao(caminho) as db:
        db.execute('CREATE TABLE IF NOT EXISTS estado (chave TEXT PRIMARY KEY, valor TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS tentativas (tipo TEXT, id TEXT, n INTEGER NOT NULL, ultimo TEXT, PRIMARY KEY(tipo,id))')
        db.execute('''CREATE TABLE IF NOT EXISTS originais (id TEXT PRIMARY KEY, caminho TEXT NOT NULL, sha256 TEXT NOT NULL,
                      status TEXT NOT NULL DEFAULT 'pendente', criado_em TEXT)''')
        db.execute('''CREATE TABLE IF NOT EXISTS eventos (id TEXT PRIMARY KEY, corpo TEXT NOT NULL,
                      status TEXT NOT NULL DEFAULT 'pendente')''')


class EnvioNuvem:
    def __init__(self, config_path, database, analysis_database, originals_dir, credencial=None, sessao=None,
                 credencial_path=CREDENCIAL, estado_path=None, project_id=None, relogio=time.time):
        if sessao is None:
            import requests
            sessao = requests.Session()
        self.config_path, self.database = Path(config_path), Path(database)
        self.analysis_database, self.originals_dir = Path(analysis_database), Path(originals_dir)
        self.credencial = credencial or carregar_credencial(credencial_path)
        self.relogio = relogio
        self.tokens = Tokens(self.credencial, sessao, credencial_path, relogio)
        self.cliente = Cliente(self.credencial, sessao, self.tokens)
        self.nuvem = self.credencial['device_id']   # o dispositivo vem do token; a fila local continua com o id local
        self.project_id = project_id or self.credencial.get('project_id', 'iarah-c569a')
        self.estado_path = Path(estado_path or self.analysis_database.parent/'nuvem.sqlite3')
        preparar_estado(self.estado_path)
        self._evento('reinicio_sincronizador', 'info', 'Sincronizador iniciado no modo cloud_run')

    # ---- estado
    def _ler(self, chave, padrao=None):
        with conexao(self.estado_path) as db:
            linha = db.execute('SELECT valor FROM estado WHERE chave=?', (chave,)).fetchone()
        return json.loads(linha[0]) if linha else padrao

    def _gravar(self, chave, valor):
        with conexao(self.estado_path) as db:
            db.execute('INSERT INTO estado VALUES (?,?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor', (chave, json.dumps(valor)))

    def _evento(self, tipo, severidade, mensagem, detalhes=None):
        ms = int(self.relogio()*1000)
        ident = f'{tipo}-{ms}'
        corpo = dict(id=ident, timestamp_ms=ms, tipo=tipo, severidade=severidade, mensagem=mensagem[:300])
        if detalhes:
            corpo['detalhes'] = detalhes
        with conexao(self.estado_path) as db:
            db.execute('INSERT OR IGNORE INTO eventos (id, corpo) VALUES (?,?)', (ident, json.dumps(corpo)))

    def _local_device(self):
        from config_store import ConfigStore
        return ConfigStore(self.config_path, self.database.parent/'control-token.txt').public()['device_id']

    # ---- ciclo
    def ciclo(self):
        """Uma passada; nunca levanta: devolve o resumo (também usado no heartbeat como fila_nuvem)."""
        agora = self.relogio()
        bloqueio = self._ler('bloqueio')
        if bloqueio:
            if agora < bloqueio['proxima']:
                return self.fila()
            try:
                self.tokens.obter(renovar=True)
                self.cliente.chamar('GET', '/v1/configuracao', aceitar=(404,))
            except ErroAutenticacao as exc:
                self._gravar('bloqueio', dict(bloqueio, proxima=agora + BLOQUEIO_A_CADA_S, motivo=str(exc)))
                return self.fila()
            except ErroTransitorio:
                self._gravar('bloqueio', dict(bloqueio, proxima=agora + ESPERA_MIN_S))
                return self.fila()
            self._gravar('bloqueio', None)
            self._evento('envio_retomado', 'info', 'Envio à nuvem retomado depois de renovar o token',
                         dict(bloqueado_desde=bloqueio['desde']))
            logging.info('Envio à nuvem retomado')
        espera = self._ler('espera') or {}
        if agora < espera.get('proxima', 0):
            return self.fila()
        fila = None
        try:
            self._configuracao(agora)
            self._analises()
            self._medicoes()
            self._eventos()
            # Uma contagem da fila por ciclo: vale para o heartbeat, para decidir a segunda passada e
            # para o retorno (os originais tratados na segunda passada são descontados).
            fila = self.fila()
            self._heartbeat(agora, fila)
            if not fila['analises_pendentes'] + fila['medicoes_pendentes']:
                fila['originais_pendentes'] = max(0, fila['originais_pendentes'] - self._originais())
            self._gravar('espera', None)
            self._gravar('ultimo_envio', agora_iso())
            fila.update(espera_s=0, ultimo_envio=self._ler('ultimo_envio'))
        except ErroAutenticacao as exc:
            self._gravar('bloqueio', dict(desde=agora_iso(), motivo=str(exc), proxima=agora + BLOQUEIO_A_CADA_S))
            self._evento('envio_bloqueado_autenticacao', 'erro', 'Envio à nuvem pausado: autenticação recusada',
                         dict(motivo=str(exc)))
            logging.error('Envio à nuvem pausado (%s); fila preservada', exc)
        except Exception as exc:   # ErroTransitorio e qualquer falha inesperada: espera crescente, nada descartado
            n = espera.get('n', 0) + 1
            segundos = min(ESPERA_MAX_S, ESPERA_MIN_S * 2 ** (n - 1))
            self._gravar('espera', dict(n=n, proxima=agora + segundos, motivo=str(exc) if isinstance(exc, ErroTransitorio)
                                        else f'Falha inesperada ({type(exc).__name__})'))
            if segundos >= 300 and n == 6:
                self._evento('envio_atrasado', 'aviso', 'Envio à nuvem atrasado', dict(motivo=str(exc)))
            logging.warning('Nuvem indisponível (%s); nova tentativa em %d s, fila preservada', exc, segundos)
            fila = None
        return fila if fila is not None else self.fila()

    def _rejeitar_ou_contar(self, tipo, ident, erro):
        with conexao(self.estado_path) as db:
            db.execute('''INSERT INTO tentativas VALUES (?,?,1,?) ON CONFLICT(tipo,id)
                          DO UPDATE SET n=n+1, ultimo=excluded.ultimo''', (tipo, ident, f'HTTP {erro.status}'))
            n = db.execute('SELECT n FROM tentativas WHERE tipo=? AND id=?', (tipo, ident)).fetchone()[0]
        if n < TENTATIVAS_REJEICAO:
            return False
        self._evento('envio_rejeitado', 'erro', f'{tipo} {ident} rejeitado pela API (HTTP {erro.status})',
                     dict(tipo=tipo, id=ident, status=erro.status, erro=erro.mensagem))
        logging.error('%s %s rejeitado pela API (HTTP %s) depois de %d tentativas', tipo, ident, erro.status, n)
        return True

    # ---- configuração
    def _configuracao(self, agora):
        if agora - (self._ler('config_em') or 0) < CONFIG_A_CADA_S:
            return
        from config_store import ConfigStore
        store = ConfigStore(self.config_path, self.database.parent/'control-token.txt')
        etag = self._ler('config_etag')
        resposta = self.cliente.chamar('GET', '/v1/configuracao', cabecalhos={'If-None-Match': etag} if etag else None,
                                       aceitar=(404,))
        if resposta.status_code == 404:
            local = dict(store.public(), device_id=self.nuvem)
            semeada = self.cliente.chamar('PUT', '/v1/configuracao/inicial', local, aceitar=(409,))
            self._gravar('config_em', agora - CONFIG_A_CADA_S if semeada.status_code == 409 else agora)
            self._gravar('config_aplicada', local['revision'])
            return
        self._gravar('config_em', agora)
        if resposta.status_code == 304:
            return
        desejada = resposta.json()
        self._gravar('config_etag', resposta.headers.get('ETag'))
        if desejada.get('revision') == self._ler('config_aplicada'):
            return
        local = store.public()
        mudanca = {k: desejada[k] for k in ('interval_seconds', 'critical_level_cm')}
        mudanca.update(device_id=local['device_id'], revision=local['revision'], calibration=desejada['calibration'])
        try:
            store.update(mudanca)
        except Exception as exc:
            self._evento('config_invalida', 'erro', 'Configuração da nuvem não aplicada',
                         dict(revisao=desejada.get('revision'), erro=str(exc)[:200]))
            self._gravar('config_aplicada', desejada.get('revision'))
            return
        self._gravar('config_aplicada', desejada['revision'])
        self.cliente.chamar('POST', '/v1/configuracao/confirmacao', dict(revision=desejada['revision'], aplicada_em=agora_iso()),
                            aceitar=(404,))
        self._evento('config_aplicada', 'info', 'Configuração da nuvem aplicada',
                     dict(revisao=desejada['revision'], interval_seconds=desejada['interval_seconds'],
                          critical_level_cm=desejada['critical_level_cm']))

    # ---- análises e medições
    def _analises(self):
        from carga_nuvem import montar_analise
        import analysis_store
        device = self._local_device()
        with analysis_store.connection(self.analysis_database) as db:
            linhas = db.execute("""SELECT id, metadata, result FROM analyses WHERE project_id=? AND device_id=?
                                   AND status='pending' ORDER BY rowid LIMIT ?""", (self.project_id, device, LOTE)).fetchall()
        for nome, metadados, resultado in linhas:
            metadados = dict(json.loads(metadados), device_id=self.nuvem)
            captura = metadados.get('capture') or {}
            original = self._arquivo_original(captura)
            status = 'sent'
            try:
                corpo = montar_analise(metadados, json.loads(resultado), captura.get('original_sha256') if original else None)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                # Carga local que nunca vai passar (imagem corrompida, campo ausente): rejeita já, sem travar a fila.
                corpo = None
                self._evento('envio_rejeitado', 'erro', f'analise {nome} com carga local inválida',
                             dict(tipo='analise', id=nome, status=0, erro=type(exc).__name__))
                status = 'rejeitado'
            try:
                if corpo is not None:
                    self.cliente.chamar('POST', '/v1/analises', corpo)
            except Rejeitado as erro:
                if not self._rejeitar_ou_contar('analise', nome, erro):
                    continue
                status = 'rejeitado'
            with analysis_store.connection(self.analysis_database) as db:
                db.execute('UPDATE analyses SET status=? WHERE project_id=? AND device_id=? AND id=?',
                           (status, self.project_id, device, nome))
            if status == 'sent' and original is not None:
                with conexao(self.estado_path) as db:
                    db.execute('INSERT OR IGNORE INTO originais (id, caminho, sha256, criado_em) VALUES (?,?,?,?)',
                               (nome, captura['original_path'], captura['original_sha256'], agora_iso()))

    def _arquivo_original(self, captura):
        relativo = captura.get('original_path') or ''
        if not relativo.startswith('originais/') or '..' in relativo or not captura.get('original_sha256'):
            return None
        caminho = self.originals_dir/relativo.split('/', 1)[1]
        return caminho if caminho.is_file() else None

    def _medicoes(self):
        from carga_nuvem import montar_medicao
        from firebase_sync import connection, prepare
        prepare(self.database)
        with connection(self.database) as db:
            linhas = db.execute("""SELECT r.device_id, r.id, r.payload FROM received r LEFT JOIN firebase_exports f
                ON r.device_id=f.device_id AND r.id=f.id WHERE json_extract(r.payload,'$.source')='ia'
                AND COALESCE(f.status,'pending') NOT IN ('sent','rejeitado') ORDER BY r.rowid LIMIT ?""", (LOTE,)).fetchall()
        for device, nome, carga in linhas:
            status, erro = 'sent', None
            try:
                self.cliente.chamar('POST', '/v1/medicoes', dict(montar_medicao(json.loads(carga)), device_id=self.nuvem))
            except Rejeitado as exc:
                if not self._rejeitar_ou_contar('medicao', nome, exc):
                    continue
                status, erro = 'rejeitado', f'HTTP {exc.status}'
            with connection(self.database) as db:
                db.execute('''INSERT INTO firebase_exports VALUES (?,?,?,1,?,?)
                    ON CONFLICT(device_id,id) DO UPDATE SET status=excluded.status,
                    attempts=attempts+1,last_error=excluded.last_error,updated_at=excluded.updated_at''',
                    (device, nome, status, erro, agora_iso()))

    # ---- eventos e heartbeat
    def _eventos(self):
        with conexao(self.estado_path) as db:
            linhas = db.execute("SELECT id, corpo FROM eventos WHERE status='pendente' ORDER BY rowid LIMIT 50").fetchall()
        if not linhas:
            return
        try:
            self.cliente.chamar('POST', '/v1/eventos', dict(eventos=[json.loads(c) for _, c in linhas]))
            status = 'enviado'
        except Rejeitado:
            status = 'rejeitado'   # eventos são diagnóstico: um lote recusado não trava a fila
        with conexao(self.estado_path) as db:
            db.executemany('UPDATE eventos SET status=? WHERE id=?', [(status, i) for i, _ in linhas])

    def _tensao(self, dados):
        """Evento tensao_baixa quando o bit 0 (agora) ou 16 (desde o boot) do get_throttled liga;
        tensao_normalizada quando o bit 0 desliga. O bit 16 pega quedas curtas entre duas amostras."""
        if dados.get('throttled') is None:
            return
        atual = dict(agora=bool(dados.get('tensao_baixa_agora')), desde_boot=bool(dados.get('tensao_baixa_desde_boot')))
        anterior = self._ler('tensao') or dict(agora=False, desde_boot=False)
        if atual == anterior:
            return
        self._gravar('tensao', atual)
        bruto = f"0x{int(dados['throttled']):x}"
        if (atual['agora'] and not anterior['agora']) or (atual['desde_boot'] and not anterior['desde_boot']):
            self._evento('tensao_baixa', 'aviso', 'Tensão baixa na alimentação da Raspberry (powerbank ou cabo)',
                         dict(throttled=bruto, agora=atual['agora'], desde_boot=atual['desde_boot']))
            logging.warning('Tensão baixa (get_throttled %s)', bruto)
        elif anterior['agora'] and not atual['agora']:
            self._evento('tensao_normalizada', 'info', 'Tensão da alimentação normalizada', dict(throttled=bruto))

    def _camera(self, dados):
        """Item 5: camera_falha quando o total acumulado de falhas do coletor sobe (pega falhas que se resolvem antes
        do heartbeat seguinte) e camera_recuperada quando as falhas seguidas voltam a 0. Total menor que o guardado:
        o coletor reiniciou e o contador recomeçou."""
        total = dados.get('camera_failures_total')
        if not isinstance(total, int) or isinstance(total, bool):
            return   # coletor antigo, sem o contador
        seguidas = dados.get('camera_failures') if isinstance(dados.get('camera_failures'), int) else 0
        anterior = self._ler('camera') or dict(total=0, falhando=False)
        base = anterior['total'] if total >= anterior['total'] else 0
        novas = total - base
        if novas == 0 and anterior['falhando'] == (seguidas > 0) and total == anterior['total']:
            return
        self._gravar('camera', dict(total=total, falhando=seguidas > 0))
        if novas > 0:
            erro = str(dados.get('camera_ultima_falha_erro') or dados.get('camera_last_error') or '')[:200]
            self._evento('camera_falha', 'erro', f'Falha da câmera: {novas} nova(s) desde o último aviso; '
                         f'{seguidas} seguida(s) agora', dict(novas=novas, total_desde_inicio=total, seguidas=seguidas,
                                                             ultima_falha=dados.get('camera_ultima_falha'), erro=erro))
            logging.warning('Falha da câmera registrada como evento (%d nova(s))', novas)
        if (anterior['falhando'] or novas > 0) and seguidas == 0:
            self._evento('camera_recuperada', 'info', 'Câmera voltou a capturar', dict(total_desde_inicio=total))

    def _heartbeat(self, agora, fila):
        if agora - (self._ler('heartbeat_em') or 0) < HEARTBEAT_A_CADA_S:
            return
        from firebase_sync import connection
        with connection(self.database) as db:
            linha = db.execute('SELECT received_at, payload FROM heartbeats WHERE device_id=?', (self._local_device(),)).fetchone()
        self._gravar('heartbeat_em', agora)
        if not linha:
            return
        idade = agora - datetime.fromisoformat(linha[0]).timestamp()
        if idade > HEARTBEAT_FRESCO_S:
            # Coletor parado: não renovar o "conectado" do painel com uma amostra velha.
            logging.warning('Heartbeat local com %.0f s; não enviado à nuvem', idade)
            return
        dados = json.loads(linha[1])
        self._tensao(dados)
        self._camera(dados)
        corpo = {k: dados[k] for k in CAMPOS_HEARTBEAT if dados.get(k) is not None}
        corpo.update(device_id=self.nuvem, fila_nuvem=fila, config_revisao=self._ler('config_aplicada'))
        if corpo['config_revisao'] is None:
            corpo.pop('config_revisao')
        try:
            self.cliente.chamar('POST', '/v1/heartbeat', corpo)
        except Rejeitado as exc:
            logging.error('Heartbeat recusado pela API (HTTP %s): %s', exc.status, exc.mensagem)

    # ---- segunda passada: originais
    def _originais(self):
        """Devolve quantos saíram de 'pendente' neste ciclo."""
        tratados = 0
        with conexao(self.estado_path) as db:
            linhas = db.execute("SELECT id, caminho, sha256 FROM originais WHERE status='pendente' ORDER BY rowid LIMIT ?",
                                (ORIGINAIS_POR_CICLO,)).fetchall()
        for nome, relativo, sha in linhas:
            caminho = self.originals_dir/relativo.split('/', 1)[1]
            status = 'enviado'
            try:
                conteudo = caminho.read_bytes()
            except OSError:
                conteudo = None
                status = 'ausente'   # apagado pela retenção antes do envio
            if conteudo is not None and (len(conteudo) > LIMITE_ORIGINAL or hashlib.sha256(conteudo).hexdigest() != sha):
                status = 'ausente'
            if conteudo is not None and status == 'enviado':
                try:
                    self.cliente.chamar('PUT', f'/v1/analises/{nome}/original', conteudo, tipo='image/jpeg')
                except Rejeitado as exc:
                    if not self._rejeitar_ou_contar('original', nome, exc):
                        continue
                    status = 'rejeitado'
                except ErroTransitorio:
                    raise
            if status == 'ausente':
                logging.warning('Original %s indisponível ou alterado na Pi; não enviado', nome)
            with conexao(self.estado_path) as db:
                db.execute('UPDATE originais SET status=? WHERE id=?', (status, nome))
            tratados += 1
        return tratados

    # ---- resumo
    def fila(self):
        import analysis_store
        from firebase_sync import connection, prepare
        try:
            device = self._local_device()
        except Exception:
            device = ''
        with analysis_store.connection(self.analysis_database) as db:
            analises = db.execute("SELECT COUNT(*) FROM analyses WHERE project_id=? AND device_id=? AND status='pending'",
                                  (self.project_id, device)).fetchone()[0]
        prepare(self.database)
        with connection(self.database) as db:
            medicoes = db.execute("""SELECT COUNT(*) FROM received r LEFT JOIN firebase_exports f
                ON r.device_id=f.device_id AND r.id=f.id WHERE json_extract(r.payload,'$.source')='ia'
                AND COALESCE(f.status,'pending') NOT IN ('sent','rejeitado')""").fetchone()[0]
        with conexao(self.estado_path) as db:
            originais = db.execute("SELECT COUNT(*) FROM originais WHERE status='pendente'").fetchone()[0]
            eventos = db.execute("SELECT COUNT(*) FROM eventos WHERE status='pendente'").fetchone()[0]
            rejeitados = db.execute("SELECT COUNT(*) FROM tentativas WHERE n>=?", (TENTATIVAS_REJEICAO,)).fetchone()[0]
        bloqueio, espera = self._ler('bloqueio'), self._ler('espera') or {}
        return dict(modo='cloud_run', dispositivo_nuvem=self.nuvem, analises_pendentes=analises, medicoes_pendentes=medicoes,
                    originais_pendentes=originais, eventos_pendentes=eventos, rejeitados=rejeitados,
                    bloqueado=bool(bloqueio), motivo_bloqueio=(bloqueio or {}).get('motivo', ''),
                    espera_s=max(0, round(espera.get('proxima', 0) - self.relogio())) if espera else 0,
                    ultimo_envio=self._ler('ultimo_envio'))
