# Preparação e análise da IA — 09/10/2026

## O que foi entregue

Foram examinados o README, as 16 células do notebook Treinamento_IARAH.ipynb,
o modelo unet_iarah_model.tflite, os dois CSVs de resultados e os seis gráficos PNG.
A análise foi comparada com o TCC 07_09_CC_2026_1.pdf, especialmente as seções
3.2 a 3.7 e o capítulo 4. Os arquivos originais da equipe foram preservados.

O notebook reúne carregamento de dados, treinamento, avaliação e exportação de
uma U-Net. Não é ainda um programa de captura/inferência contínua da Raspberry.
Ele usa Google Colab/Drive e caminhos /content/drive/MyDrive/TCC/IARAH_DATASET.
O dataset e os modelos intermediários .keras não foram entregues nesta pasta.

## Como funciona

1. Carrega imagens RGB e máscaras PNG; separa 85% para treino e 15% para validação.
2. Redimensiona as imagens para 256 x 256 e normaliza os pixels para [0, 1].
3. Lê as máscaras como IDs inteiros 0=fundo, 1=vegetação, 2=margem, 3=água,
   redimensionadas por vizinho mais próximo e convertidas para one-hot.
4. Treina uma U-Net com quatro níveis, conexões de salto e saída softmax de quatro
   probabilidades por pixel. Usa Adam, categorical cross-entropy e callbacks.
5. Calcula IoU por classe, apresenta comparações e exporta para TensorFlow Lite.
6. A célula de ajuste fino depende de um .keras que não acompanha a entrega.

Para usar a saída, é necessário aplicar argmax no eixo das classes. Os pixels de
classe 3 representam a região de água. Isso não fornece, sozinho, altura em cm:
a área de água visível depende da perspectiva, da cena e da posição da câmera.
O README descreve cálculo de nível e envio ao backend, mas esses passos não estão
implementados nos arquivos recebidos.

## Resultados entregues e limites da validação

Os CSVs informam IoU: água 0,6987; margem 0,3153; vegetação 0,0382; fundo 0,5949.
Esses são resultados fornecidos pela equipe, não uma avaliação refeita nesta revisão.
Sem imagens e máscaras originais não é possível reproduzir as métricas, confirmar
o pareamento das amostras ou vincular numericamente o CSV ao binário entregue.
Os PNGs são comparações prontas, não substituem um conjunto de validação.

A água é a classe de melhor resultado, mas o resultado informado está abaixo da
meta geral de 0,85 apresentada no trabalho. As metas por condição são diferentes;
não há avaliação separada por chuva/iluminação nos arquivos recebidos. IoU de
segmentação não comprova erro de medição em centímetros.

## Pontos a revisar com o autor do notebook

- Confirmar a origem/link do dataset, o conjunto de teste e o arquivo exato que
  produziu o TFLite. Guardar a lista de imagens de cada divisão para reprodução.
- O pareamento usa listas ordenadas e verifica quantidade, sem conferir nomes.
- As máscaras devem conter IDs 0 a 3; máscaras coloridas do CVAT precisam de uma
  conversão explícita. As cores de exibição não substituem esse contrato.
- A opção de chuva usa .numpy() dentro de Dataset.map, incompatível com o fluxo
  em grafo se ativada. As opções de augmentation estão desligadas por padrão.
- O brilho é aplicado antes da normalização; a amplitude 0,1 fica pequena na
  escala 0 a 255. Separar augmentation de treino e validação ao ativá-la.
- O parâmetro num_samples de avaliação limita lotes, não imagens individuais.
- Padronizar nomes dos arquivos .keras entre treino, checkpoint e ajuste fino.
- Para comparar gráficos, fixar a mesma paleta e os mesmos limites para todas
  as máscaras; tab10 com escala automática pode trocar cores entre imagens.

## Relação com o TCC e integração seguinte

A arquitetura U-Net/TFLite e as quatro classes correspondem à proposta. Ainda
precisamos implementar e validar:

1. Inferência em imagens locais, com o mesmo pré-processamento do treino, antes
   de depender da câmera. Imagens de teste precisam ser fornecidas pela equipe.
