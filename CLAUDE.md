# CLAUDE.md — IARAH (monitoramento de enchentes)

Contexto para o Claude Code neste repositório. Não há segredos aqui: credenciais ficam em `runtime/` (ignorada pelo Git) e nunca vão para código, logs, commits ou chat.

## Projeto

TCC "Sistema de Monitoramento de Enchentes com Visão Computacional e IoT" (UNIP, Ciência da Computação). Igor: painel, Firebase e Raspberry. Nathan: modelo de IA e dataset. Orientador: Prof. Marco Gomes. Idioma: português do Brasil em tudo.

Fase atual (31/10/2026): preparação do teste de campo de 7 dias, conforme o documento "IARAH — Plano de preparação para o teste de campo de 7 dias". Fase 0 (diagnóstico) concluída; Fase 1 (acesso remoto) em andamento.

## Regras

1. Seguir o TC1 (`07_09_CC_2026_1`): U-Net em TensorFlow Lite na Raspberry Pi 4, Firebase (Authentication + Realtime Database) e painel Streamlit.
2. Não alterar a documentação do TCC (TC1, TC2 `07_09_CC_2026_2`, Parte IA) sem pedido do Igor.
3. Registrar toda mudança na IA em `ia/ALTERACOES_2026-10-16.md` (exigência do Nathan).
4. Pedir aprovação do Igor antes de: apagar arquivos, reiniciar serviços, instalar pacotes, mexer em credenciais, habilitar serviço pago, mudar rede ou SSH da Pi.
5. Separar sempre: requisito, declaração dos autores, evidência no código, resultado reproduzido e pendência.
6. Não declarar "atende ao TC1" nem "100% funcional" sem o teste correspondente.

## Caminhos

- Windows (este repositório): `C:\Users\fabia\Documents\Codex\2026-09-29\contexto-atue-como-um-engenheiro-de\outputs\monitoramento_enchentes_publicacao`; remoto `iguor/monitoramento_enchentes_publicacao`.
- Raspberry: `/home/igornathan/monitoramento_enchentes`, usuário `igornathan`. Acesso por chave: `ssh igornathan@iarah-pi` (Tailscale) ou pelo IP local.
- Modelo final do Nathan: `C:\Users\fabia\Downloads\final-keras` (original recebido em 28/10/2026).
- Entregáveis do Nathan no repositório: `ia/modelo_final_keras/` (`config.json`, `metadata.json` e `LEIAME.md` com os SHA-256) e `ia/nathan/` (notebook do modelo final e respostas dele, de 28/10/2026). As duas pastas são guardadas byte a byte (`.gitattributes`) e não vão no pacote da Pi. O dataset ainda não está aqui: virá com um manifesto de SHA-256.
- GitHub CLI: `gh` (instalado em 02/11/2026). Release `modelo-final-2026-10-28` com `model.weights.h5` e o `.tflite` final.

## Ambientes Python (Windows)

- `.venv`: painel e testes. Suítes: `.venv\Scripts\python.exe deploy\verificar.py` (312 testes em 23/11/2026, incluindo os da API pela `.venv-api`; 3 pulados exigem o runtime de IA e o modelo final).
- `.venv-otimizar`: TensorFlow 2.20, Keras 3.15, `ai_edge_litert`. Scripts de IA: `ia\validar_modelo.py`, `ia\converter_keras.py`, `ia\avaliar_modelo_final.py`.
- `.venv-api`: Python 3.13 (mesmo da imagem do Cloud Run; instalado por winget só para o usuário), pacotes de `api/requirements-testes.txt`. Testes: `.venv-api\Scripts\python.exe -m pytest api/tests -q`. API na nuvem: `docs/NUVEM.md`.
- `ia\.venv`: Python 3.12 (histórico).
- O Python do sistema não tem as bibliotecas do projeto.

## Raspberry Pi

