"""Alertas por e-mail com SMTP falso: fila de saída, registro TC1, reenvio, anti-spam, normalização e teste do painel."""
import json
import logging
import smtplib

from fastapi.testclient import TestClient
import pytest

from api.autenticacao import Identidade
from api.main import criar_app
from api.notificacao import (INTERVALO_ALERTA_S, NotificadorEmail, SMTPGmail, montar_mensagem, validar_destinatarios)
from api.repositorio import FirebaseRepositorio
from api.servicos import Servico
from conftest import AGORA, AUT, TOKENS, VerificadorFalso, configuracao, medicao

SENHA = 'abcd efgh ijkl mnop'
BASE = 1_793_870_000_000
DESTINOS = ['defesa.civil@example.com', 'igor@example.com']


class Relogio:
    def __init__(self, t=AGORA):
        self.t = t

    def __call__(self):
        return self.t


class SMTPFalso:
    """Imita smtplib.SMTP_SSL: guarda o que foi enviado; falhas programadas por destinatário ou na conexão."""
    enviados, falhar_conexao, falhar_para, logins = [], [0], set(), []

    def __init__(self, host, porta, timeout=None, context=None):
        if SMTPFalso.falhar_conexao[0] > 0:
            SMTPFalso.falhar_conexao[0] -= 1
            raise OSError('rede indisponível')
        self.host, self.porta = host, porta

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, usuario, senha):
        SMTPFalso.logins.append(usuario)
        if senha != SENHA.replace(' ', ''):
            raise smtplib.SMTPAuthenticationError(535, b'Username and Password not accepted ' + senha.encode())

    def send_message(self, mensagem):
        if mensagem['To'] in SMTPFalso.falhar_para:
            raise smtplib.SMTPRecipientsRefused({mensagem['To']: (550, b'nao')})
        SMTPFalso.enviados.append(mensagem)


@pytest.fixture(autouse=True)
def limpar_smtp():
    SMTPFalso.enviados, SMTPFalso.falhar_conexao, SMTPFalso.falhar_para, SMTPFalso.logins = [], [0], set(), []
    TOKENS['tok-adm'] = Identidade('uid-adm', None, True)
    yield
    TOKENS.pop('tok-adm', None)


@pytest.fixture
def relogio():
    return Relogio()


@pytest.fixture
def montagem(rtdb, bucket, relogio):
    repo = FirebaseRepositorio(rtdb, 'app', bucket)
    notificador = NotificadorEmail(repo, SMTPGmail('iarah.alertas@gmail.com', SENHA.replace(' ', ''), fabrica=SMTPFalso),
                                   relogio=relogio, painel_url='https://iarah.streamlit.app')
    cliente = TestClient(criar_app(Servico(repo, notificador, relogio=relogio), VerificadorFalso(), versao='teste'))
    assert cliente.put('/v1/configuracao/inicial', json=configuracao(), headers=AUT).status_code == 201
    rtdb.data['configuracoes']['pi-001']['notificacao_email'] = dict(destinatarios=list(DESTINOS))
    return cliente, notificador


def medir(cliente, nome, nivel, ms, alerta=None):
    alerta = nivel >= 50 if alerta is None else alerta
    return cliente.post('/v1/medicoes', json=medicao(nome, nivel, alerta=alerta, ms=ms), headers=AUT)


HB = dict(device_id='pi-001', interval_seconds=120, critical_level_cm=50.0, hysteresis_cm=5.0, pending=0,
          sampled_at='2026-11-05T11:00:00+00:00', source_mode='camera')


def heartbeat(cliente, **extra):
    return cliente.post('/v1/heartbeat', json=dict(HB, **extra), headers=AUT)


# ---------- alerta real ----------

