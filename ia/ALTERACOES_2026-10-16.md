# Revisão da IA — alterações de 16/10/2026

Revisão feita com apoio de IA (Claude), a pedido dos autores. Nenhum arquivo de treino, dataset,
notebook, modelo (`unet_iarah_model.tflite`) ou resultado do Nathan foi alterado ou apagado.

## Arquivos novos
| Arquivo | Para que serve |
|---|---|
| `ia/validar_modelo.py` | Reconstrói a divisão treino/validação (seed 42), mede o IoU do modelo TFLite e das condições simuladas; opção `--varredura`. Gera `RESULTADOS_TESTES/divisao_treino_validacao.csv` e `validacao_reproduzida.csv`. |
| `ia/converter_mascaras.py` | Script de conversão RGB (CVAT) para índices 0 a 3 que faltava no repositório. Confere as 113 máscaras e interrompe se achar cor desconhecida. |
| `ia/Masks_RGB_TCC/` | Máscaras coloridas na convenção do TCC (Fundo preto, Vegetação verde, Margem marrom, Água azul), geradas a partir das originais. |
| `ia/benchmark.py` | Mede o tempo de inferência por número de threads na Raspberry. Ainda não executado na Pi. |
| `ia/ALTERACOES_2026-10-16.md` | Este relatório. |

## Arquivos alterados
| Arquivo | Mudança | Motivo |
|---|---|---|
| `segmentation_media.py` | Cor do Fundo de (35, 45, 65) para preto (0, 0, 0). `layers()` continua reconhecendo a cor antiga. | O TCC (3.2.2) descreve Fundo preto, Vegetação verde, Margem marrom e Água azul. Análises já gravadas no Firebase continuam lidas corretamente. |
| `ia/inference.py` | `num_threads` deixou de ser fixo em 2: usa `IARAH_THREADS` (1 a 16) ou até 4 núcleos. | A Raspberry Pi 4 tem 4 núcleos e a inferência leva cerca de 7 s. Ganho ainda não medido; para voltar ao valor anterior, defina `IARAH_THREADS=2`. |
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
- Tempo de inferência de cerca de 7 s na Pi contra a meta de 200 ms: exige modelo menor (retreino) ou quantização; medir com `ia/benchmark.py`.
- `estimate()` assume uma vista vertical (parede ou régua) para converter a borda da água em centímetros.
- Notebook: `.numpy()` dentro de `Dataset.map` (chuva), brilho aplicado antes da normalização e nomes de checkpoint diferentes, descritos em `ANALISE_E_AMBIENTE.md`.
