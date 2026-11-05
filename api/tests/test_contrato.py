"""Mesmo formato nos dois modos: o Publisher da Pi (firebase_direto) e a API (cloud_run)
recebem as mesmas capturas e devem deixar os nós existentes iguais.

Diferenças permitidas (só acréscimos): recebido_em_ms, sha256_envio e original_sha256 em
analises/medicoes, timestamp_ms em alertas, o horário de resumo.atualizado_em e o nó novo estado_alerta."""
import base64
import copy

from fastapi.testclient import TestClient

from api.main import criar_app
from api.repositorio import FirebaseRepositorio
from api.servicos import Servico
from carga_nuvem import montar_analise, montar_medicao
from conftest import AGORA, AUT, RTDBFalso, VerificadorFalso, configuracao, medicao, metadados, resultado
from firebase_sync import Publisher

ACRESCIMOS = {'recebido_em_ms', 'sha256_envio', 'original_sha256'}


def publicador(db):
    item = Publisher.__new__(Publisher)
    item.db, item.bucket, item.app = db, None, 'app'
    return item


def limpar(dados):
    dados = copy.deepcopy(dados)
    for no in ('analises', 'medicoes'):
        for registros in dados.get(no, {}).values():
            for registro in registros.values():
                for campo in ACRESCIMOS:
                    registro.pop(campo, None)
    for registros in dados.get('alertas', {}).values():
        for registro in registros.values():
            registro.pop('timestamp_ms', None)
    for resumo in dados.get('resumo', {}).values():
        resumo.pop('atualizado_em', None)
    dados.pop('estado_alerta', None)
    dados.pop('configuracoes', None)
    return dados


def test_analises_mesmos_nos_nos_dois_modos():
    direto, nuvem = RTDBFalso(), RTDBFalso()
    pub = publicador(direto)
    cliente = TestClient(criar_app(Servico(FirebaseRepositorio(nuvem, 'app', None), relogio=lambda: AGORA), VerificadorFalso()))
    base = 1_793_870_000_000
    capturas = [('c1', base, 'camera'), ('c2', base+120_000, 'camera'), ('t1', base+240_000, 'images'),
                ('c3', base+360_000, 'camera'), ('c4', base+480_000, 'camera'), ('atrasada', base+130_000, 'camera'),
                ('c5', base+600_000, 'camera')]
    for nome, ms, aquisicao in capturas:
        extra = dict(quality=dict(imagem_inadequada=True, motivo='escura', brightness_mean=20.0)) if nome == 'c4' else {}
        meta, result = metadados(nome, ms, aquisicao, **extra), resultado()
        pub.publish_analysis(copy.deepcopy(meta), result)
        resposta = cliente.post('/v1/analises', json=montar_analise(meta, result), headers=AUT)
        assert resposta.status_code == 201, resposta.text
    assert limpar(nuvem.data) == limpar(direto.data)
    assert set(nuvem.data['previews']['pi-001']) == set(direto.data['previews']['pi-001'])
    assert nuvem.data['galeria']['pi-001']['c4']['imagem_inadequada'] is True
    assert 't1' not in nuvem.data['galeria']['pi-001']


def test_medicao_e_alerta_mesmos_nos_nos_dois_modos():
    direto, nuvem = RTDBFalso(), RTDBFalso()
    pub = publicador(direto)
    cliente = TestClient(criar_app(Servico(FirebaseRepositorio(nuvem, 'app', None), relogio=lambda: AGORA), VerificadorFalso()))
    assert cliente.put('/v1/configuracao/inicial', json=configuracao(), headers=AUT).status_code == 201
    imagem = base64.b64decode(resultado()['image_base64'])
    base = 1_793_870_000_000
    # A Pi decide o alerta localmente (Storage.save) e a API decide de novo com a mesma regra.
    for nome, nivel, alerta, ms in (('m1', 40.0, False, base), ('m2', 52.0, True, base+120_000), ('m3', 60.0, False, base+240_000)):
        registro = dict(medicao(nome, nivel, alerta=alerta, ms=ms), mask_base64=resultado()['mask_base64'])
        pub.publish(copy.deepcopy(registro), imagem)
        resposta = cliente.post('/v1/medicoes', json=montar_medicao(registro), headers=AUT)
        assert resposta.status_code == 201, resposta.text
        assert resposta.json()['alerta'] is alerta
    assert limpar(nuvem.data) == limpar(direto.data)
    assert set(nuvem.data['alertas']['pi-001']) == {'m2'}