def test_alerta_envia_email_e_registra_notificacao_do_tc1(montagem, rtdb, relogio):
    cliente, _ = montagem
    relogio.t = BASE/1000 + 30          # 30 s depois da captura
    assert medir(cliente, 'm1', 55, BASE).json()['alerta'] is True
    assert [m['To'] for m in SMTPFalso.enviados] == DESTINOS
    assert 'ALERTA' in SMTPFalso.enviados[0]['Subject'] and '55.0 cm' in SMTPFalso.enviados[0].get_content()
    alerta = rtdb.data['alertas']['pi-001']['m1']
    assert alerta['notificacao_status'] == 'enviada' and alerta['notificacao_latencia_ms'] == 30_000
    registros = rtdb.data['notificacoes']['pi-001']
    assert len(registros) == 2
    for item in registros.values():
        assert {'id', 'id_alerta', 'canal', 'destinatario', 'status_envio', 'data_envio', 'erro_mensagem'} <= set(item)
        assert item['id_alerta'] == 'm1' and item['canal'] == 'email' and item['status_envio'] == 'enviada'
        assert item['latencia_ms'] == 30_000 and item['latencia_ms'] <= 5*60*1000   # RNF: até 5 min
    assert 'notificacoes_fila' not in rtdb.data or not rtdb.data['notificacoes_fila'].get('pi-001')


def test_reenvio_da_medicao_nao_duplica_email(montagem):
    cliente, _ = montagem
    medir(cliente, 'm1', 55, BASE)
    assert medir(cliente, 'm1', 55, BASE).json()['duplicada'] is True
    assert len(SMTPFalso.enviados) == 2


def test_sem_destinatarios(montagem, rtdb):
    cliente, _ = montagem
    rtdb.data['configuracoes']['pi-001'].pop('notificacao_email')
    medir(cliente, 'm1', 55, BASE)
    assert rtdb.data['alertas']['pi-001']['m1']['notificacao_status'] == 'sem_destinatarios'
    assert SMTPFalso.enviados == []


def test_falha_smtp_reenvia_no_heartbeat_ate_o_limite(montagem, rtdb, relogio):
    cliente, _ = montagem
    relogio.t = BASE/1000
    SMTPFalso.falhar_conexao[0] = 1
    medir(cliente, 'm1', 55, BASE)
    alerta = rtdb.data['alertas']['pi-001']['m1']
    assert alerta['notificacao_status'] == 'pendente' and alerta['notificacao_erro'] == 'OSError'
    heartbeat(cliente)                       # ainda não venceu (espera de 60 s)
    assert SMTPFalso.enviados == []
    relogio.t += 61
    heartbeat(cliente)
    assert rtdb.data['alertas']['pi-001']['m1']['notificacao_status'] == 'enviada'
    assert len(SMTPFalso.enviados) == 2
    registros = list(rtdb.data['notificacoes']['pi-001'].values())
    assert {r['tentativas'] for r in registros} == {2}


def test_tres_falhas_marcam_falhou(montagem, rtdb, relogio):
    cliente, _ = montagem
    relogio.t = BASE/1000
    SMTPFalso.falhar_conexao[0] = 10
    medir(cliente, 'm1', 55, BASE)
    relogio.t += 61
    heartbeat(cliente)
    relogio.t += 301
    heartbeat(cliente)
    relogio.t += 999
    heartbeat(cliente)                       # não tenta uma 4ª vez
    assert rtdb.data['alertas']['pi-001']['m1']['notificacao_status'] == 'falhou'
    assert SMTPFalso.falhar_conexao[0] == 7
    assert not rtdb.data.get('notificacoes_fila', {}).get('pi-001')
    # Item 8: um único evento email_falhou, sem endereços de e-mail.
    eventos = [e for e in rtdb.data['eventos']['pi-001'].values() if e['tipo'] == 'email_falhou']
    assert len(eventos) == 1
    evento = eventos[0]
    assert (evento['severidade'], evento['origem']) == ('erro', 'api')
    assert evento['detalhes'] == dict(id_alerta='m1', tipo='alerta', status='falhou', tentativas=3, falharam=2,
                                      receberam=0, erro='OSError')
    assert '@' not in json.dumps(evento)


def test_destinatario_recusado_fica_parcial(montagem, rtdb, relogio):
    cliente, _ = montagem
    relogio.t = BASE/1000
    SMTPFalso.falhar_para = {'igor@example.com'}
    medir(cliente, 'm1', 55, BASE)
    for espera in (61, 301):
        relogio.t += espera
        heartbeat(cliente)
    assert rtdb.data['alertas']['pi-001']['m1']['notificacao_status'] == 'parcial'
    assert [m['To'] for m in SMTPFalso.enviados] == ['defesa.civil@example.com']   # o que já foi não repete
    falhou = [r for r in rtdb.data['notificacoes']['pi-001'].values() if r['status_envio'] == 'falhou']
    assert falhou[0]['erro_mensagem'] == 'SMTPRecipientsRefused' and falhou[0]['tentativas'] == 3
    evento = next(e for e in rtdb.data['eventos']['pi-001'].values() if e['tipo'] == 'email_falhou')
    assert (evento['detalhes']['status'], evento['detalhes']['falharam'], evento['detalhes']['receberam']) == ('parcial', 1, 1)
    assert '@' not in json.dumps(evento)


