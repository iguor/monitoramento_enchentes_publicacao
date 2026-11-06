# Revisão da IA — alterações de 16/10/2026

Revisão feita com apoio de IA (Claude), a pedido dos autores. Nenhum arquivo de treino, dataset,
notebook, modelo (`unet_iarah_model.tflite`) ou resultado do Nathan foi alterado ou apagado.

## Arquivos novos
| Arquivo | Para que serve |
|---|---|
| `ia/validar_modelo.py` | Reconstrói a divisão treino/validação (seed 42), mede o IoU do modelo TFLite e das condições simuladas; opção `--varredura`. Gera `RESULTADOS_TESTES/divisao_treino_validacao.csv` e `validacao_reproduzida.csv`. |
| `ia/converter_mascaras.py` | Script de conversão RGB (CVAT) para índices 0 a 3 que faltava no repositório. Confere as 113 máscaras e interrompe se achar cor desconhecida. |
| `ia/Masks_RGB_TCC/` | Máscaras coloridas na convenção do TCC (Fundo preto, Vegetação verde, Margem marrom, Água azul), geradas a partir das originais. |
| `ia/benchmark.py` | Mede o tempo de inferência por número de threads na Raspberry. Executado na Pi em 18/10/2026; resultados em `ia/RESULTADOS_TESTES/benchmark_raspberry.json`. |
| `ia/otimizar_modelo.py` | Gera variantes do mesmo modelo (fp16 para fp32, int8 dinâmico, int8 estático calibrado com imagens de treino) e compara tamanho, tempo, IoU na validação e concordância de pixels com o original. Saída em `runtime/modelos_otimizados/` e `RESULTADOS_TESTES/comparacao_formatos.csv`. Mesma arquitetura e mesmos pesos; nada é retreinado. Ainda não executado. |
| `ia/converter_keras.py` (novo) | Abre o modelo Keras original do Nathan e gera TFLite fp32, fp16, int8 dinâmico e int8 estático (calibrado com imagens de treino); mede o IoU do Keras e de cada variante na mesma validação | Separar o efeito da conversão para TFLite e testar a quantização int8 direto da fonte. Ainda não executado. |
| `ia/requirements-otimizacao.txt` | Dependências do ambiente separado `.venv-otimizar`, usado só nessa etapa. |
| `ia/tests/test_runtime_options.py` | 3 testes: padrão de 2 threads, validação de `IARAH_THREADS` e `IARAH_MODEL`. |
| `ia/ALTERACOES_2026-10-16.md` | Este relatório. |

## Arquivos alterados
| Arquivo | Mudança | Motivo |
|---|---|---|
| `segmentation_media.py` | Cor do Fundo de (35, 45, 65) para preto (0, 0, 0). `layers()` continua reconhecendo a cor antiga. | O TCC (3.2.2) descreve Fundo preto, Vegetação verde, Margem marrom e Água azul. Análises já gravadas no Firebase continuam lidas corretamente. |
| `ia/inference.py` | `num_threads` agora pode ser definido por `IARAH_THREADS` (1 a 16); o padrão continua 2. Nova variável `IARAH_MODEL` para testar outra variante do modelo sem substituir o arquivo entregue. | Benchmark na Raspberry Pi 4 (18/10/2026, duas rodadas em ordens opostas): 2 threads é o melhor (6,9 a 7,4 s); 1 thread 8,8 a 9,2 s; 4 threads 8,7 a 9,7 s. Sem throttling (`get_throttled=0x0`). |
| `deploy/package_raspberry.py` | O pacote da Raspberry passou a excluir `ia/Imagens`, `ia/Masks_Convert`, `ia/Masks_RGB` e `ia/Masks_RGB_TCC`. | O dataset soma centenas de MB e só é usado no Windows; o pacote enviado à Pi continua com código, modelo e `ia/benchmark.py`. |
| `deploy/tests/test_raspberry_setup.py` | Teste do pacote cobre a exclusão do dataset e a inclusão de `ia/benchmark.py`. | Protege a regra acima. |

Suíte completa (`deploy/verificar.py`) em 18/10/2026: 71 testes, todos aprovados.

## Conferências feitas (somente leitura)
- 113 imagens, 113 máscaras RGB e 113 máscaras de índice, pareadas por nome sem exceção.
- Mapeamento das cores da exportação do CVAT, confirmado pixel a pixel: preto e verde (0,128,0) para Fundo; azul-marinho (0,0,128) para Vegetação; verde-oliva (128,128,0) para Margem; vermelho escuro (128,0,0) para Água.
- Distribuição de pixels: Água 48,7%, Fundo 29,6%, Margem 15,0%, Vegetação 6,6%. Vegetação aparece em 52 das 113 imagens.
- Divisão do notebook reconstruída: 96 treino e 17 validação (igual ao `train_test_split` do scikit-learn).
- Baseline com o modelo TFLite sobre essa validação (média por imagem): Água 0,6819, Margem 0,2831, Vegetação 0,0321, Fundo 0,6072. O TCC informa 0,6987, 0,3153, 0,0382 e 0,5949.

## Pontos abertos (não alterados)
- Experimento 7 (chuva, noite, noite + chuva) e a métrica Não-água dos experimentos 5 e 6 não estão no repositório; a simulação do notebook (`_add_rain`) não reproduz os números do TCC. Aguardam o código do Nathan.
- A validação de 17 imagens também escolhe o melhor checkpoint (EarlyStopping e ModelCheckpoint em `val_loss`); não há conjunto de teste separado.
- Tempo de inferência na Pi medido em 18/10/2026: melhor caso 2 threads, 6,9 a 7,4 s, contra a meta de 200 ms; RAM de pico 577 MB. Exige modelo menor (retreino) ou quantização.
- `estimate()` assume uma vista vertical (parede ou régua) para converter a borda da água em centímetros.
- Notebook: `.numpy()` dentro de `Dataset.map` (chuva), brilho aplicado antes da normalização e nomes de checkpoint diferentes, descritos em `ANALISE_E_AMBIENTE.md`.

## Resultados dos testes de 24/10/2026

- **Keras x TFLite entregue (17 imagens de validação):** o Keras reproduz o baseline do TCC (Água 0,7009; Margem 0,3166; Vegetação 0,0356; Fundo 0,5967, contra 0,6987/0,3153/0,0382/0,5949 no TCC). O `.tflite` entregue dá Água 0,6819 e Margem 0,2831, com 87,25% de concordância pixel a pixel com o Keras. Uma conversão nova do mesmo Keras para fp16 (`runtime/modelos_otimizados/keras_fp16.tflite`, 62,1 MB, mesmo tempo) dá 99,99% de concordância. Ou seja: o `.tflite` entregue não corresponde ao Keras entregue. **Pergunta ao Nathan:** de qual checkpoint e com qual conversão saiu o `.tflite`?
- **Experimento 7 reproduzido com o `.tflite` entregue (5 sementes):** a tendência do TCC se mantém (chuva −4 pt na Água; noite −26 pt; noite+chuva −27 pt; Margem cai a ~0,03 à noite). Diferenças absolutas de até 0,06 em relação ao TCC, que usou o Keras e uma semente desconhecida. Saída em `ia/RESULTADOS_TESTES/validacao_experimento7.csv`.
- **Quantização int8:** IoU da Água cai 0,0085 (estático) ou sobe 0,0026 (dinâmico); concordância 96,05% e 99,10%. No PC (x86) o int8 ficou mais lento (estático 6,0 a 6,9 s; dinâmico 14,4 s contra 0,69 s do fp16). As variantes "float de reserva" e "só inteiro" saíram idênticas, então o modo só-inteiro não foi aplicado. Falta medir na Pi.
- **`deploy/raspberry_setup.py`:** a mensagem final agora mostra o painel pelo IP da Pi (`hostname -I`), além do nome, porque o Windows nem sempre resolve `raspberrypi4`.

