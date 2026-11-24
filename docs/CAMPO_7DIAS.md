# Teste de campo de 7 dias (início 12/11/2026): roteiros

Preparado na noite de 10 para 11/11/2026. Cada bloco só é executado com aprovação do Igor, na ordem:
(c) deploy da API → (d) pacote na Pi e manutenção → (e) dia 0. Os comandos com `sudo`, `gcloud` e as
senhas são digitados pelo Igor. Nada aqui apaga dados: o banco antigo é arquivado (renomeado).

Contexto de campo: sem tomada; dois powerbanks alternados (cada troca é um corte ou um poweroff);
Pi e câmera numa caixa plástica com lona; rede planejada: modem 4G separado.

> **Nota de 24/11/2026 (informada pelos autores):** no campo (14 a 21/11/2026), a Pi usou o **Wi-Fi da casa**
> onde estava instalada, e não o modem 4G. As menções ao modem neste roteiro descrevem o plano, não o que foi
> usado. A queda de conexão de 15/11 (05:12 a ~13:24) foi da internet da operadora desse Wi-Fi.

## O que mudou no código (blocos a e b)

| Item | Onde | Observação |
|---|---|---|
| E-mail de alerta (TC1 §1.5, §3.3.2) | `api/notificacao.py`, `api/servicos.py`, rota `POST /v1/alertas/teste` | SMTP do Gmail com senha de app do Secret Manager; fila de saída no RTDB; registro TC1 em `notificacoes/{d}` |
| Destinatários e alerta de teste | painel: Configuração → "Alertas por e-mail" (só ADM) | `configuracoes/{d}/notificacao_email`; a API não os devolve à Pi |
| Status da notificação | painel: Logs → Alertas | Tipo (Nível/Teste), Notificação, Latência do e-mail, Erro, Aviso de normalização |
| Hora no boot | `raspberry/relogio.py`, `raspberry/main.py` | 1ª captura espera até 90 s pelo acerto; senão `horario_confiavel=false` |
| Queda de tensão | `raspberry/energia.py`, `raspberry/heartbeat.py`, `backend/envio_nuvem.py` | `get_throttled` no heartbeat; eventos `tensao_baixa` e `tensao_normalizada` |
| Fila local | `analysis_store.py`, `backend/envio_nuvem.py` | índice `analyses_fila`; `fila()` uma vez por ciclo |
| Original durável | `raspberry/vision_source.py` | `fsync` do arquivo e da pasta antes e depois do rename |
| Manutenção | `deploy/manutencao_banco.py` | `verificar`, `indice`, `arquivar` (simulação por padrão) |
| Desligamento | `deploy/sudoers/iarah-poweroff` | só `systemctl poweroff`, sem senha |

**Ordem obrigatória: API antes da Pi.** A API recusa campos desconhecidos (`extra='forbid'`): uma Pi
nova falando com a API antiga teria o heartbeat recusado (422) e as análises com `horario_confiavel`
rejeitadas depois de 3 tentativas. A API nova aceita a Pi antiga (campos opcionais).

## Alertas por e-mail: como funciona

- A API cria o alerta pela regra com histerese que já existe (`regras_alerta.avaliar`) e, **no mesmo
  update**, grava a entrada `notificacoes_fila/{d}/alerta-{id}`. O envio acontece logo depois, no mesmo
  pedido da Pi. Se a instância cair entre os dois, o heartbeat seguinte (a cada 60 s) retoma o envio.
  Com `--cpu-throttling` o Cloud Run não processa nada fora de um pedido; por isso o heartbeat é o
  "relógio" dos reenvios.
- Reenvio: 3 tentativas (na hora, +60 s, +5 min). Depois, `falhou` (ou `parcial` se parte dos
  destinatários recebeu). Quem já recebeu não recebe de novo.
- Anti-spam: no máximo 1 e-mail de **alerta** a cada 15 min por dispositivo (`suprimida`). O aviso de
  "nível normalizado" (quando o nível cai abaixo de limite − histerese) e o alerta de teste não contam.
  O teste tem o próprio limite: 1 por minuto.
- Registro TC1 (entidade Notificação), um por destinatário: `notificacoes/{d}/{id}` com `id, id_alerta,
  canal, destinatario, status_envio, data_envio, erro_mensagem` (mais `tipo`, `tentativas`, `latencia_ms`).
  O alerta guarda `notificacao_status` e `notificacao_latencia_ms` (captura → envio). RNF: até 5 min.
- Entrega "pelo menos uma vez": se a gravação do resultado falhar depois do envio, o e-mail pode repetir
  2 min depois. Preferi repetir a perder.
