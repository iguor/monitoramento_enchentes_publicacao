"""Acesso ao RTDB e ao bucket atrás de uma interface pequena, substituível nos testes.

Caminhos são textos como 'analises/pi-001/<id>'. Qualquer falha do Firebase vira
ErroArmazenamento (HTTP 503 na API; a Pi tenta de novo)."""
from typing import Any, Callable, Optional, Protocol


class ErroArmazenamento(RuntimeError):
    pass


class Repositorio(Protocol):
    bucket: Optional[str]

    def ler(self, caminho: str) -> Any: ...
    def gravar(self, caminho: str, valor: Any) -> None: ...
    def atualizar(self, caminho: str, valores: dict) -> None: ...
    def apagar(self, caminho: str) -> None: ...
    def transacao(self, caminho: str, funcao: Callable[[Any], Any]) -> Any: ...
    def criar_objeto(self, nome: str, conteudo: bytes, tipo: str) -> bool:
        """Cria o objeto só se ele não existir. True = criado; False = já existia (nada é sobrescrito)."""


class FirebaseRepositorio:
    """Admin SDK. `db` é o módulo firebase_admin.db (ou um falso com reference(path, app=...))."""

    def __init__(self, db, app, bucket=None):
        self.db, self.app = db, app
        self._bucket = bucket
        self.bucket = bucket.name if bucket is not None else None

    @classmethod
    def criar(cls, settings):
        """Credencial: conta de serviço anexada ao Cloud Run (ADC), sem arquivo de chave."""
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from firebase_admin import db, storage
        from firebase_support import app as firebase_app
        app = firebase_app(settings)
        bucket = storage.bucket(app=app) if settings.storage_bucket else None
        return cls(db, app, bucket)

    def _ref(self, caminho):
        return self.db.reference(caminho, app=self.app)

    def _executar(self, funcao, *args):
        try:
            return funcao(*args)
        except ErroArmazenamento:
            raise
        except Exception as exc:
            raise ErroArmazenamento(type(exc).__name__) from None

    def ler(self, caminho):
        return self._executar(lambda: self._ref(caminho).get())

    def gravar(self, caminho, valor):
        self._executar(lambda: self._ref(caminho).set(valor))

    def atualizar(self, caminho, valores):
        self._executar(lambda: self._ref(caminho).update(valores))

    def apagar(self, caminho):
        self._executar(lambda: self._ref(caminho).delete())

    def transacao(self, caminho, funcao):
        return self._executar(lambda: self._ref(caminho).transaction(funcao))

    def criar_objeto(self, nome, conteudo, tipo):
        if self._bucket is None:
            raise ErroArmazenamento('Bucket não configurado')

        def enviar():
            from google.api_core.exceptions import PreconditionFailed
            try:
                # if_generation_match=0: só cria; um objeto existente nunca é sobrescrito.
                self._bucket.blob(nome).upload_from_string(conteudo, content_type=tipo, if_generation_match=0,
                                                           timeout=30, retry=None)
                return True
            except PreconditionFailed:
                return False
        return self._executar(enviar)