## Resultados dos testes de 25/10/2026

- **Experimento 7 com o fp16 convertido do Keras:** reproduz o TCC (Água: baseline 0,7009; chuva 0,6581 ± 0,0118; noite 0,3799; noite+chuva 0,3631, contra 0,6987/0,6322/0,3840/0,3621 no TCC). Isso confirma que as métricas do TCC são do Keras, e não do `.tflite` entregue. `validacao_experimento7.csv` agora guarda esta rodada.
- **int8 estático na Pi:** melhor caso 4 threads, 2,93 s (2 threads: 3,56 s; 1 thread: 5,02 s), RAM de pico 228 MB, sem throttling. Detalhes em `ia/RESULTADOS_TESTES/benchmark_raspberry_int8.json`. O TC1 já prevê quantização INT8 como otimização possível.
- **Suítes:** 67 de 69 testes passaram com `.venv`. As duas falhas do painel são só falta do `firebase-admin` nesse ambiente.

## Modelo final do Nathan (recebido em 28/10/2026)

- **Arquivos:** `unet_iarah_resnet_final.keras` (salvo em 25/10/2026, Keras 3.13.2) e `unet_iarah_resnet_final.tflite` (81.878.260 bytes, fp16, SHA-256 9f70282a…88be4f).
- **O que mudou em relação ao modelo antigo:** U-Net com codificador ResNet50 (blocos 3-4-6-3, BatchNormalization, conexões de atalho do conv1 ao conv4) em vez da U-Net original; entrada 384 x 384 em vez de 256 x 256; camada `preprocess_input` da ResNet50 (RGB→BGR e subtração da média do ImageNet) dentro do próprio modelo e do `.tflite`; perda própria `combinacao_loss`; Adam com lr final de 1,6e-5. São cerca de 41 milhões de parâmetros, contra 31 milhões.
- **Consequência:** `inference.py`, `validar_modelo.py`, `converter_keras.py`, `otimizar_modelo.py`, a calibração (plano 256 x 256) e os testes da IA supõem 256 x 256 com imagem / 255, então o pipeline atual recusa este modelo. Todos os números de IoU, do Experimento 7, do int8 e de tempo na Pi são do modelo antigo.
- **`ia/avaliar_modelo_final.py` (novo):** avalia o `.tflite` final sem alterar o pipeline, em qualquer tamanho de entrada. Testa as duas escalas de entrada possíveis (0 a 1 e 0 a 255), compara com o Keras (`--keras`) e repete o Experimento 7 (`--exp7`).

### Resultados do modelo final (28/10/2026, 17 imagens da divisão antiga, Keras = TFLite em 99,96%)

- **Escala da entrada:** 0 a 255 (Água 0,8261). Com imagem / 255 o modelo não reconhece a água (Água 0,0000). A inferência precisará multiplicar por 255 antes de entrar no modelo; confirmar com o Nathan.
- **Baseline (IoU por imagem):** Água 0,8261; Margem 0,4934; Vegetação 0,1337; Fundo 0,7100, contra 0,6987/0,3153/0,0382/0,5949 do modelo antigo. Pode estar otimista se as 17 imagens entraram no treino do modelo final.
- **Experimento 7, Água (5 sementes):** chuva 0,6302 (−23,7% sobre o baseline; antigo −9,5%); noite 0,4611 (−44,2%; antigo −45,0%); noite+chuva 0,2472 (−70,1%; antigo −48,2%). Fundo e Margem melhoram em todas as condições, mas o ganho de Água se perde com chuva e é pior que o antigo em noite+chuva (0,2472 contra 0,3621).
- **Tempo no PC:** 761 ms com 2 threads, parecido com o modelo antigo. Na Pi ainda não foi medido.
- **Suítes:** 74 de 74 testes passaram com `.venv` (`deploy\verificar.py`).

### Benchmark do modelo final na Pi (28/10/2026)

- 2 threads: 4,89 s (melhor); 4 threads: 6,21 s; 1 thread: 6,76 s. RAM de pico 632 MB; sem throttling (`0x0`); temperatura de 34,0 a 32,6 °C. Detalhes em `ia/RESULTADOS_TESTES/benchmark_raspberry_final.json`.
- Mais rápido que o modelo antigo em fp16 (6,9 s), apesar da entrada 384 x 384, mas ainda cerca de 24 vezes acima do RNF01 (200 ms). Só uma rodada.
- **Fluxo Pi → Firebase → painel na nuvem conferido:** o painel publicado mostrou "Firebase acessível", coletor com comunicação recente (último contato 28/10/2026 20:33:16), câmera online, 0 registros pendentes e análises a cada 2 min com o modelo antigo (SHA b13da76f…, 6,6 a 7,8 s por inferência, sem calibração).

## Fase 3 do teste de campo: câmera USB e imagem original (02/11/2026)

- **`ia/inference.py`:** nova função `quality()`, que mede na resolução cheia, antes da miniatura, o brilho médio, a % de pixels saturados (luminância ≥ 250) e a variância do laplaciano. `analyze()` passa a devolver `resolution` e `quality`. Limites provisórios, só registrados, sem bloquear a análise: brilho < 40 ("escura") ou > 220 ("clara demais"); saturados > 5%; laplaciano < 50 ("desfocada ou sem textura"). Quando algum é atingido, `imagem_inadequada` fica verdadeiro e `motivo` diz qual. Os limites definitivos virão das capturas reais. **O modelo, o pré-processamento (256 x 256, imagem / 255) e a estimativa não mudaram.**
- **Entrada da inferência na câmera:** antes era um PNG gerado pelo Picamera2; agora é o JPEG de qualidade 95 (4:4:4) gravado como original. A rede recebe os mesmos bytes guardados em `runtime/originais/AAAA-MM-DD/<id>.jpg`, então cada análise pode ser refeita a partir do original. Como a C270 já entrega MJPEG, o PNG não preservava nada além do quadro já comprimido, e ocupava cerca de 5 vezes mais. O modelo foi treinado com PNG e JPG.
- **Testes:** `ia/tests/test_quality.py` (novo); `ia/tests/test_port.py` foi ajustado à nova API de captura (câmera escolhida pelo `Model`, `capture_image`, original gravado).
- **Suítes:** 85 de 85 testes passaram com `.venv` (`deploy\verificar.py`). Ainda não foi testado na Pi.
- **Estabilização do quadro (`raspberry/vision_source.py`, 02/11/2026):** na Pi, o 1º quadro que a C270 entrega após abrir a câmera sai antes do ajuste de exposição e balanço de branco (mais escuro e esverdeado) e podia ficar retido no buffer. Assim, a IA recebia a mesma cena com brilho de ~108 ou ~131, alternando. Agora, depois da espera de 2 s, a captura lê quadros seguidos, descarta pelo menos 2 e guarda o primeiro com variação de brilho de até 3% em relação ao anterior (no máximo 10 leituras; se não estabilizar, grava assim mesmo e registra `stabilized: false`). Metadados novos: `frames_discarded`, `stabilized`, `frame_brightness`. Ensaio na Pi com 50 capturas: brilho de 133,4 a 139,1, todas estabilizadas com 2 descartes, captura de ~217 ms. Suítes: 88 de 88.

