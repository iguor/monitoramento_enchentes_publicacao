"""Regras de gravação da API na nuvem: o que entra em cada nó do RTDB e no bucket.

Só biblioteca padrão: o teste de contrato (backend/tests/test_contrato_api.py) roda este módulo
ao lado do Publisher da Pi e compara os nós gravados. Os nós existentes mantêm o formato de
backend/firebase_sync.py; os campos novos são só acréscimos (recebido_em_ms, sha256_envio,
original_sha256, imagem_url, mascara_url e mascara_sha256 em analises, timestamp_ms em alertas)."""
import base64
from datetime import datetime, timezone
import hashlib
import json
import logging
import time

from regras_alerta import avaliar
from api.notificacao import NotificadorNulo

log = logging.getLogger('iarah.api')
PREVIEWS_KEPT = 4
NOTIFICACAO_PRIVADA = 'notificacao_email'   # destinatários: só a API lê; não volta para a Pi
SUMMARY_FIELDS = ('id', 'timestamp', 'timestamp_ms', 'acquisition', 'source_name', 'water_fraction', 'inference_ms',
                  'model_name', 'model_sha256', 'calibrated', 'reason')


class Conflito(ValueError):
    """Mesmo id com conteúdo diferente (HTTP 409)."""


class NaoEncontrado(LookupError):
    """Recurso inexistente (HTTP 404)."""


class Indisponivel(RuntimeError):
    """Falta algo do lado do servidor que deve se resolver sozinho (HTTP 503; a Pi tenta de novo)."""


class Invalido(ValueError):
    """Conteúdo coerente na forma, mas recusado pela regra (HTTP 422)."""


class MuitosPedidos(RuntimeError):
    """Limite de frequência de uma ação do painel (HTTP 429)."""


def resumo_de(metadados):
    """Igual a Publisher.summary_of: a última análise em poucos campos, para a Home."""
    item = {k: metadados[k] for k in SUMMARY_FIELDS if metadados.get(k) is not None}
    qualidade = metadados.get('quality') or {}
    item.update(imagem_inadequada=bool(qualidade.get('imagem_inadequada', False)), motivo=qualidade.get('motivo', ''))
    return item


