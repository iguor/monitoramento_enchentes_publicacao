# Teste de campo do pi-campo-01: resumo dos dados

Análise de 24/11/2026, feita só com leituras do Firebase (Realtime Database), sem acesso à Raspberry e sem baixar originais. Horários de Brasília. Números gerados por `analise_campo/etapa2_analise.py` (arquivo `numeros.json`).

**Dados lidos:** `galeria_tempos`, `analises` e `eventos` de `pi-campo-01`, e 397 miniaturas buscadas por id. Ao todo, ~14,9 MB de download do RTDB.

## 1. Período

| | |
|---|---|
| T0 (primeira captura com o enquadramento definitivo) | **14/11/2026 11:52:27** (id `3fdeee14a1514f69929a52b1a4cddcc5`) |
| Fim (última captura antes do desligamento das 17:50) | **21/11/2026 17:36:19** |
| Duração | 173,7 h (7 dias, 5 h e 44 min) |
| Instalação (contexto, fora das estatísticas) | 14/11 09:57:58 a 11:51:57: 60 capturas, enquadramento mudando, mãos ou pano na frente da lente às 10:00 e às 11:40 |
| Antes da instalação | capturas em casa de 11/11 23:46 a 13/11 20:10 (fora do campo) |

- **Como o T0 foi escolhido:** pela correlação das miniaturas com a captura de referência de 18/11 13:50. Na captura de 11:52:27, a correlação das bordas sobe de 0,04 para 0,33 e não volta mais.
- **Enquadramento:** houve acomodação do suporte nas primeiras ~24 h, cerca de 12 px na foto de 1280 × 960, e depois ficou estável dentro da resolução do método (4 px). Não houve câmera mexida de uma vez. As quedas isoladas de correlação (16/11 16:00, 19/11 09:00 e 16:00) são mudanças de sol e sombra.

## 2. Resultados

### Capturas e disponibilidade

- **Capturas no campo:** 5.242. O índice da galeria e as análises têm exatamente os mesmos ids, sem nenhum faltando num deles.
- **Disponibilidade:** 5.242 capturas feitas para 5.248 esperadas, ou seja, **99,9%**. O cálculo usa o intervalo vigente em cada trecho, segundo os eventos `config_aplicada`:

| Trecho | Intervalo | Esperadas | Feitas |
|---|---|---|---|
| 14/11 11:52:27 – 12:16:47 | 30 s | 48 | 49 |
| 14/11 12:16:47 – 21/11 17:36:19 | 120 s | 5.200 | 5.193 |

- **Troca para 120 s:** aplicada às **12:16:47** de 14/11 (evento `config_aplicada`), e não às ~12:09.
- **Lacuna maior que 5 min:** só uma, **19/11 de 21:36:45 a 21:42:14 (5,5 min)**, depois de um reinício (evento `reinicio_sincronizador` às 21:35:15).
- **Capturas perdidas isoladas:** 5, com intervalo de 240 a 245 s em vez de 120 s, em 18/11 ~20:02, 19/11 ~01:22, 19/11 ~06:10, 21/11 ~14:46 e 21/11 ~15:00. Nenhuma gerou evento e a causa não foi verificada. Hoje a falha de câmera não vira evento (item 5 do PENDENCIAS), então os dados não permitem distinguir entre as causas possíveis.
- **Fim do período:** entre a última captura (17:36:19) e o desligamento (17:50) não há captura registrada. A causa não foi verificada.

### Queda de conexão de 15/11

- **Início:** a última captura enviada normalmente foi às 05:10:30. A partir das 05:12:30, as capturas foram para a fila local.
- **Evento:** `envio_atrasado` às 05:21:43, com o motivo "GET /v1/configuracao sem rede (ConnectionError)".
- **Fim:** a conexão voltou por volta das **13:24**. A primeira captura da fila chegou à API às 13:24:48 e a última às 13:31:07, e às 13:26:31 a Pi já voltava a enviar na hora.
- **Capturas offline:** **247**, de 05:12:30 a 13:24:31, todas feitas sem rede e enviadas depois. Nenhuma se perdeu, e todas chegaram com o horário da captura.
- **Tempo na fila:** mediana de 4,2 h e máximo de 8,2 h.
- **Causa, informada pelos autores:** queda da internet da operadora do Wi-Fi da casa onde o pi-campo-01 estava instalado. No campo, a Pi usava esse Wi-Fi, não um modem 4G. Não houve falha da Raspberry. Os dados só mostram a falta de rede (evento `envio_atrasado` e capturas na fila); a causa vem do relato dos autores, não de um registro do sistema.

### Latência (da captura até a chegada à API)