## Fase 4: integração do modelo final do Nathan (02/11/2026)

- **Contrato por modelo:** `ia/unet_iarah_model.json` (256, entrada 0-1, sem preprocess embutido, SHA b13da76f…f7fc5067) e `ia/unet_iarah_resnet_final.json` (384, entrada 0-255, `preprocess_input` embutido, SHA 9f70282a…88be4f). O `Segmenter` lê o `.json` ao lado do `.tflite`, confere o SHA-256 **antes** de carregar o interpretador e confere os tensores reais contra o contrato; recusa o modelo se algo não bater. `otimizar_modelo.py` declara o contrato das variantes de teste explicitamente (parâmetro `contract`).
- **Entrada:** `resize_pixels(image, n)` é o mesmo bilinear de centro de pixel de antes, para qualquer tamanho. Modelo antigo: `resize_input` (÷255), **bit a bit igual** ao pipeline anterior. Modelo final: pixels de 0 a 255 sem divisão, sem troca RGB→BGR e sem subtração de média (o `preprocess_input` já está no modelo).
- **Saída 384 → 256:** média de área das probabilidades e depois argmax (`reduce_probabilities`). Cada pixel 256 cobre 1,5 x 1,5 pixels 384; a média ponderada conserva a fração de cada classe e evita o serrilhado do vizinho mais próximo sobre rótulos. `estimate()`, calibração, ROI, preview, máscara e sobreposição continuam no plano 256. Para o modelo antigo (256) as probabilidades passam sem alteração.
- **Metadados:** cada análise passa a registrar `model_name` e `model_input_size`, além do `model_sha256`.
- **Resultados (17 imagens da divisão antiga, IoU por imagem com nanmean, `.venv-otimizar`):**
  - modelo final, plano 384: Água 0,8261; Margem 0,4934; Vegetação 0,1337; Fundo 0,7100 (igual à avaliação de 28/10);
  - modelo final, plano 256 (média de área): Água 0,8251; Margem 0,4935; Vegetação 0,1340; Fundo 0,7103;
  - modelo antigo pelo pipeline novo: probabilidades idênticas às do pipeline anterior nas 17 imagens; Água 0,6819 (igual a `validacao_reproduzida.csv`).
  - Ressalva mantida: se o modelo final foi treinado com parte destas 17 imagens, o IoU está otimista.
- **Testes:** `ia/tests/test_model_contract.py` (interpretador simulado, roda no `.venv`) e `ia/tests/test_modelo_real.py` (modelos reais, só no `.venv-otimizar`; no `.venv` aparece como pulado). Suítes: 102 testes no `.venv`, 100 executados e 2 pulados; 12 de 12 no `.venv-otimizar`.
- **Na Pi (02/11/2026, 21:20 a 21:41 UTC):** `config.json` com `"capture_size": [1280, 960]` e `"model": "../ia/unet_iarah_resnet_final.tflite"` (cópia anterior em `raspberry/config.json.antes-fase4-20261102`). Modelo enviado com `-ComModelo` e SHA conferido na Pi. 30 ciclos do coletor à mão (`--source camera --interval 30`), todos com o modelo final (9f70282a…), 1280 x 960 e quadro estabilizado:
  - captura 329 ms (mediana; máx. 405); inferência 6,16 s (mediana; máx. 7,70); gravação do original 29 ms (máx. 42);
  - da captura até a análise no banco 9,7 s (máx. 11,8); do banco até o envio ao Firebase 8,4 s (máx. 18,8; amostragem de 2 s);
  - RAM do coletor: VmHWM 698 MB; original 1280 x 960: 209 KB em média (~1,05 GB em 7 dias x 720 capturas);
  - temperatura 38,5 °C no início e 40,4 °C no fim (máx. 44,8); `get_throttled` 0x0 no início e no fim;
  - 30 de 30 análises enviadas, nenhuma pendente; o Firebase registra `model_name` e `model_sha256` 9f70282ac01183f0 e o dispositivo com `model_error` vazio.
  - A inferência continua cerca de 30 vezes acima do RNF01 (200 ms).

## Reorganização dos entregáveis do Nathan (02/11/2026)

- **`ia/modelo_final_keras/`:** `config.json` e `metadata.json` do `unet_iarah_resnet_final.keras` (Keras 3.13.2, salvo em 25/10/2026), copiados byte a byte de `Downloads\final-keras`, e um `LEIAME.md` com origem, data e SHA-256 de cada arquivo. Os pesos (`model.weights.h5`, 492.128.828 bytes, SHA-256 d244be07…a635f2c075) não cabem no Git (limite de 100 MB) e ficam no Release `modelo-final-2026-10-28`, com o `.tflite` final como segunda cópia.
- **`ia/nathan/`:** `notebook_modelo_final_2026-10-28.txt` (código de treino do modelo final) e `respostas_nathan_2026-10-28.txt`, copiados byte a byte de `OneDrive\Documentos\Igor` (SHA-256 6f7f04b4… e 79046a8e…).
- **Proteção dos bytes:** `.gitattributes` com `-text` nas duas pastas, porque o `core.autocrlf` do Windows mudaria os fins de linha e os SHA-256 documentados deixariam de valer. `model.weights.h5` no `.gitignore`. As duas pastas não entram no pacote da Pi (`package_raspberry.py`).
- **O que as respostas do Nathan mudam na leitura dos resultados (nada foi alterado no código):**
  - o modelo final foi treinado com as 320 imagens, numa divisão nova de 272/48 (`random_state=42`); parte das 17 imagens antigas entrou no treino, então o IoU 0,8261 medido nelas é otimista;
  - o IoU do Nathan (Água 0,8382) usa `dataset.take(20)` (lotes de 4) com flip e brilho aleatórios também na validação; para uma avaliação determinística falta o `lista_validacao_final.csv` com as 48 imagens de validação.
- O dataset não foi incluído: virá do Nathan com um manifesto de SHA-256.

## Galeria do painel (02/11/2026)

