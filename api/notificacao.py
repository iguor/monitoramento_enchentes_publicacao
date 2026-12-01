"""Notificação de alertas por e-mail (TC1 §1.5 e §3.3.2; RNF: alerta em até 5 min).

Fila de saída no RTDB (notificacoes_fila/{d}/{chave}): a entrada é gravada no mesmo update que cria o
alerta (Servico.receber_medicao) e o envio acontece logo depois, no mesmo pedido. Uma entrada que
falhou é retomada nos pedidos seguintes do dispositivo (heartbeat a cada 60 s e medições), com no
máximo TENTATIVAS envios; assim uma queda da instância entre gravar o alerta e enviar não perde o
e-mail. Com cpu-throttling no Cloud Run não há trabalho em segundo plano: tudo ocorre dentro de um pedido.

Registro de cada envio no formato da entidade Notificação do TC1, em notificacoes/{d}/{id}: id,
id_alerta, canal, destinatario, status_envio, data_envio, erro_mensagem (mais tipo, tentativas,
latencia_ms). O alerta guarda o resumo em alertas/{d}/{id}/notificacao_status:
  pendente (há reenvio agendado) | enviada | parcial (parte dos destinatários falhou) | falhou |
  suprimida (limite anti-spam) | sem_destinatarios | nao_configurada (sem SMTP nesta API).

Limite anti-spam: no máximo um e-mail de alerta a cada INTERVALO_ALERTA_S por dispositivo; o aviso de
"nível normalizado" e o alerta de teste não entram nesse limite (o teste tem o seu: um por minuto).

Destinatários: configuracoes/{d}/notificacao_email/destinatarios (editado pelo ADM no painel; a API
não o devolve à Pi). Segredo: a senha de app do Gmail chega por variável de ambiente montada do
Secret Manager (SMTP_SENHA) e nunca é registrada; os logs mostram o e-mail mascarado."""
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import hashlib
import logging
import os
import re
import smtplib
import ssl
import time
from typing import Protocol

log = logging.getLogger('iarah.notificacao')

CANAL = 'email'
INTERVALO_ALERTA_S = 15*60
INTERVALO_TESTE_S = 60
TENTATIVAS = 3
ESPERAS_S = (60, 300)        # antes da 2ª e da 3ª tentativa
RESERVA_S = 120              # uma entrada em envio não é pega por outro pedido nesse tempo
POR_PEDIDO = 3
MAX_DESTINATARIOS = 5
BRASILIA = timezone(timedelta(hours=-3))   # sem horário de verão desde 2019
re_email = re.compile(r'^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$')


class Notificador(Protocol):
    def notificar(self, dispositivo: str, alerta: dict) -> str:
        """Envia (ou agenda) a notificação do alerta e devolve o status a gravar no alerta."""


class NotificadorNulo:
    """Nenhum canal configurado: não envia nada e registra 'nao_configurada', como antes."""
    com_fila = False

    def notificar(self, dispositivo, alerta):
        return 'nao_configurada'


def mascarar(email):
    local, _, dominio = str(email).partition('@')
    return (local[:2] + '***@' + dominio)[:80] if dominio else '(inválido)'


def validar_destinatarios(valores):
    """Lista limpa (minúsculas, sem repetição) ou ValueError com o motivo; no máximo MAX_DESTINATARIOS."""
    if isinstance(valores, str):
        valores = re.split(r'[\s,;]+', valores)
    limpos = []
    for valor in valores or []:
        valor = str(valor).strip().lower()
        if not valor:
            continue
        if not re_email.fullmatch(valor) or '..' in valor:
            raise ValueError(f'E-mail inválido: {valor[:80]}')
        if valor not in limpos:
            limpos.append(valor)
    if len(limpos) > MAX_DESTINATARIOS:
        raise ValueError(f'No máximo {MAX_DESTINATARIOS} destinatários')
    return limpos


def erro_curto(exc):
    """Tipo e código SMTP, nunca o texto do servidor (pode ecoar o usuário) nem a senha."""
    codigo = getattr(exc, 'smtp_code', None)
    return f'{type(exc).__name__}' + (f' {codigo}' if codigo else '')


