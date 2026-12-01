"""Contratos de entrada da API (Pydantic). Campos desconhecidos são recusados (extra='forbid')."""
import base64
import binascii
from datetime import datetime
import re
from typing import Annotated, Any, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

re_id = re.compile(r'^[A-Za-z0-9_-]{1,100}$')
Id = Annotated[str, Field(pattern=re_id.pattern)]
Sha256 = Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]
Texto = Annotated[str, Field(max_length=300)]

JPEG, PNG = b'\xff\xd8\xff', b'\x89PNG\r\n\x1a\n'


def horario_com_fuso(valor):
    try:
        momento = datetime.fromisoformat(valor)
    except (TypeError, ValueError):
        raise ValueError('Horário ISO 8601 inválido') from None
    if momento.tzinfo is None:
        raise ValueError('Horário sem fuso')
    return valor


Horario = Annotated[str, Field(max_length=40), AfterValidator(horario_com_fuso)]


def imagem_base64(assinatura, maximo, nome):
    def conferir(valor):
        try:
            conteudo = base64.b64decode(valor, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError(f'{nome}: base64 inválido') from None
        if not conteudo.startswith(assinatura):
            raise ValueError(f'{nome}: formato de imagem inesperado')
        if len(conteudo) > maximo:
            raise ValueError(f'{nome}: imagem acima de {maximo} bytes')
        return valor
    return Annotated[str, AfterValidator(conferir)]


class Modelo(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Metadados(Modelo):
    """O que analysis_store.save grava na Pi (metadata), sem nível físico."""
    id: Id
    device_id: Id
    source: Literal['ia']
    source_name: Annotated[str, Field(max_length=200)]
    timestamp: Horario
    timestamp_ms: Annotated[int, Field(ge=0)]
    timestamp_kind: Literal['capture', 'processing']
    processing_site: Literal['raspberry', 'panel']
    acquisition: Literal['camera', 'images', 'upload']
    water_fraction: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    inference_ms: Annotated[float, Field(ge=0, le=600_000, allow_inf_nan=False)]
    model_sha256: Sha256
    calibrated: bool
    reason: Texto
    images_location: Annotated[str, Field(max_length=40)]
    resolution: Optional[list[Annotated[int, Field(ge=1, le=10_000)]]] = Field(default=None, max_length=2)
    quality: Optional[dict[str, Any]] = None
    model_name: Optional[Annotated[str, Field(max_length=200)]] = None
    model_input_size: Optional[Annotated[int, Field(ge=1, le=4096)]] = None
    capture: Optional[dict[str, Any]] = None
    # False: capturada antes do acerto de hora do boot (a Pi não tem RTC); o horário pode estar atrasado.
    horario_confiavel: Optional[bool] = None

    @model_validator(mode='after')
    def horario_coerente(self):
        esperado = int(datetime.fromisoformat(self.timestamp).timestamp()*1000)
        if abs(esperado - self.timestamp_ms) > 1:
            raise ValueError('timestamp_ms não corresponde a timestamp')
        return self


class Previa(Modelo):
    """Prévia da Home (segmentation_media.previews na Pi): imagem e sobreposição JPEG, máscara PNG."""
    image_base64: imagem_base64(JPEG, 100_000, 'image_base64')
    mask_base64: imagem_base64(PNG, 200_000, 'mask_base64')
    overlay_base64: imagem_base64(JPEG, 100_000, 'overlay_base64')


class Galeria(Modelo):
    """Miniatura da Galeria (segmentation_media.gallery_thumbnail na Pi)."""
    thumbnail_base64: imagem_base64(JPEG, 40_000, 'thumbnail_base64')
    thumbnail_quality: Annotated[int, Field(ge=1, le=100)]


class AnaliseEntrada(Modelo):
    metadados: Metadados
    previa: Previa
    galeria: Optional[Galeria] = None
    original_sha256: Optional[Sha256] = None

    @model_validator(mode='after')
    def galeria_da_camera(self):
        if (self.metadados.acquisition == 'camera') != (self.galeria is not None):
            raise ValueError('galeria é obrigatória nas capturas da câmera e só nelas')
        return self


class MedicaoEntrada(Modelo):
    """Medição calibrada: o contrato da API local da Pi, sem as imagens (o original vai ao bucket)."""
    id: Id
    device_id: Id
    timestamp: Horario
    nivel_cm: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    critical_level_cm: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    source: Literal['ia']
    scenario: Literal['images', 'camera', 'upload']
    alert_triggered: bool
    analysis: dict[str, Any]
    cpu_temperature_c: Optional[Annotated[float, Field(ge=-40, le=150, allow_inf_nan=False)]] = None
    lighting_condition: Optional[Annotated[str, Field(max_length=40)]] = None

    @model_validator(mode='after')
    def nivel_da_calibracao(self):
        from contrato_medicao import conferir_analise
        try:
            conferir_analise(self.nivel_cm, self.analysis)
        except (KeyError, TypeError):
            raise ValueError('Análise incompleta') from None
        return self


class Heartbeat(Modelo):
    """Amostra de raspberry/heartbeat.py (mesmos campos) + estado da fila da nuvem."""
    device_id: Id
    interval_seconds: Annotated[float, Field(gt=0, le=86_400, allow_inf_nan=False)]
    critical_level_cm: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    hysteresis_cm: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    pending: Annotated[int, Field(ge=0)]
    sampled_at: Horario
    source_mode: Literal['synthetic', 'images', 'camera', 'auto']
    calibration: Optional[dict[str, Any]] = None
    last_success: Optional[Horario] = None
    last_error: Annotated[str, Field(max_length=300)] = ''
    camera_status: Annotated[str, Field(max_length=100)] = ''
    camera_failures: Annotated[int, Field(ge=0)] = 0
    camera_last_error: Annotated[str, Field(max_length=300)] = ''
    model: Annotated[str, Field(max_length=200)] = ''
    model_error: Annotated[str, Field(max_length=300)] = ''
    last_analysis: Optional[Horario] = None
    analysis_pending: Annotated[int, Field(ge=0)] = 0
    disk_free_bytes: Optional[Annotated[int, Field(ge=0)]] = None
    disk_total_bytes: Optional[Annotated[int, Field(ge=0)]] = None
    cpu_c: Optional[Annotated[float, Field(ge=-40, le=150, allow_inf_nan=False)]] = None
    config_revisao: Optional[Annotated[str, Field(max_length=100)]] = None
    fila_nuvem: Optional[dict[str, Any]] = None
    # Relógio do sistema sincronizado (NTP) no momento da amostra; a Pi não tem RTC.
    horario_confiavel: Optional[bool] = None
    # vcgencmd get_throttled: valor bruto e os bits de tensão baixa (0 = agora, 16 = desde o boot).
    throttled: Optional[Annotated[int, Field(ge=0, le=0xFFFFFFFF)]] = None
    tensao_baixa_agora: Optional[bool] = None
    tensao_baixa_desde_boot: Optional[bool] = None
    # Item 5: falhas da câmera acumuladas desde o início do coletor (não zeram no sucesso) e a última falha.
    camera_failures_total: Optional[Annotated[int, Field(ge=0)]] = None
    camera_ultima_falha: Optional[Horario] = None
    camera_ultima_falha_erro: Annotated[str, Field(max_length=300)] = ''


TIPOS_EVENTO = Literal[
    'camera_falha', 'camera_recuperada', 'modelo_indisponivel', 'analise_falhou', 'imagem_inadequada',
    'envio_atrasado', 'envio_rejeitado', 'envio_bloqueado_autenticacao', 'envio_retomado',
    'config_aplicada', 'config_invalida', 'reinicio_sincronizador', 'tensao_baixa', 'tensao_normalizada']


class Evento(Modelo):
    id: Id
    timestamp_ms: Annotated[int, Field(ge=0)]
    tipo: TIPOS_EVENTO
    severidade: Literal['info', 'aviso', 'erro']
    mensagem: Texto
    detalhes: Optional[dict[str, Any]] = None


class Eventos(Modelo):
    eventos: list[Evento] = Field(min_length=1, max_length=50)


class Configuracao(Modelo):
    """configuracoes/{d} como a Pi semeia hoje (ConfigStore.public)."""
    device_id: Id
    interval_seconds: Annotated[float, Field(ge=1, le=86_400, allow_inf_nan=False)]
    critical_level_cm: Annotated[float, Field(ge=0.01, le=100_000, allow_inf_nan=False)]
    hysteresis_cm: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    revision: Annotated[str, Field(min_length=1, max_length=100)]
    calibration: dict[str, Any]
    source_mode: Literal['synthetic', 'images', 'camera', 'auto']

    @field_validator('calibration')
    @classmethod
    def calibracao_valida(cls, valor):
        from ia.calibration import validate
        return validate(valor)


class AlertaTeste(Modelo):
    device_id: Id


class Confirmacao(Modelo):
    revision: Annotated[str, Field(min_length=1, max_length=100)]
    aplicada_em: Horario


def recusar_constante(valor):
    """json.loads(parse_constant=...): recusa NaN e Infinity em qualquer ponto do JSON."""
    raise ValueError('Número não finito')
