"""Itens 2, 3 e 4 do pacote de campo, de ponta a ponta (Pi falsa -> API real em memÃ³ria):
hora no boot (horario_confiavel), queda de tensÃ£o (get_throttled + eventos) e Ã­ndice/fila() uma vez por ciclo."""
import json
import sqlite3

import pytest

import analysis_store
from conftest import AUT
from test_envio_pi import BASE_MS, Pi, Rede, Relogio, nuvem  # noqa: F401 (fixture)


@pytest.fixture
def pi(tmp_path, nuvem):
    return Pi(tmp_path, Rede(nuvem[2]), Relogio())


def heartbeat_com(pi, **extra):
    pi.heartbeat()
    with sqlite3.connect(pi.database) as db:
        dados = json.loads(db.execute('SELECT payload FROM heartbeats').fetchone()[0])
        db.execute('UPDATE heartbeats SET payload=?', (json.dumps(dict(dados, **extra)),))


def test_fila_contada_uma_vez_por_ciclo(pi, monkeypatch):
    for i in range(3):
        pi.captura(f'c{i}', BASE_MS + i*120_000)
    pi.heartbeat()
    chamadas = []
    original = pi.envio.fila
    monkeypatch.setattr(pi.envio, 'fila', lambda: chamadas.append(1) or original())
    resumo = pi.envio.ciclo()
    assert len(chamadas) == 1
    assert resumo['analises_pendentes'] == 0 and resumo['originais_pendentes'] == 0
    chamadas.clear()
    pi.relogio.t += 15
    pi.envio.ciclo()                                  # ciclo sem nada a enviar: tambÃ©m uma contagem
    assert len(chamadas) == 1


def test_indice_da_fila_usado_nas_consultas(tmp_path):
    banco = tmp_path/'analyses.sqlite3'
    with analysis_store.connection(banco) as db:
        planos = {
            'fila': db.execute("EXPLAIN QUERY PLAN SELECT COUNT(*) FROM analyses WHERE project_id=? AND device_id=? AND status='pending'",
                               ('p', 'd')).fetchall(),
            'resumo': db.execute("EXPLAIN QUERY PLAN SELECT COUNT(*),COALESCE(SUM(status='pending'),0) FROM analyses WHERE project_id=? AND device_id=?",
                                 ('p', 'd')).fetchall(),
            'lote': db.execute("EXPLAIN QUERY PLAN SELECT id, metadata, result FROM analyses WHERE project_id=? AND device_id=? AND status='pending' ORDER BY rowid LIMIT 20",
                               ('p', 'd')).fetchall()}
    for nome, plano in planos.items():
        texto = ' '.join(str(linha[-1]) for linha in plano)
        assert 'analyses_fila' in texto, (nome, texto)
    assert 'COVERING INDEX' in ' '.join(str(l[-1]) for l in planos['fila'])


def test_banco_existente_ganha_o_indice(tmp_path):
    banco = tmp_path/'analyses.sqlite3'
    with sqlite3.connect(banco) as db:     # como o banco de 10/11: tabela sem Ã­ndice
        db.execute("""CREATE TABLE analyses (project_id TEXT, device_id TEXT, id TEXT, metadata TEXT NOT NULL,
                      result TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', PRIMARY KEY(project_id,device_id,id))""")
        db.executemany('INSERT INTO analyses (project_id, device_id, id, metadata, result) VALUES (?,?,?,?,?)',
                       [('p', 'd', f'a{i}', '{}', 'x'*1000) for i in range(500)])
    assert analysis_store.summary('p', 'd', banco) == dict(analises=500, analises_pendentes=500)
    with sqlite3.connect(banco) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE type='index' AND name='analyses_fila'").fetchone()


def test_horario_nao_confiavel_chega_a_api(pi, nuvem):
    rtdb = nuvem[0]
    pi.captura('c0', BASE_MS)
    with analysis_store.connection(pi.analises) as db:
        meta = json.loads(db.execute('SELECT metadata FROM analyses').fetchone()[0])
        db.execute('UPDATE analyses SET metadata=?', (json.dumps(dict(meta, horario_confiavel=False)),))
    heartbeat_com(pi, horario_confiavel=False)
    pi.envio.ciclo()
    assert pi.status_analises() == {'c0': 'sent'}
    assert rtdb.data['analises']['pi-001']['c0']['horario_confiavel'] is False
    assert rtdb.data['dispositivos']['pi-001']['horario_confiavel'] is False


def eventos_de(rtdb, tipo):
    return [e for e in (rtdb.data.get('eventos', {}).get('pi-001') or {}).values() if e['tipo'] == tipo]


def test_tensao_baixa_no_heartbeat_e_eventos_sem_repetir(pi, nuvem):
    rtdb = nuvem[0]
    heartbeat_com(pi, throttled=0, tensao_baixa_agora=False, tensao_baixa_desde_boot=False)
    pi.ciclos_ate(61)
    assert rtdb.data['dispositivos']['pi-001']['throttled'] == 0
    assert not eventos_de(rtdb, 'tensao_baixa')
    heartbeat_com(pi, throttled=0x50005, tensao_baixa_agora=True, tensao_baixa_desde_boot=True)
    pi.ciclos_ate(61)
    heartbeat_com(pi, throttled=0x50005, tensao_baixa_agora=True, tensao_baixa_desde_boot=True)
    pi.ciclos_ate(61)                                   # mesmo estado: nÃ£o repete o evento
    baixa = eventos_de(rtdb, 'tensao_baixa')
    assert len(baixa) == 1 and baixa[0]['detalhes']['throttled'] == '0x50005' and baixa[0]['severidade'] == 'aviso'
    assert rtdb.data['dispositivos']['pi-001']['tensao_baixa_agora'] is True
    heartbeat_com(pi, throttled=0x50000, tensao_baixa_agora=False, tensao_baixa_desde_boot=True)
    pi.ciclos_ate(61)
    assert len(eventos_de(rtdb, 'tensao_normalizada')) == 1


