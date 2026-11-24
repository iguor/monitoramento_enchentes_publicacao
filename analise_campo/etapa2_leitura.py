"""Etapa 2, leitura: analises/pi-campo-01 em fatias de 1 dia (orderByChild timestamp_ms) e eventos/pi-campo-01,
de 14/11/2026 09:50 a 21/11/2026 18:00 (instalação, como contexto, até o fim). Resultado em runtime/campo/
(analises.json e eventos.json). Cada fatia fica em cache: rodar de novo não baixa de novo."""
from datetime import datetime, timedelta
import json
import sys
from leitor import DADOS, DISPOSITIVO, Leitor
from tempos import BRASILIA

INICIO = datetime(2026, 11, 14, 9, 50, tzinfo=BRASILIA)
FIM = datetime(2026, 11, 21, 18, 0, tzinfo=BRASILIA)


def ms(momento):
    return int(momento.timestamp() * 1000)


def fatias(inicio=INICIO, fim=FIM):
    atual = inicio
    while atual < fim:
        proximo = min(atual + timedelta(days=1), fim)
        yield ms(atual), ms(proximo) - 1
        atual = proximo


if __name__ == '__main__':
    so_primeira = '--primeira' in sys.argv
    leitor = Leitor()
    analises = {}
    for a, b in fatias():
        analises.update(leitor.por_filho(f'analises/{DISPOSITIVO}', 'timestamp_ms', a, b))
        print(f'{datetime.fromtimestamp(a/1000, BRASILIA):%d/%m %H:%M}: {len(analises)} análises · '
              f'{leitor.total_bytes/1e6:.2f} MB nesta execução', flush=True)
        if so_primeira:
            break
    if so_primeira:
        exemplo = next(iter(analises.values()))
        print(json.dumps({k: (v if not isinstance(v, str) or len(v) < 80 else v[:80] + '…') for k, v in exemplo.items()},
                         ensure_ascii=False, indent=1))
        sys.exit()
    eventos = leitor.por_filho(f'eventos/{DISPOSITIVO}', 'timestamp_ms', ms(INICIO), ms(FIM))
    (DADOS / 'analises.json').write_text(json.dumps(analises, ensure_ascii=False), encoding='utf-8')
    (DADOS / 'eventos.json').write_text(json.dumps(eventos, ensure_ascii=False), encoding='utf-8')
    print(f'pronto: {len(analises)} análises, {len(eventos)} eventos · {leitor.total_bytes/1e6:.2f} MB nesta execução')