def test_entrega_na_segunda_tentativa_nao_gera_email_falhou(montagem, rtdb, relogio):
    cliente, _ = montagem
    relogio.t = BASE/1000
    SMTPFalso.falhar_conexao[0] = 1
    medir(cliente, 'm1', 55, BASE)
    relogio.t += 61
    heartbeat(cliente)
    assert rtdb.data['alertas']['pi-001']['m1']['notificacao_status'] == 'enviada'
    assert not [e for e in (rtdb.data.get('eventos', {}).get('pi-001') or {}).values() if e['tipo'] == 'email_falhou']


def test_queda_entre_gravar_o_alerta_e_enviar_retoma_no_heartbeat(montagem, rtdb, relogio, monkeypatch):
    cliente, notificador = montagem
    relogio.t = BASE/1000
    original = notificador.processar
    monkeypatch.setattr(notificador, 'processar', lambda d: (_ for _ in ()).throw(RuntimeError('instância encerrada')))
    assert medir(cliente, 'm1', 55, BASE).status_code == 201       # a Pi não vê a falha do e-mail
    assert rtdb.data['alertas']['pi-001']['m1']['notificacao_status'] == 'pendente'
    monkeypatch.setattr(notificador, 'processar', original)
    heartbeat(cliente)
    assert rtdb.data['alertas']['pi-001']['m1']['notificacao_status'] == 'enviada'


def test_anti_spam_e_normalizado_fora_do_limite(montagem, rtdb, relogio):
    cliente, _ = montagem
    relogio.t = BASE/1000
    medir(cliente, 'm1', 55, BASE)                         # alerta: e-mail
    relogio.t += 120
    medir(cliente, 'm2', 40, BASE + 120_000)               # normalizou: e-mail (fora do limite)
    relogio.t += 120
    medir(cliente, 'm3', 56, BASE + 240_000)               # novo alerta 4 min depois: suprimido
    alertas = rtdb.data['alertas']['pi-001']
    assert alertas['m1']['notificacao_status'] == 'enviada'
    assert alertas['m1']['normalizacao_status'] == 'enviada' and alertas['m1']['normalizado_medicao'] == 'm2'
    assert alertas['m3']['notificacao_status'] == 'suprimida'
    assunto = [m['Subject'] for m in SMTPFalso.enviados]
    assert len(assunto) == 4 and sum('normalizado' in a for a in assunto) == 2
    relogio.t += INTERVALO_ALERTA_S
    medir(cliente, 'm4', 30, BASE + 360_000)
    medir(cliente, 'm5', 60, BASE + 480_000)               # 15 min depois do último alerta enviado: envia
    assert rtdb.data['alertas']['pi-001']['m5']['notificacao_status'] == 'enviada'


def test_sem_smtp_continua_nao_configurada(cliente, rtdb):
    cliente.put('/v1/configuracao/inicial', json=configuracao(), headers=AUT)
    cliente.post('/v1/medicoes', json=medicao('m1', 55, alerta=True), headers=AUT)
    assert rtdb.data['alertas']['pi-001']['m1']['notificacao_status'] == 'nao_configurada'
    assert 'notificacoes_fila' not in rtdb.data


def test_destinatarios_nao_voltam_para_a_pi(montagem):
    cliente, _ = montagem
    resposta = cliente.get('/v1/configuracao', headers=AUT)
    assert resposta.status_code == 200 and 'notificacao_email' not in resposta.json()
    assert 'example.com' not in resposta.text


# ---------- alerta de teste do painel ----------

ADM = {'Authorization': 'Bearer tok-adm'}