- Debian 13 (trixie), aarch64, Python 3.13.5, ambiente `.venv` do projeto.
- Serviços (habilitados no boot): `enchentes-api`, `enchentes-coletor`, `enchentes-firebase`, `enchentes-painel`. Consultar sem reiniciar: `systemctl is-active <serviço>` e `journalctl -u <serviço> -n 30 --no-pager`.
- Câmera: Logitech C270 USB (`046d:0825`), lida pelo Picamera2 via libcamera (`uvcvideo`). Caminho V4L2 estável: `/dev/v4l/by-id/usb-046d_0825_7072A3F0-video-index0`.
- Configuração local: `raspberry/config.json` (hoje `source_mode: auto`, `device_id: pi-001`).
- Campo (decidido em 31/10/2026): `source_mode: camera` e `device_id: pi-campo-01`, trocados no dia 0 também em `runtime/raspberry.env` e no segredo `MONITORAMENTO_DEVICE_ID` do Streamlit Cloud. Os dados de `pi-001` ficam como histórico de laboratório; nada é apagado.
- Envio do pacote: `powershell -ExecutionPolicy Bypass -File .\deploy\windows\enviar_raspberry.ps1 -Destino igornathan@<host>`.
- Benchmark: parar os quatro serviços, rodar `.venv/bin/python ia/benchmark.py --modelo <arquivo> --threads 2 4 1` e religar os serviços.

## Modelos (contratos de entrada diferentes)

- Antigo, em uso: `ia/unet_iarah_model.tflite`, 256×256, entrada imagem/255, SHA-256 `b13da76f…f7fc5067`.
- Final (Nathan, U-Net com codificador ResNet50): `unet_iarah_resnet_final.tflite`, 384×384, entrada de 0 a 255, `preprocess_input` já embutido no modelo; nunca aplicar de novo. SHA-256 `9f70282a…88be4f`.
- Calibração e painel trabalham no plano 256×256. A saída 384 do modelo final é reduzida por média de área das probabilidades antes do argmax (`reduce_probabilities`).
- Contrato de cada modelo em `ia/<modelo>.json` (`sha256`, `input_size`, `input_scale`, `preprocess_embutido`), ao lado do `.tflite`. O `Segmenter` recusa o modelo se o SHA, o contrato ou os tensores não baterem.
- Escolha na Pi: chave `model` do `raspberry/config.json` (ex.: `"../ia/unet_iarah_resnet_final.tflite"`); sem a chave, o modelo antigo. Sem troca automática: se o modelo falhar, a captura é guardada com `<id>.sem_analise.json` ao lado do original e o heartbeat leva `model_error`.

### Onde fica o `.tflite` final

- Versionado no Git em `ia/unet_iarah_resnet_final.tflite` (82 MB, abaixo do limite de 100 MB do GitHub), junto com o contrato `ia/unet_iarah_resnet_final.json`. O repositório é privado (Igor e Nathan).
- Outras cópias: original do Nathan em `C:\Users\fabia\Downloads\final-keras`; na Pi, em `ia/unet_iarah_resnet_final.tflite`. Sempre conferido pelo SHA-256 do `.json`.
- Segunda cópia: anexo do Release `modelo-final-2026-10-28` (repositório privado). Cópia de segurança: pasta privada no Google Drive (a definir). Não tornar o repositório público: o modelo é do Nathan e a licença do dataset ainda não foi conferida.
- Pesos do `.keras` (`model.weights.h5`, 492 MB, SHA-256 `d244be07…a635f2c075`): só no Release, porque passam do limite de 100 MB do Git. Baixar e conferir:
  `gh release download modelo-final-2026-10-28 -p model.weights.h5 -D ia\modelo_final_keras`
  `(Get-FileHash ia\modelo_final_keras\model.weights.h5 -Algorithm SHA256).Hash`. O arquivo está no `.gitignore`. Detalhes em `ia/modelo_final_keras/LEIAME.md`.
- Conferir no Windows: `(Get-FileHash ia\unet_iarah_resnet_final.tflite -Algorithm SHA256).Hash` deve ser igual ao `sha256` do `.json` (comparação sem diferenciar maiúsculas).
- Enviar para a Pi: `enviar_raspberry.ps1 -Destino igornathan@iarah-pi -ComModelo` envia os dois modelos (final e antigo) como `.part`, confere o SHA na Pi com `sha256sum -c` e só então renomeia. O pacote comum (~3 MB) não leva nenhum `.tflite`: só confere na Pi o SHA dos modelos instalados contra os contratos e o `PACOTE.sha256`. O script não reinicia serviços; no fim mostra o reinício controlado dos quatro.
- Testes com os modelos reais (pulados no `.venv`): `.venv-otimizar\Scripts\python.exe -m unittest ia.tests.test_modelo_real -v`.

## Firebase

Projeto `iarah-c569a`, plano Spark (sem faturamento), sem Cloud Storage. Regras do Realtime Database fechadas a acesso direto (`deploy/firebase/database.rules.json`).
