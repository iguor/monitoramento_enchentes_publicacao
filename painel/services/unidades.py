"""Tamanhos exibidos no painel na convenção do Windows: 1 KB = 1.024 bytes e 1 MB = 1.048.576 bytes."""
KIB = 1024
MIB = 1024 * 1024


def formatar_tamanho(n):
    """'0 KB', '293 KB', '34.3 MB' (mesma conta do Explorador de Arquivos e do Chrome)."""
    n = max(0, int(n or 0))
    if n < MIB:
        return f'{round(n / KIB):.0f} KB'
    return f'{n / MIB:.1f} MB'