def sha256_json(dados):
    return hashlib.sha256(json.dumps(dados, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def dia_utc(timestamp):
    return datetime.fromisoformat(timestamp).astimezone(timezone.utc).strftime('%Y-%m-%d')


class Servico:
    def __init__(self, repositorio, notificador=None, relogio=time.time):
        self.repo = repositorio
        self.notificador = notificador or NotificadorNulo()
        self.relogio = relogio

    def agora_ms(self):
        return int(self.relogio()*1000)

    def agora_iso(self):
        return datetime.fromtimestamp(self.relogio(), timezone.utc).isoformat()

    # ---------- análises ----------

    def receber_analise(self, dispositivo, dados):
        """dados: {metadados, previa, galeria?, original_sha256?} já validados. Devolve (resposta, criada)."""
        meta = dados['metadados']
        nome, ts = meta['id'], meta['timestamp_ms']
        sha = sha256_json(dados)
        caminho = f'analises/{dispositivo}/{nome}'
        atual = self.repo.ler(caminho)
        if atual is not None:
            # Já gravada (por este caminho ou pelo sincronizador direto, que não tem sha256_envio).
            if atual.get('sha256_envio', sha) != sha:
                raise Conflito('Identificador já usado para outro conteúdo')
            return dict(id=nome, device_id=dispositivo, duplicada=True,
                        recebido_em_ms=atual.get('recebido_em_ms')), False
        # Ordem: prévia, galeria, resumo, limpeza das prévias e, por último, o registro em analises,
        # que marca a análise como concluída. Uma queda no meio é refeita inteira no reenvio.
        self.repo.gravar(f'previews/{dispositivo}/{nome}', dict(dados['previa'], timestamp_ms=ts))
        galeria = dados.get('galeria')
        if meta.get('acquisition') == 'camera' and galeria:
            qualidade = meta.get('quality') or {}
            entrada = dict(timestamp_ms=ts, acquisition='camera', source_name=meta.get('source_name', ''),
                           water_fraction=meta.get('water_fraction'), model_name=meta.get('model_name', ''),
                           model_sha256=str(meta.get('model_sha256', ''))[:16],
                           imagem_inadequada=bool(qualidade.get('imagem_inadequada', False)), motivo=qualidade.get('motivo', ''),
                           thumbnail_base64=galeria['thumbnail_base64'], thumbnail_quality=galeria['thumbnail_quality'])
            self.repo.gravar(f'galeria/{dispositivo}/{nome}', entrada)
            self.repo.gravar(f'galeria_tempos/{dispositivo}/{nome}', ts)
        saem = []

        def juntar(atual_resumo):
            atual_resumo = atual_resumo or {}
            mantidas = dict(atual_resumo.get('previews') or {})
            mantidas[nome] = ts
            ordem = sorted(mantidas.items(), key=lambda item: (item[1], item[0]))
            saem[:] = [chave for chave, _ in ordem[:-PREVIEWS_KEPT]]
            ultima = atual_resumo.get('ultima') or {}
            # Uma análise atrasada da fila não volta a Home no tempo.
            if not ultima or (ts, nome) >= (ultima.get('timestamp_ms', 0), ultima.get('id', '')):
                ultima = resumo_de(meta)
            return dict(ultima=ultima, previews=dict(ordem[-PREVIEWS_KEPT:]), atualizado_em=self.agora_iso())

        self.repo.transacao(f'resumo/{dispositivo}', juntar)
        for antiga in saem:
            self.repo.apagar(f'previews/{dispositivo}/{antiga}')
        registro = dict(meta, images_location='rtdb_preview', recebido_em_ms=self.agora_ms(), sha256_envio=sha)
        if dados.get('original_sha256'):
            registro['original_sha256'] = dados['original_sha256']
        if meta.get('acquisition') == 'camera':
            registro.update(self.gravar_mascara(dispositivo, nome, meta['timestamp'], dados['previa']['mask_base64']))
        self.repo.gravar(caminho, registro)
        return dict(id=nome, device_id=dispositivo, duplicada=False, recebido_em_ms=registro['recebido_em_ms']), True

    def gravar_mascara(self, dispositivo, nome, timestamp, mascara_base64):
        """PNG da máscara (todas as classes, 256 x 256) da prévia em mascaras/{d}/{AAAA-MM-DD UTC}/{id}.png.

        Item 19: nunca recusa a análise. Sem bucket, não faz nada; se o upload falhar, a análise é gravada sem
        mascara_url e fica o evento mascara_nao_gravada (deploy/nuvem/mascaras_historico.py completa depois).
        Devolve os campos para o registro da análise ({} se não gravou)."""
        if not self.repo.bucket:
            return {}
        conteudo = base64.b64decode(mascara_base64)
        sha = hashlib.sha256(conteudo).hexdigest()
        objeto = f'mascaras/{dispositivo}/{dia_utc(timestamp)}/{nome}.png'
        try:
            self.repo.criar_objeto(objeto, conteudo, 'image/png')   # False: já existia (reenvio); vale igual
        except Exception as exc:
            log.warning('Máscara de %s/%s não gravada no Storage (%s)', dispositivo, nome, type(exc).__name__)
            try:
                self.repo.gravar(f'eventos/{dispositivo}/api-mascara_nao_gravada-{nome}', dict(
                    id=f'api-mascara_nao_gravada-{nome}', timestamp_ms=self.agora_ms(), tipo='mascara_nao_gravada',
                    severidade='aviso', origem='api', mensagem='Máscara da análise não gravada no Storage',
                    detalhes=dict(analise_id=nome, objeto=objeto, erro=type(exc).__name__)))
            except Exception as falha_evento:
                log.warning('Evento mascara_nao_gravada de %s/%s não gravado (%s)', dispositivo, nome,
                            type(falha_evento).__name__)
            return {}
        return dict(mascara_url=f'gs://{self.repo.bucket}/{objeto}', mascara_sha256=sha)

    def receber_original(self, dispositivo, nome, conteudo):
        """JPEG da captura em originais/{d}/{AAAA-MM-DD UTC}/{id}.jpg. Devolve (resposta, criado)."""
        if not self.repo.bucket:
            raise Indisponivel('Bucket do Storage não configurado nesta API')
        registro = self.repo.ler(f'analises/{dispositivo}/{nome}')
        if registro is None:
            raise NaoEncontrado('Análise inexistente; envie a análise antes do original')
        esperado = registro.get('original_sha256')
        if not esperado:
            raise Invalido('A análise não declarou original_sha256')
        if hashlib.sha256(conteudo).hexdigest() != esperado:
            raise Invalido('SHA-256 do original diferente do declarado na análise')
        objeto = f"originais/{dispositivo}/{dia_utc(registro['timestamp'])}/{nome}.jpg"
        criado = self.repo.criar_objeto(objeto, conteudo, 'image/jpeg')
        url = f'gs://{self.repo.bucket}/{objeto}'
        self.repo.atualizar(f'analises/{dispositivo}/{nome}', dict(imagem_url=url))
        # images_location não muda: com 'firebase_storage' o painel procuraria analises/{d}/{id}.png no bucket.
        if self.repo.ler(f'medicoes/{dispositivo}/{nome}/id') is not None:
            self.repo.atualizar(f'medicoes/{dispositivo}/{nome}', dict(imagem_url=url))
        return dict(id=nome, imagem_url=url, ja_existia=not criado), criado

    # ---------- medições e alertas ----------

    def receber_medicao(self, dispositivo, dados):
        """Medição calibrada (formato de Publisher.publish). A API é a fonte única de alertas/."""
        nome = dados['id']
        sha = sha256_json(dados)
        caminho = f'medicoes/{dispositivo}/{nome}'
        atual = self.repo.ler(caminho)
        if atual is not None:
            if atual.get('sha256_envio', sha) != sha:
                raise Conflito('Identificador já usado para outro conteúdo')
            return dict(id=nome, device_id=dispositivo, duplicada=True, alerta=bool(self.repo.ler(f'alertas/{dispositivo}/{nome}/id'))), False
        config = self.repo.ler(f'configuracoes/{dispositivo}')
        if not config or 'hysteresis_cm' not in config:
            raise Indisponivel('Configuração do dispositivo ainda não semeada')
        ts = int(datetime.fromisoformat(dados['timestamp']).timestamp()*1000)
        nivel, limite = dados['nivel_cm'], dados['critical_level_cm']
        decisao = {}

        def avaliar_estado(estado):
            estado = estado or {}
            if estado.get('medicao_id') == nome:          # reenvio depois de queda: mesma decisão
                decisao.update(disparou=bool(estado.get('disparou')), normalizou=bool(estado.get('normalizou')),
                               alerta_id=estado.get('alerta_id'), fora_de_ordem=False)
                return estado
            if ts < estado.get('timestamp_ms', 0):       # mais antiga que o estado: não mexe no alerta
                decisao.update(disparou=False, normalizou=False, fora_de_ordem=True)
                return estado
            anterior = estado.get('ativo', 0)
            disparou, ativo = avaliar(nivel, limite, config['hysteresis_cm'], anterior)
            normalizou = bool(anterior) and not ativo
            alerta_id = nome if disparou else estado.get('alerta_id')
            decisao.update(disparou=disparou, normalizou=normalizou, alerta_id=alerta_id, fora_de_ordem=False)
            novo = dict(ativo=ativo, timestamp_ms=ts, medicao_id=nome, disparou=disparou)
            if normalizou:
                novo['normalizou'] = True
            if alerta_id and (ativo or normalizou):
                novo['alerta_id'] = alerta_id   # id do alerta em curso: o aviso de normalização aponta para ele
            return novo

        self.repo.transacao(f'estado_alerta/{dispositivo}', avaliar_estado)
        analysis = dados.get('analysis', {})
        url = self.repo.ler(f'analises/{dispositivo}/{nome}/imagem_url')
        # images_location como no sincronizador direto sem bucket: a imagem da medição fica na API local da Pi.
        registro = dict(dados, timestamp_ms=ts, nivel_m=nivel/100, limite_ultrapassado=nivel >= limite,
                        images_location='local_api', recebido_em_ms=self.agora_ms(), sha256_envio=sha)
        if url:
            registro['imagem_url'] = url
        registro['metadados'] = dict(id_medicao=nome, tempo_inferencia_ms=analysis.get('inference_ms'),
                                     temperatura_cpu=dados.get('cpu_temperature_c'),
                                     condicao_luminosidade=dados.get('lighting_condition'), origem=dados.get('source'))
        gravacoes = {}
        com_fila = getattr(self.notificador, 'com_fila', False)
        if decisao['disparou']:
            alerta = dict(id=nome, id_medicao=nome, nivel_cm=nivel, timestamp_alerta=dados['timestamp'],
                          timestamp=dados['timestamp'], timestamp_ms=ts, mensagem='Nível crítico atingido')
            if com_fila:
                # Alerta e entrada da fila de e-mail no mesmo update: uma queda depois dele não perde o envio.
                alerta['notificacao_status'] = 'pendente'
                gravacoes.update(self.notificador.enfileirar(dispositivo, 'alerta', nome, ts,
                                                             dict(nivel_cm=nivel, limite_cm=limite))[1])
            else:
                alerta['notificacao_status'] = self.notificador.notificar(dispositivo, alerta)
            gravacoes[f'alertas/{dispositivo}/{nome}'] = alerta
        if com_fila and decisao.get('normalizou') and decisao.get('alerta_id'):
            alerta_id = decisao['alerta_id']
            gravacoes.update(self.notificador.enfileirar(dispositivo, 'normalizado', alerta_id, ts, dict(nivel_cm=nivel))[1])
            gravacoes[f'alertas/{dispositivo}/{alerta_id}/normalizado_em'] = dados['timestamp']
            gravacoes[f'alertas/{dispositivo}/{alerta_id}/normalizado_medicao'] = nome
        if decisao['fora_de_ordem'] or bool(dados.get('alert_triggered')) != decisao['disparou']:
            tipo = 'medicao_fora_de_ordem' if decisao['fora_de_ordem'] else 'alerta_divergente'
            gravacoes[f'eventos/{dispositivo}/api-{tipo}-{nome}'] = dict(
                id=f'api-{tipo}-{nome}', timestamp_ms=self.agora_ms(), tipo=tipo, severidade='aviso', origem='api',
                mensagem=f"Pi: alerta={bool(dados.get('alert_triggered'))}; API: alerta={decisao['disparou']}",
                detalhes=dict(medicao_id=nome))
        # Medição por último: marca a conclusão (o reenvio refaz alerta e evento com as mesmas chaves).
        gravacoes[caminho] = registro
        self.repo.atualizar('/', gravacoes)
        self.processar_notificacoes(dispositivo)
        return dict(id=nome, device_id=dispositivo, duplicada=False, alerta=decisao['disparou']), True

    def processar_notificacoes(self, dispositivo):
        """Envia o que estiver vencido na fila de e-mail; uma falha aqui nunca derruba o pedido da Pi."""
        if not getattr(self.notificador, 'com_fila', False):
            return
        try:
            self.notificador.processar(dispositivo)
        except Exception as exc:
            log.warning('Fila de notificações de %s não processada (%s)', dispositivo, type(exc).__name__)

    def alerta_teste(self, dispositivo, uid):
        """Alerta marcado como teste, pelo mesmo caminho do alerta real (fila + SMTP). Devolve o resultado do envio."""
        if not getattr(self.notificador, 'com_fila', False):
            raise Indisponivel('Notificação por e-mail não configurada nesta API')
        if self.repo.ler(f'configuracoes/{dispositivo}/revision') is None:
            raise NaoEncontrado('Dispositivo sem configuração')
        if not self.notificador.teste_liberado(dispositivo):
            raise MuitosPedidos('Aguarde 1 minuto entre alertas de teste')
        ms = self.agora_ms()
        nome = f'teste-{ms}'
        momento = datetime.fromtimestamp(ms/1000, timezone.utc).isoformat()
        alerta = dict(id=nome, teste=True, timestamp_alerta=momento, timestamp=momento, timestamp_ms=ms,
                      mensagem='Alerta de teste enviado pelo painel', solicitado_por=uid, notificacao_status='pendente')
        chave, fila = self.notificador.enfileirar(dispositivo, 'teste', nome, ms)
        self.repo.atualizar('/', {f'alertas/{dispositivo}/{nome}': alerta, **fila})
        status = self.notificador.processar_chave(dispositivo, chave)
        final = self.repo.ler(f'alertas/{dispositivo}/{nome}') or {}
        return dict(id=nome, device_id=dispositivo, notificacao_status=status or final.get('notificacao_status'),
                    latencia_ms=final.get('notificacao_latencia_ms'), erro=final.get('notificacao_erro', ''),
                    destinatarios=len(self.notificador.destinatarios(dispositivo)))

    # ---------- heartbeat, eventos e configuração ----------

    def receber_heartbeat(self, dispositivo, dados):
        """Mesmo formato de hoje em dispositivos/{d}: a amostra e o horário de chegada (do servidor)."""
        self.repo.gravar(f'dispositivos/{dispositivo}', dict(dados, received_at=self.agora_iso()))
        # O heartbeat (60 s) é o relógio dos reenvios de e-mail: sem pedido, o Cloud Run não processa nada.
        self.processar_notificacoes(dispositivo)

    def receber_eventos(self, dispositivo, eventos):
        """Um update com todos os eventos do lote; o id vem da Pi, então o reenvio não duplica."""
        recebido = self.agora_ms()
        gravacoes = {f"eventos/{dispositivo}/{e['id']}": dict(e, origem='pi', recebido_em_ms=recebido) for e in eventos}
        if gravacoes:
            self.repo.atualizar('/', gravacoes)
        return dict(aceitos=len(gravacoes))

    def configuracao(self, dispositivo):
        atual = self.repo.ler(f'configuracoes/{dispositivo}')
        if not atual:
            raise NaoEncontrado('Configuração ainda não semeada')
        atual.pop(NOTIFICACAO_PRIVADA, None)
        return atual

    def configuracao_inicial(self, dispositivo, dados):
        """Semeia configuracoes/{d} só se estiver vazio (única transação do fluxo). Devolve (valor, criada)."""
        resultado = {}

        def semear(atual):
            resultado['criada'] = not atual
            return atual or dados

        valor = self.repo.transacao(f'configuracoes/{dispositivo}', semear)
        if not resultado['criada']:
            raise Conflito('Configuração já existe; use GET /v1/configuracao')
        return valor, True

    def confirmar_configuracao(self, dispositivo, revisao, aplicada_em):
        if self.repo.ler(f'configuracoes/{dispositivo}/revision') is None:
            raise NaoEncontrado('Configuração ainda não semeada')
        self.repo.atualizar(f'configuracoes/{dispositivo}/confirmacao', dict(revision=revisao, aplicada_em=aplicada_em))
