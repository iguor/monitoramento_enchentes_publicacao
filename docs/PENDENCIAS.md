# Pendências do projeto IARAH

Atualizado em 24/11/2026 (análise de campo, itens 13 e 14; itens 1, 2 e 3 concluídos; item 4 adiado para depois da banca; painel congelado até a banca de 25/11/2026). Lista para consulta; cada item vira um pedido ao Claude Code só quando o Igor decidir.

## Situação em 23/11/2026

- Repositório sem commits novos desde `2e267d1` (12/11/2026).
- Raspberry `pi-campo-01` desligada no sábado, 21/11/2026, às 17:50; será religada só na apresentação à banca.
- Intervalo de captura voltou a 120 s ao meio-dia de 14/11/2026 (antes esteve em 10 s e depois em 30 s, para a gravação do vídeo).
- Com a Pi desligada, a nuvem só guarda o que já foi gravado. Conferir no console se o Realtime Database está abaixo de 1 GB e o Storage abaixo de 5 GB (cotas sem custo do Blaze); acima disso, há cobrança mensal de armazenamento.

## Painel (pedido ao Claude Code em 23/11/2026)

1. ~~**Original na Galeria.**~~ **Concluído em 23/11/2026** (commit `5e3b99b`; conferido pelo Igor no painel publicado; ajustes de estimativa, unidades e versão na rodada seguinte). Em "Detalhes" há só a miniatura de 320 px, e o texto ainda diz "o original fica na Raspberry". Faltam: ver e baixar o original 1280 × 960, com nome de arquivo com id e hora de Brasília, e baixar os originais de um período de uma vez (para calibração e reprocessamento).
2. ~~**Caminho do original no Storage.**~~ **Concluído em 23/11/2026** (commit `5e3b99b`; conferido no painel publicado). Mostrar o caminho `originais/{dispositivo}/{data UTC}/{id}.jpg`. A pasta é pela data em UTC: capturas das 21:00 às 23:59 (Brasília) ficam na pasta do dia seguinte.
3. ~~**Calibração sobre a foto original.**~~ **Concluído em 23/11/2026** (commit `996192c`; conferido pelo Igor no painel publicado, sem salvar a calibração em `pi-campo-01`). Hoje a Configuração pede coordenadas no plano 256 × 256, e a conversão é feita à mão (manual, seção 5.1). Permitir marcar a referência, a linha d'água conhecida e a ROI nas coordenadas da foto original, com conversão automática para o plano 256.
4. **Períodos maiores que 7 dias.** **Adiado para depois da apresentação à banca** (decisão de 23/11/2026), para não mexer no cache e nas telas de período às vésperas da banca. Dashboard, Galeria e Logs devem aceitar qualquer período desde a primeira captura registrada, que vira a data mínima do seletor. Hoje há três travas: `MAX_PERIODO` de 7 dias em `painel/ui/periodo.py`, atalhos até 7 dias e corte de 7 dias no cache (`HistoryStore.MAX_AGE_MS`). Para ficar dentro da cota sem custo do Realtime Database (~360 MB/dia no Blaze): períodos longos lidos só em "Aplicar", sem recarga automática; gráfico agregado por hora ou dia; tabela paginada; data mínima obtida sem baixar o histórico.

## Painel, com mudança também na Pi ou na API

5. **Falha da câmera como evento.** Hoje a falha aparece só no heartbeat enquanto dura e não fica em Logs → Eventos do sistema (item 7 do pacote "robustez do coletor").
6. **Retenção na nuvem.** Sem limpeza, só a galeria chega a 1 GB em cerca de 87 dias (720 capturas por dia). Definir política para miniaturas, prévias e originais.
7. **Campo de hora no celular.** Em 23/11/2026 o campo de texto passou a aceitar só a hora completa (HH:MM ou HHMM) e a mostrar HH:MM ao aplicar; o calendário ficou limitado às datas com capturas. `MODO_HORA = 'texto'` porque o `st.time_input` não pôde ser conferido no celular. Testar e decidir.
8. **Regras do alerta por e-mail.** Revisar as decisões conservadoras de 11/11: aviso de "nível normalizado" também por e-mail, no máximo 1 alerta de teste por minuto, até 3 tentativas de envio.

## Raspberry e modelo

