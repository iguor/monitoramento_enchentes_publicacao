"""Contrato HTTP da API: autenticação, limites, validação, idempotência e gravações (sem rede)."""
import json
import logging

from fastapi.testclient import TestClient

from api.main import criar_app
from api.repositorio import FirebaseRepositorio
from api.servicos import Servico
from unittest.mock import patch

from conftest import (AGORA, AUT, BlobFalso, BucketFalso, RTDBFalso, VerificadorFalso, carga_analise, configuracao, jpeg,
                      medicao)


def enviar(cliente, carga, cabecalhos=AUT):
    return cliente.post('/v1/analises', json=carga, headers=cabecalhos)


# ---------- saúde e autenticação ----------

def test_health_sem_token(cliente):
    resposta = cliente.get('/health')
    assert resposta.status_code == 200
    assert resposta.json() == {'status': 'ok', 'versao': 'teste'}


def test_sem_token_401_com_www_authenticate(cliente):
    resposta = enviar(cliente, carga_analise(), {})
    assert resposta.status_code == 401
    assert resposta.headers['www-authenticate'] == 'Bearer'


def test_token_invalido_401(cliente):
    assert enviar(cliente, carga_analise(), {'Authorization': 'Bearer qualquer'}).status_code == 401
    assert enviar(cliente, carga_analise(), {'Authorization': 'Basic abc'}).status_code == 401


def test_usuario_sem_dispositivo_403(cliente, rtdb):
    assert enviar(cliente, carga_analise(), {'Authorization': 'Bearer tok-painel'}).status_code == 403
    assert rtdb.data == {}


def test_device_id_de_outro_dispositivo_403(cliente, rtdb):
    resposta = enviar(cliente, carga_analise(), {'Authorization': 'Bearer tok-pi-002'})
    assert resposta.status_code == 403
    assert 'device_id' in resposta.json()['erro']
    assert rtdb.data == {}


def test_autenticacao_antes_de_ler_o_corpo(cliente):
    # Corpo grande demais e sem token: recusa por token (o corpo não chega a ser lido).
    resposta = cliente.post('/v1/analises', content=b'x'*500_000, headers={'Content-Type': 'application/json'})
    assert resposta.status_code == 401


# ---------- limites e formato ----------

def test_content_length_acima_do_limite_413(cliente):
    resposta = cliente.post('/v1/analises', content=b'{' + b' '*130_000 + b'}',
                            headers=dict(AUT, **{'Content-Type': 'application/json'}))
    assert resposta.status_code == 413


def test_corpo_em_partes_sem_content_length_para_no_limite(cliente):
    def partes():
        for _ in range(20):
            yield b' '*10_000
    resposta = cliente.post('/v1/analises', content=partes(), headers=dict(AUT, **{'Content-Type': 'application/json'}))
    assert resposta.status_code == 413


def test_tipo_de_conteudo_errado_415(cliente):
    resposta = cliente.post('/v1/analises', content=json.dumps(carga_analise()), headers=dict(AUT, **{'Content-Type': 'text/plain'}))
    assert resposta.status_code == 415


def test_json_invalido_e_nan_400(cliente):
    cab = dict(AUT, **{'Content-Type': 'application/json'})
    assert cliente.post('/v1/analises', content=b'{nao json', headers=cab).status_code == 400
    texto = json.dumps(carga_analise()).replace('0.073', 'NaN')
    assert cliente.post('/v1/analises', content=texto, headers=cab).status_code == 400


def test_validacao_422_sem_ecoar_conteudo(cliente):
    carga = carga_analise()
    carga['metadados']['campo_extra'] = 'x'
    resposta = enviar(cliente, carga)
    assert resposta.status_code == 422 and 'campo_extra' in resposta.json()['erro']
    carga = carga_analise()
    carga['metadados']['timestamp'] = '2026-11-05T10:00:00'
    resposta = enviar(cliente, carga)
    assert resposta.status_code == 422 and 'fuso' in resposta.json()['erro']
    assert carga['previa']['image_base64'][:40] not in resposta.text


