"""API do IARAH no Cloud Run (TC1 §3.3.2): recebe da Raspberry e grava no RTDB e no bucket.

Execução: uvicorn api.main:criar_app_padrao --factory. Nos testes, criar_app(servico, verificador)
com repositório e verificador falsos (sem rede).

Ordem em cada rota: autenticação -> tipo de conteúdo -> tamanho -> leitura limitada -> validação.
Assim um pedido sem token ou grande demais é recusado antes de o corpo ser lido."""
import json
import logging
import os
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from api import modelos
from api.autenticacao import ErroAutenticacao, ErroPermissao, administrador_do_cabecalho, dispositivo_do_cabecalho
from api.repositorio import ErroArmazenamento
from api.servicos import Conflito, Indisponivel, Invalido, MuitosPedidos, NaoEncontrado

LIMITE_ANALISE = 128_000
LIMITE_ORIGINAL = 1_000_000
LIMITE_MEDICAO = 16_000
LIMITE_HEARTBEAT = 4_096
LIMITE_EVENTOS = 64_000
LIMITE_CONFIGURACAO = 4_096
LIMITE_TESTE = 512

log = logging.getLogger('iarah.api')


class ErroHTTP(Exception):
    def __init__(self, status, mensagem, cabecalhos=None):
        super().__init__(mensagem)
        self.status, self.mensagem, self.cabecalhos = status, mensagem, cabecalhos


async def ler_corpo(request, limite, tipo):
    if request.headers.get('content-type', '').split(';')[0].strip().lower() != tipo:
        raise ErroHTTP(415, f'Content-Type deve ser {tipo}')
    declarado = request.headers.get('content-length')
    if declarado is not None:
        if not declarado.isdigit():
            raise ErroHTTP(400, 'Content-Length inválido')
        if int(declarado) > limite:
            raise ErroHTTP(413, f'Corpo acima de {limite} bytes')
    corpo = bytearray()
    async for parte in request.stream():
        corpo += parte
        if len(corpo) > limite:  # corpo sem Content-Length (ou mentindo): para de ler no limite
            raise ErroHTTP(413, f'Corpo acima de {limite} bytes')
    if not corpo:
        raise ErroHTTP(400, 'Corpo vazio')
    return bytes(corpo)


async def ler_json(request, limite, modelo):
    corpo = await ler_corpo(request, limite, 'application/json')
    try:
        dados = json.loads(corpo, parse_constant=modelos.recusar_constante)
    except (ValueError, UnicodeDecodeError):
        raise ErroHTTP(400, 'JSON inválido') from None
    try:
        return modelo.model_validate(dados)
    except ValidationError as exc:
        # Só local e motivo: nunca ecoa o conteúdo recebido (pode ter base64 grande).
        detalhes = ['.'.join(str(p) for p in e['loc']) + ': ' + e['msg'] for e in exc.errors(include_input=False, include_url=False)]
        raise ErroHTTP(422, '; '.join(detalhes)[:1000]) from None


