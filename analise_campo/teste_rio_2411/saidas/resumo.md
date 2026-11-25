# Teste no rio de 24/11/2026 (pi-campo-01): resumo

Análise de 24/11/2026, feita só com leituras: o Realtime Database (`galeria_tempos`, `analises`, `eventos` e `configuracoes` do `pi-campo-01`, no dia 24/11) e os originais das janelas no Cloud Storage. A Raspberry não foi acessada, e nada foi gravado. Horários de Brasília.

**Volume:** ~24 MB no total (0,25 MB do RTDB e 101 originais, 25,2 MB do Storage).

**Reprodução:**
- `leitura.py` e `figuras.py` rodam no `.venv-analise`.
- `reprocessar.py` roda no `.venv-otimizar`, que tem o runtime TFLite.
- Números completos em `numeros_2411.json`.

## 1. Janelas

| Janela | Cenário | Início | Fim |
|---|---|---|---|
| P1 | posição 1 | 17:14:14 | 17:27:44 |
| P2 | posição 2 | 17:31:14 | 17:45:14 |
| P3 | posição 3 | 17:46:44 | 17:58:44 |
| P4a | posição 4, câmera à direita | 17:59:44 | 18:04:45 |
| P4b | posição 4, câmera à esquerda | 18:12:45 | 18:15:45 |
| Pote | pote com régua ao fundo | 18:20:05 | 18:23:05 |

O dia teve **137 capturas**, de 17:04:15 a 18:23:35. **101** caem nas janelas, e **36 ficaram fora** e foram descartadas (montagem e troca de posição). O índice da galeria e as análises têm os mesmos 137 ids.

## 2. Resultados

### Por posição (valores gravados pela Pi)

| Janela | Capturas | Intervalo | Água: mín / mediana / máx | Inadequadas | Inferência (mediana) | Latência (mediana) |
|---|---|---|---|---|---|---|
| P1 | 27 | 30 s | 69,5 / **69,9** / 83,0% | 24 (desfocada ou sem textura) | 5,27 s | 15,0 s |
| P2 | 28 | 30 s | 51,8 / **57,2** / 60,8% | 0 | 5,07 s | 14,9 s |
| P3 | 24 | 30 s | 29,5 / **30,3** / 31,1% | 24 (saturada) | 5,05 s | 15,2 s |
| P4a | 10 | 30 s | 38,4 / **38,9** / 39,7% | 10 (saturada) | 5,32 s | 17,3 s |
| P4b | 6 | 30 s | 72,3 / **73,2** / 74,4% | 6 (5 desfocada, 1 saturada) | 5,21 s | 13,9 s |
| Pote | 6 | 30 s | 76,9 / **88,9** / 97,5% | 6 (desfocada ou sem textura) | 4,99 s | 16,0 s |

- **Modelo:** todas as análises usam `unet_iarah_resnet_final.tflite` (SHA `9f70282ac01183f0…`).
- **Horário confiável:** em todas as 101 capturas.
- **Calibração:** nenhuma captura calibrada (`calibrated = false`, "Calibração não confirmada; apenas segmentação disponível"). **Não há `nivel_cm`**, então não há tabela de nível para comparar com a régua.

### Reprocessamento no PC

- **Como:** os 101 originais foram reprocessados com o modelo final, por `IARAH_MODEL` (o mesmo caminho da Análise IA do painel desde o commit `21a5f29`), e com a calibração salva no Firebase.
- **Resultado:** a % de água ficou **igual** à gravada pela Pi em todas as capturas. A maior diferença foi de 1,1 × 10⁻¹⁴ ponto percentual, só arredondamento numérico.
- **Por que nada muda:** o mesmo modelo foi usado nos dois lugares, e a fração de água sai do `argmax` das 4 classes, sem depender da calibração.

### Qualidade

O diagnóstico da Pi usa limites provisórios: brilho de 40 a 220, até 5% de pixels saturados e nitidez (variância do laplaciano) de pelo menos 50.

| Janela | O que aconteceu |
|---|---|
| P1 | nitidez de 37 a 58 (mediana 42): quase todas abaixo de 50 |
| P2 | nitidez de 144 a 205 e saturação de 1,6 a 4,7%: nenhuma marcada |
| P3 | 15 a 18% de pixels saturados (céu claro no quadro) |
| P4a | 11 a 15% de pixels saturados |
| P4b | nitidez em torno de 43 |
| Pote | nitidez de 2 a 4: imagem quase sem textura |