def test_horario_e_ms_divergentes_422(cliente):
    carga = carga_analise()
    carga['metadados']['timestamp_ms'] += 5000
    assert enviar(cliente, carga).status_code == 422


def test_camera_sem_galeria_e_imagem_com_galeria_422(cliente):
    carga = carga_analise()
    del carga['galeria']
    assert enviar(cliente, carga).status_code == 422
    carga = carga_analise(aquisicao='images')
    carga['galeria'] = carga_analise()['galeria']
    assert enviar(cliente, carga).status_code == 422


def test_png_no_lugar_de_jpeg_422(cliente):
    carga = carga_analise()
    carga['previa']['image_base64'] = carga['previa']['mask_base64']
    resposta = enviar(cliente, carga)
    assert resposta.status_code == 422 and 'image_base64' in resposta.json()['erro']


# ---------- análises ----------

def test_analise_grava_nos_de_hoje(cliente, rtdb):
    resposta = enviar(cliente, carga_analise('a1'))
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo['duplicada'] is False and corpo['recebido_em_ms'] == int(AGORA*1000)
    dados = rtdb.data
    assert set(dados) == {'analises', 'previews', 'galeria', 'galeria_tempos', 'resumo'}
    registro = dados['analises']['pi-001']['a1']
    assert registro['images_location'] == 'rtdb_preview'
    assert registro['recebido_em_ms'] == int(AGORA*1000) and len(registro['sha256_envio']) == 64
    assert dados['resumo']['pi-001']['ultima']['id'] == 'a1'
    assert dados['galeria_tempos']['pi-001']['a1'] == registro['timestamp_ms']
    # Registro em analises por último: marca a conclusão.
    gravacoes = [c for op, c in rtdb.log if op in ('set', 'transaction', 'delete')]
    assert gravacoes[-1] == 'analises/pi-001/a1'


def test_reenvio_igual_200_sem_regravar(cliente, rtdb):
    carga = carga_analise('a1')
    assert enviar(cliente, carga).status_code == 201
    rtdb.log.clear()
    resposta = enviar(cliente, carga)
    assert resposta.status_code == 200 and resposta.json()['duplicada'] is True
    assert [op for op, _ in rtdb.log] == ['get']


def test_mesmo_id_outro_conteudo_409(cliente):
    assert enviar(cliente, carga_analise('a1')).status_code == 201
    outra = carga_analise('a1', water_fraction=.5)
    assert enviar(cliente, outra).status_code == 409


def test_analise_gravada_pelo_modo_direto_conta_como_duplicada(cliente, rtdb):
    rtdb.data = {'analises': {'pi-001': {'a1': {'id': 'a1', 'timestamp_ms': 1}}}}
    assert enviar(cliente, carga_analise('a1')).json()['duplicada'] is True


def test_queda_no_meio_e_reenvio(cliente, rtdb):
    rtdb.falhar_em.add(('set', 'analises/pi-001/a5'))
    for indice in range(1, 5):
        assert enviar(cliente, carga_analise(f'a{indice}', 1_793_870_000_000 + indice*120_000)).status_code == 201
    carga = carga_analise('a5', 1_793_870_000_000 + 5*120_000)
    resposta = enviar(cliente, carga)
    assert resposta.status_code == 503 and resposta.json() == {'erro': 'Armazenamento indisponível'}
    assert 'a5' not in rtdb.data['analises']['pi-001']
    assert enviar(cliente, carga).status_code == 201
    resumo = rtdb.data['resumo']['pi-001']
    assert resumo['ultima']['id'] == 'a5'
    assert set(resumo['previews']) == {'a2', 'a3', 'a4', 'a5'} == set(rtdb.data['previews']['pi-001'])


def test_analise_atrasada_nao_vira_ultima(cliente, rtdb):
    for indice in range(1, 5):
        enviar(cliente, carga_analise(f'a{indice}', 1_793_870_000_000 + indice*120_000))
    enviar(cliente, carga_analise('atrasada', 1_793_870_000_000 + 150_000))
    resumo = rtdb.data['resumo']['pi-001']
    assert resumo['ultima']['id'] == 'a4'
    assert set(resumo['previews']) == {'atrasada', 'a2', 'a3', 'a4'}


