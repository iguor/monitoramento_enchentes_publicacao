"""Login ADM do protótipo e login Firebase, com sessões e perfis separados."""
import os
from services.mock_backend import MockBackend


class PrototypeBackend(MockBackend):
    remote_accounts=True

    def __init__(self):
        super().__init__(generate_data=False)
        self._users.clear()
        self.prototype_email=os.environ.get('PROTOTIPO_USUARIO','prototipo@iarah.local').strip().lower()
        self._create('Administrador do protótipo',self.prototype_email,
                     os.environ.get('PROTOTIPO_SENHA','Iarah@2026'),'ADM')
        self._firebase_backend=None
        self._remote_sessions={}

    def _firebase(self):
        if self._firebase_backend is None:
            from services.firebase_backend import FirebaseBackend
            try:
                self._firebase_backend=FirebaseBackend()
            except (ImportError,ValueError,OSError):
                raise ConnectionError('Configuração Firebase indisponível neste servidor') from None
        return self._firebase_backend

    def authenticate(self,email,password):
        if email.strip().lower()==self.prototype_email:
            result=super().authenticate(email,password)
            if result:
                result['user']['auth_provider']='prototype'
            return result
        # Outros e-mails são autenticados no Firebase, nunca como contas locais.
        result=self._firebase().authenticate(email,password)
        if result is None:
            return None
        token='firebase:'+result['token']
        self._remote_sessions[token]=result['token']
        return dict(token=token,user=dict(result['user'],auth_provider='firebase'))

    def current_user(self,token):
        if token in self._remote_sessions:
            try:
                return dict(self._firebase().current_user(self._remote_sessions[token]),auth_provider='firebase')
            except PermissionError:
                self._remote_sessions.pop(token,None)
                raise
        return dict(super().current_user(token),auth_provider='prototype')

    def logout(self,token):
        remote=self._remote_sessions.pop(token,None)
        if remote is not None:
            self._firebase().logout(remote)
        else:
            super().logout(token)

    def logs(self,token,kind,start_ms=None,end_ms=None):
        self.current_user(token)
        if token in self._remote_sessions:
            return self._firebase().logs(self._remote_sessions[token],kind,start_ms,end_ms)
        return super().logs(token,kind,start_ms,end_ms)

    def list_users(self,token):
        self._admin(token)
        return self._firebase()._list_users()

    def add_user(self,token,name,email,password,role):
        actor=self._admin(token)
        return self._firebase()._add_user(actor,name,email,password,role)

    def delete_user(self,token,uid):
        actor=self._admin(token)
        return self._firebase()._delete_user(actor,uid)


class CloudReader:
    """Acesso ao SDK com as permissões verificadas da sessão do painel."""
    def __init__(self,backend):
        from firebase_support import Settings,app
        from firebase_admin import db
        self.backend=backend
        self.settings=Settings.load()
        self.app=app(self.settings)
        self.db=db

    def current_user(self,token):
        return self.backend.current_user(token)

    def _admin(self,token):
        return self.backend._admin(token)
