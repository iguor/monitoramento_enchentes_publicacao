"""Leitor do Realtime Database só com get(), para a análise de campo (somente leitura).

- Usa a credencial que já existe no PC (runtime/firebase-config.json, via firebase_support).
- Só os nós aprovados pelo Igor: galeria_tempos/<d>, analises/<d>, eventos/<d> e, por id, a miniatura
  galeria/<d>/<id>/thumbnail_base64 (nunca o nó galeria inteiro). Qualquer outro caminho é recusado.
- Não expõe set/update/push/delete/transaction: o objeto de referência do SDK nunca sai daqui.
- Cada leitura vai para runtime/campo/leituras.jsonl com o caminho e os bytes (tamanho do JSON) e o
  resultado fica em cache em disco: rodar de novo não baixa de novo."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
DADOS = RAIZ / 'runtime' / 'campo'
DISPOSITIVO = 'pi-campo-01'
ID = r'[A-Za-z0-9_-]{1,100}'
PERMITIDOS = [re.compile(p) for p in (
    rf'galeria_tempos/{DISPOSITIVO}', rf'analises/{DISPOSITIVO}', rf'eventos/{DISPOSITIVO}',
    rf'galeria/{DISPOSITIVO}/{ID}/thumbnail_base64')]


class Leitor:
    def __init__(self, dados=None, permitidos=None):
        """dados e permitidos: pasta do cache e caminhos aceitos (padrão: os da análise de 14 a 21/11)."""
        from firebase_support import Settings, app
        from firebase_admin import db
        self._settings = Settings.load()
        self._app = app(self._settings)
        self._db = db
        self.dados = Path(dados) if dados else DADOS
        self.permitidos = permitidos or PERMITIDOS
        self.dados.mkdir(parents=True, exist_ok=True)
        self.total_bytes = 0

    def _ref(self, caminho):
        if not any(p.fullmatch(caminho) for p in self.permitidos):
            raise PermissionError(f'Caminho fora dos aprovados para a análise de campo: {caminho}')
        return self._db.reference(caminho, app=self._app)

    def _registrar(self, caminho, consulta, valor):
        n = len(json.dumps(valor, separators=(',', ':'), ensure_ascii=False).encode())
        self.total_bytes += n
        with open(self.dados / 'leituras.jsonl', 'a', encoding='utf-8') as f:
            f.write(json.dumps(dict(quando=datetime.now(timezone.utc).isoformat(), caminho=caminho, consulta=consulta,
                                    bytes=n), ensure_ascii=False) + '\n')
        return valor

    def _cache(self, caminho, consulta, buscar):
        nome = hashlib.sha256(f'{caminho}|{consulta}'.encode()).hexdigest()[:20]
        arquivo = self.dados / 'cache' / f'{nome}.json'
        if arquivo.exists():
            return json.loads(arquivo.read_text(encoding='utf-8'))
        valor = self._registrar(caminho, consulta, buscar())
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(json.dumps(dict(caminho=caminho, consulta=consulta, valor=valor), ensure_ascii=False), encoding='utf-8')
        return dict(caminho=caminho, consulta=consulta, valor=valor)

    def get(self, caminho):
        """Valor inteiro de um caminho aprovado."""
        return self._cache(caminho, 'get', lambda: self._ref(caminho).get())['valor']

    def por_filho(self, caminho, filho, inicio, fim):
        """orderByChild(filho).startAt(inicio).endAt(fim): só o intervalo pedido."""
        consulta = f'orderByChild={filho}&startAt={inicio}&endAt={fim}'
        return self._cache(caminho, consulta,
                           lambda: self._ref(caminho).order_by_child(filho).start_at(inicio).end_at(fim).get() or {})['valor']

    def por_valor(self, caminho, inicio, fim):
        """orderByValue().startAt(inicio).endAt(fim): só o intervalo pedido (ex.: galeria_tempos de um dia)."""
        consulta = f'orderByValue&startAt={inicio}&endAt={fim}'
        return self._cache(caminho, consulta,
                           lambda: self._ref(caminho).order_by_value().start_at(inicio).end_at(fim).get() or {})['valor']

    def miniatura(self, nome):
        """JPEG da miniatura de uma captura (só o campo thumbnail_base64, ~16 KB); None se não houver."""
        import base64
        valor = self.get(f'galeria/{DISPOSITIVO}/{nome}/thumbnail_base64')
        return base64.b64decode(valor) if valor else None
