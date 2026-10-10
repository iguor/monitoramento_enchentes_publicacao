# Monitoramento de enchentes — IARAH

Painel Streamlit e coletor Raspberry Pi para estudar a estimativa do nível da água
com visão computacional. O projeto integra segmentação U-Net/TFLite, calibração,
armazenamento SQLite, sincronização offline e visualização pela API local.

**Atualização de 10/10/2026:** instalação completa da IA, API e painel na Raspberry,
login Firebase (perfil ADM/Visitante por claim) e cópia do painel preparada para Streamlit Cloud.
Firebase já recebe análises; as quatro últimas imagens e máscaras têm prévias
remotas para consulta mesmo com a Raspberry desligada. A Home separa fundo,
vegetação, margem e água. Câmera física, calibração em centímetros e desempenho
real na Pi ainda dependem da validação no equipamento. Notificações externas
continuam pendentes.

Para instalar hoje, siga o [guia de instalação na Raspberry e publicação](docs/RASPBERRY_COMPLETA.md).
Na nuvem (Streamlit Cloud) o acesso é somente por contas do Firebase Authentication; não há senha compartilhada no código.

## Começar pelo computador

Abra **Iniciar IA local.cmd** na pasta do projeto. Ou, no PowerShell dessa pasta:

```powershell
.\ia\.venv\Scripts\python.exe deploy/local.py
```

Acesse http://localhost:8510. O comando inicia uma API local na porta 8010 e o
painel na porta 8510. Não exige Raspberry, câmera, Firebase ou túnel SSH.
Pressione Ctrl+C no terminal para encerrar os dois processos.

O ambiente de IA já foi instalado no computador de desenvolvimento. Em outra
máquina Windows com Python 3.12, crie `ia/.venv` e instale `ia/requirements.txt`.
Não copie ambientes virtuais entre máquinas. Para trabalhar apenas no painel,
permanece disponível `requirements.txt` na raiz e `streamlit run app.py`.

### Acesso

| Perfil | E-mail | Senha inicial do protótipo |
|---|---|---|
| Administrador | adm@demo.com | Adm@12345 |
| Visitante | visitante@demo.com | Visita@12345 |

O administrador acessa todas as telas. O visitante consulta Home, Dashboard,
Informações do Dispositivo e Logs. Usuários, sessões e alterações de contas deste
modo são mantidos pelo backend local da sessão do painel; não são contas Firebase.

## Como usar

### Análise IA

Disponível para administradores. Envie uma imagem PNG/JPEG original, processe e
compare a entrada, a segmentação e a sobreposição. O modelo classifica fundo,
vegetação, margem e água. Sem calibração confirmada, a tela permite analisar a
máscara, mas não registrar uma altura em centímetros.

Configure escala, linha de referência e região de interesse no plano 256 × 256.
Quando a medição for válida, use **Registrar medição no histórico**. O resultado
fica disponível nas telas conectadas. Se houver falha de envio, ele permanece
na fila deste computador; use **Enviar pendências da IA deste computador**.

Leia o [manual de integração e calibração](docs/INTEGRACAO_IA.md) antes de informar
valores físicos. Uma escala arbitrária serve apenas a um ensaio de software,
não demonstra precisão da medição real.

### Home

Mostra as últimas imagens recebidas, o limite da última medição, a máscara e o
tempo de inferência quando presentes. Também apresenta a comunicação com a API
e o sinal de atividade do coletor. Uma API acessível não comprova captura ativa.

### Dashboard

Apresenta nível e limite ao longo do tempo, filtro de período, origem dos registros,
últimas medições e exportação CSV. O padrão de período é 24 horas. O painel
conectado consulta automaticamente a API a cada 10 segundos enquanto a página
estiver aberta. O limite exibido é o que estava em uso no registro.

### Informações do Dispositivo

Mostra o último heartbeat do coletor, intervalo aplicado, temperatura disponível,
fila pendente, espaço livre, fonte de imagens e última falha informada. No modo
local de upload, é normal não haver heartbeat, pois nenhum coletor foi iniciado.

### Logs

Separa registros recebidos, acessos locais ao painel e eventos de alerta do coletor.
Os eventos locais ainda não representam entrega de e-mail ou push.

### Configuração

Permite ao administrador salvar intervalo, limite crítico e calibração na API do
coletor. A chave de controle é exigida para alterações. O coletor aplica controles
sem reiniciar; trocar sua fonte de aquisição exige reiniciar o processo.