- **Sincronizador (`backend/firebase_sync.py`):** além das 4 prévias, cada análise da câmera (`acquisition == 'camera'`) grava `galeria/{device}/{id}` com `set()` direto (sem transação no nó): miniatura JPEG de 320 px (320 x 240 no 4:3; qualidade 70, reduzida de 5 em 5 até 50 se passar de 20 KB em base64), `timestamp_ms`, `acquisition`, `source_name`, `water_fraction`, `model_name`, `model_sha256` (16 caracteres), `imagem_inadequada` e `motivo`. Grava também `galeria_tempos/{device}/{id} = timestamp_ms`, um índice leve para contar o período sem baixar miniaturas. Imagens de teste não entram. Análises enviadas antes desta versão não têm miniatura.
- **Regras (`deploy/firebase/database.rules.json`):** `.indexOn ["timestamp_ms"]` em `galeria/$device` e `.indexOn [".value"]` em `galeria_tempos/$device`. Publicação no console do Firebase pelo Igor.
- **Painel:** página "Galeria" (ADM e visitante) com data, intervalo de horas (Brasília), total no período, 24 miniaturas por página (`orderByChild('timestamp_ms')`, `startAt`/`endAt` e `limitToLast(25)`; paginação por cursor) e detalhes da captura. A página não fica na atualização automática de 10 s e guarda na sessão a página já baixada. "Informações do Dispositivo" mostra falhas e último erro da câmera, modelo em uso e `model_error`; a Home mostra "Modelo: <arquivo> · <SHA de 16 caracteres>".
- **Medição (54 análises reais da câmera em 1280 x 960 guardadas na Pi, mesma função do sincronizador):** miniatura 15.493 bytes em base64 em média (máx. 15.900), todas na qualidade 70; registro da galeria 15.823 bytes; índice 50 bytes. Em 1280 x 720 (33 análises): 11.068 bytes.
  - **Armazenamento em 7 dias (5.040 capturas):** 5.040 x 15.873 B ≈ 80 MB, cerca de 8% de 1 GB. Sem limpeza, só a galeria chegaria a 1 GB em cerca de 87 dias (720 capturas por dia): é preciso uma retenção antes disso.
  - **Download por página:** até 25 registros x 15,8 KB ≈ 396 KB, mais a contagem do dia (até 720 x 50 B ≈ 36 KB) na primeira consulta do filtro: cerca de 0,43 MB. Com 10 GB por mês, cerca de 23 mil páginas por mês. Abrir "Detalhes" não baixa nada de novo.
- **Risco anterior, não alterado:** Home, Dashboard e Logs leem `analises/{device}` com `limitToLast(1000)` a cada 10 s. Os registros têm hoje 617 bytes em média (996 nos 30 mais recentes, com os metadados de captura), ou seja, 0,6 a 1 MB por atualização: cerca de 360 MB por hora com uma aba aberta, o que esgotaria os 10 GB do mês em cerca de 28 horas. Precisa ser revisto antes do teste de campo de 7 dias.
- **Testes:** `backend/tests/test_gallery_sync.py` (miniatura, só câmera, gravação da chave e do índice) e `painel/tests/test_gallery.py` (paginação com RTDB simulado, horário de Brasília, AppTest da Galeria para ADM e visitante, detalhes sem novo download, Informações do Dispositivo e modelo na Home). Contagem de páginas do menu atualizada em 4 testes (ADM 8, visitante 5). Suítes: 115 testes, 113 executados e 2 pulados.

## Consumo de download do RTDB: painel e sincronizador (04 e 05/11/2026)

Objetivo: menos de cerca de 50 MB por dia por aba aberta (cota do Spark: 10 GB de download por mês) e tráfego da Pi conhecido para dimensionar o modem 4G.

- **Nós novos em relação à modelagem do TC1:** `galeria/{device}` e `galeria_tempos/{device}` (02/11, seção anterior) e `resumo/{device}` (esta seção). Os nós do TC1 continuam iguais; as chaves de `analises` seguem aleatórias, por isso a leitura incremental usa `timestamp_ms`, não a chave.
- **Sincronizador (`backend/firebase_sync.py`):** a transação sobre `previews/{device}` (que baixava e regravava as 4 prévias a cada análise) foi retirada. Ordem nova por análise: (a) `set` de `previews/{device}/{id}`; galeria e índice (só câmera); registro em `analises`; (b) `get` de `resumo/{device}` (< 1 KB), junta as prévias por `timestamp_ms`, mantém as 4 mais novas e troca `ultima` só se a análise for a mais nova (uma análise atrasada da fila não volta a Home no tempo); `set` do resumo; (c) apaga as prévias que saíram. Se o processo cair entre (a) e (c), sobra no máximo uma prévia a mais. Na partida, `reconcile_previews` lê as chaves de `previews` com leitura rasa (`shallow`), cria o resumo se ele não existir e apaga as prévias que não estão nele.
  - `resumo/{device}`: `ultima` (id, horário, aquisição, fonte, fração de água, inferência, modelo, SHA, calibração, motivo, imagem inadequada) + `previews` (id → `timestamp_ms` das 4 prévias) + `atualizado_em`.
- **Painel:**
  - Home na nuvem: lê só `resumo/{device}` a cada 10 s; as imagens vêm de `previews/{device}/{id}/{campo}`, um campo por vez, e ficam num cache LRU do servidor (64 itens), porque uma prévia não muda depois de gravada. Sem resumo, a Home mostra "Aguardando dados".
  - Dashboard e Logs: seletor "Período" (6 h, 24 h, padrão, 3 dias e 7 dias). Histórico em `painel/services/cache.py`, compartilhado entre as abas do mesmo servidor: consulta incremental a cada 60 s dos últimos 10 min antes do registro mais novo (`orderByChild('timestamp_ms').startAt`), com deduplicação pelo id, para pegar itens que chegam atrasados; recarga completa a cada 1 h para períodos de até 24 h. **Desvio aprovado pelo Igor:** em 3 e 7 dias, a recarga completa é proporcional ao período (a cada 3 h e 7 h), para o custo diário ficar parecido com o de 24 h. Memória cortada em 7 dias.
  - A sessão do usuário é conferida antes de qualquer leitura, mesmo quando o dado está no cache.
- **Painel, antes e depois (por dia, uma aba aberta, tamanhos reais lidos do RTDB em 05/11/2026 03:26 UTC, `pi-001`):**

  | Página | Antes | Depois |
  |---|---|---|
  | Home | 7.089 MB (801 KB a cada 10 s) | 27,2 MB |
  | Dashboard | 6.318 MB | 12,5 MB |
  | Logs | 6.354 MB | 12,5 MB |
  | Informações do Dispositivo | 6 MB | 5,8 MB |

  - Base: resumo 771 B, heartbeat 670 B, imagens novas por análise 20,4 KB, sobreposição de 10 min 7,2 KB, `analises` das últimas 24 h 87 KB (61 registros, 1,43 KB em média). Com 720 análises por dia, as 24 h passam a cerca de 1 MB e Dashboard e Logs ficam em cerca de 35 MB por dia. Abas a mais no mesmo servidor somam só o resumo e o heartbeat (cerca de 12,5 MB por dia), porque histórico e imagens são compartilhados.
  - As contas do "depois" são estimativas a partir dos tamanhos reais e da frequência de leitura do código; o número de verdade é o do console: Realtime Database → Uso → Downloads, comparando um dia com uma aba aberta antes e depois do push.