class SMTPGmail:
    """smtp.gmail.com:465 (TLS implícito) com senha de app. `fabrica` é substituída nos testes."""

    def __init__(self, usuario, senha, host='smtp.gmail.com', porta=465, timeout=10, fabrica=smtplib.SMTP_SSL):
        self.usuario, self._senha = usuario, senha
        self.host, self.porta, self.timeout, self.fabrica = host, porta, timeout, fabrica

    def __repr__(self):
        return f'SMTPGmail({mascarar(self.usuario)})'

    def enviar(self, mensagens):
        """[(destinatario, EmailMessage)] -> {destinatario: None (ok) | erro curto}."""
        resultado = {}
        try:
            with self.fabrica(self.host, self.porta, timeout=self.timeout, context=ssl.create_default_context()) as conexao:
                conexao.login(self.usuario, self._senha)
                for destinatario, mensagem in mensagens:
                    try:
                        conexao.send_message(mensagem)
                        resultado[destinatario] = None
                    except (smtplib.SMTPException, OSError) as exc:
                        resultado[destinatario] = erro_curto(exc)
        except (smtplib.SMTPException, OSError) as exc:
            erro = erro_curto(exc)
            for destinatario, _ in mensagens:
                resultado.setdefault(destinatario, erro)
        return resultado


def _horario(ms):
    return datetime.fromtimestamp(ms/1000, BRASILIA).strftime('%d/%m/%Y %H:%M:%S')


def montar_mensagem(remetente, destinatario, dispositivo, entrada, painel_url=''):
    tipo, resumo = entrada['tipo'], entrada.get('resumo') or {}
    quando = _horario(entrada['evento_ms'])
    if tipo == 'alerta':
        assunto = f'[IARAH] ALERTA: nível crítico em {dispositivo}'
        corpo = (f"Nível crítico atingido no ponto monitorado {dispositivo}.\n\n"
                 f"Nível medido: {resumo.get('nivel_cm', 0):.1f} cm (limite {resumo.get('limite_cm', 0):.1f} cm)\n"
                 f"Horário da captura: {quando} (Brasília)\n")
    elif tipo == 'normalizado':
        assunto = f'[IARAH] Nível normalizado em {dispositivo}'
        corpo = (f"O nível voltou abaixo do limite menos a histerese em {dispositivo}.\n\n"
                 f"Nível medido: {resumo.get('nivel_cm', 0):.1f} cm\nHorário da captura: {quando} (Brasília)\n")
    else:
        assunto = f'[IARAH] Alerta de TESTE ({dispositivo})'
        corpo = (f"Este é um alerta de teste enviado pelo painel do IARAH. Nenhuma medição foi feita.\n\n"
                 f"Solicitado em: {quando} (Brasília)\n")
    corpo += f"\nPainel: {painel_url}\n" if painel_url else ''
    corpo += '\nMensagem automática do IARAH (TCC UNIP). Não responda este e-mail.\n'
    mensagem = EmailMessage()
    mensagem['From'], mensagem['To'], mensagem['Subject'] = remetente, destinatario, assunto
    mensagem.set_content(corpo)
    return mensagem


def chave_destinatario(email):
    return hashlib.sha256(email.encode()).hexdigest()[:10]