| | Capturas | Mediana | p95 | Máximo |
|---|---|---|---|---|
| Envio normal | 4.995 | **14,7 s** | **21,6 s** | 277 s |
| Fila de 15/11 | 247 | 4,2 h | 7,8 h | 8,2 h |

Dos envios normais, só 2 passaram de 120 s, ambos logo depois de a fila esvaziar.

### Dia e noite

- **Critério:** o brilho médio da imagem inteira calculado pela Pi (`quality.brightness_mean`, de 0 a 255), com **noite quando o brilho é menor que 60**.
- **Por que 60:** a distribuição tem dois grupos, um de noite com a cena iluminada por luz artificial (20 a 40: 2.021 capturas) e outro de dia (120 a 160: 2.603). Entre 40 e 120 há só 141 capturas (amanhecer e anoitecer), e o corte cai nesse vale.
- **Resultado:** 3.012 capturas de dia e 2.230 de noite.

### Qualidade (diagnóstico da Pi, com limites provisórios)

- **Inadequadas:** **3.499 de 5.242 (66,7%)**.
  - **Noite:** 97% a 100% em todos os dias. Motivos: "escura, desfocada ou sem textura" (2.162), "escura" (34) e "desfocada ou sem textura" (16).
  - **Dia:** de 16% (14/11, só a tarde) a 59% (20/11). Motivos: "saturada" (1.286) e "desfocada ou sem textura" (1).
- **Limites usados pela Pi** (`QUALITY_LIMITS` em `ia/inference.py`, marcados como provisórios): brilho de 40 a 220, até 5% de pixels saturados e nitidez (variância do laplaciano) de pelo menos 50.
- **Quadros cinza do primeiro ciclo depois de um boot:**
  - Nas miniaturas, há 7 quadros cinza uniformes, sem cena: 13/11 06:42:41 e 20:10:12 (em casa), 14/11 09:57:58, 10:17:19, 11:10:28 e 11:29:27 (instalação) e **19/11 21:42:14 (campo)**.
  - O do campo **não foi marcado como inadequado** (brilho 103, laplaciano 9.152). Dos 4 da instalação, 2 foram marcados como "saturada" e 2 não.
  - O cinza uniforme tem muito ruído fino, por isso o laplaciano alto passa pelo teste de nitidez.
  - Dois deles, 09:57:58 e 11:29:27, geraram originais de 2.263.022 e 1.673.793 bytes, acima do limite de 1.000.000 bytes da Pi e da API, então não foram para o Storage.
  - O quadro de 19/11 21:42:14 deu 86% de "água" e ficou fora das estatísticas de água.
- **Quadros pretos (brilho abaixo de 5):** 110 capturas, todas marcadas como inadequadas, sempre ao anoitecer:

| Noite | Início | Fim | Capturas |
|---|---|---|---|
| 15/11 | 18:46 | 18:54 | 5 |
| 16/11 | 18:46 | 20:40 | 58 |
| 17/11 | 18:42 | 19:14 | 17 |
| 19/11 | 18:48 | 19:06 | 10 |
| 20/11 | 18:28 | 19:06 | 20 |

  Em 20/11 o trecho vai das 18:28 às 19:06; os quadros das 18:56 às 19:04 vistos na Etapa 1 fazem parte dele. É provável falta de luz no local, mas a causa não foi verificada. Como o mesmo padrão aparece ao anoitecer em 5 das 7 noites, pode ser o intervalo entre o fim da luz do dia e o acendimento da luz artificial que ilumina a cena.

### Fração de água (`water_fraction` gravada pela Pi)

Sem o quadro cinza de 19/11 21:42:14.

| | Mínimo | Mediana | Máximo |
|---|---|---|---|
| Dia | 0% | **8,0%** | 51,8% (20/11) |
| Noite | 0% | **0,5%** | 16,6% (16/11) |

| Data | Dia: mín / mediana / máx | Noite: mín / mediana / máx |
|---|---|---|
| 14/11 | 0,0 / 6,9 / 37,6% | 0,0 / 0,1 / 2,8% |
| 15/11 | 0,0 / 6,7 / 39,7% | 0,0 / 0,1 / 3,4% |
| 16/11 | 0,4 / 5,7 / 36,5% | 0,0 / 0,5 / 16,6% |
| 17/11 | 0,0 / 9,7 / 45,8% | 0,0 / 0,2 / 10,4% |
| 18/11 | 0,5 / 9,7 / 41,7% | 0,0 / 0,3 / 8,2% |
| 19/11 | 0,1 / 7,0 / 48,2% | 0,0 / 1,0 / 9,5% |
| 20/11 | 0,1 / 11,0 / 51,8% | 0,0 / 1,9 / 8,7% |
| 21/11 | 0,0 / 8,5 / 36,0% | 0,4 / 3,8 / 7,0% |