- **Pi: tráfego de rede do sincronizador em `wlan0`** (contadores do kernel, inclui TLS, HTTP e TCP; extrapolado para 24 h):

  | Medição | Download | Upload | Total |
  |---|---|---|---|
  | Antes (02/11, 23:58 a 00:18 UTC, 20 min, 9 análises) | 159 MB/dia | 113 MB/dia | 272 MB/dia |
  | Depois (05/11, 02:23 a 03:23 UTC, 60 min, 28 análises da câmera) | 17,2 MB/dia | 71,3 MB/dia | 88,5 MB/dia |
  | Linha de base sem o sincronizador (05/11, 01:17 a 01:27 UTC, 10 min) | 3,4 MB/dia | 2,4 MB/dia | 5,8 MB/dia |
  | Só o sincronizador, depois (depois − base) | 13,8 MB/dia | 68,9 MB/dia | 82,7 MB/dia |

  - Cerca de 2,7 GB por mês no total da Pi. Para o 4G, um plano de 5 GB por mês deixa folga para reenvios e acesso remoto.
  - Tamanho de cada gravação (JSON compacto, análise `7f1abc8d…`): análise 1.406 B; prévia 22.241 B (original 8.362, sobreposição 12.118, máscara 1.682); miniatura da galeria 11.065 B; índice `galeria_tempos` 13 B; resumo 771 B (lido e regravado). A cada 15 s, fora das análises: heartbeat 670 B e a transação de `configuracoes` (330 B lidos e regravados). Por análise sobem cerca de 35,5 KB de dados; o resto do upload medido é o laço de 15 s (cerca de 720 requisições por hora) e o custo de cabeçalhos e TLS de cada requisição.
  - Ponto aberto (não alterado): espaçar o heartbeat e a transação de `configuracoes` reduziria a maior parte do upload restante.
- **Na Pi (04/11/2026, 22:14):** pacote enviado com aprovação do Igor; `Prévias reconciliadas: {"removidas": 0, "resumo": "criado"}`; `previews/pi-001` com exatamente as 4 prévias do resumo.
- **Testes:** `backend/tests/test_preview_summary.py` (RTDB simulado com registro de operações: ordem das gravações, sem transação, download < 2 KB por análise, análise atrasada, reconciliação com leitura rasa e sem resumo) e `painel/tests/test_cache.py` (cache de 60 s, sobreposição com item atrasado e deduplicação, recarga de 1 h, recarga proporcional em 7 dias, corte do período e de 7 dias, LRU). Ajustados para o resumo: `test_firebase_sync`, `test_gallery_sync`, `test_cloud_analyses`, `test_gallery`, `test_prototype_port` e `test_firebase_auth` (Home lê o resumo e não lê `analises`). Suítes: 127 testes, 125 executados e 2 pulados.

## Período com data e hora de início e fim no painel (05/11/2026)

Mudança só no painel; nada na Raspberry.

- **Componente novo `painel/ui/periodo.py`:** Data inicial, Hora inicial, Data final e Hora final (datas DD/MM/AAAA com `max_value` = hoje; horas 24 h HH:MM, passo de 1 min), sempre em `America/Sao_Paulo` e convertidas para ms UTC. Os campos ficam num `st.form`: o Firebase só é consultado em "Aplicar". Atalhos "Última hora", "Hoje" (hoje 00:00 até agora) e "Ontem" (ontem 00:00 a 23:59) preenchem os campos e já aplicam o período (ajuste pedido pelo Igor depois do teste no Streamlit Cloud em 05/11/2026; na primeira versão, commit d57af5b, eles só preenchiam e era preciso clicar em "Aplicar"). A tela mostra o intervalo aplicado.
  - A hora final inclui o minuto inteiro (até HH:MM:59,999). Como as datas são separadas, períodos que atravessam a meia-noite funcionam.
  - Validações, nesta ordem, sem consultar o Firebase quando inválido: início depois de agora: "O início está no futuro." (antes do ajuste do fim, para não virar "fim anterior ao início"); fim no futuro: ajustado para agora com aviso; fim igual ou anterior ao início: erro; período maior que 7 dias: erro. Período sem dados: "Nenhuma captura neste período."
  - Campo de hora: caixa de texto HH:MM (`MODO_HORA = 'texto'`), que aceita "930", "0930", "09:30", "9:30" e "9h30" e recusa 24:00 e minutos acima de 59 com erro claro, sem consultar o Firebase. Motivo: o `st.time_input(step=60, format='24h')` aceitou digitação direta no Chrome do Windows em 05/11/2026 ("1437" virou 14:37), mas não foi possível conferir no celular (o endereço da rede local não abriu no aparelho), e a regra combinada era a caixa de texto se não funcionar nos dois. Para voltar ao `time_input`, basta `MODO_HORA = 'time_input'`.
- **Galeria:** o slider de horas cheias de um único dia foi trocado pelo componente (padrão: hoje 00:00 até agora). Paginação por cursor, contagem por `galeria_tempos` e cache da página na sessão continuam iguais. "Atualizar galeria" move o fim para o horário atual quando o intervalo aplicado termina em "agora" (padrão, "Hoje", "Última hora" ou fim ajustado); num intervalo fechado, consulta de novo o mesmo intervalo.
- **Dashboard e Logs:** os períodos relativos (6 h, 24 h, 3 dias, 7 dias) continuam e atualizam sozinhos; a opção nova "Personalizado" mostra o componente e exibe um intervalo fechado, que não atualiza sozinho. O seletor e o form saem do fragmento de 10 s, para a página não se redesenhar enquanto o usuário digita. Gráfico, tabela e exportação CSV usam o mesmo período da tela; no Personalizado, o nome do arquivo leva o período (`analises_ia_20261104-0800_20261104-1859.csv`).
- **Consumo do RTDB (mantém a correção do commit f0233d6):**
  - períodos relativos: sem mudança (leitura incremental e cache compartilhado);
  - Personalizado dentro do que o cache compartilhado já guarda (e atualizado até o fim do intervalo, com a tolerância de 60 s da leitura incremental): recorte da memória, 0 B;
  - fora disso: uma consulta `orderByChild('timestamp_ms').startAt(início).endAt(fim)`, nunca o nó inteiro, e o cache compartilhado não é ampliado (senão o servidor passaria a recarregar o período maior a cada poucas horas). Estimativa com 720 análises por dia de 1,43 KB: 1 h ≈ 43 KB, 1 dia ≈ 1 MB, 7 dias ≈ 7,2 MB por "Aplicar". Os redesenhos de 10 s usam o resultado guardado na sessão;
  - intervalos fechados há mais de 10 min ficam num LRU compartilhado de 8 entradas e no máximo 30 MB no total (`RANGES` em `painel/services/cache.py`); os mais recentes, não, porque ainda podem receber análises atrasadas;
  - Galeria: a contagem e a página só são consultadas em "Aplicar", num atalho ou em "Atualizar galeria" (antes, cada movimento do slider refazia a contagem).
