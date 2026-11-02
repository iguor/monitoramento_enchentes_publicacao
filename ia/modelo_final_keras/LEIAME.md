# Modelo final do Nathan em formato Keras

U-Net com codificador ResNet50, entrada 384 x 384 com pixels de 0 a 255 e `preprocess_input` da ResNet50 embutido no modelo.

## Origem

- Enviado pelo Nathan em 28/10/2026 como `unet_iarah_resnet_final.keras` (pasta descompactada), guardado no Windows em `C:\Users\fabia\Downloads\final-keras\unet_iarah_resnet_final.keras`.
- Salvo pelo Keras 3.13.2 em 25/10/2026 às 21:10:56 (`metadata.json`).
- Código de treino: `ia/nathan/notebook_modelo_final_2026-10-28.txt`. Respostas do Nathan sobre escala, divisão e IoU: `ia/nathan/respostas_nathan_2026-10-28.txt`.
- Versão TFLite usada na Raspberry: `ia/unet_iarah_resnet_final.tflite`, com contrato em `ia/unet_iarah_resnet_final.json`.

## Arquivos e SHA-256

| Arquivo | Onde está | Bytes | SHA-256 |
|---|---|---|---|
| `config.json` | nesta pasta (Git) | 189.674 | `68fddc67a0b24645566de4df837733908cac1ca9922d18988846898344fc647b` |
| `metadata.json` | nesta pasta (Git) | 64 | `f6031d61eeb050f8d6fceff40e80125151838ecc178ea02588777b9387cd3064` |
| `model.weights.h5` | Release `modelo-final-2026-10-28` do GitHub | 492.128.828 | `d244be07e4623a3d8a92fa2043984c5d8a00eb69ce2a9be51251d4a635f2c075` |
| `unet_iarah_resnet_final.tflite` | `ia/` (Git) e Release, como segunda cópia | 81.878.260 | `9f70282ac01183f0db2fe14307ea94fa7e129286fa1182ddff5310dec988be4f` |

O `model.weights.h5` (492 MB) não está no Git: o GitHub recusa arquivos acima de 100 MB. Ele fica anexado ao Release `modelo-final-2026-10-28` do repositório privado.

Esta pasta é guardada byte a byte (`.gitattributes` com `-text`), para que os SHA-256 acima continuem valendo no Windows.

## Como baixar e conferir os pesos (PowerShell, na raiz do repositório)

```
gh release download modelo-final-2026-10-28 -p model.weights.h5 -D ia\modelo_final_keras
(Get-FileHash ia\modelo_final_keras\model.weights.h5 -Algorithm SHA256).Hash
```

O hash deve ser igual ao da tabela (o PowerShell mostra em maiúsculas). Não faça commit do `model.weights.h5`: ele está no `.gitignore`.

## Como montar o `.keras` de novo

O `.keras` é um zip sem compressão com `config.json`, `metadata.json` e `model.weights.h5` na raiz. `ia/avaliar_modelo_final.py --keras <pasta>` aceita a pasta com os três arquivos e monta o zip sozinho (exige o `.venv-otimizar`).

## Ressalvas registradas a partir das respostas do Nathan

- O modelo final foi treinado com as 320 imagens, com uma divisão nova de 272 para treino e 48 para validação (`random_state=42`). Parte das 17 imagens da divisão antiga entrou no treino, então o IoU medido nelas (Água 0,8261) é otimista e não vale como validação.
- O IoU informado por ele (Água 0,8382) foi calculado com `dataset.take(20)`, que pega lotes de 4 imagens, e com o aumento de dados (flip e brilho aleatórios) ativo também na validação. Para refazer a avaliação de forma determinística, falta a lista das 48 imagens de validação (`lista_validacao_final.csv`, no Drive do Nathan).
