# Inicialização automática da Raspberry

Os dois serviços executam como igornathan, usando /usr/bin/python3 e a pasta
/home/igornathan/monitoramento_enchentes. Não precisam de .venv nem de SSH aberto.
Para outro usuário ou caminho, ajuste User, WorkingDirectory e ExecStart nos arquivos.

## Instalar

No Windows, na raiz do projeto:

```powershell
scp -r ./deploy igornathan@raspberrypi4:~/monitoramento_enchentes/
```

Antes de ativar, pare com Ctrl+C os processos manuais da API e do coletor.
Não pare o túnel do painel. Não execute um segundo coletor sobre o mesmo banco.

No SSH:

```bash
cd ~/monitoramento_enchentes
python3 -c 'import json; print(json.load(open("raspberry/config.json")))'
sudo install -m 644 deploy/systemd/enchentes-api.service /etc/systemd/system/enchentes-api.service
sudo install -m 644 deploy/systemd/enchentes-coletor.service /etc/systemd/system/enchentes-coletor.service
sudo systemctl daemon-reload
sudo systemctl enable --now enchentes-api.service enchentes-coletor.service
systemctl is-active enchentes-api.service enchentes-coletor.service
systemctl is-enabled enchentes-api.service enchentes-coletor.service
curl http://127.0.0.1:8000/health
```

Antes de ativar, confirme api_url=http://127.0.0.1:8000 no config.json.
O coletor respeita interval_seconds do arquivo: padrão 120 segundos. Para apresentação,
altere para 5 com nano raspberry/config.json e reinicie o serviço do coletor.
Não há alteração automática do arquivo de configuração ou dos bancos.

is-active deve apresentar active para ambos; is-enabled deve apresentar enabled.
Em falha, consulte os logs abaixo. Os serviços tentam reiniciar após 5 segundos
quando o processo encerra com erro. Erros tratados pelo coletor usam sua própria
repetição por ciclo. A API indisponível não impede a coleta e armazenamento local.

## Acompanhar e controlar

```bash
sudo systemctl status enchentes-api enchentes-coletor --no-pager
journalctl -u enchentes-api -u enchentes-coletor -n 50 --no-pager
journalctl -u enchentes-coletor -f
sudo systemctl restart enchentes-coletor
sudo systemctl restart enchentes-api
```

Ctrl+C no journalctl encerra apenas a visualização dos logs.

Para parar temporariamente:

```bash
sudo systemctl stop enchentes-coletor enchentes-api
```

Para desativar a inicialização automática e parar:

```bash
sudo systemctl disable --now enchentes-coletor enchentes-api
```

Para reativar, repita enable --now. Depois de alterar um arquivo .service, copie-o
novamente para /etc/systemd/system, execute daemon-reload e reinicie o serviço.
Depois de alterar apenas código Python ou config.json, basta reiniciar o serviço.

## Validar após reinicialização

Quando puder interromper a Raspberry, execute sudo reboot. Reconecte por SSH e
repita is-active, is-enabled e curl. A reinicialização não foi executada pelo assistente.

O túnel SSH do Windows precisa ser reconectado depois do reboot. Coletor e API
continuam funcionando com todos os terminais fechados; o painel no Windows ainda
precisa do Streamlit e do túnel abertos para consultar os dados.

## Atualização do painel

O modo conectado consulta a API a cada 10 segundos enquanto a página de dados está
aberta. Configuração e Recursos não são atualizados por temporizador, para preservar
os formulários. Em falha, há nova tentativa automática sem trocar para dados mock.
O intervalo de coleta é independente: com coleta a cada 120s, várias consultas
consecutivas do painel apresentarão a mesma medição. Imagens e bancos continuam
sem limpeza automática; acompanhe o espaço do cartão.

Referência: https://manpages.debian.org/trixie/systemd/systemd.service.5.en.html

## Atalhos de operação

Consulte o [guia de operação](OPERACAO.md) para usar o menu da Raspberry e o atalho
Abrir painel.cmd no Windows.