- **Testes:** `painel/tests/test_periodo.py` (fuso, minuto final, virada de dia, fim igual/anterior, início no futuro, fim no futuro com aviso, fim no minuto atual, limite de 7 dias, atalhos "Hoje", "Ontem" e "Última hora" na virada do dia, mover o fim, hora digitada, recorte do cache, LRU com limite de bytes, consulta limitada sem ampliar o cache, intervalo recente fora do LRU, e AppTest do Dashboard Personalizado com recorte, redesenho sem consulta e período vazio). `painel/tests/test_gallery.py`: padrão hoje 00:00 até agora, consulta só em "Aplicar", período inválido e hora inválida (24:00, minuto 60) sem consulta, "930" e "10h15" aceitos, atalhos preenchendo e aplicando, "Atualizar galeria" movendo o fim no "até agora" e mantendo-o no intervalo fechado. Mensagem de período vazio atualizada em `test_connected.py`. Suítes: 149 testes, 147 executados e 2 pulados.

## Intervalo entre capturas de início a início (05/11/2026)

Requisito: TC1 §1.5 (p. 3, "intervalos regulares de 2 minutos") e §4.6 (p. 27, 120 s).

- **Antes (export do painel, 05/11, 09:41 a 10:39):** 27 capturas em 57 min 42 s, intervalos de 132 a 135 s (mediana 133 s), cerca de 650 capturas por dia. Causa: `wait_for_collection()` contava os 120 s a partir do fim do ciclo (`finished = time.monotonic()` depois de `collect()` e `synchronize(budget_seconds=5)`), então o intervalo real era 120 s + duração do ciclo.
- **Mudança (`raspberry/main.py`):**
  - laço separado em `run_cycles()` (mesmo comportamento: `reload_controls` no início do ciclo, `heartbeat.update` antes e depois, `config["_last_error"]`, retorno 1 do `--once` em falha);
  - o instante de início (`time.monotonic()`) é guardado antes de `collect()`; a espera vai até início + `interval_seconds`, recalculado a cada volta com o intervalo atual e nunca antes de agora (`next_start`). Relógio monotônico, sem alinhar ao relógio de parede (o NTP pode saltar);
  - ciclo mais longo que o intervalo: a próxima captura começa logo em seguida, sem recuperar as perdidas, com aviso no log ("passou do intervalo");
  - sincronização no ciclo e durante a espera com orçamento `min(5 s, tempo até o próximo início)`: nunca atrasa a captura;
  - ciclo com falha segue a mesma agenda (sem laço rápido de tentativas);
  - troca de `interval_seconds` pela configuração remota vale já na espera em curso, para menos ou para mais (ajuste do Igor ao plano);
  - parada (SIGTERM) como antes: até 2 s na espera; durante uma captura com inferência ou um envio em andamento, ao fim dele;
  - log de cada ciclo para as evidências: `Ciclo | duração X s | atraso Y s | intervalo Z s | próximo em W s` (atraso = início real − previsto);
  - `raspberry/retention.py`: o log da retenção diária passa a mostrar quanto tempo ela levou ("Retenção local (X s)"), porque ela roda dentro da espera.
- **Testes (`raspberry/tests/test_scheduler.py`, relógio falso):** ciclo de 13 s começa exatamente a cada 120 s; ciclo de 130 s: próximo imediato, uma captura por início, aviso no log; ciclo longo seguido de curto volta a 120 s; sincronização que consome todo o orçamento não passa do próximo início (ciclo de 118 s: 2 s de orçamento); redução 120 → 60 aos 50 s (capturas em 0, 60 e 120 s); aumento 120 → 300 aos 50 s (próxima em 300 s); parada aos 50 s sai até 52 s sem nova captura; ciclo com falha em 0, 120 e 240 s com `_last_error`; `--once` devolve 1 na falha e 0 no sucesso. `test_interval_change_is_applied` (600 → 30 termina em 30 s) mantido. Suítes: 158 testes, 156 executados e 2 pulados.
- **Impacto estimado:** de ~650 para 720 capturas por dia (+10,8%). 4G: cerca de 45 KB por captura (35,5 KB de dados + cabeçalhos e TLS) → +3 MB/dia (teto de +8 MB/dia se todo o tráfego do sincronizador crescesse 10%). Cartão da Pi: +70 originais de 209 KB ≈ +15 MB/dia. Firebase: ≈ +0,9 MB/dia armazenados.
- **Reverter:** `git revert` do commit, reenviar o pacote e reiniciar só o `enchentes-coletor`; nada a migrar.
- **Depois (na Pi):** medição de 1 h em 05/11/2026, das 10:59:53 às 11:59:53 (Brasília), só com o `enchentes-coletor` reiniciado (`source_mode: auto`, origem câmera, modelo final). Resultado: 30 capturas, todas com "Segmentação salva", e 29 intervalos de início a início entre 119,9 s e 120,7 s, com média de 120,05 s. O início de cada ciclo foi calculado como a hora do log "Ciclo" menos a duração. Os ciclos duraram de 12,3 s a 14,4 s. O atraso foi de 0,0 s em 27 ciclos e de 0,4 s a 0,6 s em 3. Nenhum aviso "passou do intervalo" e nenhuma falha. Os horários de "Segmentação salva" ficaram entre 118,0 s e 121,7 s de distância, porque a inferência varia. Critério (30 ± 1 capturas e 120 ± 2 s): atendido nesta medição. Observação: um atraso conta a partir do início real, não do planejado, então a hora seguinte começa um pouco mais tarde. Foram cerca de 1,5 s em 1 h, sem efeito na contagem por hora.

## API na nuvem, fase B1: FastAPI no PC, sem deploy (05/11/2026)

Requisito: TC1 §3.3.2 (p. 15–16): Raspberry → REST → backend FastAPI em Docker no Cloud Run → Firebase, com avaliação das regras de alerta; Cloud Storage para as imagens brutas. Plano B0 aprovado pelo Igor em 05/11/2026, com os ajustes a–e. Nada foi publicado, nenhum `gcloud` rodou e a Pi não mudou. Detalhes e roteiro da B3 em `docs/NUVEM.md`.

