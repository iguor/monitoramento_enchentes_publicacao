# Situação da entrega do TCC — 09/10/2026

Documento de apoio à revisão com o professor em 10/10/2026. Diferencia software
implementado, verificação local e validação experimental. Não substitui os ensaios
previstos no TCC 07_09_CC_2026_1.pdf.

## Requisitos funcionais (seções 3.3–3.5)

| Requisito | Situação atual | Evidência / próximo passo |
|---|---|---|
| Aquisição periódica | Implementada com fonte sintética e arquivos; adaptador CSI implementado | Agendador testado; câmera ainda ausente |
| Segmentação U-Net/TFLite | Executada localmente com o modelo recebido | ia/verify.py; quatro classes; SHA do modelo registrado |
| Medição em cm | Pós-processamento e calibração implementados | Teste geométrico conhecido; falta validação física |
| Persistência com timestamp | Implementada em SQLite e API local | Testes de persistência e reenvio idempotente |
| Comparação com limite crítico | Implementada com histerese | Testes de ativação e rearme de alerta |
| Notificações externas | Pendente | Não há e-mail/FCM enviado; Firebase será configurado em seguida |
| Dashboard e histórico 24 h | Implementados | Filtros, CSV, imagens, máscara e atualização de 10 segundos |
| Calibração manual | Implementada | Plano 256 x 256; escala, referência, ROI; gravação remota |
| Registro de desempenho do modelo | Implementado para inferência | Tempo e SHA do modelo por medição; falta avaliação por cenário |
| Operação offline | Implementada no coletor; fila local de uploads também persiste | Coletor tem retry periódico; uploads usam botão de reenvio |
| Sincronização após retorno | Implementada para API local | Reenvios não duplicam registros; Firebase ainda pendente |
| Perfis de acesso | Implementados no painel local | ADM/Visitante; migração para Firebase Authentication pendente |

## Requisitos não funcionais (seções 3.5.2 e 3.7)

| Meta | Resultado que pode ser declarado |
|---|---|
| Inferência <= 200 ms na Raspberry | Ainda não comprovada. Teste inicial no Windows ficou em cerca de 1,1 s; não é benchmark da Raspberry. |
| Alerta <= 5 minutos | Evento local funciona; entrega de notificação externa não foi testada. |
| Disponibilidade >= 99% | Serviços e recuperação implementados; falta medir em operação prolongada. |
| Erro médio <= 5 cm | Cálculo implementado, sem dataset de alturas conhecidas/régua para medir erro real. |
| Autenticação | Login e perfis locais testados; ainda não é autenticação Firebase. |
| Versionamento Git | Estrutura e arquivos prontos para revisão/commit pelo responsável. |

## Validação realizada nesta etapa

As suítes abrangem coletor, painel, controle/backup e IA. Há testes com API HTTP
local real e bancos temporários para confirmar o caminho de gravação e consulta.
O teste da interface registra uma medição com resultado de inferência controlado,
confere sua presença no Dashboard e o carregamento da máscara na Home.

Separadamente, o modelo TFLite REAL foi carregado e executado com LiteRT 2.3.0.
O resultado gerou máscara e recusou medição sem calibração. O pré-processamento
foi comparado com tf.image.resize, com tolerância absoluta de 2e-6.

Isso verifica componentes e integração; não constitui avaliação de acurácia com
fotografias anotadas. O conjunto original não foi recebido. Os CSVs do colega
informam IoU de água 0,6987, não medido novamente nesta etapa.

Comandos reproduzíveis:

```powershell
.\ia\.venv\Scripts\python.exe -m pip check
.\ia\.venv\Scripts\python.exe deploy/verificar.py
.\ia\.venv\Scripts\python.exe ia/verify.py
```

## Roteiro sugerido para apresentar o protótipo

1. Executar Iniciar IA local.cmd e fazer login como ADM.
2. Mostrar Análise IA com uma imagem original fornecida pela equipe.
3. Apresentar a máscara, o tempo de inferência e o controle de calibração.
4. Se houver referência física, registrar uma estimativa válida e mostrar histórico,
   CSV e máscara. Com escala ilustrativa, identificar o resultado como ensaio de
   software, sem afirmar precisão física.
5. Demonstrar que calibração ausente não produz uma medição fictícia.
6. Apresentar o fluxo offline já ensaiado com a Raspberry e os testes automatizados.
7. Explicar a matriz acima e o plano até a entrega definitiva em novembro.

## Pendências prioritárias após a integração local

1. Configurar Firebase Authentication, Realtime Database e Storage; integração e
   autorização por usuário/dispositivo, preservando a fila offline.
2. Configurar os canais de notificação e registrar tentativas/entregas.
3. Obter as imagens/máscaras originais e confirmar proveniência do modelo e divisão
   de treino/validação. Testar com as imagens do local de instalação.
4. Instalar o runtime na Raspberry, medir memória/latência e ajustar o modelo caso
   o requisito de tempo não seja atingido.
5. Conectar câmera, calibrar com régua, coletar dados por condição de iluminação e
   chuva e medir IoU, erro absoluto médio e taxa de sucesso dos alertas.
6. Ensaiar operação contínua e em campo conforme metodologia.

## Ajustes a discutir no texto do TCC

- A seção 3.5.2 pede inferência <= 200 ms, mas a tabela 4 prevê 380 ms.
- O resumo/meta ideal cita erro < 3 cm; os requisitos adotam <= 5 cm.
- Há referências a alertas em 5 minutos e em 3 minutos, e a Telegram versus e-mail/FCM.
- O texto propõe BCE + Dice, mas o notebook usa categorical cross-entropy.
- Os valores do capítulo 4 são expectativas, não resultados experimentais já obtidos.
- A arquitetura prevista usa FastAPI/Firebase/Cloud Run; a entrega local atual usa
  HTTPServer/SQLite. Registrar a etapa de prototipagem e planejar a migração.

A entrega local funcional não deve ser descrita como atendimento integral de
100% das metas do TCC: hardware, serviços externos e desempenho precisam de
validação específica. O objetivo desta etapa é fornecer uma base executável e
verificável para essa validação.

### Resultado da execução final

Em 09/10/2026: **28 testes passaram** — 11 do coletor, 11 do painel, 3 de
controle/backup e 3 da integração de IA. `pip check` não encontrou conflitos.
Também passaram a execução do modelo com LiteRT e a chamada real do analisador
em subprocesso pelo serviço do painel. O modelo original foi preservado.

A execução no hardware Raspberry e a captura CSI não foram realizadas nesta
verificação. Os testes de geometria usam superfícies controladas; não são dados
experimentais de um rio. Nenhum resultado foi enviado ao Firebase.
