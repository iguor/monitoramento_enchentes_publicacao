"""Interface de notificação de alertas (TC1: e-mail e push). Por enquanto, sem efeito.

O e-mail entra numa etapa seguinte como outra implementação de Notificador, sem mudar a
gravação do alerta: o valor devolvido vai para alertas/{d}/{id}/notificacao_status."""
from typing import Protocol


class Notificador(Protocol):
    def notificar(self, dispositivo: str, alerta: dict) -> str:
        """Envia (ou agenda) a notificação do alerta e devolve o status a gravar no alerta."""


class NotificadorNulo:
    """Nenhum canal configurado: não envia nada e registra 'nao_configurada', como hoje."""

    def notificar(self, dispositivo, alerta):
        return 'nao_configurada'
