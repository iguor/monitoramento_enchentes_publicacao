"""Login REST e autorização verificada; contas reais do Firebase Authentication."""
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from collections import deque
import secrets
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from firebase_support import Settings, app as firebase_app


PUSH_CHARS = '-0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz'


def push_prefix(ms):
    """Os 8 primeiros caracteres de uma chave de push do Firebase para o horário ms (ordem lexicográfica)."""
    ms, chars = int(ms), []
    for _ in range(8):
        chars.append(PUSH_CHARS[ms % 64])
        ms //= 64
    return ''.join(reversed(chars))


class AcessoRecusado(PermissionError):
    """Login recusado com o motivo registrado em logs/acessos (nunca a senha)."""
    def __init__(self, motivo):
        super().__init__('Acesso não permitido')
        self.motivo = motivo


MOTIVOS_REST = {'INVALID_LOGIN_CREDENTIALS': 'credenciais_invalidas', 'INVALID_PASSWORD': 'credenciais_invalidas',
                'EMAIL_NOT_FOUND': 'credenciais_invalidas', 'INVALID_EMAIL': 'credenciais_invalidas',
                'USER_DISABLED': 'conta_desativada', 'TOO_MANY_ATTEMPTS_TRY_LATER': 'muitas_tentativas',
                'TOKEN_EXPIRED': 'sessao_expirada', 'INVALID_REFRESH_TOKEN': 'sessao_expirada'}
RECUSAS_POR_HORA = 30


def mascarar_email(email):
    """ig***@gmail.com: dois primeiros caracteres e o domínio, até 80 caracteres; '(inválido)' fora do formato."""
    email = str(email or '').strip().lower()
    local, arroba, dominio = email.partition('@')
    if not arroba or not local or not dominio or '@' in dominio or any(c.isspace() for c in email):
        return '(inválido)'
    return (local[:2] + '***@' + dominio)[:80]


class LimiteRecusas:
    """No máximo RECUSAS_POR_HORA registros de recusa por hora neste processo; ao atingir, um aviso e silêncio."""
    def __init__(self, limite=RECUSAS_POR_HORA, janela_s=3600, relogio=time.time):
        self.limite, self.janela_s, self.relogio = limite, janela_s, relogio
        self.momentos, self.lock = deque(), threading.Lock()

    def permitir(self):
        """'registrar', 'aviso' (o primeiro além do limite) ou 'suprimir'."""
        with self.lock:
            agora = self.relogio()
            while self.momentos and agora - self.momentos[0] >= self.janela_s:
                self.momentos.popleft()
            if len(self.momentos) > self.limite:
                return 'suprimir'
            self.momentos.append(agora)
            return 'registrar' if len(self.momentos) <= self.limite else 'aviso'