As linhas usam a data do calendário. A "noite" de cada data junta a madrugada e o início da noite.

### Inferência na Raspberry Pi 4 (U-Net ResNet50, TFLite, 384 × 384)

- **Tempo:** mediana de **5,05 s**, p95 de **5,32 s**, mínimo de 4,88 s e máximo de 5,79 s.
- **Padrão diário:** cerca de 4,95 s de madrugada e 5,3 s à tarde.

### Eventos do sistema

| Hora | Evento | Fase |
|---|---|---|
| 14/11 09:57:59, 10:25:29, 10:25:31, 11:04:56 | reinício do sincronizador | instalação |
| 14/11 10:00:58 / 11:41:00 / 11:51:15 | configuração aplicada: 30 s / 120 s / 30 s | instalação |
| 14/11 12:16:47 | configuração aplicada: 120 s | campo |
| 15/11 05:21:43 | envio atrasado (sem rede) | campo |
| 19/11 21:35:15 | reinício do sincronizador | campo |

- Não há eventos de tensão baixa nem de falha de envio no período. A tensão fica no heartbeat, que não foi lido nesta análise.
- **Horário confiável:** **0 de 5.242** capturas com `horario_confiavel = false`.
- **Originais:** mediana de 390 KB (427 KB de dia e 317 KB de noite) e máximo de 606 KB. Nenhum original do campo passou de 1.000.000 bytes.

## 3. Interpretação

- **Aquisição e envio:** funcionaram de forma contínua por 7 dias, com 99,9% das capturas esperadas.
- **Queda de 15/11:** a fila local guardou as 247 capturas das ~8 h sem rede, e elas chegaram à nuvem com o horário certo. Os dados do campo não perderam capturas por falta de conexão.
- **Latência fora da queda:** ~15 s na mediana, bem abaixo dos 120 s do ciclo.
- **Qualidade:** o diagnóstico com limites provisórios marca quase todas as capturas noturnas e cerca de 40% das diurnas. Os limites ainda não estão ajustados para esta cena:
  - à noite, a cena iluminada tem brilho de 20 a 40, abaixo do mínimo de 40;
  - de dia, o céu e as áreas claras passam de 5% de pixels saturados.
  - Os quadros cinza depois do boot não são detectados pelo diagnóstico atual.
- **Fração de água:** tem ciclo diário marcado. Fica perto de zero à noite e alta perto do meio-dia, ao contrário do que se esperaria de um nível de água real, que não muda com a hora do dia. Isso indica que a segmentação responde à iluminação (reflexos e sombra), além da água.
- **Inferência:** ~5 s por imagem, pequena em relação ao ciclo de 120 s. A variação diária de ~0,3 s talvez venha da temperatura do processador, que não foi analisada aqui.

## 4. O que não pode ser afirmado

- **A fração de água não é nível em centímetros.** É a proporção da imagem classificada como água, e varia com a iluminação, as sombras, os reflexos e a vegetação.
- **Não há medida de nível nem validação em cm.** A calibração ficou desligada (`calibrated = false`, "Calibração não confirmada"), não houve leitura manual do nível no local e a escala provisória da parede de tijolos reprovou no teste de resolução (12,5 px em 10 cm, para um mínimo de 23 px).
- **Não é possível dizer se houve cheia ou variação de nível no período** a partir destes dados.
- **O diagnóstico de qualidade não diz se a imagem é aproveitável.** Os limites são provisórios e não foram validados para esta cena.
- **Causas não verificadas:** as 5 capturas perdidas isoladas, os quadros pretos ao anoitecer, o fim das capturas às 17:36 e o padrão diário da inferência. A causa da queda de 15/11 (internet da operadora do Wi-Fi da casa) foi **informada pelos autores**, sem registro independente nos dados.
- **Desempenho da segmentação no campo:** não há máscaras de referência das imagens do campo, então nenhuma métrica de acerto (IoU) foi calculada sobre elas.

## 5. Arquivos

- **`capturas.csv`:** uma linha por captura, com id, hora de Brasília, dia ou noite, brilho, `water_fraction`, `imagem_inadequada`, motivo, `inference_ms`, latência, se passou pela fila, chegada, horário confiável e tamanho do original.
- **`lacunas.csv`:** a lacuna de 19/11 e o trecho sem envio de 15/11.
- **Gráficos (1600 × 900):**
  - `g1_fracao_de_agua.png`
  - `g2_capturas_por_hora.png`
  - `g3_latencia.png`
  - `g4_inadequadas_por_dia.png`
  - `g5_inferencia.png`
- **Etapa 1:**
  - `etapa1_t0.png`
  - `etapa1_enquadramento.png`
  - `etapa1_quedas.png`
  - `etapa1_amostras.csv`
