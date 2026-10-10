# Executar o IARAH na Raspberry e acessar pela nuvem

Todo o processamento, captura, API e painel local são executados na Raspberry Pi 4
com Raspberry Pi OS Lite 64 bits, Python 3.13 e acesso SSH. Não é necessário desktop.
O painel na nuvem é uma segunda instância: consulta os últimos resultados do Firebase;
não executa o coletor nem depende de túnel SSH. Sem a Pi, não surgem novas capturas.

## 1. Transferir o projeto do Windows

No PowerShell, na raiz do projeto:

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\enviar_raspberry.ps1
```

O OpenSSH pedirá sua senha. Se o hostname não resolver, acrescente
`-Destino igornathan@IP_DA_RASPBERRY` usando o endereço real.
O script envia código, modelo e testes; preserva `raspberry/config.json`, bancos,
imagens e ambiente existentes. Credenciais Firebase são transferidas separadamente
para arquivos privados na Pi; não fazem parte do pacote nem do GitHub.

## 2. Instalar na Raspberry

```bash
cd ~/monitoramento_enchentes
python3 deploy/raspberry_setup.py --install --start --interval 120
```

Execute como `igornathan`, sem colocar `sudo` antes de Python. O instalador usa sudo
para os pacotes do sistema e serviços. Instala Picamera2 via apt, Streamlit,
Firebase Admin, NumPy, Pillow e LiteRT no `.venv`; não instala TensorFlow de treinamento.
Testa o modelo antes de trocar os serviços, guarda a configuração anterior em
`runtime/install/` e configura API, coletor, painel e sincronização Firebase para iniciar
no boot. A confirmação de funcionamento real na Pi depende do resultado desse comando.

A checagem considera as dependências do projeto e seus pacotes transitivos, inclusive
NumPy/Pillow do apt quando utilizados. Avisos globais sobre `apt-listchanges` ou
`types-flask-*` no Pi OS Lite não bloqueiam a instalação; dependência ausente ou
incompatível usada pelo IARAH continua sendo um erro. Picamera2 e as bibliotecas
de execução também são importados para verificar o ambiente antes de iniciar serviços.

Abra **http://raspberrypi4:8501** em um dispositivo na mesma rede, ou use o IP da Pi.
Login genérico: **prototipo@iarah.local** / **Iarah@2026**, com perfil **ADM** no protótipo.
A mesma tela também aceita usuários Firebase, incluindo **igor2014.io@gmail.com**,
com a senha cadastrada no Firebase. O perfil dessas contas vem das claims verificadas:
um Visitante Firebase continua Visitante, mesmo com a conta genérica configurada como ADM.
O login genérico funciona sem internet; o login Firebase e a gestão de usuários
precisam de conexão. Recursos gerencia as contas reais do Firebase, sem alterar
a conta genérica local.
Para alterar o login genérico local, edite `runtime/raspberry.env` e reinicie o painel.

## 3. Conferir o funcionamento

```bash
sudo systemctl is-active enchentes-api enchentes-coletor enchentes-painel enchentes-firebase
curl http://127.0.0.1:8000/health
curl 'http://127.0.0.1:8000/analyses?device_id=pi-001'
.venv/bin/python raspberry/main.py --status
journalctl -u enchentes-coletor -u enchentes-firebase -n 40 --no-pager
```

Na Home, confira a data da análise, a entrada, segmentação colorida, sobreposição e
as quatro máscaras separadas: fundo, vegetação, margem e água. Sem calibração,
`Segmentação salva` é esperado no log; não serão inventados níveis em centímetros.
As imagens de teste são recortes da entrada nas montagens recebidas da equipe,
processados novamente pelo modelo na Pi. A interface identifica essa origem.

Para iniciar/parar/reiniciar os serviços: `python3 deploy/controle.py`.
Parar todos também para o painel local; a instância publicada na nuvem permanece acessível.
Para testar somente a indisponibilidade da Pi na nuvem, pare o coletor e a sincronização:
`sudo systemctl stop enchentes-coletor enchentes-firebase`.

Se a instalação de bibliotecas/modelo já passou e é preciso reparar apenas os
arquivos dos serviços, após atualizar `deploy/raspberry_setup.py`, execute
`python3 deploy/raspberry_setup.py --repair-services --start`.
O instalador usa `systemd-analyze verify` antes de instalar as unidades e novamente
antes de iniciar, incluindo os overrides em `/etc/systemd/system`.

## 4. Quando a câmera chegar

Desligue a Raspberry antes de conectar o cabo CSI, conecte a câmera e ligue novamente.
O modo `auto` consulta Picamera2 a cada ciclo: com câmera detectada usa captura real;
sem câmera reproduz os testes. Erro de captura em uma câmera detectada é registrado,
sem substituir silenciosamente a captura por um teste.
Verifique com `.venv/bin/python -c "from picamera2 import Picamera2; print(Picamera2.global_camera_info())"`.
A câmera ainda não foi validada fisicamente neste projeto. Depois de instalá-la,
calibre a referência física antes de ativar medições e alertas de nível.

## 5. Publicar a cópia do painel no Streamlit Community Cloud

No Windows, na raiz do projeto:

```powershell
.\ia\.venv\Scripts\python.exe deploy/cloud_setup.py
```

O arquivo gerado **runtime/firebase/streamlit-secrets.toml** contém credenciais privadas.
Abra-o localmente para copiar; não envie ao GitHub ou para conversas. No Community Cloud,
selecione o repositório `iguor/monitoramento_enchentes_publicacao`, branch `master`,
arquivo **cloud_app.py**, Python **3.13** (3.12 também é compatível). Em Advanced settings →
Secrets, cole o conteúdo desse arquivo. O código atualizado deve estar publicado no GitHub.
Depois de iniciar o deploy, o próprio Streamlit fornece a URL pública.
A cópia na nuvem aceita apenas contas do Firebase Authentication (sem login genérico).

A Home usa prévias reduzidas das quatro últimas análises no Realtime Database;
as máscaras mantêm as cores exatas, sem compressão com perdas. Essas prévias funcionam
mesmo sem Firebase Storage e sem a Pi. Imagens completas e histórico local permanecem
no SQLite da Pi; arquivos de análise em PNG são limitados a 512 pixels nesta versão.
O histórico remoto contém metadados; apenas quatro conjuntos de prévias são mantidos,
para limitar armazenamento e tráfego. Sem internet, a fila local é preservada e tenta
novamente a cada 15 segundos. O painel informa quando o último contato está desatualizado.

As credenciais ficam no servidor Streamlit, nunca nos arquivos públicos do GitHub.
O login por e-mail Firebase verifica senha e perfil (claim admin) no servidor remoto.

Se o login exceder 30 segundos, execute `.venv/bin/python deploy/firebase_diagnostico.py`
na raiz do projeto. O diagnóstico mostra somente disponibilidade e contagens, sem chaves.
Na rede testada em 10/10, IPv4 alcançou o Google enquanto IPv6 expirou. Para esse caso,
`sudo python3 deploy/ajustar_rede.py` prioriza IPv4 no sistema, preservando backup em
`/etc/gai.conf.iarah-backup`; reinicie painel e sincronizador depois do ajuste.
Para reverter: `sudo cp /etc/gai.conf.iarah-backup /etc/gai.conf` e reinicie os serviços.

A [avaliação do TCC](AVALIACAO_TCC.md) distingue implementações, evidências e pendências.

Referências: [deploy Streamlit](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy),
[Secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management),
[LiteRT ARM64 / Python 3.13](https://pypi.org/project/ai-edge-litert/2.3.0/).
