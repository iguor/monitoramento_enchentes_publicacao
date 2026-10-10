"""Menu local da Raspberry para serviços já instalados."""
import subprocess
import sys
from pathlib import Path

SERVICES = ["enchentes-api.service", "enchentes-coletor.service"]
ROOT = Path(__file__).resolve().parents[1]


def backup_action(verify=False):
    script = ROOT / "deploy/backup.py"
    if not script.is_file():
        print("Envie deploy/backup.py para a Raspberry antes de usar esta opção.")
        return
    if verify:
        folder = ROOT / "runtime/backups"
        try:
            files = sorted(folder.glob("enchentes-*.zip"), key=lambda p:p.stat().st_mtime, reverse=True)
            if not files:
                print("Nenhum backup encontrado em", folder)
                return
            print("Verificando:", files[0])
            execute([sys.executable, str(script), "--verify", str(files[0])])
        except OSError as exc:
            print("Não foi possível consultar os backups:", exc)
        return
    states = show_status()
    if not all(states.get(service) == "inactive" for service in SERVICES):
        print("Backup não iniciado. Use a opção 3 e confirme que ambos os serviços estão parados.")
        return
    print("Não inicie serviços ou processos manuais durante o backup.")
    result = execute([sys.executable, str(script), "--root", str(ROOT)])
    if result == 0:
        print("Copie o ZIP para o Windows; uma cópia no mesmo cartão não protege contra falha do cartão.")
    print("Use a opção 2 para retomar API e coletor, mesmo se o backup falhou.")


def execute(arguments):
    try:
        result = subprocess.run(arguments, check=False)
        if result.returncode:
            print("Comando terminou com código", result.returncode, "— confira a mensagem acima.")
        return result.returncode
    except FileNotFoundError:
        print("Comando indisponível. Execute este menu na Raspberry com systemd.")
        return 1
    except KeyboardInterrupt:
        print("\nVisualização interrompida; serviços continuam no estado atual.")
        return 130


def show_status():
    """Consulta propriedades; serviço parado é um estado, não um erro."""
    states = {}
    labels = {"active": "Em execução", "inactive": "Parado", "failed": "Falhou",
              "activating": "Iniciando", "deactivating": "Parando"}
    for service in SERVICES:
        try:
            result = subprocess.run(
                ["systemctl", "show", service, "--property=LoadState,ActiveState,UnitFileState"],
                check=False, capture_output=True, text=True)
        except FileNotFoundError:
            print("Execute este menu na Raspberry com systemd.")
            return {}
        if result.returncode:
            print(f"Não foi possível consultar {service}: {result.stderr.strip()}")
            continue
        props = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        if props.get("LoadState") == "not-found":
            print(f"{service}: não instalado. Consulte docs/SERVICOS.md.")
            continue
        state = props.get("ActiveState", "desconhecido")
        states[service] = state
        boot = props.get("UnitFileState", "desconhecido")
        boot = {"enabled": "Ativado", "disabled": "Desativado"}.get(boot, boot)
        print(f"{service}: {labels.get(state, state)} | Início no boot: {boot}")
    return states


def action(choice):
    if choice == "1":
        show_status()
    elif choice in ("2", "3", "4"):
        operation = {"2":"start", "3":"stop", "4":"restart"}[choice]
        order = list(reversed(SERVICES)) if choice == "3" else SERVICES
        result = execute(["sudo", "systemctl", operation, *order])
        states = show_status()
        if result == 0 and choice == "3" and all(states.get(s) == "inactive" for s in SERVICES):
            print("API e coletor parados. O painel ficará sem acesso aos dados até iniciar a API novamente.")
            print("Connection refused no túnel é esperado enquanto a API estiver parada.")
    elif choice == "5":
        execute(["journalctl", "-u", SERVICES[0], "-u", SERVICES[1], "-n", "30", "-f"])
    elif choice in ("6", "7"):
        if execute(["sudo", "systemctl", "enable" if choice == "6" else "disable", *SERVICES]) == 0:
            print("Esta opção altera somente o próximo boot; use Iniciar/Parar para agir agora.")
        show_status()
    elif choice == "8":
        backup_action()
    elif choice == "9":
        backup_action(verify=True)
    else:
        print("Opção inválida.")


def main():
    global SERVICES
    if (ROOT/'runtime/raspberry.env').exists():
        for service in ('enchentes-painel.service','enchentes-firebase.service'):
            if Path('/etc/systemd/system',service).exists():
                SERVICES.append(service)
    while True:
        print("""\nMONITORAMENTO DE ENCHENTES
1. Ver estado dos serviços e início automático
2. Iniciar serviços do sistema
3. Parar serviços do sistema
4. Reiniciar serviços do sistema
5. Acompanhar logs (Ctrl+C retorna)
6. Ativar início automático
7. Desativar início automático
8. Criar backup (serviços devem estar parados)
9. Verificar backup mais recente
0. Sair sem parar serviços""")
        try:
            choice = input("Opção: ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if choice == "0":
            return
        action(choice)


if __name__ == "__main__":
    main()