- **Antes:** a Pi grava direto no RTDB com a chave Admin (`backend/firebase_sync.py`); sem bucket (plano Spark), originais só no SD da Pi; alertas decididos só na Pi.
- **Verificação prévia (só leitura, pedida pelo Igor):** `storage_bucket` vazio em `runtime/firebase-config.json` na Pi e no Windows; nenhuma variável `FIREBASE_STORAGE_BUCKET` no `raspberry.env`, nas units nem no processo do sincronizador. Assim, vincular o faturamento não faz o modo direto começar a enviar PNGs ao Storage.
- **API (`api/`):** rotas `/health`, `/v1/analises`, `/v1/analises/{id}/original`, `/v1/medicoes`, `/v1/heartbeat`, `/v1/eventos` e `/v1/configuracao` (+ `/inicial` e `/confirmacao`). ID token do Firebase Auth com custom claim `dispositivo`; o `device_id` vem do token (corpo com outro → 403). Ordem em cada rota: token, tipo de conteúdo, tamanho (Content-Length e leitura limitada), validação Pydantic (`extra='forbid'`, NaN/Infinity recusados). Limites: análise 128 KB, original 1 MB (JPEG), medição 16 KB, heartbeat 4 KB, eventos 64 KB (até 50). Logs só com método, rota, status, dispositivo e duração (sem token nem conteúdo). `/docs` e `/openapi.json` desligados.
  - Acesso ao RTDB e ao bucket atrás de `Repositorio` (`FirebaseRepositorio`, com credencial ADC da conta de serviço anexada; falsos nos testes). Falha do Firebase → 503.
  - Idempotência: `sha256_envio` no registro; reenvio igual → 200 "duplicada"; mesmo id com outro conteúdo → 409; registro já gravado pelo modo direto conta como duplicado. Na análise, `analises/{d}/{id}` é gravado por último (marca de concluída); na medição, o estado do alerta guarda a decisão por id, então o reenvio depois de uma queda repete a mesma decisão.
  - Formato dos nós existentes igual ao do sincronizador direto, comprovado pelo teste de contrato (o `Publisher` atual e a API recebem as mesmas capturas e gravam os mesmos nós). Acréscimos: `recebido_em_ms` (latência), `sha256_envio`, `original_sha256`, `imagem_url` em `analises` e `medicoes`, `timestamp_ms` em `alertas`. Nós novos: `eventos/{d}` e `estado_alerta/{d}`. `images_location` não muda: com `firebase_storage` o painel atual procuraria `analises/{d}/{id}.png` no bucket.
  - **Ajuste d:** no modo `cloud_run` a API é a fonte única de `alertas/`, com estado em `estado_alerta/{d}` (transação), mesma regra de histerese da Pi e histerese lida de `configuracoes/{d}`. Medição mais antiga que o estado não mexe no alerta (evento `medicao_fora_de_ordem`); decisão diferente da Pi → evento `alerta_divergente`. Interface `Notificador` (`api/notificacao.py`) sem efeito por enquanto (`notificacao_status: "nao_configurada"`), para o e-mail entrar sem redesenho.
  - **Ajuste e:** `imagem_url` = `gs://<bucket>/originais/{d}/{AAAA-MM-DD UTC}/{id}.jpg` (bucket privado). O original só é aceito se o SHA-256 bater com o `original_sha256` declarado na análise; criado com `if_generation_match=0` (nunca sobrescreve).
- **Módulos comuns (sem mudar comportamento):** `regras_alerta.py` (regra de alerta com histerese, extraída de `raspberry/storage.py`, que passa a usá-la) e `contrato_medicao.py` (conferência do nível pela calibração, extraída de `backend/server.py`, que passa a usá-la). A agenda do coletor (`raspberry/main.py`) e `raspberry/vision_source.py` não mudaram.
- **Pi, preparação da B4:** `backend/carga_nuvem.py` monta o corpo dos envios com as mesmas funções do modo direto (prévia e miniatura geradas na Pi). Ainda não é usado pelo sincronizador.
- **Contêiner:** `api/Dockerfile` (`python:3.13-slim`, usuário sem root, `$PORT`, `uvicorn --factory`), `api/requirements.txt` com versões fixadas, `api/cloudbuild.yaml`. **Ajuste b:** `.dockerignore` e `.gcloudignore` com a mesma lista de permitidos (só `api/` sem testes, `firebase_support.py`, `regras_alerta.py`, `contrato_medicao.py`, `ia/__init__.py`, `ia/calibration.py`); simulação com git: 16 arquivos, nenhum segredo, modelo ou ambiente. A conferência real (`gcloud meta list-files-for-upload`) e a regra de 7 dias no bucket `iarah-c569a_cloudbuild` estão no roteiro da B3. Política do Artifact Registry: manter as 2 imagens mais recentes.
- **Ajuste c, pacote da Pi (`deploy/package_raspberry.py`):** montado a partir de um commit (`git ls-tree` + `git cat-file`), byte a byte como no Git (LF), só arquivos versionados, sem `raspberry/config.json` e sem `api/`; `PACOTE.json` (commit) e `PACOTE.sha256` (`sha256sum -c` na Pi) na raiz; avisa quando há mudanças fora de commit. Inclui agora `regras_alerta.py` e `contrato_medicao.py`, de que a Pi passa a depender.
- **Ambiente:** Python 3.13.17 instalado por `winget` só para o usuário (sem PATH), `.venv-api` com `api/requirements-testes.txt` (aprovado pelo Igor). Nada no Python do sistema.
- **Testes:** `api/tests/test_api.py` (36: token ausente/inválido/sem claim/de outro dispositivo, autenticação antes da leitura do corpo, 413 por Content-Length e por corpo em partes, 415, JSON inválido e NaN, 422 sem ecoar conteúdo, idempotência, 409, queda no meio e reenvio, análise atrasada, original com SHA/404/415/413/sem bucket, alerta com histerese, fora de ordem, divergência, queda depois da transação, nível fora da calibração, `imagem_url` pelos dois caminhos, notificador substituível, heartbeat, eventos, configuração com ETag/304/confirmação, logs sem token nem conteúdo) e `api/tests/test_contrato.py` (2: mesmos nós nos dois modos para análises e para medições com alerta). `deploy/tests/test_raspberry_setup.py`: pacote vindo do commit, LF, manifesto. `deploy/verificar.py` roda também o pytest da API na `.venv-api`. Suítes: 197 testes, 195 executados e 2 pulados.
- **Reverter:** `git revert` do commit; nada foi publicado nem enviado à Pi.

## API na nuvem, fase B1: parte do painel (05/11/2026)

Liberada pelo Igor depois do teste dos campos de período no painel publicado. Commit da API: `a980437`.

- **Logs (`painel/ui/logs.py`, chamado por `connected.render_data`):** abas **Alertas** (`alertas/{d}`), **Acessos ao painel** (`logs/acessos`) e **Eventos do sistema** (`eventos/{d}`), todas no período da tela (relativo ou Personalizado, componente `periodo`), cada uma com CSV próprio (`alertas_|acessos_|eventos_AAAAMMDD-HHMM_AAAAMMDD-HHMM.csv`, horário de Brasília). Saíram as abas "Análises da IA" e "Registros recebidos", que repetiam o Dashboard; a página de Logs não lê mais `analises` nem `medicoes`.
  - Consumo: consultas limitadas ao período (`orderByChild('timestamp_ms').startAt.endAt`, no máximo 2.000 itens); os acessos usam a ordem das chaves de push, que começam pelo horário em ms (`push_prefix`), então não precisam de índice. Uma leitura por aba por minuto (a página se redesenha a cada 10 s); intervalo fechado há mais de 10 min, uma vez por sessão.
  - Uma aba que falha (ex.: índice ainda não publicado) mostra aviso sem derrubar as outras.
  - API local da Pi (modo de desenvolvimento): os alertas vêm das medições marcadas, como antes; eventos só no Firebase.
