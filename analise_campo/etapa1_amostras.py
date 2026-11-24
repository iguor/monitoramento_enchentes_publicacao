"""Etapa 1, amostragem: miniaturas por bloco de funcionamento, comparadas com a referência do local.

Amostra (só por id, nunca o nó galeria inteiro): primeira e última captura de cada bloco (blocos separados
por lacunas de mais de 5 min), a captura mais próxima de cada hora cheia e, até 14/11/2026 12:00 (antes da
operação contínua), uma a cada 10 min. Resultado: runtime/campo/etapa1_amostras.csv."""
import csv
from datetime import datetime
import sys
from leitor import DADOS, Leitor
from tempos import BRASILIA, capturas, texto
from enquadramento import REFERENCIA, comparar, guardar

DENSO_ATE = int(datetime(2026, 11, 14, 12, 0, tzinfo=BRASILIA).timestamp() * 1000)


def blocos(itens, lacuna_s=300):
    atual = [itens[0]]
    for anterior, item in zip(itens, itens[1:]):
        if (item[0] - anterior[0]) / 1000 > lacuna_s:
            yield atual
            atual = []
        atual.append(item)
    yield atual


def amostra(itens):
    escolhidos = {}
    for numero, bloco in enumerate(blocos(itens), 1):
        for ts, nome in (bloco[0], bloco[-1]):
            escolhidos[nome] = (ts, numero)
        # A cada 10 min até 14/11 12:00 e de hora em hora depois (o passo vale pela hora do alvo, não do bloco).
        alvo = (bloco[0][0] // 600_000 + 1) * 600_000
        i = 0
        while alvo <= bloco[-1][0]:
            if alvo < DENSO_ATE or alvo % 3_600_000 == 0:
                while i + 1 < len(bloco) and abs(bloco[i + 1][0] - alvo) <= abs(bloco[i][0] - alvo):
                    i += 1
                escolhidos[bloco[i][1]] = (bloco[i][0], numero)
            alvo += 600_000
    return sorted((ts, nome, numero) for nome, (ts, numero) in escolhidos.items())


if __name__ == '__main__':
    leitor = Leitor()
    itens = capturas(leitor)
    ref = leitor.miniatura(REFERENCIA)
    guardar(DADOS / 'miniaturas', REFERENCIA, ref)
    linhas = []
    escolhidos = amostra(itens)
    print(f'{len(escolhidos)} miniaturas na amostra', flush=True)
    for k, (ts, nome, numero) in enumerate(escolhidos, 1):
        jpeg = leitor.miniatura(nome)
        if not jpeg:
            print('sem miniatura:', nome, file=sys.stderr)
            continue
        guardar(DADOS / 'miniaturas', nome, jpeg)
        linhas.append(dict(id=nome, timestamp_ms=ts, hora=texto(ts), bloco=numero, **comparar(jpeg, ref)))
        if k % 50 == 0:
            print(f'{k} lidas · {leitor.total_bytes/1e6:.2f} MB nesta execução', flush=True)
    with open(DADOS / 'etapa1_amostras.csv', 'w', newline='', encoding='utf-8') as f:
        escritor = csv.DictWriter(f, fieldnames=list(linhas[0]))
        escritor.writeheader()
        escritor.writerows(linhas)
    print(f'pronto: {len(linhas)} amostras · {leitor.total_bytes/1e6:.2f} MB lidos nesta execução')