O brilho ficou entre 82 e 157 em todas as janelas. Nenhuma captura foi marcada como "escura".

### Eventos do dia

| Hora | Evento | Detalhe |
|---|---|---|
| 17:14:30 | configuração aplicada | intervalo de 30 s, limite de 100 cm |
| 18:14:34 | reinício do sincronizador | dentro de P4b; o aviso chegou à nuvem às 18:19:23; as capturas de P4b continuaram a cada 30 s |

## 3. O que as figuras mostram

- **`r1_posicoes.png`:** a captura de % de água mediana de cada posição, com o original, todas as classes e as 4 camadas.
  - A água (azul) ocupa a parte de baixo da imagem em todas as posições.
  - A mata acima da água foi classificada quase toda como **Fundo**, e quase nada como Vegetação (no máximo 1,2%).
- **`r2_agua_no_tempo.png`:**
  - Dentro de cada posição, a % de água fica quase constante: P3 e P4a variam menos de 2 pontos.
  - A % muda muito de uma posição para outra (de 30% a 73%), porque depende do enquadramento.
  - As duas primeiras capturas de P1 (17:14:14 e 17:14:44) estão em ~83% e caem para ~70% a partir de 17:15:14. A causa não foi verificada; pode ter sido um ajuste da câmera no começo da janela.
- **`r3_agua_por_posicao.png`:** a mesma informação por posição (mínimo, mediana e máximo). P2 tem a maior dispersão (51,8 a 60,8%).
- **`r4_pote.png`:** no pote com régua ao fundo, a IA classificou 87,5% da imagem como água, incluindo a parede plástica do pote. O modelo não separa a água da parede neste cenário, fora do tipo de imagem em que foi treinado.
- **`r5_qualidade.png`:** as marcações de inadequada mudam com a posição.
  - P1, P4b e o pote ficam abaixo da nitidez mínima.
  - P3 e P4a passam do limite de saturação.
  - P2 não é marcada.
  - Como a % de água de P3 e P4a ficou estável, a marcação "saturada" não indica, sozinha, falha da segmentação.

## 4. O que não pode ser afirmado

- **A % de água não é nível em centímetros.** É a área da imagem classificada como água, e depende do enquadramento: a mesma margem deu de 30% a 73% conforme a posição da câmera.
- **Não há nível em cm validado.** A calibração está desligada, nenhuma análise tem `nivel_cm` e não houve comparação com leitura da régua.
- **Os resultados valem só para este teste:** um dia, um local e poucos minutos por posição (de 3 a 14 min, de 6 a 28 capturas), sem variação de nível no período.
- **Não há medida de acerto da segmentação (IoU)**, porque não existem máscaras de referência destas imagens. As figuras mostram o que o modelo marcou, não se está certo.
- **O pote mostra uma limitação** do modelo, não um defeito do sistema de captura.
- **Causas não verificadas:** a queda de 83% para 70% no início de P1 e o reinício do sincronizador às 18:14.

## 5. Configuração salva hoje (o que a Pi aplica quando for ligada)

`configuracoes/pi-campo-01`, revisão `76f72879bc9d4a6082aef3a608a83b27` (a mesma aplicada pela Pi às 17:14:30):

| Campo | Valor |
|---|---|
| Intervalo de coleta | **30 s** |
| Limite crítico | **100 cm** |
| Histerese | 10 cm |
| Calibração | **desligada** (`enabled: false`) |
| `pixels_per_cm` | 2,5 |
| `reference_y` | 220 |
| `reference_level_cm` | 0 |
| ROI | [64, 16, 192, 240] |
| `min_confidence` | 0,55 |

Os valores de calibração são os padrão de `ia/calibration.py`. Com a calibração desligada, a Pi só faz segmentação, sem nível nem alerta.

## 6. Arquivos (`analise_campo/teste_rio_2411/saidas/`)

- `capturas_2411.csv`: as 101 capturas das janelas, com janela, id, hora, `water_fraction`, brilho, saturação, nitidez, `imagem_inadequada`, motivo, `inference_ms`, `calibrated`, `reason`, `nivel_cm` (vazio), latência, chegada, horário confiável e tamanho do original.
- Figuras: `r1_posicoes.png`, `r2_agua_no_tempo.png`, `r3_agua_por_posicao.png`, `r4_pote.png` e `r5_qualidade.png`, todas em 1600 × 900.
- `numeros_2411.json`.
