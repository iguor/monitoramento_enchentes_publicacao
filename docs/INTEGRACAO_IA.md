# Integração local da IA — manual de execução

## Entrega atual

O modelo IARAH está integrado a um fluxo local de análise, calibração, persistência,
API e painel. O Firebase será configurado na etapa seguinte, conforme decisão da
equipe. A inferência funciona sem câmera, usando PNG/JPEG enviados pelo painel ou
uma pasta de imagens lida pelo coletor. O notebook e o modelo recebidos não foram
retreinados nem substituídos.

## Apresentação no Windows, sem Raspberry e sem SSH

Na raiz do projeto, abra **Iniciar IA local.cmd**, ou execute:

```powershell
.\ia\.venv\Scripts\python.exe deploy/local.py
```

Abra http://localhost:8510. API: http://127.0.0.1:8010. Entre com a conta local
ADM existente (`adm@demo.com`, senha `Adm@12345`) e escolha **Análise IA**.
Essas contas pertencem ao protótipo local; não são contas Firebase.

O atalho utiliza o ambiente da IA instalado neste computador. Em outro Windows,
crie ia/.venv com Python 3.12 e instale `ia/requirements.txt`. Não copie a .venv de
uma máquina para outra. A pasta é ignorada pelo Git.

1. Envie uma imagem ORIGINAL de rio/reservatório, não uma montagem de resultados.
2. Inicialmente deixe a confirmação de calibração desmarcada e clique em
   **Processar imagem**. Verifique imagem, máscara e sobreposição.
3. Configure a região que contém a superfície da água e a referência física.
4. Confirme a calibração apenas quando corresponder à imagem/câmera utilizada.
5. Processe novamente. Uma estimativa válida habilita **Registrar medição no histórico**.
6. Consulte Home, Dashboard e Logs. Use **Origem dos registros** para separar os
   resultados de IA dos dados sintéticos e de outras formas de aquisição.
7. O relatório JSON e a máscara PNG podem ser baixados na tela de análise.

O dispositivo desta bancada é `laboratorio-ia`. Nenhum coletor sintético é iniciado
pelo atalho. A tela de dispositivo pode informar ausência de heartbeat: isso é
esperado quando somente imagens enviadas pelo painel estão sendo processadas.
API acessível não significa câmera conectada.

Para encerrar, pressione Ctrl+C no terminal do atalho. Isso encerra apenas API e
painel locais criados por ele. As portas podem ser alteradas com `--api-port` e
`--panel-port`, se estiverem ocupadas.

## Calibração e interpretação do nível

Toda a calibração usa o plano **256 x 256** empregado pelo modelo. O eixo Y cresce
para baixo. A fórmula aplicada é:

`nível_cm = nível_da_referência_cm + (Y_referência - Y_superfície) / pixels_por_cm`

Exemplo MATEMÁTICO, não calibração de campo: referência em Y=228, nível de referência
0 cm, superfície em Y=128 e escala 2 pixels/cm correspondem a 50 cm.

Obtenha a escala com duas marcas de altura conhecida da régua, na mesma cena:
`pixels_por_cm = distância_vertical_em_pixels / distância_em_cm`.
Se mediu os pixels na foto original de altura H, converta primeiro a coordenada
vertical para `Y * 256 / H`; para X use `X * 256 / largura`. A orientação EXIF é
corrigida antes dessa transformação. A calibração só vale para aquela perspectiva.
Não use a porcentagem de pixels classificados como água como altura em centímetros.

A ROI contém X inicial, Y inicial, X final e Y final, no plano 256 x 256. Escolha
uma faixa em que a interface água/margem apareça aproximadamente horizontal.
Amarelo indica a ROI, branco a referência e vermelho a superfície encontrada.

O pós-processamento procura a transição para água com pelo menos cinco pixels
verticais consecutivos. Exige superfície em ao menos 60% das colunas da ROI e
rejeita dispersão mediana acima de 15 pixels. Não é um método universal para
qualquer rio: perspectiva, vegetação e reflexos exigem validação no cenário real.
Sem superfície consistente ou calibração confirmada, há segmentação, mas nenhuma
medição/alerta é criada. A probabilidade do modelo não é uma medida de erro em cm.

A calibração usada em cada registro é preservada. Em Configuração, a seção
**Calibração da visão computacional** salva parâmetros remotos para as próximas
análises do coletor. Na tela Análise IA, os campos valem para aquela análise;
eles não alteram automaticamente a configuração do coletor.

## Onde ficam os dados

- Modelo: `ia/unet_iarah_model.tflite`.
- Bancada Windows: `runtime/local/received.sqlite3` contém os registros recebidos,
  cópias PNG de entrada e máscaras. `runtime/local/config.json` contém controles.
- Fila de uploads: `runtime/ia/monitoramento.sqlite3` e `runtime/ia/images/`.
- Raspberry: `raspberry/runtime/monitoramento.sqlite3` e `raspberry/runtime/images/`;
  API: `backend/runtime/received.sqlite3`.
