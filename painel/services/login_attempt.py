"""Prazo total do login; nenhum resultado tardio autentica a interface."""
import threading


def _bounded(backend, operation, timeout, discard=None):
    previous = getattr(backend, '_login_worker', None)
    if previous is not None and previous.is_alive():
        raise TimeoutError('A tentativa anterior ainda está encerrando. Aguarde antes de tentar novamente.')
    ready = threading.Event()
    lock = threading.Lock()
    state = {'expired': False}

    def run():
        result = None
        try:
            result = operation()
            with lock:
                if not state['expired']:
                    state['result'] = result
                    result = None
        except Exception as exc:
            with lock:
                state['error'] = exc
        finally:
            # A chamada de rede pode terminar depois do prazo. Descarte sua sessão.
            if result is not None and discard:
                discard(result)
            ready.set()

    worker = threading.Thread(target=run, daemon=True, name='firebase-login')
    backend._login_worker = worker
    worker.start()
    if not ready.wait(timeout):
        with lock:
            state['expired'] = True
            late = state.pop('result', None)
        if late is not None and discard:
            discard(late)
        raise TimeoutError('O login não respondeu em 30 segundos. Verifique a conexão da Raspberry com o Firebase e tente novamente.')
    if 'error' in state:
        raise state['error']
    return state.get('result')


def authenticate(backend, email, password, timeout=30):
    return _bounded(backend, lambda: backend.authenticate(email, password), timeout,
                    lambda result: backend.logout(result['token']))


def current_user(backend, token, timeout=30):
    return _bounded(backend, lambda: backend.current_user(token), timeout)