### Recursos

Permite gerenciar as contas locais do protótipo. A integração com Firebase
Authentication será feita após configurar o projeto na nuvem.

## Modos de operação

| Modo | Origem | Armazenamento |
|---|---|---|
| Painel sem endereço de API | Dados de exemplo do painel | Memória da sessão |
| Bancada IA local | Upload processado pelo modelo no computador | runtime/local e runtime/ia |
| Coletor sintético | Valores e imagens gerados para testar o transporte | SQLite da Raspberry |
| Coletor IA com arquivos | Imagens de uma pasta, repetidas em sequência | SQLite da Raspberry |
| Coletor IA com câmera | Captura Picamera2; exige hardware e validação | SQLite da Raspberry |

O histórico identifica a origem. Não misture dados sintéticos com IA ao avaliar
métricas. Arquivos reenviados recebem horário de processamento; não são novas
capturas do local monitorado. Não há fallback silencioso para dados de exemplo
quando uma API configurada está indisponível.

## Conectar à Raspberry

Continue usando o atalho **Abrir painel.cmd** ou o túnel existente. Manualmente,
no Windows, mantenha este comando em um terminal separado:

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 8001:127.0.0.1:8000 igornathan@raspberrypi4
```

No terminal que inicia o Streamlit:

```powershell
$env:MONITORAMENTO_API_URL = 'http://127.0.0.1:8001'
$env:MONITORAMENTO_DEVICE_ID = 'pi-001'
.\ia\.venv\Scripts\python.exe -m streamlit run app.py
```

O serviço da API precisa estar ativo na Raspberry. A interrupção do túnel afeta
a consulta no Windows, mas não para o coletor. Parar a API preserva a fila do
coletor; parar o coletor interrompe novas capturas/processamentos.

A implantação da IA, instalação das dependências ARM64 e ajuste do serviço estão
no [manual de integração](docs/INTEGRACAO_IA.md). Preserve configurações e dados
locais ao atualizar os arquivos.

## Dados e backup

Os registros enviados são confirmados pela API antes de sair da fila. Reenvios
com o mesmo identificador e conteúdo não duplicam o histórico. A cópia da imagem,
máscara, calibração e versão do modelo acompanham os registros de IA.

O coletor remove cópias PNG locais com mais de 10 dias apenas quando o envio está
confirmado. Isso não apaga medições, alertas ou máscaras incorporadas ao banco.
A pasta de imagens de entrada não é limpa automaticamente. A fila Windows de
uploads também não é limpa automaticamente nesta entrega.

Use [Backup](docs/BACKUP.md) para o ambiente Raspberry e copie os arquivos de
backup para outro dispositivo. A bancada Windows guarda seus dados em `runtime`;
preserve essa pasta separadamente, com os processos locais encerrados.

## Verificar a instalação

```powershell
.\ia\.venv\Scripts\python.exe -m pip check
.\ia\.venv\Scripts\python.exe deploy/verificar.py
.\ia\.venv\Scripts\python.exe ia/verify.py
```

Os testes não usam os bancos reais. O último comando carrega o modelo real e
gera uma máscara de teste; não calcula IoU nem erro contra uma régua física.

## Organização

- `painel/`: autenticação local, páginas, cliente da API e bancada de análise.
- `ia/`: modelo recebido, notebook original, inferência e calibração.
- `raspberry/`: aquisição, armazenamento, heartbeat, sincronização e retenção.
- `backend/`: API local, recebimento idempotente e configuração remota.
- `deploy/`: execução local, serviços systemd, controle e backup.
- `docs/`: manuais e matriz de atendimento dos requisitos do TCC.

## Documentação

- [Integração IA e calibração](docs/INTEGRACAO_IA.md)
- [Situação dos requisitos e validação da entrega](docs/ENTREGA_TCC.md)
- [Painel conectado](docs/PAINEL_CONECTADO.md)
- [Configuração remota](docs/CONFIGURACAO_REMOTA.md)
- [Serviços](docs/SERVICOS.md) e [operação](docs/OPERACAO.md)
- [Telemetria](docs/TELEMETRIA.md), [sincronização](docs/SINCRONIZACAO.md) e [retenção](docs/RETENCAO.md)
- [Backup](docs/BACKUP.md) e [Firebase](docs/FIREBASE.md)
- [Funcionamento em texto](FUNCIONAMENTO.txt)