# ---------- original ----------

def test_original_fluxo_completo(cliente, rtdb, bucket):
    conteudo = jpeg()
    assert cliente.put('/v1/analises/a1/original', content=conteudo, headers=dict(AUT, **{'Content-Type': 'image/jpeg'})).status_code == 404
    enviar(cliente, carga_analise('a1', original=conteudo))
    resposta = cliente.put('/v1/analises/a1/original', content=conteudo, headers=dict(AUT, **{'Content-Type': 'image/jpeg'}))
    assert resposta.status_code == 201
    objeto = 'originais/pi-001/2026-11-05/a1.jpg'
    assert resposta.json()['imagem_url'] == f'gs://{BucketFalso.name}/{objeto}'
    assert bucket.objetos[objeto] == (conteudo, 'image/jpeg')
    registro = rtdb.data['analises']['pi-001']['a1']
    assert registro['imagem_url'].startswith('gs://') and registro['images_location'] == 'rtdb_preview'
    repetido = cliente.put('/v1/analises/a1/original', content=conteudo, headers=dict(AUT, **{'Content-Type': 'image/jpeg'}))
    assert repetido.status_code == 200 and repetido.json()['ja_existia'] is True


def test_original_recusas(cliente):
    conteudo = jpeg()
    cab = dict(AUT, **{'Content-Type': 'image/jpeg'})
    enviar(cliente, carga_analise('sem', 1_793_870_000_000))
    assert cliente.put('/v1/analises/sem/original', content=conteudo, headers=cab).status_code == 422  # não declarou SHA
    enviar(cliente, carga_analise('a1', original=conteudo))
    assert cliente.put('/v1/analises/a1/original', content=jpeg((65, 48)), headers=cab).status_code == 422  # SHA diferente
    assert cliente.put('/v1/analises/a1/original', content=b'\x89PNG\r\n\x1a\n...', headers=cab).status_code == 415
    assert cliente.put('/v1/analises/a1/original', content=conteudo, headers=dict(AUT, **{'Content-Type': 'image/png'})).status_code == 415
    assert cliente.put('/v1/analises/a1/original', content=jpeg(extra=1_000_001), headers=cab).status_code == 413
    assert cliente.put('/v1/analises/a.b/original', content=conteudo, headers=cab).status_code in (404, 422)


def test_original_sem_bucket_503(rtdb):
    cliente = TestClient(criar_app(Servico(FirebaseRepositorio(rtdb, 'app', None), relogio=lambda: AGORA), VerificadorFalso()))
    conteudo = jpeg()
    enviar(cliente, carga_analise('a1', original=conteudo))
    resposta = cliente.put('/v1/analises/a1/original', content=conteudo, headers=dict(AUT, **{'Content-Type': 'image/jpeg'}))
    assert resposta.status_code == 503


# ---------- medições e alertas ----------

def semear(cliente, histerese=5.0):
    assert cliente.put('/v1/configuracao/inicial', json=configuracao(histerese), headers=AUT).status_code == 201


def medir(cliente, *args, **kwargs):
    return cliente.post('/v1/medicoes', json=medicao(*args, **kwargs), headers=AUT)


def test_medicao_sem_configuracao_503(cliente):
    assert medir(cliente).status_code == 503