- Segmentation/metadados adicionais são preservados no SQLite. O painel recebe
  o SHA-256 do modelo, tempo de inferência, origem e calibração utilizada.
- Imagens no histórico são cópias RGB PNG reduzidas a até 512 pixels no maior eixo.
  Os arquivos de entrada na pasta do coletor não são alterados. Preserve originais
  separadamente para validação acadêmica; a cópia reduzida não é arquivo bruto.

A fila Windows é persistente. Se o envio falhar, use **Enviar pendências da IA
 deste computador** quando a API voltar. Repetir o registro da mesma análise não
cria duplicata. Uma nova execução do modelo cria outra análise. A fila Windows
não possui agendador nem limpeza automática nesta entrega. A fila do coletor
mantém sincronização independente a cada 15 segundos e retenção de 10 dias das
cópias PNG confirmadas, como antes; máscaras incorporadas ao banco não são limpas
por essa retenção. Fazer backup continua sendo necessário.

O modo local usa uma chave de controle própria, sem substituir a chave da Raspberry.
A variável `MONITORAMENTO_API_TOKEN_FILE` permite indicar a chave do destino.

## Usar com a API que já está na Raspberry

Mantenha o túnel SSH e a inicialização do painel usados anteriormente. O novo menu
Análise IA utilizará esse endereço e o dispositivo selecionado. A inferência de
upload roda no computador que executa o Streamlit; o registro segue para a API na
Raspberry. Na implantação definitiva, a inferência periódica deve rodar no coletor.
Não confunda esses dois locais de processamento nas medições de desempenho.

Atualize a pasta `ia` (arquivos Python e TFLite), `raspberry`, `backend` e `painel`.
Não copie a .venv do Windows. Não sobrescreva `raspberry/config.json`, pastas runtime
ou credenciais existentes com valores de exemplo. Reinicie a API após atualizar.

## Coletor com IA na Raspberry

A partir de `~/monitoramento_enchentes`, use o ambiente existente com acesso aos
pacotes do sistema para Picamera2. Se ainda não existir, crie com
`python3 -m venv --system-site-packages .venv`.

```bash
.venv/bin/python -m pip install -r raspberry/requirements-ia.txt
.venv/bin/python ia/verify.py
mkdir -p ia/input
```

Há distribuição LiteRT 2.3.0 para CPython 3.13 / Linux ARM64 no PyPI. Isso permite
preparar a instalação para o ambiente informado, mas a execução e o desempenho
na Raspberry ainda precisam ser confirmados no dispositivo.
Referências: https://pypi.org/project/ai-edge-litert/2.3.0/ e
https://developers.google.com/edge/litert/overview.

Copie imagens ORIGINAIS para `ia/input/`. No `raspberry/config.json`, preserve as
configurações existentes e acrescente `"source_mode": "images"` e
`"input_dir": "../ia/input"`. Configure a calibração pelo painel. O exemplo completo
está em `raspberry/config-ia.example.json` e vem desabilitado para medição até ser
calibrado. O coletor percorre a pasta em ordem e repete ao chegar ao fim; cada
registro representa um processamento, não uma nova captura do rio.

Pare o serviço do coletor antes do teste manual para não criar duas instâncias:

```bash
sudo systemctl stop enchentes-coletor
.venv/bin/python raspberry/main.py --source images --input-dir ia/input --once
.venv/bin/python raspberry/main.py --status
```

Para que o serviço use as dependências da .venv:

```bash
sudo mkdir -p /etc/systemd/system/enchentes-coletor.service.d
sudo cp deploy/systemd/enchentes-coletor-ia.conf /etc/systemd/system/enchentes-coletor.service.d/ia.conf
sudo systemctl daemon-reload
sudo systemctl restart enchentes-api enchentes-coletor
journalctl -u enchentes-coletor -f -o cat
```

Quando houver câmera, a fonte `camera` usa Picamera2 sem interface gráfica. A
captura foi implementada, mas não foi testada fisicamente porque a câmera ainda
não está disponível. Os pacotes Picamera2 devem vir do sistema Raspberry Pi OS.
Não os instale como dependências de treinamento no Windows.

## Testes locais

```powershell
.\ia\.venv\Scripts\python.exe deploy/verificar.py
.\ia\.venv\Scripts\python.exe ia/verify.py
```

A primeira execução valida regras, migração do armazenamento, sincronização,
perfis, interface e operação existente. A segunda realmente carrega o modelo e
gera uma máscara, bloqueando a medição sem calibração. Quando TensorFlow estiver
presente, compara o pré-processamento com o do treinamento.

Esses testes não substituem as imagens anotadas, a régua física, o benchmark na
Raspberry nem a avaliação de IoU exigidos no TCC. O dataset original ainda precisa
ser fornecido pela equipe.
