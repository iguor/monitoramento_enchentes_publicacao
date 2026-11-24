"""Etapa 1, detalhe: todas as miniaturas da janela de instalação (14/11 09:50–12:10), as 4 últimas em casa e
as vizinhas (±2 capturas) dos pontos com correlação baixa no período. Resultado: runtime/campo/etapa1_detalhe.csv."""
import csv
from datetime import datetime
from leitor import DADOS, Leitor
from tempos import BRASILIA, capturas, texto
from enquadramento import REFERENCIA, comparar, guardar

JANELA = (datetime(2026, 11, 14, 9, 50, tzinfo=BRASILIA), datetime(2026, 11, 14, 12, 10, tzinfo=BRASILIA))
# Amostras de hora em hora com correlação baixa (etapa1_amostras.csv): ver se é cena mexida ou só luz/pessoa.
SUSPEITAS = [datetime(2026, 11, 16, 16, 0, 34, tzinfo=BRASILIA), datetime(2026, 11, 19, 16, 0, 44, tzinfo=BRASILIA),
             datetime(2026, 11, 19, 9, 0, 43, tzinfo=BRASILIA), datetime(2026, 11, 20, 19, 0, 16, tzinfo=BRASILIA)]


def ms(momento):
    return int(momento.timestamp() * 1000)


if __name__ == '__main__':
    leitor = Leitor()
    itens = capturas(leitor)
    ref = leitor.miniatura(REFERENCIA)
    escolhidos = {}
    a, b = (ms(m) for m in JANELA)
    casa = [x for x in itens if x[0] < a][-4:]
    for ts, nome in casa:
        escolhidos[nome] = (ts, 'casa')
    for ts, nome in itens:
        if a <= ts <= b:
            escolhidos[nome] = (ts, 'instalacao')
    for momento in SUSPEITAS:
        i = min(range(len(itens)), key=lambda k: abs(itens[k][0] - ms(momento)))
        for ts, nome in itens[max(0, i - 2): i + 3]:
            escolhidos[nome] = (ts, 'suspeita ' + momento.strftime('%d/%m %H:%M'))
    linhas = []
    for nome, (ts, grupo) in sorted(escolhidos.items(), key=lambda kv: kv[1][0]):
        jpeg = leitor.miniatura(nome)
        if not jpeg:
            continue
        guardar(DADOS / 'miniaturas', nome, jpeg)
        linhas.append(dict(id=nome, timestamp_ms=ts, hora=texto(ts), grupo=grupo, **comparar(jpeg, ref)))
    with open(DADOS / 'etapa1_detalhe.csv', 'w', newline='', encoding='utf-8') as f:
        escritor = csv.DictWriter(f, fieldnames=list(linhas[0]))
        escritor.writeheader()
        escritor.writerows(linhas)
    print(f'{len(linhas)} miniaturas · {leitor.total_bytes/1e6:.2f} MB lidos nesta execução (as já baixadas vêm do cache)')
