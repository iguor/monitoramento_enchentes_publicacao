"""Regra de alerta por nível com histerese, sem dependências: usada pela Pi (raspberry/storage.py) e pela API na nuvem."""


def avaliar(nivel_cm, limite_cm, histerese_cm, ativo):
    """Devolve (disparou, ativo_novo).

    Dispara uma vez quando o nível alcança o limite com o alerta inativo; o alerta só desarma
    quando o nível cai abaixo de limite - histerese, para não disparar de novo a cada oscilação."""
    disparou = not ativo and nivel_cm >= limite_cm
    if disparou:
        ativo = 1
    elif nivel_cm < limite_cm - histerese_cm:
        ativo = 0
    return bool(disparou), int(bool(ativo))
