"""ID token do Firebase Auth e vínculo usuário -> dispositivo (custom claim 'dispositivo')."""
from dataclasses import dataclass
import re
from typing import Optional, Protocol

CLAIM = 'dispositivo'


class ErroAutenticacao(Exception):
    """Token ausente, inválido ou expirado (HTTP 401)."""


class ErroPermissao(Exception):
    """Token válido, mas sem vínculo com um dispositivo, ou com outro dispositivo (HTTP 403)."""


@dataclass(frozen=True)
class Identidade:
    uid: str
    dispositivo: Optional[str]


class Verificador(Protocol):
    def verificar(self, token: str) -> Identidade: ...


class VerificadorFirebase:
    """Confere assinatura, validade, emissor e projeto (chaves públicas do Google, em cache no SDK).

    Sem check_revoked (seria uma chamada a mais por requisição): um usuário desativado no
    console perde o acesso quando o token atual expira (até 1 h)."""

    def __init__(self, app):
        self.app = app

    def verificar(self, token):
        from firebase_admin import auth
        try:
            dados = auth.verify_id_token(token, app=self.app, clock_skew_seconds=10)
        except Exception:
            raise ErroAutenticacao('Token inválido ou expirado') from None
        return Identidade(uid=dados['uid'], dispositivo=dados.get(CLAIM))


def dispositivo_do_cabecalho(cabecalho, verificador):
    """Authorization: Bearer <token> -> device_id do token. Erros sem detalhes do token."""
    if not cabecalho or not cabecalho.startswith('Bearer ') or len(cabecalho) > 4096:
        raise ErroAutenticacao('Envie Authorization: Bearer <ID token>')
    identidade = verificador.verificar(cabecalho[7:].strip())
    dispositivo = identidade.dispositivo
    if not isinstance(dispositivo, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', dispositivo):
        raise ErroPermissao('Usuário sem vínculo com um dispositivo')
    return dispositivo
