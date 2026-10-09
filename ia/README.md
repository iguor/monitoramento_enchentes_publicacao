# I.A.R.A.H. - Módulo de Inteligência Artificial

Módulo responsável pela segmentação semântica da lâmina d'água em imagens de rios urbanos, utilizando a arquitetura U-Net.

---

## 📋 Descrição

O módulo de IA recebe imagens capturadas por uma câmera fixa e retorna uma máscara segmentada com 4 classes:
- **0** - Fundo
- **1** - Vegetação
- **2** - Margem
- **3** - Água

A partir da máscara, o sistema calcula o nível da água (em pixels) e envia os dados para o backend.

---

## 🧠 Arquitetura do Modelo

| Item | Valor |
|------|-------|
| Arquitetura | U-Net (4 níveis de profundidade) |
| Entrada | Imagem RGB 256x256 |
| Saída | Máscara 256x256 com 4 classes |
| Parâmetros | ~31 milhões |
| Framework | TensorFlow 2.20 |
| Formato final | TensorFlow Lite (.tflite) |

---

## 📊 Dataset

| Item | Valor |
|------|-------|
| Total de imagens | 113 |
| Fonte | Dataset público (Kaggle) |
| Anotação | Manual no CVAT |
| Classes | 4 (Fundo, Vegetação, Margem, Água) |
| Divisão | 85% treino / 15% validação |

---

## 🏆 Melhor Modelo

**U-Net original - 4 classes - 256x256**

| Classe | IoU |
|--------|-----|
| Água | **0,70** |
| Margem | 0,32 |
| Vegetação | 0,04 |
| Fundo | 0,59 |

**Hiperparâmetros:**
- Otimizador: Adam (LR 0,001)
- Épocas: 50
- Batch size: 8
- Função de perda: Categorical Crossentropy
- EarlyStopping: patience 15


## Integração executável (09/10/2026)

O notebook e o modelo acima são a entrega original. A aplicação agora possui
inferência em `inference.py`, validação em `calibration.py` e execução isolada
em `analyze.py`. Veja [o manual de integração](../docs/INTEGRACAO_IA.md).
A medição em cm exige calibração; sem ela somente a segmentação é apresentada.
