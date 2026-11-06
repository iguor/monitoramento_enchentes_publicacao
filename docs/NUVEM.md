# API na nuvem (caminho B: FastAPI no Cloud Run + originais no Cloud Storage)

Segue o TC1 §3.3.2: a Raspberry envia por REST a um backend FastAPI em Docker no Cloud Run,
que grava no Firebase (RTDB e Storage) e avalia as regras de alerta. O painel continua lendo o RTDB.

Estado (05/11/2026): **B1 concluída; B3 com a API publicada** em
`https://iarah-api-360690149176.us-central1.run.app` (imagem `api:67f1ff5`, mínimo 0 / máximo 1 instância).
Conferido sem token (`/health` 200, `/v1/*` 401); falta o teste de fumaça com token de dispositivo. Fases seguintes: B3 deploy de teste, B4 troca na Pi, B5 falhas, B6 limpeza.

## Código

| Arquivo | Papel |
|---|---|
| `api/main.py` | rotas FastAPI; ordem: token -> tipo -> tamanho -> leitura limitada -> validação |
| `api/modelos.py` | contratos Pydantic (`extra='forbid'`) |
| `api/servicos.py` | o que vai para cada nó; só biblioteca padrão |
| `api/repositorio.py` | interface do RTDB e do bucket (`FirebaseRepositorio`; falsos nos testes) |
| `api/autenticacao.py` | ID token do Firebase Auth e claim `dispositivo` |
| `api/notificacao.py` | interface de notificação; hoje `NotificadorNulo` (`nao_configurada`) |
| `regras_alerta.py`, `contrato_medicao.py` | regra de alerta e conferência do nível, usadas pela Pi e pela API |
| `backend/carga_nuvem.py` | corpo dos envios da Pi (usado na B4; já coberto pelo teste de contrato) |

## Rotas

Todas as `/v1/*` exigem `Authorization: Bearer <ID token>` de um usuário com a custom claim
`{"dispositivo": "<device_id>"}`. O `device_id` vem do token; corpo com outro → 403.

| Rota | Corpo (limite) | Respostas |
|---|---|---|
| `GET /health` | — | 200 `{status, versao}` (sem token, sem RTDB) |
| `POST /v1/analises` | JSON ≤ 128 KB: `metadados`, `previa`, `galeria` (só câmera), `original_sha256` | 201 · 200 duplicada · 409 · 422 · 413 · 415 · 401 · 403 · 503 |
| `PUT /v1/analises/{id}/original` | `image/jpeg` ≤ 1 MB, SHA-256 igual ao declarado | 201 · 200 já existia · 404 · 422 · 415 · 413 · 503 |
| `POST /v1/medicoes` | JSON ≤ 16 KB (nível conferido pela calibração) | 201 · 200 duplicada · 409 · 422 · 503 (configuração não semeada) |
| `POST /v1/heartbeat` | JSON ≤ 4 KB | 204 |
| `POST /v1/eventos` | até 50 eventos, ≤ 64 KB | 200 `{aceitos}` |
| `GET /v1/configuracao` | `If-None-Match: "<revision>"` | 200 + `ETag` · 304 · 404 |
| `PUT /v1/configuracao/inicial` | configuração local | 201 · 409 (já existe) |
| `POST /v1/configuracao/confirmacao` | `{revision, aplicada_em}` | 204 · 404 |

Erros: `{"erro": "..."}`, sem ecoar o conteúdo recebido. Falha do Firebase → 503 "Armazenamento indisponível".

## Gravações no RTDB e no bucket

- Nós existentes no **mesmo formato** do sincronizador direto (`backend/firebase_sync.py`), conferido
  pelo teste de contrato `api/tests/test_contrato.py`. Acréscimos: `recebido_em_ms`, `sha256_envio`,
  `original_sha256` e `imagem_url` (`gs://<bucket>/originais/...`, bucket privado) em `analises` e
  `medicoes`; `timestamp_ms` em `alertas` (também no sincronizador direto; índice por período).
