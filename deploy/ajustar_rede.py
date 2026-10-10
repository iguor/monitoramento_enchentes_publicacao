"""Prioriza IPv4 no Linux quando IPv6 resolve nomes mas não alcança a internet."""
import os
from pathlib import Path
import re
import shutil


def prefer_ipv4(text):
    # Uma regra de precedence substitui a tabela padrão da glibc. Preserve as
    # demais prioridades padrão quando não há nenhuma regra ativa existente.
    active = re.findall(r'^\s*precedence\s+\S+\s+\d+', text, re.MULTILINE)
    text = re.sub(r'^\s*precedence\s+::ffff:0:0/96\s+\d+[^\n]*\n?', '', text, flags=re.MULTILINE)
    if not active:
        text += '\nprecedence ::1/128 50\nprecedence ::/0 40\nprecedence 2002::/16 30\nprecedence ::/96 20\n'
    return text.rstrip()+'\nprecedence ::ffff:0:0/96 100\n'


if __name__ == '__main__':
    if os.name != 'posix' or os.geteuid() != 0:
        raise SystemExit('Execute na Raspberry: sudo python3 deploy/ajustar_rede.py')
    path = Path('/etc/gai.conf')
    original = path.read_text() if path.exists() else ''
    updated = prefer_ipv4(original)
    if updated == original:
        print('IPv4 já priorizado.')
    else:
        backup = Path('/etc/gai.conf.iarah-backup')
        if not backup.exists():
            if path.exists():
                shutil.copy2(path, backup)
            else:
                backup.write_text('')
        path.write_text(updated)
        print('IPv4 priorizado para novas conexões da Raspberry; IPv6 continua habilitado.')
        print('Backup: /etc/gai.conf.iarah-backup. Reinicie os serviços do projeto.')