2. Pós-processamento da máscara e calibração: região de interesse, linha de
   referência, escala pixels/cm e transformação de coordenadas ao redimensionar.
   Rejeitar medições inválidas em vez de gerar níveis fictícios.
3. Fonte de dados de IA no coletor e contrato no backend/painel: imagem original,
   máscara, origem, versão do modelo, nível, validade e tempo de inferência.
4. Benchmark na Raspberry Pi 4, incluindo memória e tempo. O modelo tem cerca
   de 62 MB; tamanho em disco não corresponde ao consumo de RAM em execução.
5. Validação com régua física: erro absoluto médio, IoU por condição, tempo de
   resposta e testes de reconexão/alerta. Só depois substituir a fonte sintética.
6. Integrações previstas em FastAPI/Firebase/Storage/FCM e notificações, que não
   são fornecidas pelo notebook de IA.

O documento contém metas que precisam ser harmonizadas: inferência <= 200 ms
na seção 3.5.2 versus 380 ms na tabela 4; alerta <= 5 minutos nos requisitos
versus 3 minutos na seção 4.6; referências a Telegram e a e-mail/push. A perda
prevista é BCE + Dice, enquanto o notebook usa categorical cross-entropy.
Esses pontos devem ser registrados como decisões da equipe, não como resultados
já atingidos. Os números do capítulo 4 são expectativas, não validações reais.

## Ambiente local

Foi escolhido um ambiente isolado em IA/.venv, com Python 3.12 no Windows,
para não misturar bibliotecas de treinamento com as dependências do painel.
A instalação não configura a Raspberry remotamente. O runtime ARM64/Python 3.13
será validado no dispositivo na etapa de implantação; não copiar a .venv Windows.

O notebook pode ser aberto no JupyterLab, mas executar todas as células localmente
exige adaptar os caminhos do Colab e obter o dataset. Não é preciso retreinar
para utilizar o arquivo TFLite existente. Não instalar google.colab no Windows:
a montagem do Drive é uma integração do ambiente Colab.

Referência de instalação: https://www.tensorflow.org/install/pip

## Comandos no Windows

Execute a partir da raiz monitoramento_enchentes_publicacao:

```powershell
# Conferir as dependências do ambiente de IA
.\IA\.venv\Scripts\python.exe -m pip check

# Abrir o notebook para leitura e desenvolvimento
.\IA\.venv\Scripts\python.exe -m jupyterlab .\IA\Treinamento_IARAH.ipynb
```

Para recriar em outro computador Windows com Python 3.12 instalado, crie primeiro
IA/.venv usando o executável desse Python, depois instale IA/requirements.txt.
requirements-lock-windows-py312.txt registra também as dependências transitivas
instaladas nesta revisão. Não usar esse lock como instalação para Linux/ARM.
O diretório .venv já é ignorado pelo .gitignore do projeto.

## Verificação concluída

- Instalação concluída; pip check retornou "No broken requirements found".
- Importações de TensorFlow, NumPy, Matplotlib, scikit-learn, Pandas, Pillow e
  JupyterLab concluídas no ambiente isolado.
- Modelo carregado e executado com TensorFlow Lite/XNNPACK, usando duas threads.
- Entrada float32 [1, 256, 256, 3]; saída float32 [1, 256, 256, 4].
- Há tensores float16 no modelo, mas entrada e saída são float32, não INT8.
- Saída finita e probabilidades por pixel somando aproximadamente 1.
- Uma inferência inicial no Windows levou cerca de 1.378 ms, com entrada zerada.
  Esse tempo isolado não é benchmark da Raspberry nem validação de precisão.
- Resultado técnico e SHA-256 registrados em VERIFICACAO_MODELO.json.

O TensorFlow emitiu aviso de descontinuação de tf.lite.Interpreter; ele funcionou
nesta versão. Na implantação, avaliar o runtime LiteRT adequado à Raspberry.
A configuração padrão de cache do Matplotlib ficou sem permissão no ambiente
restrito de teste, e a biblioteca utilizou cache temporário automaticamente.
Nenhuma alteração foi feita no notebook, modelo, imagens, coletor ou painel.