class FirebaseBackend:
    recusas = LimiteRecusas()   # compartilhado pelas sessões do mesmo servidor do painel
    remote_accounts = True
    def __init__(self, settings=None):
        from firebase_admin import auth, db
        self.settings = settings or Settings.load()
        if not self.settings.web_api_key:
            raise ValueError('Configure web_api_key para o login Firebase.')
        self.app = firebase_app(self.settings)
        self.auth, self.db = auth, db
        self.sessions = {}

    def _rest(self, refresh=False, **payload):
        endpoint = 'https://securetoken.googleapis.com/v1/token' if refresh else 'https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword'
        headers = {'Content-Type': 'application/x-www-form-urlencoded' if refresh else 'application/json'}
        body = urlencode(payload).encode() if refresh else json.dumps(payload).encode()
        request = Request(endpoint+'?'+urlencode({'key': self.settings.web_api_key}), data=body, headers=headers)
        try:
            with urlopen(request, timeout=10) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code == 400:
                try:
                    code = json.loads(exc.read()).get('error', {}).get('message', '')
                except (ValueError, OSError):
                    code = ''
                # TOO_MANY_ATTEMPTS_TRY_LATER pode vir com um texto depois do código (" : ...").
                motivo = MOTIVOS_REST.get(code.split(' ')[0].split(':')[0])
                if motivo:
                    raise AcessoRecusado(motivo) from None
                logging.warning('Firebase login: configuração REST recusada (HTTP 400).')
            raise ConnectionError('Firebase Authentication indisponível') from None
        except (URLError, OSError, ValueError):
            raise ConnectionError('Não foi possível conectar ao Firebase Authentication') from None

    def authenticate(self, email, password):
        token = None
        stage = 'autenticacao_email_senha'
        try:
            response = self._rest(email=email.strip(), password=password, returnSecureToken=True)
            token = secrets.token_urlsafe(32)
            self.sessions[token] = dict(id_token=response['idToken'], refresh_token=response['refreshToken'],
                                       expires=time.time()+int(response['expiresIn']))
            stage = 'verificacao_token_e_perfil'
            user = self.current_user(token)
            stage = 'registro_acesso'
            self._log(user['email'], 'Login permitido')
            return {'token': token, 'user': user}
        except PermissionError as exc:
            if token:
                self.sessions.pop(token, None)
            self._log_recusa(email, getattr(exc, 'motivo', 'verificacao_recusada'))
            return None
        except Exception as exc:
            logging.warning('Firebase login falhou: etapa=%s tipo=%s', stage, type(exc).__name__)
            if token:
                self.sessions.pop(token, None)
            raise ConnectionError('Não foi possível confirmar o login Firebase') from None

    def current_user(self, token):
        session = self.sessions.get(token)
        if not session:
            raise PermissionError('Acesso não permitido')
        try:
            if session['expires'] <= time.time()+60:
                refreshed = self._rest(refresh=True, grant_type='refresh_token', refresh_token=session['refresh_token'])
                session.update(id_token=refreshed['id_token'], refresh_token=refreshed['refresh_token'], expires=time.time()+int(refreshed['expires_in']))
            claims = self.auth.verify_id_token(session['id_token'], app=self.app, check_revoked=True)
            if claims.get('dispositivo') is not None:
                # Conta de dispositivo (Raspberry -> API na nuvem): só envia dados, nunca entra no painel.
                raise AcessoRecusado('conta_dispositivo')
            return dict(uid=claims['uid'], email=claims.get('email', ''), name=claims.get('name') or claims.get('email', 'Usuário'),
                        role='ADM' if claims.get('admin') is True else 'Visitante')
        except self.auth.UserDisabledError:
            self.sessions.pop(token, None)
            raise AcessoRecusado('conta_desativada') from None
        except AcessoRecusado:
            self.sessions.pop(token, None)
            raise
        except (self.auth.InvalidIdTokenError, self.auth.ExpiredIdTokenError, self.auth.RevokedIdTokenError, PermissionError):
            self.sessions.pop(token, None)
            raise PermissionError('Acesso não permitido') from None
        except (KeyError, ValueError):
            self.sessions.pop(token, None)
            raise PermissionError('Acesso não permitido') from None
        except Exception:
            raise ConnectionError('Não foi possível verificar a sessão Firebase') from None

    def _admin(self, token):
        user = self.current_user(token)
        if user['role'] != 'ADM':
            raise PermissionError('Acesso não permitido')
        return user

    def id_token(self, token):
        """ID token do Firebase Auth desta sessão (renovado se preciso), para chamar a API na nuvem como o próprio usuário."""
        self.current_user(token)
        return self.sessions[token]['id_token']

    def _log(self, email, event):
        # Falha de auditoria não expõe tokens nem altera o resultado do login.
        try:
            self.db.reference('logs/acessos', app=self.app).push(dict(email=email, evento=event, timestamp=datetime.now(timezone.utc).isoformat()))
        except Exception:
            pass

    def _log_recusa(self, email, motivo):
        """Login recusado em logs/acessos: e-mail truncado e motivo; nunca a senha nem o token."""
        decisao = self.recusas.permitir()
        if decisao == 'suprimir':
            return
        registro = dict(email=mascarar_email(email), evento='Login recusado', motivo=motivo,
                        timestamp=datetime.now(timezone.utc).isoformat())
        if decisao == 'aviso':
            registro = dict(email='', evento='Limite de registros de recusa atingido', motivo=f'mais de {self.recusas.limite} por hora',
                            timestamp=registro['timestamp'])
        try:
            self.db.reference('logs/acessos', app=self.app).push(registro)
        except Exception:
            pass

    def logout(self, token):
        session = self.sessions.pop(token, None)
        if session:
            # Descarta ambos os tokens desta sessão; não revoga sessões de outros dispositivos.
            session.clear()

    LOGS_MAX = 2000

    def logs(self, token, kind, start_ms=None, end_ms=None):
        """Acessos ao painel. Com start_ms/end_ms, só o período: as chaves de push do RTDB começam pelo
        horário em ms, então a consulta por chave limita o download sem índice novo."""
        self.current_user(token)
        if kind != 'acessos':
            raise ValueError('Tipo de log inválido')
        try:
            query = self.db.reference('logs/acessos', app=self.app).order_by_key()
            if start_ms is None:
                rows = query.limit_to_last(100).get() or {}
            else:
                end = push_prefix(end_ms if end_ms is not None else int(time.time()*1000)) + 'z'*12
                rows = query.start_at(push_prefix(start_ms)).end_at(end).limit_to_last(self.LOGS_MAX).get() or {}
        except Exception:
            raise ConnectionError('Não foi possível consultar os acessos') from None
        return pd.DataFrame(list(rows.values()), columns=['timestamp', 'email', 'evento', 'motivo']).fillna('').iloc[::-1]

    def list_users(self, token):
        self._admin(token)
        return self._list_users()

    def _list_users(self):
        try:
            records = self.auth.list_users(app=self.app).iterate_all()
            return [dict(uid=u.uid, email=u.email or '', name=u.display_name or u.email or u.uid,
                         role='ADM' if (u.custom_claims or {}).get('admin') is True else 'Visitante') for u in records]
        except Exception:
            raise ConnectionError('Não foi possível consultar os usuários Firebase') from None

    def add_user(self, token, name, email, password, role):
        actor = self._admin(token)
        return self._add_user(actor,name,email,password,role)

    def _add_user(self,actor,name,email,password,role):
        if not name.strip() or len(password)<8 or role not in ('ADM', 'Visitante'):
            raise ValueError('Informe nome, senha com ao menos 8 caracteres e perfil válido.')
        try:
            user = self.auth.create_user(email=email.strip(), password=password, display_name=name.strip(), app=self.app)
            self.auth.set_custom_user_claims(user.uid, {'admin': role == 'ADM'}, app=self.app)
        except self.auth.EmailAlreadyExistsError:
            raise ValueError('Este e-mail já está cadastrado.') from None
        except ValueError:
            raise ValueError('Dados de usuário inválidos.') from None
        except Exception:
            raise ConnectionError('Cadastro não confirmado. Consulte a lista de usuários antes de tentar novamente.') from None
        self._log(actor['email'], 'Usuário criado: '+email)
        return user.uid

    def delete_user(self, token, uid):
        actor = self._admin(token)
        return self._delete_user(actor,uid)

    def _delete_user(self,actor,uid):
        try:
            user = self.auth.get_user(uid, app=self.app)
            if uid == actor['uid'] or (user.custom_claims or {}).get('admin') is True:
                raise ValueError('Administradores e a própria conta não podem ser removidos.')
            self.auth.delete_user(uid, app=self.app)
        except ValueError:
            raise
        except self.auth.UserNotFoundError:
            raise ValueError('Usuário não encontrado.') from None
        except Exception:
            raise ConnectionError('Remoção não confirmada pelo Firebase.') from None
        self._log(actor['email'], 'Usuário removido: '+(user.email or uid))
