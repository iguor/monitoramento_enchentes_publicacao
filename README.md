# Sistema de Monitoramento de Enchentes

Painel web desenvolvido para um Trabalho de Conclusão de Curso sobre monitoramento de enchentes com visão computacional e IoT. Permite acompanhar níveis de água, visualizar imagens e registros, configurar limites de alerta e gerenciar usuários.

**Estado atual:** protótipo funcional com medições, imagens e autenticação simuladas. A leitura dos registros da Raspberry pela API local está disponível como modo opcional. Câmera real e Firebase ainda não estão integrados. Os indicadores de conexão e hardware exibidos não confirmam o estado de equipamentos reais.

## Sumário

- [Requisitos](#requisitos)
- [Instalação e primeiro acesso](#instalação-e-primeiro-acesso)
- [Contas e permissões](#contas-e-permissões)
- [Como usar o painel](#como-usar-o-painel)
- [Dados e funcionamento offline](#dados-e-funcionamento-offline)
- [Solução de problemas](#solução-de-problemas)
- [Organização do projeto](#organização-do-projeto)
- [Documentação e testes](#documentação-e-testes)

## Requisitos

- Python instalado e disponível no terminal. As instruções abaixo utilizam `python`.
- Navegador web.
- Internet para baixar o projeto e instalar as dependências pela primeira vez.

Não é necessário possuir Raspberry Pi, câmera ou uma conta Firebase para utilizar esta versão do painel.

## Instalação e primeiro acesso

### 1. Obtenha o projeto

No GitHub, use **Code → Download ZIP** e extraia o arquivo, ou utilize a cópia que já está sincronizada no seu computador.

Abra o terminal na pasta principal do projeto: aquela que contém `app.py`, `requirements.txt` e a pasta `painel`. No VS Code, abra essa pasta e selecione **Terminal → Novo Terminal**.

### 2. Prepare o ambiente

No Windows, execute no PowerShell:

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Se já existir uma `.venv` funcionando nesta pasta, basta executar a instalação das dependências. Não é necessário ativar o ambiente: os comandos usam diretamente o Python dele.

### 3. Inicie o painel

Ainda na pasta principal:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Mantenha o terminal aberto durante o uso. Acesse o endereço mostrado como **Local URL**, normalmente [http://localhost:8501](http://localhost:8501).

Esse endereço abre o painel no próprio computador que iniciou o programa; não é um endereço público na internet.

### 4. Entre na aplicação

Preencha e-mail e senha com uma das contas abaixo e clique em **Login**. Após entrar, use o menu lateral para navegar.

### Iniciar novamente ou encerrar

Nas próximas utilizações, execute apenas o comando da etapa 3. Para encerrar o servidor, pressione **Ctrl+C** no terminal. Fechar somente a aba do navegador não encerra o programa.

<details>
<summary>Instalação em Linux ou macOS</summary>

Na pasta principal, com Python e suporte a ambientes virtuais instalados:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py
```

Esses comandos executam o painel. O programa de aquisição da Raspberry será um componente separado.

</details>

## Contas e permissões

As credenciais abaixo são públicas e exclusivas do protótipo:

| Perfil | E-mail | Senha |
|---|---|---|
| Administrador | `adm@demo.com` | `Adm@12345` |
| Visitante | `visitante@demo.com` | `Visita@12345` |

| Página | Visitante | Administrador |
|---|---|---|
| Home | Visualização | Visualização |
| Dashboard | Consulta, filtro e exportação | Consulta, filtro e exportação |
| Informações do Dispositivo | Visualização | Visualização |
| Logs | Visualização | Visualização |
| Configuração | Sem acesso | Alteração de parâmetros |
| Recursos | Sem acesso | Gestão de usuários |

Credenciais inválidas exibem **Acesso não permitido**. Para trocar de conta, clique em **Sair** no menu lateral. Não há recuperação de senha nesta versão.

## Como usar o painel

### Home

Consulte a imagem mais recente e as três anteriores, acompanhadas dos horários. Os cartões apresentam tempo de processamento, quantidade de imagens processadas, erros, sincronização, armazenamento e limite de água configurado.

As imagens são ilustrações geradas pelo programa. Os valores de hardware e comunicação são exemplos para apresentação do protótipo.

### Dashboard

1. Escolha o **Intervalo de tempo**: últimas 6 horas, últimas 24 horas, últimos 3 dias ou últimos 7 dias. O padrão é 24 horas.
2. Consulte o nível atual, o máximo no período e o limite crítico, em centímetros.
3. Compare a curva do nível estimado com a linha do limite crítico.
4. Clique em **Atualizar dados** para atualizar a série simulada.
5. Use **Exportar medições (CSV)** para baixar os registros do período selecionado.

A atualização acrescenta amostras quando houver novos intervalos completos de dois minutos. Se ainda não passou esse tempo, o painel informa que não há novo intervalo disponível. Não há coleta automática de uma câmera nesta versão.

O gráfico oferece controles próprios de interação. Abaixo dele, a tabela **Últimas imagens processadas** mostra os dez registros mais recentes de processamento.

O gráfico apresenta horários de Brasília; os horários exportados no CSV estão em UTC.

### Informações do Dispositivo

Visualize o modelo do dispositivo, estado da câmera, temperatura do processador, tempo de resposta e última comunicação. São informações simuladas; esta tela ainda não consulta a Raspberry.

### Logs

Selecione uma das três abas:

| Aba | Conteúdo |
|---|---|
| Processamento | Registros associados às imagens processadas |
| Acessos ao painel | Ações de acesso registradas na sessão |
| Alertas de transbordamento | Eventos simulados de cruzamento do limite crítico |

Cada evento de alerta conserva o limite utilizado quando foi registrado. Alterar a configuração não modifica os eventos anteriores. Não há envio de e-mail ou notificação externa.

### Configuração — administrador

1. Informe a **Relação pixel/metro (px/m)**.
2. Defina a **Linha de limite — nível crítico (cm)**.
3. Clique em **Salvar configuração**.

Os valores devem ser positivos. O limite é uma altura em centímetros, não uma coordenada em pixels. Após salvar, o novo limite aparece na Home e no Dashboard.

As alterações valem para a sessão atual. A relação pixel/metro fica armazenada como parâmetro; não executa calibração física nem recalcula o histórico.

### Recursos — administrador

**Adicionar uma conta:** abra a aba **Adicionar usuário**, preencha nome, e-mail, senha inicial e perfil e confirme em **Adicionar usuário**. A senha deve ter pelo menos oito caracteres e o e-mail não pode estar cadastrado na sessão.

**Remover uma conta:** abra **Remover usuário**, escolha um visitante, marque a confirmação e clique em **Remover usuário**. Contas de administrador são protegidas contra remoção nesta versão.

Para experimentar uma conta recém-criada, clique em **Sair** e entre com as novas credenciais na mesma aba, sem recarregar a página. O cadastro não é compartilhado com outras sessões do navegador.

## Dados e funcionamento offline

O painel atual funciona localmente sem internet após a instalação das dependências. Ele não precisa se conectar ao Firebase para apresentar os dados de exemplo.

- As medições são calculadas pelo programa e mantidas em memória.
- As imagens são desenhadas em memória; não vêm de uma câmera ou de um servidor de imagens.
- Contas criadas, configurações e logs pertencem à sessão atual.
- Recarregar a página, perder a sessão ou reiniciar o servidor pode descartar essas alterações.
- Sessões diferentes possuem dados independentes.
- Os arquivos antigos em `painel/data/` e `painel/assets/` são referências e não alimentam o painel atual.

Não há armazenamento persistente, sincronização com a Raspberry ou monitoramento real ativo nesta versão.

## Solução de problemas

| Situação | Como resolver |
|---|---|
| `python` não é reconhecido | Verifique se o Python está instalado e disponível no terminal. Se acabou de instalá-lo, reabra o terminal. |
| `py` não é reconhecido | Os comandos deste manual usam `python`; o iniciador `py` não é necessário. |
| `.venv\Scripts\python.exe` não é encontrado | Confirme que o terminal está na pasta principal e que o ambiente foi criado na etapa 2. |
| `No module named 'streamlit'` | Instale as dependências com o Python da `.venv` e utilize esse mesmo executável para iniciar o painel. |
| Arquivo de dependências não encontrado | O nome é `requirements.txt`. Execute o comando na pasta principal do projeto. |
| O botão de executar Python do VS Code não abre o painel | Inicie pelo terminal com `-m streamlit run app.py`, conforme a etapa 3. |
| O navegador não abre a aplicação | Confira se o processo continua rodando e utilize a **Local URL** indicada no terminal. |
| **Acesso não permitido** | Confira e-mail e senha, inclusive letras maiúsculas. Contas criadas só existem na sessão em que foram cadastradas. |
| Configurações ou contas desapareceram | Os dados são temporários. Recarregar a página ou reiniciar o servidor pode criar uma nova sessão. |
| **Atualizar dados** não acrescentou medições | Aguarde um intervalo completo de dois minutos antes de atualizar novamente. |

Se uma `.venv` antiga apontar para um Python removido, encerre o servidor, renomeie essa pasta para `.venv_backup` e repita a criação do ambiente da etapa 2. Guarde o backup fora da pasta do repositório para não enviá-lo ao GitHub.

## Organização do projeto

```text
monitoramento_enchentes_publicacao/
├── app.py                  # Entrada para iniciar o painel
├── requirements.txt        # Dependências do painel via arquivo incluído
├── .streamlit/             # Configuração visual do Streamlit
├── painel/
│   ├── app.py              # Login e navegação
│   ├── requirements.txt    # Lista das bibliotecas do painel
│   ├── services/           # Dados e autenticação simulados
│   ├── ui/                 # Telas e componentes visuais
│   ├── assets/             # Referências visuais
│   ├── data/               # Referências de dados
│   └── tests/              # Testes automatizados
├── raspberry/              # Coletor sintético com SQLite
├── backend/                # API local de recebimento
├── docs/                   # Documentação técnica
└── FUNCIONAMENTO.txt        # Descrição detalhada da implementação
```

A pasta `raspberry/` contém o coletor de protótipo com imagens sintéticas e SQLite. Consulte o [manual do coletor](raspberry/README.md). Ele ainda não envia dados ao painel. A pasta `backend/` contém a API local de recebimento, com confirmação e persistência SQLite. Consulte o [manual da API](backend/README.md).

Mantenha `.venv`, credenciais, bancos locais e capturas fora do versionamento. O `.gitignore` já contém exclusões para os principais arquivos locais; arquivos previamente rastreados pelo Git não deixam de ser versionados apenas por adicionar uma regra.

## Documentação e testes

- [Funcionamento detalhado e funções implementadas](FUNCIONAMENTO.txt)
- [Orientações para integração com Firebase](docs/FIREBASE.md)
- [Orientações para publicação](docs/PUBLICAR.md)
- [Registro de verificação](VERIFICACAO.md)

Para executar os testes no PowerShell, a partir da pasta principal:

```powershell
Push-Location painel
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
Pop-Location
```

Para publicação, a entrada continua sendo `app.py` na raiz do repositório. Consulte as orientações de publicação antes de configurar a hospedagem.

## Usar dados recebidos da Raspberry

Consulte o [guia do painel conectado](docs/PAINEL_CONECTADO.md) para configurar
a API, o túnel SSH e o endereço utilizado pelo painel. As instruções de uso com
dados locais acima descrevem o modo padrão, sem MONITORAMENTO_API_URL.

## Execução automática

Consulte [Serviços da Raspberry](docs/SERVICOS.md) para iniciar a API e o coletor
no boot. O painel conectado atualiza as páginas de dados a cada 10 segundos.

## Atalhos de operação

Consulte o [guia de operação](docs/OPERACAO.md) para usar o menu da Raspberry e o atalho
Abrir painel.cmd no Windows.


Configuração remota: intervalo e limite crítico podem ser salvos no coletor
pelo painel conectado (ADM). Consulte docs/CONFIGURACAO_REMOTA.md.


Telemetria do coletor: sinal de atividade, parâmetros carregados, fila pendente
e temperatura disponíveis no modo conectado. Consulte docs/TELEMETRIA.md.


Sincronização independente: o coletor agora tenta enviar a fila durante a espera
entre coletas, a cada 15 segundos após a tentativa anterior. Não exige uma nova
medição. Consulte docs/SINCRONIZACAO.md na raiz do projeto.


Retenção local: cópias de imagens confirmadas com mais de 10 dias são limpas
na inicialização do coletor contínuo e a cada 24 horas. Medições, alertas e
pendências são preservados. Guia: docs/RETENCAO.md na raiz do projeto.


Backup e espaço em disco: deploy/backup.py cria ZIP verificável dos bancos,
configuração e imagens pendentes. O painel mostra espaço livre via heartbeat.
Consulte docs/BACKUP.md para criação, cópia e restauração manual.