9. Restante do pacote "robustez do coletor": não regravar o `config.json` quando os valores forem iguais (e preservar a permissão), limpeza de prévias e VACUUM, contador de falhas da câmera, reset do USB da câmera, tratamento do HTTP 429.
10. Espaçar o heartbeat e a transação de `configuracoes`, responsáveis pela maior parte do upload da Pi.
11. Reprocessar offline os originais do campo com recorte e calibração pela parede de tijolos (fiadas medidas com trena, vegetação cortada no contato água/parede). **Antes de tudo (23/11):** a Pi e a API não enviam originais acima de 1.000.000 bytes (a Pi os marca como `ausente`). Se o lote de um dia de sol mostrar ausentes, esses originais grandes estão só no cartão da Pi e devem ser copiados para o PC assim que ela for religada, antes de qualquer outra operação (inclusive antes de religar os serviços ou de qualquer limpeza). Conferência de 23/11: no dia de sol de 15/11 (10:00 às 14:00), 121 imagens e 0 ausentes. **Escala provisória (23/11):** parede de tijolos (cinza, com musgo) estimada em 60 cm para 7 fiadas, pelo tamanho do tijolo (7 cm mais a argamassa), na captura `636ba137b1114566b446475c999e4557` (18/11 13:50), com marcas em (339, 617) e (341, 692), água em (330, 724) e ROI 300–380 × 650–770 (pixels da foto de 1280 × 960). O teste de resolução reprovou (12,5 px em 10 cm; mínimo de 23 px). A validação do nível em cm continua pendente de medida no local: trena na vertical sobre pelo menos 7 fiadas, perto da coluna X ≈ 340, e uma leitura manual do nível com data e hora. Nada foi salvo em `pi-campo-01`. **Enquadramento (análise de 24/11):** o suporte se acomodou nas primeiras ~24 h depois do T0 (cerca de 12 px na foto de 1280 × 960) e depois ficou estável dentro da resolução do método (4 px); um reprocessamento futuro deve considerar essa acomodação (calibração por posição de pixel no primeiro dia diferente da dos dias seguintes). Detalhes em `analise_campo/saidas/resumo.md`.
12. Gerar e medir na Pi a versão int8 do modelo final; avaliar a perda de IoU.

## Campo e documentação (TC II, versão da banca)

13. ~~Análise dos dados de campo (decisão de 18/11), pelo procedimento da seção 3.7 do TC II.~~ **Feita em 24/11/2026 com os dados do Firebase (sem acesso à Pi e sem originais):** `analise_campo/` e `analise_campo/saidas/resumo.md` (5.242 capturas de 14/11 11:52:27 a 21/11 17:36:19, disponibilidade de 99,9%, latência mediana de 14,7 s, inferência mediana de 5,05 s, gráficos para a apresentação). Falta, depois da banca, conferir com a seção 3.7 do TC II e decidir o que entra no texto.
14. Fatos a registrar (apurados em 24/11/2026 pelos dados do Firebase): **T0 = 14/11/2026 11:52:27** (id `3fdeee14a1514f69929a52b1a4cddcc5`, primeira captura com o enquadramento definitivo; instalação de 09:57:58 a 11:51:57); **fim = 21/11/2026 17:36:19**; intervalo de **30 s** até **14/11 12:16:47** (configuração de 120 s aplicada nesse horário, não às 12:00) e 120 s depois. Os intervalos de 10 s (123 vezes) e de 30 s aconteceram em 13/11, ainda em casa, pelo índice `galeria_tempos`; no campo, só 30 s (do T0 até 12:16:47) e 120 s. Queda de 15/11: capturas na fila de **05:12:30 a 13:24:31** (247, nenhuma perdida), conexão de volta por volta de **13:24** (primeira chegada da fila às 13:24:48; fila esvaziada às 13:31:07); evento `envio_atrasado` às 05:21:43 por falta de rede. **Causa da queda: falta registrar (Igor).**
15. Pendências do TC II listadas no relatório da consolidação de 19/11 (referências a conferir, aspas de Karavarsamis, frase sem fonte na 5.4, fonte das imagens do e-NOE, capturas novas para o Apêndice B, prompts arquivados).

## Acrescentadas depois

16. **Limite de 1 MB por original (23/11/2026).** Avaliar subir o limite de 1.000.000 bytes na Pi (`backend/envio_nuvem.py`, `LIMITE_ORIGINAL`) e na API (`api/main.py`), junto com o limite do painel (`ORIGINAL_MAX`) e o custo de Storage e de 4G. Depende da conferência dos ausentes num dia de sol (item 11).
17. **Quadro cinza depois do boot (depois da banca; achado da análise de campo de 24/11/2026).** Descartar ou marcar como inadequado o quadro cinza uniforme do primeiro ciclo depois de um boot: o diagnóstico atual não o detecta (o ruído fino passa no teste de nitidez), e em 19/11 21:42:14 ele deu 86% de "água". Na instalação, dois desses quadros geraram originais acima de 1 MB.
18. **Limites do diagnóstico de qualidade para a cena do campo (depois da banca).** Os limites provisórios (`QUALITY_LIMITS` em `ia/inference.py`: brilho de 40 a 220, até 5% de pixels saturados, laplaciano de pelo menos 50) marcaram 66,7% das capturas: 97 a 100% à noite, porque a cena iluminada tem brilho de 20 a 40, e de 16 a 59% de dia, por saturação do céu. Ajustar com base em `analise_campo/saidas/capturas.csv`. Mudança na IA: registrar em `ia/ALTERACOES_2026-10-16.md`.