def test_alerta_com_histerese(cliente, rtdb):
    semear(cliente)
    base = 1_793_870_000_000
    assert medir(cliente, 'm1', 40, ms=base).json()['alerta'] is False
    assert medir(cliente, 'm2', 50, alerta=True, ms=base+120_000).json()['alerta'] is True
    assert medir(cliente, 'm3', 60, ms=base+240_000).json()['alerta'] is False      # já ativo
    assert medir(cliente, 'm4', 46, ms=base+360_000).json()['alerta'] is False      # dentro da histerese
    assert medir(cliente, 'm5', 50, ms=base+480_000).json()['alerta'] is False      # ainda ativo
    assert medir(cliente, 'm6', 44, ms=base+600_000).json()['alerta'] is False      # desarma (< 45)
    assert medir(cliente, 'm7', 51, alerta=True, ms=base+720_000).json()['alerta'] is True
    alertas = rtdb.data['alertas']['pi-001']
    assert set(alertas) == {'m2', 'm7'}
    assert alertas['m2']['notificacao_status'] == 'nao_configurada'
    assert alertas['m2']['timestamp_ms'] == base+120_000 and alertas['m2']['mensagem'] == 'Nível crítico atingido'
    registro = rtdb.data['medicoes']['pi-001']['m2']
    assert registro['limite_ultrapassado'] is True and registro['nivel_m'] == .5
    assert registro['metadados']['tempo_inferencia_ms'] == 6100.0


def test_medicao_fora_de_ordem_nao_mexe_no_alerta(cliente, rtdb):
    semear(cliente)
    base = 1_793_870_000_000
    medir(cliente, 'm2', 40, ms=base+120_000)
    resposta = medir(cliente, 'm1', 70, alerta=True, ms=base)
    assert resposta.status_code == 201 and resposta.json()['alerta'] is False
    assert 'alertas' not in rtdb.data
    evento = rtdb.data['eventos']['pi-001']['api-medicao_fora_de_ordem-m1']
    assert evento['tipo'] == 'medicao_fora_de_ordem' and evento['origem'] == 'api'


def test_divergencia_com_a_pi_vira_evento(cliente, rtdb):
    semear(cliente)
    medir(cliente, 'm1', 55, alerta=False)
    assert 'api-alerta_divergente-m1' in rtdb.data['eventos']['pi-001']


def test_medicao_reenvio_e_queda_depois_da_transacao(cliente, rtdb):
    semear(cliente)
    rtdb.falhar_em.add(('update', ''))
    assert medir(cliente, 'm1', 55, alerta=True).status_code == 503
    assert rtdb.data['estado_alerta']['pi-001']['medicao_id'] == 'm1'
    resposta = medir(cliente, 'm1', 55, alerta=True)
    assert resposta.status_code == 201 and resposta.json()['alerta'] is True   # mesma decisão no reenvio
    assert medir(cliente, 'm1', 55, alerta=True).json() == {'id': 'm1', 'device_id': 'pi-001', 'duplicada': True, 'alerta': True}
    assert medir(cliente, 'm1', 56, alerta=True).status_code == 409


def test_medicao_nivel_fora_da_calibracao_422(cliente):
    semear(cliente)
    carga = medicao()
    carga['nivel_cm'] = carga['analysis']['nivel_cm'] = 41.0  # linha d'água continua a de 40 cm
    assert cliente.post('/v1/medicoes', json=carga, headers=AUT).status_code == 422


def test_imagem_url_na_medicao_pelos_dois_caminhos(cliente, rtdb):
    semear(cliente)
    conteudo = jpeg()
    cab = dict(AUT, **{'Content-Type': 'image/jpeg'})
    enviar(cliente, carga_analise('m1', original=conteudo))
    cliente.put('/v1/analises/m1/original', content=conteudo, headers=cab)
    medir(cliente, 'm1', 40)
    assert rtdb.data['medicoes']['pi-001']['m1']['imagem_url'].startswith(f'gs://{BucketFalso.name}/originais/pi-001/')
    assert rtdb.data['medicoes']['pi-001']['m1']['images_location'] == 'local_api'
    medir(cliente, 'm2', 40, ms=1_793_870_120_000)
    enviar(cliente, carga_analise('m2', 1_793_870_120_000, original=conteudo))
    cliente.put('/v1/analises/m2/original', content=conteudo, headers=cab)
    assert rtdb.data['medicoes']['pi-001']['m2']['imagem_url'].endswith('/m2.jpg')