def test_queda_curta_entre_amostras_pega_pelo_bit_16(pi, nuvem):
    rtdb = nuvem[0]
    heartbeat_com(pi, throttled=0x50000, tensao_baixa_agora=False, tensao_baixa_desde_boot=True)
    pi.ciclos_ate(61)
    assert len(eventos_de(rtdb, 'tensao_baixa')) == 1


def test_falha_da_camera_vira_evento_mesmo_resolvida_antes_do_heartbeat(pi, nuvem):
    # Item 5: falha às 12:14 e captura normal às 12:16; o heartbeat seguinte já mostra 0 falhas seguidas.
    rtdb = nuvem[0]
    heartbeat_com(pi, camera_failures=0, camera_failures_total=0)
    pi.ciclos_ate(61)
    assert not eventos_de(rtdb, 'camera_falha')
    heartbeat_com(pi, camera_failures=0, camera_failures_total=1, camera_ultima_falha='2026-11-10T15:14:03+00:00',
                  camera_ultima_falha_erro='Input/output error')
    pi.ciclos_ate(61)
    falha = eventos_de(rtdb, 'camera_falha')
    assert len(falha) == 1 and falha[0]['severidade'] == 'erro'
    assert falha[0]['detalhes'] == dict(novas=1, total_desde_inicio=1, seguidas=0,
                                        ultima_falha='2026-11-10T15:14:03+00:00', erro='Input/output error')
    assert len(eventos_de(rtdb, 'camera_recuperada')) == 1
    assert rtdb.data['dispositivos']['pi-001']['camera_failures_total'] == 1
    pi.ciclos_ate(61)                                    # mesmo total: nada novo
    assert len(eventos_de(rtdb, 'camera_falha')) == 1


def test_falha_que_dura_e_reinicio_do_coletor(pi, nuvem):
    rtdb = nuvem[0]
    heartbeat_com(pi, camera_failures=2, camera_failures_total=2, camera_last_error='câmera não encontrada')
    pi.ciclos_ate(61)
    heartbeat_com(pi, camera_failures=3, camera_failures_total=3)
    pi.ciclos_ate(61)
    assert [e['detalhes']['novas'] for e in eventos_de(rtdb, 'camera_falha')] == [2, 1]
    assert not eventos_de(rtdb, 'camera_recuperada')     # ainda falhando
    heartbeat_com(pi, camera_failures=0, camera_failures_total=3)
    pi.ciclos_ate(61)
    assert len(eventos_de(rtdb, 'camera_recuperada')) == 1
    heartbeat_com(pi, camera_failures=0, camera_failures_total=0)   # coletor reiniciado: contador recomeça
    pi.ciclos_ate(61)
    heartbeat_com(pi, camera_failures=1, camera_failures_total=1)
    pi.ciclos_ate(61)
    assert len(eventos_de(rtdb, 'camera_falha')) == 3


def test_pi_antiga_sem_os_campos_novos_continua_valida(pi, nuvem):
    pi.heartbeat()
    pi.ciclos_ate(61)
    gravado = nuvem[0].data['dispositivos']['pi-001']
    assert 'throttled' not in gravado and 'horario_confiavel' not in gravado
    assert 'camera_failures_total' not in gravado and not eventos_de(nuvem[0], 'camera_falha')
    assert nuvem[2].get('/health').status_code == 200 and AUT


BASE = 1_793_870_000_000
HB_API = dict(device_id='pi-001', interval_seconds=120, critical_level_cm=50.0, hysteresis_cm=5.0, pending=0,
              sampled_at='2026-11-05T11:00:00+00:00', source_mode='camera')


# ---------- campos novos do heartbeat e eventos de tensão ----------

def test_heartbeat_com_hora_e_tensao(cliente, rtdb):
    resposta = cliente.post('/v1/heartbeat', json=dict(HB_API, horario_confiavel=False, throttled=0x50005,
                                                       tensao_baixa_agora=True, tensao_baixa_desde_boot=True), headers=AUT)
    assert resposta.status_code == 204
    assert rtdb.data['dispositivos']['pi-001']['throttled'] == 0x50005
    assert cliente.post('/v1/heartbeat', json=dict(HB_API, throttled=-1), headers=AUT).status_code == 422


def test_eventos_de_tensao_aceitos(cliente):
    lote = {'eventos': [dict(id='t1', timestamp_ms=BASE, tipo='tensao_baixa', severidade='aviso', mensagem='Tensão baixa'),
                        dict(id='t2', timestamp_ms=BASE, tipo='tensao_normalizada', severidade='info', mensagem='ok')]}
    assert cliente.post('/v1/eventos', json=lote, headers=AUT).json() == {'aceitos': 2}
