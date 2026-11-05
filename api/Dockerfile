# API do IARAH para o Cloud Run. Contexto de build: a raiz do repositório, filtrada por
# .dockerignore (docker build) e .gcloudignore (gcloud builds submit), as duas com a mesma lista
# de permitidos: só a API e os módulos comuns. Sem segredos, modelos nem dataset.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY api/requirements.txt api/requirements.txt
RUN pip install -r api/requirements.txt

COPY firebase_support.py regras_alerta.py contrato_medicao.py ./
COPY ia/__init__.py ia/calibration.py ia/
COPY api/ api/

RUN useradd --system --uid 10001 --no-create-home app
USER app

# O Cloud Run informa a porta em $PORT. Credencial: conta de serviço anexada (ADC), sem arquivo de chave.
CMD ["sh", "-c", "exec uvicorn api.main:criar_app_padrao --factory --host 0.0.0.0 --port ${PORT:-8080} --workers 1 --no-access-log"]