- Segredo: a senha de app chega como variável `SMTP_SENHA` montada do Secret Manager. Não vai para o
  repositório, a imagem ou os logs; os erros gravados são só o tipo e o código SMTP (ex.:
  `SMTPAuthenticationError 535`); o remetente aparece mascarado no log (`ia***@gmail.com`).
- Sem `SMTP_USUARIO`/`SMTP_SENHA`, a API funciona como hoje (`nao_configurada`).

### Custo do Secret Manager (página oficial, conferida em 10/11/2026)

Franquia mensal por conta de faturamento: 6 versões ativas de segredo e 10.000 operações de acesso
(além de 3 notificações de rotação). Uso aqui: 1 segredo com 1 versão; como variável de ambiente, o
valor é lido só quando uma instância inicia (com a Pi mandando heartbeat a cada 60 s, poucas partidas
por dia). Fica dentro da franquia. Acima dela: US$ 0,06 por versão/mês e US$ 0,03 por 10.000 acessos.

Papel mínimo: `roles/secretmanager.secretAccessor` concedido **só no segredo** (não no projeto) à conta
`iarah-api@iarah-c569a.iam.gserviceaccount.com`. Fonte: documentação do Cloud Run (segredos), que
também recomenda fixar a versão (`:1`) em vez de `latest` para variáveis de ambiente.

## (c) Deploy da API (Igor roda)

Pré-requisitos (Igor, no console/navegador):
1. Conta Gmail remetente (sugestão: uma conta só para o IARAH) com verificação em 2 etapas ativa.
   Criar uma **senha de app** (Conta Google → Segurança → Senhas de app). São 16 letras.
2. Ativar a API Secret Manager no projeto `iarah-c569a` (o projeto já está no Blaze; confira o orçamento).
3. Criar o segredo **pelo console** (assim a senha não passa pelo histórico do terminal):
   Secret Manager → Criar secret → nome `iarah-smtp-senha` → valor = a senha de app → criar.
   Fica a versão 1.

Comandos (cada um com a aprovação do Igor; `<commit>` = hash do commit aprovado do bloco a):

```
PROJ=iarah-c569a
SA=iarah-api@$PROJ.iam.gserviceaccount.com

# 1. Acesso só a este segredo
gcloud secrets add-iam-policy-binding iarah-smtp-senha --project $PROJ \
    --member=serviceAccount:$SA --role=roles/secretmanager.secretAccessor

# 2. Imagem
gcloud builds submit --config api/cloudbuild.yaml --substitutions=_TAG=<commit> .

# 3. Revisão nova: as demais configurações (min 0, max 1, concorrência 8, cpu-throttling) são mantidas
gcloud run deploy iarah-api --image us-central1-docker.pkg.dev/$PROJ/iarah/api:<commit> --region us-central1 \
    --update-secrets=SMTP_SENHA=iarah-smtp-senha:1 \
    --update-env-vars=SMTP_USUARIO=<gmail remetente>,VERSAO_API=<commit>,PAINEL_URL=<URL do painel no Streamlit>

# 4. Conferências
gcloud run services describe iarah-api --region us-central1 --format="value(spec.template.metadata.annotations)"
curl -s https://iarah-api-360690149176.us-central1.run.app/health        # versao = <commit>
gcloud logging read 'resource.type="cloud_run_revision" AND textPayload:"Notificação por e-mail"' --limit 3 --freshness 10m
```

Painel (Streamlit Cloud, Igor): Secrets → acrescentar
`IARAH_API_URL = "https://iarah-api-360690149176.us-central1.run.app"` → reiniciar o app.
Depois: Configuração → Alertas por e-mail → salvar os destinatários → "Enviar alerta de teste".
Conferir a caixa de entrada (e o spam) e Logs → Alertas (linha "Teste", latência em segundos).

Se der errado: `gcloud run services update-traffic iarah-api --region us-central1 --to-revisions iarah-api-00001-vd8=100`
volta para a revisão de hoje (sem e-mail), sem apagar nada.

## (d) Pacote na Pi e manutenção (Igor roda)

