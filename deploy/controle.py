"""Menu local da Raspberry para serviços já instalados."""
import subprocess

SERVICES = ["enchentes-api.service", "enchentes-coletor.service"]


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
    else:
        print("Opção inválida.")


def main():
    while True:
        print("""\nMONITORAMENTO DE ENCHENTES
1. Ver estado dos serviços e início automático
2. Iniciar API e coletor
3. Parar API e coletor
4. Reiniciar API e coletor
5. Acompanhar logs (Ctrl+C retorna)
6. Ativar início automático
7. Desativar início automático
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