- `images_location` não muda (`rtdb_preview` nas análises, `local_api` nas medições). O painel lê o
  original pela `imagem_url` só no botão "Ver imagem original" (só `originais/<device>/` do bucket configurado); `firebase_storage`
  continua indicando os PNGs antigos do sincronizador direto (`analises/{d}/{id}*.png`).

## Painel (B1)

- Logs: Alertas, Acessos ao painel e Eventos do sistema, no período da tela, CSV por aba
  (`painel/ui/logs.py`). Índices `alertas/$device` e `eventos/$device` por `timestamp_ms`
  (`deploy/firebase_database.py --apply-indexes`; sem a opção, só confere).
- Exportação do Dashboard: id, qualidade, `recebido_em` e `latencia_s`.
- Login recusa contas com a claim `dispositivo`.
- Com o segredo `FIREBASE_STORAGE_BUCKET` preenchido no Streamlit Cloud, a Home ganha o botão "Ver imagem
  original" (download sob demanda, cache por id: até 8 imagens/8 MB). A atualização de 10 s e a Galeria
  continuam só com prévias e miniaturas do RTDB.
- Índices `alertas` e `eventos` publicados em 05/11/2026.
- Nós novos: `eventos/{d}/{id}` e `estado_alerta/{d}` (`ativo`, `timestamp_ms`, `medicao_id`, `disparou`).
- Análise: prévia → galeria → `resumo` (transação de ~771 B no servidor) → limpeza das prévias →
  `analises/{d}/{id}` por último (marca a conclusão; uma queda no meio é refeita no reenvio).
- Medição: a API é a **fonte única de `alertas/`** no modo `cloud_run`. Mesma regra com histerese da Pi
  (`regras_alerta.py`), histerese lida de `configuracoes/{d}`; medição mais antiga que o estado não
  mexe no alerta (evento `medicao_fora_de_ordem`); decisão diferente da Pi → evento `alerta_divergente`.
- Original: `originais/{d}/{AAAA-MM-DD UTC}/{id}.jpg`, criado com `if_generation_match=0` (nunca sobrescreve).

## Na Pi (B4, a implementar)

- `sync_mode` em `raspberry/config.json`: `"firebase_direto"` (padrão, igual a hoje) ou `"cloud_run"`.
  Sem troca automática. O coletor e a API local não mudam: a agenda de 120 s não depende do envio.
- Credencial do dispositivo em `runtime/dispositivo-nuvem.json`, permissão 600 (o serviço recusa se não for).
- Reenvio: espera crescente (15 s até 10 min) em rede, timeout, 5xx e 429, sem descartar.
  **401 e 403 pausam a fila inteira** (nada é descartado), geram o evento
  `envio_bloqueado_autenticacao` e aparecem no heartbeat (`fila_nuvem`); a fila retoma depois de
  renovar o token com sucesso (evento `envio_retomado`). Só **400, 409, 413, 415 e 422** rejeitam o
  item, depois de 3 tentativas (evento `envio_rejeitado`). Timeouts: conexão 10 s, leitura 40 s.
- Heartbeat a cada 60 s; configuração a cada 5 min com `If-None-Match` (sem transação).

## Pacote da Pi

`deploy/package_raspberry.py` monta o pacote a partir de um commit (`git ls-tree` + `git cat-file`):
só arquivos versionados, byte a byte como no Git (LF), sem `raspberry/config.json`, sem `api/`.
Na raiz do pacote: `PACOTE.json` (commit) e `PACOTE.sha256` (`sha256sum -c PACOTE.sha256` na Pi).
Mudanças não commitadas não entram (o script avisa).

## Ambiente de testes no PC

```
.venv-api\Scripts\python.exe -m pytest api/tests -q      # também roda em deploy\verificar.py
```
`.venv-api`: Python 3.13 (mesmo da imagem), pacotes de `api/requirements-testes.txt`.

## Roteiro da B3 (só com aprovação do Igor)

### O que o Igor faz no console