```
# PC (sem reiniciar nada na Pi)
powershell -ExecutionPolicy Bypass -File .\deploy\windows\enviar_raspberry.ps1 -Destino igornathan@iarah-pi

# Pi
cd ~/monitoramento_enchentes
sudo systemctl stop enchentes-coletor enchentes-firebase enchentes-painel enchentes-api
.venv/bin/python deploy/manutencao_banco.py verificar          # integrity_check dos 4 bancos

# Antes do dia 0 (banco de pi-001 continua): índice no banco atual (~860 MB; leva alguns minutos)
.venv/bin/python deploy/manutencao_banco.py indice              # simulação
.venv/bin/python deploy/manutencao_banco.py indice --executar

# Desligamento sem senha (só systemctl poweroff)
sudo visudo -cf deploy/sudoers/iarah-poweroff
sudo install -m 0440 -o root -g root deploy/sudoers/iarah-poweroff /etc/sudoers.d/iarah-poweroff
sudo visudo -c
sudo -l | grep poweroff                                          # deve listar NOPASSWD: /usr/bin/systemctl poweroff

sudo systemctl start enchentes-api enchentes-coletor enchentes-firebase enchentes-painel
journalctl -u enchentes-coletor -n 5 --no-pager                   # "Ciclo | ..." a cada 120 s
```

Depois de religar, eu faço uma leitura de 30 min (só leitura): agenda de 120 s, CPU do sincronizador
(antes: 22% de um núcleo; consultas de 2,2 s e 1,7 s), heartbeat com `throttled` e `horario_confiavel`.

**Trocar o powerbank:** ver o roteiro do local (seção "No local", item 7).

## Corte de energia sem poweroff

- Os 4 bancos estão em `journal_mode=delete` com `synchronous=2` (FULL), conferido na Pi em 10/11 23:45
  (SQLite 3.46.1, ext4 `rw,noatime`). É o modo mais resistente: uma transação confirmada já está no
  cartão; uma interrompida é desfeita na próxima abertura (arquivo `-journal`). **Proposta: não mudar.**
  WAL não aumenta a resistência; com `synchronous=NORMAL` perderia as últimas transações num corte.
- Fila: análise e medição só saem de `pending` depois da resposta 2xx da API, então um corte no meio
  do envio só causa um reenvio (a API é idempotente pelo id).
- Original JPEG (corrigido em 11/11): antes era gravado com `flush` e sem `fsync`, e dois cortes
  deixaram a última captura com 0 bytes (08/11 00:23:11 e 11/11 06:38:09). Agora `save_original` faz
  `fsync` do arquivo e da pasta antes e depois do rename. O sincronizador continua conferindo o SHA-256.
- Verificação depois de um corte (só leitura): `journalctl --list-boots` (o boot anterior termina sem as
  mensagens de desligamento), `systemctl is-active` dos 4 serviços, a fila no painel e, com os serviços
  parados, `deploy/manutencao_banco.py verificar`.

## (e) Dia 0 (12/11)

### Em casa, antes de sair (Wi-Fi)
1. Bloco (c) feito e alerta de teste recebido.
2. Parar os serviços **antes** de trocar a credencial (o sincronizador em execução regrava
   `runtime/dispositivo-nuvem.json` quando renova o token e poderia devolver a de pi-001):
   ```
   cd ~/monitoramento_enchentes
   sudo systemctl stop enchentes-coletor enchentes-firebase enchentes-painel enchentes-api
   ```
3. Arquivar o banco de pi-001 (rename, nada apagado) e trocar a credencial, guardando a de pi-001:
   ```
   .venv/bin/python deploy/manutencao_banco.py verificar
   .venv/bin/python deploy/manutencao_banco.py arquivar                    # simulação
   .venv/bin/python deploy/manutencao_banco.py arquivar --executar --sha256
   cp -p runtime/dispositivo-nuvem.json runtime/dispositivo-nuvem.pi-001.json
   .venv/bin/python deploy/nuvem/credencial_dispositivo.py pi-campo-01     # senha digitada pelo Igor
   ```
   O arquivamento recusa se houver análise ou original pendente; nesse caso religar, esperar a fila
   zerar no painel e repetir a partir do passo 2.
4. `device_id`, `source_mode` e `sync_mode` (mantendo dono e permissão do arquivo):
   ```
   cp -p raspberry/config.json runtime/config.json.antes-campo
   .venv/bin/python - <<'PY'
   import json
   with open('raspberry/config.json', 'r+', encoding='utf-8') as f:
       c = json.load(f)
       c.update(device_id='pi-campo-01', source_mode='camera', sync_mode='cloud_run')
       f.seek(0); json.dump(c, f, indent=2, ensure_ascii=False); f.write('\n'); f.truncate()
   print({k: c[k] for k in ('device_id', 'source_mode', 'sync_mode', 'interval_seconds', 'critical_level_cm')})
   PY
   sed -i 's/^MONITORAMENTO_DEVICE_ID=.*/MONITORAMENTO_DEVICE_ID=pi-campo-01/' runtime/raspberry.env
   sudo systemctl start enchentes-api enchentes-coletor enchentes-firebase enchentes-painel
   ```
