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


def action(choice):
    if choice == "1":
        execute(["systemctl", "status", *SERVICES, "--no-pager"])
        execute(["systemctl", "is-enabled", *SERVICES])
    elif choice in ("2", "3", "4"):
        operation = {"2":"start", "3":"stop", "4":"restart"}[choice]
        order = list(reversed(SERVICES)) if choice == "3" else SERVICES
        execute(["sudo", "systemctl", operation, *order])
        execute(["systemctl", "is-active", *SERVICES])
    elif choice == "5":
        execute(["journalctl", "-u", SERVICES[0], "-u", SERVICES[1], "-n", "30", "-f"])
    elif choice in ("6", "7"):
        execute(["sudo", "systemctl", "enable" if choice == "6" else "disable", *SERVICES])
        print("Esta opção altera somente o próximo boot; use Iniciar/Parar para agir agora.")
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