- **Exportação do Dashboard:** análises com `id`, `acquisition`, `reason`, `imagem_inadequada` e `motivo_qualidade` (diagnóstico de qualidade), `model_name`, `recebido_em` (chegada ao Firebase, gravada pela API) e `latencia_s` (chegada − captura). Medições com `recebido_em` e `latencia_s`. Registros do envio direto não têm chegada: colunas vazias.
- **Login:** contas com a custom claim `dispositivo` são recusadas (`FirebaseBackend.current_user`), inclusive no login, sem registrar "Login permitido".
- **Original do bucket só sob demanda (para o segredo `FIREBASE_STORAGE_BUCKET` poder ser preenchido no fim):** botão "Ver imagem original" na Home (última imagem), por id; `FirebaseClient.original(id)` lê a `imagem_url` (`gs://<bucket>/originais/<device>/...`) da medição ou da análise e guarda em cache por id (`ORIGINAIS`: até 8 imagens e 8 MB). A atualização de 10 s e a Galeria nunca baixam o original: imagens e máscaras vêm da prévia do RTDB (ou dos PNGs antigos `imagens/{d}/{id}.png` e da API local); a Galeria usa só as miniaturas. Só lê objetos de `originais/<este dispositivo>/` no bucket configurado, até 1 MB. `images_location` continua como está na API (`rtdb_preview`/`local_api`); o caminho antigo `firebase_storage` (PNGs do sincronizador direto com bucket) segue funcionando. Aprovado pelo Igor em 05/11/2026.
- **Índices:** `alertas/$device` e `eventos/$device` por `timestamp_ms` em `deploy/firebase/database.rules.json`. `deploy/firebase_database.py` passa a ler os índices desse arquivo (fonte única) em vez de uma lista fixa de dois nós. Conferência só de leitura em 05/11/2026: pendentes só `alertas` e `eventos` (galeria já publicada); raiz fechada a leitura e escrita. **A publicar pelo Igor**, antes do push do painel.
- **Sincronizador direto (`backend/firebase_sync.py`):** o alerta passa a levar `timestamp_ms` (mesmo campo da API), para aparecer na consulta por período dos Logs. Vai para a Pi no próximo pacote; nada foi enviado nem reiniciado.
- **Testes:** `painel/tests/test_logs_nuvem.py` (16: chave de push ordenada e reversível; acessos por período e o caso antigo; conta de dispositivo recusada; alertas/eventos do mais novo; original só pelo botão e em cache por id; máscara e imagem pela prévia; recusa de outro bucket, outro dispositivo, `..` e arquivo grande; análise sem prévia não baixa o original sozinha; botão mostra o original só depois do clique; CSV do Dashboard com qualidade e latência; nome do CSV em Brasília; página de Logs com 3 abas, sem ler análises/medições, 3 botões de CSV; sem nova consulta em redesenhos dentro de 1 min; aba com falha sem derrubar as outras; período vazio). Ajustados: `test_cloud_analyses` (Logs com as 3 abas), `test_contrato` (alertas com `timestamp_ms` nos dois modos), `deploy/tests/test_network_preference.py` (índices vindos do arquivo). Índices `alertas` e `eventos` publicados no RTDB em 05/11/2026 (backup `runtime/firebase/rules-backup-20261106T015502.json`; raiz continua fechada). Suítes: 214 testes, 212 executados e 2 pulados.
- **Fica para a B4 (como no plano):** limite de "coletor conectado" de 35 s para ~150 s e aviso de até 5 min para a configuração chegar.
- **Reverter:** `git revert` do commit; os índices extras no RTDB não atrapalham a versão anterior.

## API na nuvem, fase B3: preparação (05/11/2026)

- **Console (Igor):** projeto `iarah-c569a` no Blaze (conta de faturamento de teste); bucket padrão `iarah-c569a.firebasestorage.app` em `us-central1`, modo de produção; usuários de dispositivo `pi-teste-nuvem`, `pi-001` e `pi-campo-01` (`@iarah.dispositivo`) no Authentication; APIs Cloud Run Admin, Cloud Build e Artifact Registry ativadas. Segredo `FIREBASE_STORAGE_BUCKET` do Streamlit continua vazio.
- **Índices do RTDB:** `alertas/$device` e `eventos/$device` por `timestamp_ms`, publicados com `deploy/firebase_database.py --apply-indexes` depois de conferir o diff (só esses dois nós). Raiz continua com `.read`/`.write` false; índices de `analises`, `medicoes`, `galeria` e `galeria_tempos` mantidos. Backup: `runtime/firebase/rules-backup-20261106T015502.json`.
- **Claims:** `deploy/nuvem/claims_dispositivo.py` (padrão só confere; `--aplicar` grava `{"dispositivo": "<id>"}` preservando outras claims e recusando conta com `admin`; `--testar <id>` pede a senha em campo oculto e confere a claim no ID token, sem imprimir nem gravar senha ou token). Conferência: as 3 contas sem nenhuma claim; aplicado com aprovação do Igor; nova conferência: as 3 "já configurada" com a claim do próprio id. Teste de login do Igor, em janela própria (senha digitada fora da sessão): `--testar pi-teste-nuvem` → "claim ok"; repetido para as 3 contas (`pi-teste-nuvem`, `pi-001`, `pi-campo-01`) → "claim ok" em todas.
- **Google Cloud SDK:** `winget install Google.CloudSDK --scope user` recusado pelo winget (o pacote não tem instalador por usuário). Nada instalado; aguardando decisão do Igor.
- **Recursos criados com aprovação do Igor, um comando por vez (05/11/2026, gcloud 592.0.0):** conta de serviço `iarah-api` (sem chaves de usuário) com `roles/firebasedatabase.admin` no projeto e só `roles/storage.objectCreator` no bucket `iarah-c569a.firebasestorage.app` (US-CENTRAL1); repositório Docker `iarah` em `us-central1` com a política "manter 2 mais recentes, apagar as demais após 1 dia" (sem simulação); `gcloud meta list-files-for-upload`: os 16 arquivos esperados, sem segredo; build `a83baa4c-4b52-4c07-86de-105a8a7f1064` (43 s, SUCCESS), imagem `api:67f1ff5` com ~70 MB; regra de 7 dias no bucket `iarah-c569a_cloudbuild` (multirregional US, criado pelo build).
- **Deploy (rodado pelo Igor, porque o modo automático do Claude Code bloqueou o `--allow-unauthenticated`):** serviço `iarah-api`, revisão `iarah-api-00001-vd8`, `https://iarah-api-360690149176.us-central1.run.app`. Conferido: mínimo 0 (padrão, sem anotação), máximo 1, conta de serviço `iarah-api`, 1 vCPU, 512 MiB, concorrência 8, cobrança por requisição (`cpu-throttling`). Teste sem token: `/health` 200 `{"status":"ok","versao":"67f1ff5"}`; `POST /v1/heartbeat` sem token e com token falso → 401; `/docs` → 404. Ainda não houve envio com token de dispositivo.
- **Teste de fumaça:** `deploy/nuvem/fumaca_api.py` (o Igor roda em janela própria; pede a senha de `pi-teste-nuvem` em campo oculto). Heartbeat 204, configuração 404 (não semeada), evento, análise 201 + original 201 no bucket, e os reenvios 200 (idempotência). Grava só em nós de `pi-teste-nuvem`; imagens geradas pelo script. Corpos conferidos contra os modelos da API sem rede.