class NotificadorEmail:
    """Fila de saída no RTDB + SMTP. `repo` é o mesmo repositório da API (ler/gravar/atualizar/transacao)."""
    com_fila = True

    def __init__(self, repo, smtp, relogio=time.time, painel_url=''):
        self.repo, self.smtp, self.relogio, self.painel_url = repo, smtp, relogio, painel_url

    def agora_ms(self):
        return int(self.relogio()*1000)

    # ---- entrada na fila (gravada junto com o alerta, no mesmo update)
    def enfileirar(self, dispositivo, tipo, id_alerta, evento_ms, resumo=None):
        """{caminho: valor} para o update do alerta; a chave é estável, então o reenvio da medição não duplica."""
        chave = f'{tipo}-{id_alerta}'
        entrada = dict(id_alerta=id_alerta, tipo=tipo, evento_ms=int(evento_ms), criado_ms=self.agora_ms(),
                       proxima_ms=self.agora_ms(), tentativas=0, reservado_ate=0, resumo=resumo or {})
        return chave, {f'notificacoes_fila/{dispositivo}/{chave}': entrada}

    def destinatarios(self, dispositivo):
        try:
            return validar_destinatarios((self.repo.ler(f'configuracoes/{dispositivo}/notificacao_email/destinatarios') or []))
        except ValueError:
            log.warning('Destinatários inválidos em configuracoes/%s; nenhum e-mail enviado', dispositivo)
            return []

    # ---- envio
    def processar(self, dispositivo):
        """Envia as entradas vencidas da fila deste dispositivo (no máximo POR_PEDIDO). Nunca levanta."""
        try:
            fila = self.repo.ler(f'notificacoes_fila/{dispositivo}') or {}
        except Exception:
            log.warning('Fila de notificações indisponível para %s', dispositivo)
            return {}
        agora = self.agora_ms()
        devidas = sorted((v.get('proxima_ms', 0), k) for k, v in fila.items()
                         if isinstance(v, dict) and v.get('proxima_ms', 0) <= agora and v.get('reservado_ate', 0) <= agora)
        resultados = {}
        for _, chave in devidas[:POR_PEDIDO]:
            try:
                resultados[chave] = self.processar_chave(dispositivo, chave)
            except Exception as exc:
                log.warning('Notificação %s/%s não processada (%s); nova tentativa no próximo pedido',
                            dispositivo, chave, type(exc).__name__)
        return resultados

    def _reservar(self, caminho):
        agora, reservada = self.agora_ms(), {}

        def reservar(entrada):
            reservada.clear()
            if not entrada or entrada.get('reservado_ate', 0) > agora or entrada.get('proxima_ms', 0) > agora:
                return entrada
            reservada.update(entrada)
            return dict(entrada, reservado_ate=agora + RESERVA_S*1000)
        self.repo.transacao(caminho, reservar)
        return dict(reservada) if reservada else None

    def _liberado_pelo_limite(self, dispositivo, campo, intervalo_s):
        agora, liberado = self.agora_ms(), {}

        def conferir(estado):
            estado = dict(estado or {})
            liberado['ok'] = agora - estado.get(campo, 0) >= intervalo_s*1000
            if liberado['ok']:
                estado[campo] = agora
            return estado
        self.repo.transacao(f'notificacoes_estado/{dispositivo}', conferir)
        return liberado['ok']

    def processar_chave(self, dispositivo, chave):
        """Uma entrada: reserva, aplica o limite, envia, registra. Devolve o status do alerta (ou None se ocupada)."""
        caminho = f'notificacoes_fila/{dispositivo}/{chave}'
        entrada = self._reservar(caminho)
        if entrada is None:
            return None
        tipo, id_alerta, agora = entrada['tipo'], entrada['id_alerta'], self.agora_ms()
        campo_status = 'normalizacao_status' if tipo == 'normalizado' else 'notificacao_status'
        base_alerta = f'alertas/{dispositivo}/{id_alerta}'
        destinatarios = self.destinatarios(dispositivo)
        enviados = list(entrada.get('enviados') or [])
        faltam = [d for d in destinatarios if d not in enviados]
        gravacoes = {}

        def registro(destinatario, status, erro='', data_ms=None, tentativas=0):
            ident = f'{chave}-{chave_destinatario(destinatario)}'
            item = dict(id=ident, id_alerta=id_alerta, canal=CANAL, destinatario=destinatario, status_envio=status,
                        data_envio=datetime.fromtimestamp((data_ms or agora)/1000, timezone.utc).isoformat(),
                        data_envio_ms=data_ms or agora, erro_mensagem=erro, tipo=tipo, tentativas=tentativas)
            if status == 'enviada':
                item['latencia_ms'] = (data_ms or agora) - entrada['evento_ms']
            gravacoes[f'notificacoes/{dispositivo}/{ident}'] = item

        def concluir(status, **extra):
            gravacoes[caminho] = None
            gravacoes[f'{base_alerta}/{campo_status}'] = status
            for campo, valor in extra.items():
                gravacoes[f'{base_alerta}/{campo}'] = valor
            self.repo.atualizar('/', gravacoes)
            log.info('Notificação %s de %s: %s (%d destinatário(s))', tipo, dispositivo, status, len(destinatarios))
            return status

        if not destinatarios:
            return concluir('sem_destinatarios')
        if tipo == 'alerta' and entrada.get('tentativas', 0) == 0 and not enviados \
                and not self._liberado_pelo_limite(dispositivo, 'ultimo_alerta_ms', INTERVALO_ALERTA_S):
            for destinatario in destinatarios:
                registro(destinatario, 'suprimida', f'Limite de 1 e-mail de alerta a cada {INTERVALO_ALERTA_S//60} min')
            return concluir('suprimida')
        tentativas = entrada.get('tentativas', 0) + 1
        mensagens = [(d, montar_mensagem(self.smtp.usuario, d, dispositivo, entrada, self.painel_url)) for d in faltam]
        resultado = self.smtp.enviar(mensagens)
        enviado_ms = self.agora_ms()
        falhas = {}
        for destinatario in faltam:
            erro = resultado.get(destinatario, 'sem resposta')
            if erro is None:
                enviados.append(destinatario)
                registro(destinatario, 'enviada', '', enviado_ms, tentativas)
            else:
                falhas[destinatario] = erro
                registro(destinatario, 'falhou', erro, enviado_ms, tentativas)
        latencia = enviado_ms - entrada['evento_ms']
        if not falhas:
            return concluir('enviada', notificacao_latencia_ms=latencia)
        if tentativas >= TENTATIVAS:
            # Item 8 (01/12/2026): esgotadas as tentativas, um evento em Logs > Eventos do sistema, no mesmo update.
            # Sem endereços de e-mail: só quantos falharam, quantos receberam e o tipo do erro.
            status = 'parcial' if enviados else 'falhou'
            erro = sorted(set(falhas.values()))[0]
            ident = f'api-email_falhou-{chave}'
            gravacoes[f'eventos/{dispositivo}/{ident}'] = dict(
                id=ident, timestamp_ms=enviado_ms, tipo='email_falhou', severidade='erro', origem='api',
                mensagem=f'E-mail de {tipo} não entregue a {len(falhas)} destinatário(s) depois de {tentativas} tentativas',
                detalhes=dict(id_alerta=id_alerta, tipo=tipo, status=status, tentativas=tentativas,
                              falharam=len(falhas), receberam=len(enviados), erro=erro))
            return concluir(status, notificacao_erro=erro)
        espera = ESPERAS_S[min(tentativas, len(ESPERAS_S)) - 1]
        gravacoes[caminho] = dict(entrada, tentativas=tentativas, enviados=enviados, reservado_ate=0,
                                  proxima_ms=enviado_ms + espera*1000)
        gravacoes[f'{base_alerta}/{campo_status}'] = 'pendente'
        gravacoes[f'{base_alerta}/notificacao_erro'] = sorted(set(falhas.values()))[0]
        self.repo.atualizar('/', gravacoes)
        log.warning('Notificação %s de %s: %d falha(s) na tentativa %d; nova tentativa em %d s',
                    tipo, dispositivo, len(falhas), tentativas, espera)
        return 'pendente'

    def teste_liberado(self, dispositivo):
        return self._liberado_pelo_limite(dispositivo, 'ultimo_teste_ms', INTERVALO_TESTE_S)


def notificador_do_ambiente(repo):
    """SMTP_USUARIO + SMTP_SENHA (do Secret Manager) -> e-mail; sem um deles, NotificadorNulo."""
    usuario, senha = os.environ.get('SMTP_USUARIO', '').strip(), os.environ.get('SMTP_SENHA', '').strip()
    if not usuario or not senha:
        log.info('Notificação por e-mail desativada (SMTP_USUARIO/SMTP_SENHA ausentes)')
        return NotificadorNulo()
    log.info('Notificação por e-mail ativa (remetente %s)', mascarar(usuario))
    return NotificadorEmail(repo, SMTPGmail(usuario, senha.replace(' ', '')), painel_url=os.environ.get('PAINEL_URL', ''))