1. Vincular o projeto `iarah-c569a` à conta de faturamento de teste (o Firebase passa ao Blaze).
2. Conferir o orçamento: R$ 50/mês, avisos em 10/50/100%, créditos de promoção desmarcados.
3. Ativar as APIs Cloud Run, Cloud Build e Artifact Registry.
4. Criar o bucket padrão do Firebase Storage em `us-central1` (console do Firebase) e informar o nome.
5. Criar no Firebase Auth os usuários de dispositivo `pi-teste-nuvem`, `pi-001` e `pi-campo-01`
   (as claims são aplicadas por script, com aprovação, porque mexem em credencial).
   Script: `deploy/nuvem/claims_dispositivo.py` (só confere; `--aplicar` grava; `--testar <id>` pede a
   senha e confere a claim no token). Feito em 05/11/2026: itens 1 a 5 e os índices do RTDB.
6. Publicar as regras de Storage (`originais/**` fechado a clientes) e os índices novos do RTDB quando pedido.

Antes do vínculo: `storage_bucket` vazio na `runtime/firebase-config.json` da Pi e do Windows
(conferido em 05/11/2026), senão o modo direto passaria a enviar PNGs ao Storage.

### Comandos (rodados só com aprovação)

```
PROJ=iarah-c569a
SA=iarah-api@$PROJ.iam.gserviceaccount.com
BUCKET=<nome mostrado no console, ex.: iarah-c569a.firebasestorage.app>

gcloud config set project $PROJ
gcloud iam service-accounts create iarah-api --display-name="IARAH API (Cloud Run)"
gcloud projects add-iam-policy-binding $PROJ --member=serviceAccount:$SA --role=roles/firebasedatabase.admin
gcloud storage buckets add-iam-policy-binding gs://$BUCKET --member=serviceAccount:$SA --role=roles/storage.objectCreator
gcloud storage buckets add-iam-policy-binding gs://$BUCKET --member=serviceAccount:$SA --role=roles/storage.objectViewer   # só se o if_generation_match exigir leitura (conferir no teste de fumaça)
gcloud artifacts repositories create iarah --repository-format=docker --location=us-central1
gcloud artifacts repositories set-cleanup-policies iarah --location=us-central1 \
    --policy=deploy/nuvem/limpeza-artifact-registry.json --no-dry-run

# Antes do PRIMEIRO build: conferir o que seria enviado (deve ser só api/ e os módulos comuns).
gcloud meta list-files-for-upload

gcloud builds submit --config api/cloudbuild.yaml --substitutions=_TAG=<commit> .

# Logo depois do primeiro build (o bucket do Cloud Build é criado por ele, multirregional US, fora da
# franquia regional): apagar fontes enviadas com mais de 7 dias.
gcloud storage buckets update gs://${PROJ}_cloudbuild --lifecycle-file=deploy/nuvem/ciclo-cloudbuild-7dias.json

gcloud run deploy iarah-api --image us-central1-docker.pkg.dev/$PROJ/iarah/api:<commit> \
    --region us-central1 --service-account $SA --min-instances 0 --max-instances 1 \
    --cpu 1 --memory 512Mi --cpu-throttling --concurrency 8 --timeout 60 --allow-unauthenticated \
    --set-env-vars FIREBASE_PROJECT_ID=$PROJ,FIREBASE_DATABASE_URL=<url do RTDB>,FIREBASE_STORAGE_BUCKET=$BUCKET,VERSAO_API=<commit>

# Conferir depois de cada deploy: mínimo 0 e máximo 1 instância.
gcloud run services describe iarah-api --region us-central1 --format="value(spec.template.metadata.annotations)"
```

- `--allow-unauthenticated`: quem autentica é o Firebase (ID token), não o IAM; `--max-instances 1`
  limita o custo de abuso. `--cpu-throttling` = cobrança por requisição.
- No RTDB não há papel menor por caminho: `firebasedatabase.admin` é o mínimo para o Admin SDK gravar.
- Sem arquivo de chave no contêiner: credencial pela conta de serviço anexada (ADC).