5. Streamlit Cloud: segredo `MONITORAMENTO_DEVICE_ID = "pi-campo-01"` → reiniciar o app. Os dados de
   pi-001 continuam no Firebase como histórico de laboratório.
6. Primeiro contato: a Pi semeia `configuracoes/pi-campo-01` (a cada 5 min consulta). Depois disso, no
   painel: destinatários de pi-campo-01 (são por dispositivo) e um alerta de teste.
7. Conferência de hora: `timedatectl` (`System clock synchronized: yes`); painel → Informações do
   Dispositivo sem o aviso "Relógio ... não sincronizado".
8. Conferência de câmera: `journalctl -u enchentes-coletor -n 20 --no-pager | grep -E "Ciclo|câmera"`
   sem "Falha da câmera"; painel → Home com a imagem da câmera (não uma imagem de teste: com
   `source_mode: camera` a falha da câmera nunca usa imagens de teste); Informações → "Câmera: online".
9. Tensão: Informações → "Alimentação (tensão): Normal" com cada um dos dois powerbanks.

### No local (roteiro curto)
Autonomia: a Pi sozinha gastou ~5,4% por hora (78% → 39% em ~7,3 h, 10–11/11), ~17–18 h por carga. No
campo o **modem 4G fica no mesmo powerbank**: contar **~12 a 14 h por carga** até medirmos, e trocar a
cada **~12 h** (manhã e noite). Pi 4 e modem juntos podem passar do que a porta do powerbank entrega:
um `tensao_baixa` nos Logs ou "Tensão baixa" em Informações do Dispositivo é sinal disso.

1. **Montagem:** câmera fixa para a régua marcada na parede (régua inteira e um pedaço da água à vista);
   caixa fechada com a lona, sem tapar a lente.
2. **Ligar:** primeiro o modem 4G (esperar ~1 min, sinal), depois a Pi. Esperar ~3 min (boot, até 90 s
   pelo acerto de hora, primeira captura).
3. **Painel → Informações do Dispositivo:** "Coletor com comunicação recente"; "Relógio da Raspberry
   sincronizado" (se "não sincronizado": sem internet, conferir o modem); "Alimentação (tensão): Normal";
   "Câmera: online na última captura"; fonte `camera`.
4. **Home:** imagem da câmera com a régua visível. Mexeu na câmera: esperar a próxima captura (2 min).
   Depois de enquadrada, não mexer (mexer exige recalibrar).
5. **Calibração** (Configuração → Calibração da visão computacional), no plano 256 × 256 da IA. Da foto
   da câmera (1280 × 960): Y₂₅₆ = Y_foto × 256/960 e X₂₅₆ = X_foto × 256/1280. No local, anotar duas
   marcas da régua e a distância real entre elas (ex.: 0 e 50 cm), o nível da água lido na régua com a
   hora, e uma foto da régua. Pixels por cm = diferença de Y₂₅₆ entre as marcas ÷ distância em cm;
   Linha de referência Y = Y₂₅₆ de uma marca; Nível conhecido = valor dessa marca em cm; ROI = retângulo
   da régua e da água (0 a 256). Marcar "Confirmo…" e salvar. Pode ser feito à noite no PC com o original
   baixado do painel; a Pi pega a configuração em até 5 min; até lá só há segmentação, sem alerta.
6. **Limiar de alerta:** "Limite crítico (cm)" = nível da régua em que deve sair o alerta, maior que a
   histerese (10 cm). Salvar e esperar "O coletor informou que carregou os valores salvos" (até 5 min).
   Sem calibração confirmada não há medição de nível nem alerta.
7. **Troca de powerbank (~a cada 12 h):** pelo celular (Termius, Tailscale ligado):
   `ssh igornathan@iarah-pi sudo -n systemctl poweroff`; esperar o LED verde da Pi parar de piscar
   (~20 s); passar modem e Pi para o outro powerbank; ligar o modem, ~1 min, ligar a Pi. Os serviços
   voltam sozinhos; conferir no painel o coletor conectado e a tensão normal. Sem o desligamento (corte
   direto) a fila não perde nada; a captura em andamento pode se perder.
8. **Anotar:** hora da primeira captura no local (início do campo para a análise), limite e calibração
   usados, nível lido na régua com a hora, cada troca de powerbank (hora e % se o powerbank mostrar).
