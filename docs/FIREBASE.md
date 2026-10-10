# Conectar o projeto Firebase IARAH

Projeto criado pelo responsável: **IARAH**, ID **iarah-c569a**.
O código está disponível; a conexão real precisa das configurações locais abaixo.
Não há ativação automática de faturamento nem envio de notificações externas.

## Configuração no console

1. Em Authentication, habilite o provedor E-mail/senha e crie o primeiro usuário.
2. Crie o Realtime Database em modo bloqueado. Copie sua URL exata.
3. Em Configurações do projeto → Geral, obtenha a Web API Key (se necessário,
   registre uma aplicação Web para exibir a configuração).
4. Em Configurações do projeto → Contas de serviço → Firebase Admin SDK, gere
   uma chave privada. Guarde o JSON em `runtime/firebase/service-account.json`.
   Esse arquivo fica no servidor, não no navegador, e a pasta runtime é ignorada
   pelo Git. Não envie seu conteúdo pelo chat.
5. Storage é opcional nesta etapa. Firebase Cloud Storage exige atualmente plano
   Blaze com faturamento vinculado; sem bucket, as imagens permanecem na API/fila
   local e somente os metadados são enviados ao Realtime Database.

No PowerShell da raiz do projeto:

```powershell
.\ia\.venv\Scripts\python.exe deploy/firebase_setup.py --configure
.\ia\.venv\Scripts\python.exe deploy/firebase_setup.py --check
.\ia\.venv\Scripts\python.exe deploy/firebase_setup.py --grant-admin SEU_EMAIL
```

O assistente pergunta ID, URL, API Key, bucket opcional e caminho do JSON. A chave
não é exibida. O arquivo gerado é `runtime/firebase-config.json`, ignorado pelo Git.
O comando de ADM deve usar a conta que você já criou no console. Ele altera uma
custom claim; faça login novamente depois de aplicá-la.

## Abrir o painel com login real

Use `Iniciar Firebase.cmd` e abra http://localhost:8511. Esse modo usa Authentication;
as senhas iniciais do protótipo local não são usadas. A barra lateral mostra
`Login: firebase` e permite escolher **Firebase** como fonte de medições.

O painel verifica a assinatura do ID token e revogação; renova a sessão quando
necessário. Visitantes continuam limitados a quatro páginas. Gestão de usuários
exige ADM verificado. O Admin SDK opera no servidor e as permissões são verificadas
no código antes das operações. Sem conexão válida, a sessão não recebe acesso local
como alternativa. Os testes recebidos continuam disponíveis como fonte de imagens.

## Sincronizar a API com a nuvem

A fila Raspberry → API local permanece como antes. Uma segunda fila, no banco da
API, controla API → Firebase. Ela envia somente leituras `source=ia`, conserva
pendências após erro e usa chaves estáveis por dispositivo/ID para impedir duplicação.
Sem bucket, o campo `images_location` é `local_api`; com bucket, é `firebase_storage`.
As imagens no Storage são privadas e acessadas pelo SDK no servidor.

Na Raspberry, instale `backend/requirements-firebase.txt` na .venv e configure
as credenciais do próprio dispositivo. Não copie o JSON de configuração Windows
sem ajustar o caminho do arquivo de conta de serviço.

```bash
.venv/bin/python -m pip install -r backend/requirements-firebase.txt
.venv/bin/python deploy/firebase_setup.py --configure
.venv/bin/python backend/firebase_sync.py --once
.venv/bin/python backend/firebase_sync.py --status
```

Para iniciar automaticamente depois da verificação:

```bash
sudo cp deploy/systemd/enchentes-firebase.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now enchentes-firebase
journalctl -u enchentes-firebase -f -o cat
```

O processo tenta novamente a cada 15 segundos. Configuração remota é publicada em
`configuracoes/{device}` e aplicada ao arquivo local quando a revisão muda. O sinal
do coletor é publicado em `dispositivos/{device}`. O painel mostra confirmação somente
quando o heartbeat contém os parâmetros aplicados.

Para a bancada Windows já iniciada por `deploy/local.py`, substitua os caminhos:

```powershell
.\ia\.venv\Scripts\python.exe backend/firebase_sync.py --database runtime/local/received.sqlite3 --config runtime/local/config.json --once
```

Essa bancada usa o dispositivo `laboratorio-ia`; para consultá-la no painel Firebase,
defina MONITORAMENTO_DEVICE_ID=laboratorio-ia antes de iniciar. A Raspberry usa pi-001.

## Esquema e regras

- `medicoes/{device}/{id}`: timestamp UTC, timestamp_ms, nível em cm/m, limite,
  origem, metadados da IA e caminho das imagens quando disponíveis.
- `alertas/{device}/{id}`: evento de cruzamento do limite. O campo de notificação
  permanece `nao_configurada`; ainda não representa um e-mail/push enviado.
- `configuracoes/{device}`: intervalo, limite, histerese, calibração e revisão.
- `dispositivos/{device}`: heartbeat e horário de recebimento.
- `logs/acessos`: registros de acesso autenticado.

Os arquivos `deploy/firebase/database.rules.json` e `storage.rules` fornecem
regras fechadas: o banco não aceita leitura nem escrita diretas de clientes; só o
servidor (Admin SDK, no painel e na Raspberry) acessa os dados. O arquivo mantém
apenas os índices `timestamp_ms` exigidos pelas consultas. O Admin SDK não depende dessas regras para autorização,
portanto os checks de usuário/perfil no servidor continuam obrigatórios.

A consulta do histórico possui limite de 10.000 registros e índice timestamp_ms.
Sem Storage configurado, o painel procura imagens na API (se MONITORAMENTO_API_URL
estiver configurado) ou na fila local do computador que executa o painel.

Os testes automatizados desta etapa usam respostas controladas do SDK para conferir
regras, renovação/revogação, filas e falhas. Não comprovam conexão com seu projeto;
`firebase_setup.py --check` e uma sincronização confirmada fazem essa verificação real.

Referências oficiais:
- https://firebase.google.com/docs/admin/setup
- https://firebase.google.com/docs/reference/rest/auth
- https://firebase.google.com/docs/auth/admin/custom-claims
- https://firebase.google.com/docs/storage/web/start