def criar_app(servico, verificador, versao=None):
    app = FastAPI(title='IARAH API', docs_url=None, redoc_url=None, openapi_url=None)
    versao = versao or os.environ.get('VERSAO_API') or os.environ.get('K_REVISION', 'local')

    def autenticar(request):
        dispositivo = dispositivo_do_cabecalho(request.headers.get('authorization'), verificador)
        request.state.dispositivo = dispositivo
        return dispositivo

    def mesmo_dispositivo(dispositivo, informado):
        if informado != dispositivo:
            raise ErroPermissao('device_id diferente do dispositivo do token')

    @app.middleware('http')
    async def registrar(request, chamar):
        inicio = time.perf_counter()
        resposta = await chamar(request)
        rota = getattr(request.scope.get('route'), 'path', request.url.path)
        # Sem corpo, token ou base64: só o necessário para operar.
        log.info('%s %s %s %s %.0f ms', request.method, rota, resposta.status_code,
                 getattr(request.state, 'dispositivo', '-'), (time.perf_counter()-inicio)*1000)
        return resposta

    @app.exception_handler(ErroHTTP)
    async def _http(request, exc):
        return JSONResponse({'erro': exc.mensagem}, exc.status, headers=exc.cabecalhos)

    @app.exception_handler(ErroAutenticacao)
    async def _401(request, exc):
        return JSONResponse({'erro': str(exc)}, 401, headers={'WWW-Authenticate': 'Bearer'})

    for classe, status in ((ErroPermissao, 403), (NaoEncontrado, 404), (Conflito, 409), (Invalido, 422),
                           (MuitosPedidos, 429), (Indisponivel, 503), (ErroArmazenamento, 503)):
        def tratar(request, exc, status=status):
            mensagem = 'Armazenamento indisponível' if isinstance(exc, ErroArmazenamento) else str(exc)
            return JSONResponse({'erro': mensagem}, status)
        app.add_exception_handler(classe, tratar)

    @app.get('/health')
    def health():
        return {'status': 'ok', 'versao': versao}

    @app.post('/v1/analises')
    async def analises(request: Request):
        dispositivo = autenticar(request)
        entrada = await ler_json(request, LIMITE_ANALISE, modelos.AnaliseEntrada)
        mesmo_dispositivo(dispositivo, entrada.metadados.device_id)
        corpo, criada = await run_in_threadpool(servico.receber_analise, dispositivo, entrada.model_dump(exclude_none=True))
        return JSONResponse(corpo, 201 if criada else 200)

    @app.put('/v1/analises/{nome}/original')
    async def original(nome: str, request: Request):
        dispositivo = autenticar(request)
        if not modelos.re_id.fullmatch(nome):
            raise ErroHTTP(422, 'id inválido')
        conteudo = await ler_corpo(request, LIMITE_ORIGINAL, 'image/jpeg')
        if not conteudo.startswith(modelos.JPEG):
            raise ErroHTTP(415, 'O corpo não é um JPEG')
        corpo, criado = await run_in_threadpool(servico.receber_original, dispositivo, nome, conteudo)
        return JSONResponse(corpo, 201 if criado else 200)

    @app.post('/v1/medicoes')
    async def medicoes(request: Request):
        dispositivo = autenticar(request)
        entrada = await ler_json(request, LIMITE_MEDICAO, modelos.MedicaoEntrada)
        mesmo_dispositivo(dispositivo, entrada.device_id)
        corpo, criada = await run_in_threadpool(servico.receber_medicao, dispositivo, entrada.model_dump(exclude_none=True))
        return JSONResponse(corpo, 201 if criada else 200)

    @app.post('/v1/heartbeat')
    async def heartbeat(request: Request):
        dispositivo = autenticar(request)
        entrada = await ler_json(request, LIMITE_HEARTBEAT, modelos.Heartbeat)
        mesmo_dispositivo(dispositivo, entrada.device_id)
        await run_in_threadpool(servico.receber_heartbeat, dispositivo, entrada.model_dump())
        return Response(status_code=204)

    @app.post('/v1/eventos')
    async def eventos(request: Request):
        dispositivo = autenticar(request)
        entrada = await ler_json(request, LIMITE_EVENTOS, modelos.Eventos)
        lista = [e.model_dump(exclude_none=True) for e in entrada.eventos]
        return await run_in_threadpool(servico.receber_eventos, dispositivo, lista)

    @app.get('/v1/configuracao')
    async def configuracao(request: Request):
        dispositivo = autenticar(request)
        atual = await run_in_threadpool(servico.configuracao, dispositivo)
        etag = '"' + str(atual.get('revision', '')) + '"'
        if request.headers.get('if-none-match') == etag:
            return Response(status_code=304, headers={'ETag': etag})
        return JSONResponse(atual, headers={'ETag': etag})

    @app.put('/v1/configuracao/inicial')
    async def configuracao_inicial(request: Request):
        dispositivo = autenticar(request)
        entrada = await ler_json(request, LIMITE_CONFIGURACAO, modelos.Configuracao)
        mesmo_dispositivo(dispositivo, entrada.device_id)
        valor, _ = await run_in_threadpool(servico.configuracao_inicial, dispositivo, entrada.model_dump())
        return JSONResponse(valor, 201)

    @app.post('/v1/configuracao/confirmacao')
    async def confirmacao(request: Request):
        dispositivo = autenticar(request)
        entrada = await ler_json(request, LIMITE_CONFIGURACAO, modelos.Confirmacao)
        await run_in_threadpool(servico.confirmar_configuracao, dispositivo, entrada.revision, entrada.aplicada_em)
        return Response(status_code=204)

    @app.post('/v1/alertas/teste')
    async def alerta_teste(request: Request):
        """Botão "Enviar alerta de teste" do painel (só ADM): mesmo caminho do alerta real, marcado como teste."""
        uid = administrador_do_cabecalho(request.headers.get('authorization'), verificador)
        request.state.dispositivo = 'painel'
        entrada = await ler_json(request, LIMITE_TESTE, modelos.AlertaTeste)
        corpo = await run_in_threadpool(servico.alerta_teste, entrada.device_id, uid)
        return JSONResponse(corpo, 201)

    return app


def criar_app_padrao():
    """Cloud Run: projeto, RTDB e bucket por variáveis de ambiente; credencial pela conta de serviço anexada."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from firebase_support import Settings
    from api.autenticacao import VerificadorFirebase
    from api.repositorio import FirebaseRepositorio
    from api.servicos import Servico
    from api.notificacao import notificador_do_ambiente
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s %(message)s')
    repositorio = FirebaseRepositorio.criar(Settings.load())
    # E-mail: SMTP_USUARIO (variável comum) e SMTP_SENHA (montada do Secret Manager); sem eles, nada é enviado.
    return criar_app(Servico(repositorio, notificador_do_ambiente(repositorio)), VerificadorFirebase(repositorio.app))