def test_alerta_de_teste_so_adm_mesmo_caminho_e_latencia(montagem, rtdb, relogio):
    cliente, _ = montagem
    assert cliente.post('/v1/alertas/teste', json={'device_id': 'pi-001'}, headers={'Authorization': 'Bearer tok-painel'}).status_code == 403
    assert cliente.post('/v1/alertas/teste', json={'device_id': 'pi-001'}, headers=AUT).status_code == 403
    assert cliente.post('/v1/alertas/teste', json={'device_id': 'pi-001'}).status_code == 401
    resposta = cliente.post('/v1/alertas/teste', json={'device_id': 'pi-001'}, headers=ADM)
    assert resposta.status_code == 201, resposta.text
    corpo = resposta.json()
    assert corpo['notificacao_status'] == 'enviada' and corpo['destinatarios'] == 2 and corpo['latencia_ms'] == 0
    alerta = rtdb.data['alertas']['pi-001'][corpo['id']]
    assert alerta['teste'] is True and alerta['solicitado_por'] == 'uid-adm' and 'nivel_cm' not in alerta
    assert all('TESTE' in m['Subject'] for m in SMTPFalso.enviados)
    assert cliente.post('/v1/alertas/teste', json={'device_id': 'pi-001'}, headers=ADM).status_code == 429
    relogio.t += 61
    assert cliente.post('/v1/alertas/teste', json={'device_id': 'pi-001'}, headers=ADM).status_code == 201
    assert cliente.post('/v1/alertas/teste', json={'device_id': 'pi-999'}, headers=ADM).status_code == 404
    assert cliente.post('/v1/alertas/teste', json={'device_id': 'pi-001', 'x': 1}, headers=ADM).status_code == 422


def test_teste_nao_consome_o_limite_do_alerta_real(montagem, rtdb, relogio):
    cliente, _ = montagem
    relogio.t = BASE/1000
    cliente.post('/v1/alertas/teste', json={'device_id': 'pi-001'}, headers=ADM)
    medir(cliente, 'm1', 55, BASE)
    assert rtdb.data['alertas']['pi-001']['m1']['notificacao_status'] == 'enviada'


def test_alerta_de_teste_sem_smtp_503(cliente):
    TOKENS['tok-adm'] = Identidade('uid-adm', None, True)
    cliente.put('/v1/configuracao/inicial', json=configuracao(), headers=AUT)
    assert cliente.post('/v1/alertas/teste', json={'device_id': 'pi-001'}, headers=ADM).status_code == 503


# ---------- segredo, destinatários e mensagem ----------

def test_senha_errada_nunca_aparece_em_registros_nem_logs(rtdb, bucket, relogio, caplog):
    caplog.set_level(logging.INFO)
    repo = FirebaseRepositorio(rtdb, 'app', bucket)
    notificador = NotificadorEmail(repo, SMTPGmail('iarah.alertas@gmail.com', 'senha-errada-secreta', fabrica=SMTPFalso), relogio=relogio)
    cliente = TestClient(criar_app(Servico(repo, notificador, relogio=relogio), VerificadorFalso()))
    cliente.put('/v1/configuracao/inicial', json=configuracao(), headers=AUT)
    rtdb.data['configuracoes']['pi-001']['notificacao_email'] = dict(destinatarios=DESTINOS)
    cliente.post('/v1/medicoes', json=medicao('m1', 55, alerta=True), headers=AUT)
    assert rtdb.data['alertas']['pi-001']['m1']['notificacao_erro'] == 'SMTPAuthenticationError 535'
    assert 'senha-errada-secreta' not in str(rtdb.data) and 'senha-errada-secreta' not in caplog.text
    assert 'senha-errada-secreta' not in repr(notificador.smtp)
    assert 'iarah.alertas@gmail.com' not in caplog.text


def test_validar_destinatarios():
    assert validar_destinatarios('A@x.com, b@y.com.br;\na@x.com') == ['a@x.com', 'b@y.com.br']
    for invalido in ('sem-arroba', 'a@b', 'a b@c.com', 'x@y..com'):
        with pytest.raises(ValueError):
            validar_destinatarios([invalido])
    with pytest.raises(ValueError):
        validar_destinatarios([f'p{i}@x.com' for i in range(6)])


def test_mensagem_em_horario_de_brasilia():
    entrada = dict(tipo='alerta', evento_ms=BASE, resumo=dict(nivel_cm=55.0, limite_cm=50.0))
    texto = montar_mensagem('r@x.com', 'd@x.com', 'pi-campo-01', entrada, 'https://painel').get_content()
    assert '05/11/2026 06:13:20 (Brasília)' in texto and 'limite 50.0 cm' in texto and 'https://painel' in texto
