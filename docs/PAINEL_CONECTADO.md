# Painel conectado à API da Raspberry

O painel pode consultar a API e mostrar as imagens e medições que o coletor enviou.
A origem continua sendo sintética. Login e gestão de usuários permanecem locais,
com as contas de teste existentes. Não há Firebase nesta etapa.

## 1. Atualize a API na Raspberry

No Windows, na raiz do projeto, copie apenas o servidor atualizado:

```powershell
scp ./backend/server.py igornathan@raspberrypi4:~/monitoramento_enchentes/backend/server.py
```

No SSH, encerre a API anterior com Ctrl+C e inicie novamente:

```bash
cd ~/monitoramento_enchentes
python3 backend/server.py
```

O banco recebido.sqlite3 existente é preservado. O coletor pode continuar enviando
para http://127.0.0.1:8000 na Raspberry.

## 2. Abra o túnel no Windows

Em outro terminal PowerShell:

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 8001:127.0.0.1:8000 igornathan@raspberrypi4
```

Mantenha esse terminal aberto. É normal não mostrar um prompt após conectar.
A porta 8001 do Windows passa a acessar a API na porta 8000 da Raspberry.
Use o endereço IP habitual se o nome raspberrypi4 não resolver.
Não é necessário abrir a porta HTTP no roteador.

## 3. Inicie o painel conectado

Em outro PowerShell, na raiz do projeto, encerre o painel anterior e execute:

```powershell
$env:MONITORAMENTO_API_URL = "http://127.0.0.1:8001"
$env:MONITORAMENTO_DEVICE_ID = "pi-001"
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Entre com as contas de teste existentes. Home mostra até quatro imagens recebidas;
Dashboard mostra as leituras e permite filtrar e exportar; Logs mostra os eventos
do coletor e os acessos locais. Clique em Atualizar dados para buscar novidades.
As páginas de dados consultam a API automaticamente a cada 10 segundos.

Informações do Dispositivo apresenta a última medição; não inventa temperatura,
estado de câmera ou tempo de resposta. A API online não confirma que o coletor está
ativo. Configuração orienta editar raspberry/config.json, pois a edição remota
não foi implementada. Recursos continua gerenciando apenas contas da sessão.

A consulta traz no máximo 10.000 registros recentes por dispositivo. O painel avisa
quando há truncamento; filtros e CSV aplicam-se somente aos registros carregados.
Sem dados, exibe estado vazio. Sem conexão, exibe erro e não substitui os dados por
valores gerados localmente. A última medição pode ser antiga: confira seu horário.

## Voltar ao painel independente

Encerre o Streamlit e execute no mesmo terminal:

```powershell
Remove-Item Env:MONITORAMENTO_API_URL -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m streamlit run app.py
```

As variáveis acima valem para o terminal atual. Um novo terminal precisa receber
as configurações novamente. O endereço do túnel é para execução local; uma
hospedagem pública não consegue acessar a Raspberry por esse localhost.

## Rotas de leitura

GET /readings?device_id=pi-001 retorna metadados, sem imagens embutidas.
GET /image?device_id=pi-001&id=IDENTIFICADOR retorna o PNG persistido.
A API continua restrita ao loopback e ao túnel SSH, sem autenticação HTTP.

Para iniciar API e coletor automaticamente, consulte [Serviços](SERVICOS.md).