def test_notificador_e_substituivel(rtdb, bucket):
    class Registrador:
        def __init__(self):
            self.chamadas = []

        def notificar(self, dispositivo, alerta):
            self.chamadas.append((dispositivo, alerta['id']))
            return 'enviada'
    notificador = Registrador()
    cliente = TestClient(criar_app(Servico(FirebaseRepositorio(rtdb, 'app', bucket), notificador, relogio=lambda: AGORA), VerificadorFalso()))
    semear(cliente)
    medir(cliente, 'm1', 60, alerta=True)
    assert notificador.chamadas == [('pi-001', 'm1')]
    assert rtdb.data['alertas']['pi-001']['m1']['notificacao_status'] == 'enviada'


# ---------- heartbeat, eventos e configuração ----------

HEARTBEAT = dict(device_id='pi-001', interval_seconds=120, critical_level_cm=50.0, hysteresis_cm=5.0, pending=0,
                 sampled_at='2026-11-05T11:00:00+00:00', source_mode='camera', calibration=None, last_success=None,
                 last_error='', camera_status='online na última captura', camera_failures=0, camera_last_error='',
                 model='unet_iarah_resnet_final.tflite', model_error='', last_analysis='2026-11-05T10:59:34+00:00',
                 analysis_pending=0, disk_free_bytes=10**10, disk_total_bytes=3*10**10, cpu_c=48.2)


def test_heartbeat(cliente, rtdb):
    assert cliente.post('/v1/heartbeat', json=HEARTBEAT, headers=AUT).status_code == 204
    gravado = rtdb.data['dispositivos']['pi-001']
    assert gravado['received_at'].startswith('2026-11-05') and gravado['camera_status'] == 'online na última captura'
    assert 'calibration' not in gravado   # null não fica no RTDB
    assert cliente.post('/v1/heartbeat', json=dict(HEARTBEAT, extra=1), headers=AUT).status_code == 422
    assert cliente.post('/v1/heartbeat', json=dict(HEARTBEAT, last_error='x'*5000), headers=AUT).status_code == 413
    assert cliente.post('/v1/heartbeat', json=dict(HEARTBEAT, device_id='pi-002'), headers=AUT).status_code == 403


def evento(nome, tipo='camera_falha'):
    return dict(id=nome, timestamp_ms=1_793_870_000_000, tipo=tipo, severidade='erro', mensagem='câmera não encontrada')


def test_eventos_lote_idempotente(cliente, rtdb):
    lote = {'eventos': [evento('e1'), evento('e2', 'envio_bloqueado_autenticacao')]}
    assert cliente.post('/v1/eventos', json=lote, headers=AUT).json() == {'aceitos': 2}
    assert cliente.post('/v1/eventos', json=lote, headers=AUT).status_code == 200
    eventos = rtdb.data['eventos']['pi-001']
    assert set(eventos) == {'e1', 'e2'} and eventos['e1']['origem'] == 'pi'
    assert cliente.post('/v1/eventos', json={'eventos': [evento(f'e{i}') for i in range(51)]}, headers=AUT).status_code == 422
    assert cliente.post('/v1/eventos', json={'eventos': [evento('x', 'desconhecido')]}, headers=AUT).status_code == 422


def test_configuracao_semente_leitura_e_confirmacao(cliente, rtdb):
    assert cliente.get('/v1/configuracao', headers=AUT).status_code == 404
    assert cliente.post('/v1/configuracao/confirmacao', json=dict(revision='rev-1', aplicada_em='2026-11-05T11:00:00+00:00'), headers=AUT).status_code == 404
    semear(cliente)
    assert cliente.put('/v1/configuracao/inicial', json=configuracao(revisao='outra'), headers=AUT).status_code == 409
    assert rtdb.data['configuracoes']['pi-001']['revision'] == 'rev-1'
    resposta = cliente.get('/v1/configuracao', headers=AUT)
    assert resposta.status_code == 200 and resposta.headers['etag'] == '"rev-1"'
    rtdb.log.clear()
    assert cliente.get('/v1/configuracao', headers=dict(AUT, **{'If-None-Match': '"rev-1"'})).status_code == 304
    assert not any(op == 'transaction' for op, _ in rtdb.log)  # leitura sem transação
    assert cliente.post('/v1/configuracao/confirmacao', json=dict(revision='rev-1', aplicada_em='2026-11-05T11:00:00+00:00'), headers=AUT).status_code == 204
    assert rtdb.data['configuracoes']['pi-001']['confirmacao'] == dict(revision='rev-1', aplicada_em='2026-11-05T11:00:00+00:00')


