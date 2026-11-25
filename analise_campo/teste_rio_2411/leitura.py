"""Leitura (só leitura) do teste de 24/11/2026: índice, análises, eventos e configuração do pi-campo-01 no
dia 24/11 (Brasília) e os originais das capturas dentro das janelas. Gera saidas/capturas_2411.csv.

Rodar com .venv-analise: python analise_campo/teste_rio_2411/leitura.py [--sem-originais]"""
import csv
import json
import sys
from comum import DADOS, DIA, DISPOSITIVO, JANELAS, SAIDAS, baixar_original, hora, janela_de, leitor, ms

COLUNAS = ['janela', 'id', 'hora_brasilia', 'timestamp_ms', 'recebido_em_ms', 'latencia_s', 'water_fraction',
           'brilho', 'saturacao_pct', 'laplaciano', 'imagem_inadequada', 'motivo', 'inference_ms', 'calibrated',
           'reason', 'nivel_cm', 'horario_confiavel', 'original_bytes', 'model_name', 'acquisition']


def linha(janela, nome, v):
    q, c = v.get('quality') or {}, v.get('capture') or {}
    rec, ts = v.get('recebido_em_ms'), int(v['timestamp_ms'])
    return dict(janela=janela, id=nome, hora_brasilia=hora(ts).strftime('%d/%m/%Y %H:%M:%S'), timestamp_ms=ts,
                recebido_em_ms=rec, latencia_s=round((rec - ts) / 1000, 1) if rec else None,
                water_fraction=v.get('water_fraction'), brilho=q.get('brightness_mean'), saturacao_pct=q.get('saturated_pct'),
                laplaciano=q.get('laplacian_var'), imagem_inadequada=q.get('imagem_inadequada'), motivo=q.get('motivo', ''),
                inference_ms=v.get('inference_ms'), calibrated=v.get('calibrated'), reason=v.get('reason', ''),
                nivel_cm=v.get('nivel_cm'), horario_confiavel=v.get('horario_confiavel'),
                original_bytes=c.get('original_bytes'), model_name=v.get('model_name'), acquisition=v.get('acquisition'))


if __name__ == '__main__':
    l = leitor()
    a, b = ms(DIA[0]), ms(DIA[1])
    tempos = l.por_valor(f'galeria_tempos/{DISPOSITIVO}', a, b)
    analises = l.por_filho(f'analises/{DISPOSITIVO}', 'timestamp_ms', a, b)
    eventos = l.por_filho(f'eventos/{DISPOSITIVO}', 'timestamp_ms', a, b)
    config = l.get(f'configuracoes/{DISPOSITIVO}') or {}
    print(f'RTDB: {len(tempos)} no índice, {len(analises)} análises, {len(eventos)} eventos · {l.total_bytes/1e6:.2f} MB nesta execução')
    for nome, valor in (('analises', analises), ('eventos', eventos), ('galeria_tempos', tempos)):
        (DADOS / f'{nome}_2411.json').write_text(json.dumps(valor, ensure_ascii=False), encoding='utf-8')
    # Da configuração, só o que a Pi aplica (sem os destinatários de e-mail).
    aplicada = {k: config.get(k) for k in ('interval_seconds', 'critical_level_cm', 'hysteresis_cm', 'calibration', 'revision')}
    (DADOS / 'configuracao_2411.json').write_text(json.dumps(aplicada, ensure_ascii=False, indent=1), encoding='utf-8')
    linhas, fora = [], []
    for nome, v in sorted(analises.items(), key=lambda kv: kv[1]['timestamp_ms']):
        janela = janela_de(int(v['timestamp_ms']))
        (linhas if janela else fora).append(linha(janela, nome, v))
    so_indice = sorted(set(tempos) - set(analises))
    SAIDAS.mkdir(parents=True, exist_ok=True)
    with open(SAIDAS / 'capturas_2411.csv', 'w', newline='', encoding='utf-8-sig') as f:
        escritor = csv.DictWriter(f, fieldnames=COLUNAS)
        escritor.writeheader()
        escritor.writerows(linhas)
    resumo = dict(analises_no_dia=len(analises), no_indice=len(tempos), so_no_indice=so_indice,
                  nas_janelas={s: sum(1 for r in linhas if r['janela'] == s) for s, *_ in JANELAS},
                  fora_das_janelas=len(fora),
                  fora_por_hora=sorted({r['hora_brasilia'][11:16] for r in fora}),
                  primeira=hora(min(int(v['timestamp_ms']) for v in analises.values())).strftime('%H:%M:%S') if analises else None,
                  ultima=hora(max(int(v['timestamp_ms']) for v in analises.values())).strftime('%H:%M:%S') if analises else None,
                  campos_exemplo=sorted(next(iter(analises.values())).keys()) if analises else [])
    (DADOS / 'leitura_2411.json').write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in resumo.items() if k != 'campos_exemplo'}, ensure_ascii=False))
    print('configuração salva:', json.dumps(aplicada, ensure_ascii=False))
    if '--sem-originais' in sys.argv:
        sys.exit()
    total = 0
    for r in linhas:
        try:
            _, n = baixar_original(l, r['id'], r['timestamp_ms'])
            total += n
        except Exception as exc:   # registra e segue: o manifesto do reprocessamento aponta o que faltou
            print('sem original:', r['id'], r['hora_brasilia'], type(exc).__name__, file=sys.stderr)
    print(f'originais baixados nesta execução: {total/1e6:.2f} MB')