def test_configuracao_com_calibracao_invalida_422(cliente):
    carga = configuracao()
    carga['calibration'] = dict(carga['calibration'], roi=[0, 0, 4, 4])
    assert cliente.put('/v1/configuracao/inicial', json=carga, headers=AUT).status_code == 422


# ---------- logs ----------

def test_logs_sem_token_nem_conteudo(cliente, caplog):
    caplog.set_level(logging.INFO, logger='iarah.api')
    carga = carga_analise('a1')
    enviar(cliente, carga)
    cliente.post('/v1/analises', json=carga, headers={'Authorization': 'Bearer tok-invalido-secreto'})
    texto = caplog.text
    assert 'POST /v1/analises 201 pi-001' in texto
    assert 'tok-' not in texto and carga['previa']['image_base64'][:30] not in texto


# ---------- máscara no Storage (item 19) ----------

def test_mascara_da_camera_vai_ao_storage(cliente, rtdb, bucket):
    import base64
    import hashlib
    carga = carga_analise('a1')
    assert enviar(cliente, carga).status_code == 201
    objeto = 'mascaras/pi-001/2026-11-05/a1.png'
    conteudo = base64.b64decode(carga['previa']['mask_base64'])
    assert bucket.objetos[objeto] == (conteudo, 'image/png')   # os mesmos bytes da prévia, sem recodificar
    registro = rtdb.data['analises']['pi-001']['a1']
    assert registro['mascara_url'] == f'gs://{BucketFalso.name}/{objeto}'
    assert registro['mascara_sha256'] == hashlib.sha256(conteudo).hexdigest()
    # Reenvio igual: duplicada, sem erro e sem segundo objeto.
    assert enviar(cliente, carga).status_code == 200
    assert len([n for n in bucket.objetos if n.startswith('mascaras/')]) == 1


def test_mascara_ja_existente_no_storage_nao_recusa(cliente, rtdb, bucket):
    carga = carga_analise('a1')
    bucket.objetos['mascaras/pi-001/2026-11-05/a1.png'] = (b'antigo', 'image/png')   # ex.: carga do histórico
    assert enviar(cliente, carga).status_code == 201
    assert bucket.objetos['mascaras/pi-001/2026-11-05/a1.png'] == (b'antigo', 'image/png')   # nunca sobrescreve
    assert rtdb.data['analises']['pi-001']['a1']['mascara_url'].endswith('/a1.png')


def test_falha_da_mascara_nao_recusa_a_analise(cliente, rtdb, bucket):
    def falhar(self, *a, **k):
        raise TimeoutError('Storage fora')
    with patch.object(BlobFalso, 'upload_from_string', falhar):
        resposta = enviar(cliente, carga_analise('a1'))
    assert resposta.status_code == 201
    registro = rtdb.data['analises']['pi-001']['a1']
    assert 'mascara_url' not in registro and 'mascara_sha256' not in registro
    assert rtdb.data['galeria']['pi-001']['a1']['thumbnail_base64']
    evento = rtdb.data['eventos']['pi-001']['api-mascara_nao_gravada-a1']
    assert (evento['tipo'], evento['origem'], evento['detalhes']['analise_id']) == ('mascara_nao_gravada', 'api', 'a1')
    assert not [n for n in bucket.objetos if n.startswith('mascaras/')]


def test_mascara_so_da_camera_e_so_com_bucket(cliente, rtdb, bucket):
    assert enviar(cliente, carga_analise('t1', aquisicao='images')).status_code == 201
    assert 'mascara_url' not in rtdb.data['analises']['pi-001']['t1']
    assert not bucket.objetos
    sem_bucket = TestClient(criar_app(Servico(FirebaseRepositorio(RTDBFalso(), 'app', None), relogio=lambda: AGORA), VerificadorFalso()))
    assert enviar(sem_bucket, carga_analise('a2')).status_code == 201
