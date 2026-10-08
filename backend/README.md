# API local de recebimento — protótipo

Recebe medições sintéticas e imagens do coletor. Usa somente a biblioteca padrão
Python 3.10+, sem instalação de dependências. Não se conecta ao Firebase e o painel
continua usando seu mock. Este é um receptor local para validar o transporte.

## Primeiro teste: tudo na Raspberry

Copie as pastas raspberry e backend atualizadas para ~/monitoramento_enchentes.
Preserve raspberry/runtime e seu config.json local ao atualizar versões futuras.

Em um primeiro terminal SSH:

```bash
cd ~/monitoramento_enchentes
python3 backend/server.py
```

Mantenha esse terminal aberto. Em um segundo terminal SSH, edite
raspberry/config.json e altere apenas api_url:

```json
"api_url": "http://127.0.0.1:8000"
```

Depois execute:

```bash
cd ~/monitoramento_enchentes
python3 raspberry/main.py --sync-only
python3 raspberry/main.py --status
curl http://127.0.0.1:8000/health
```

--sync-only tenta enviar até 50 registros pendentes, sem gerar uma nova medição.
Repita para esvaziar uma fila maior. O status local deve mostrar menos pendências;
health mostra received, a quantidade de registros únicos recebidos.

Para coletar e enviar continuamente:

```bash
python3 raspberry/main.py --scenario subida --interval 5
```

Pare a API com Ctrl+C e observe a fila crescer. Reinicie a API: no próximo ciclo,
o coletor tenta enviar as pendências. Use Ctrl+C para parar também o coletor.

## Executar a API no Windows

Na raiz do repositório, em um terminal Windows:

```powershell
.\.venv\Scripts\python.exe backend/server.py
```

Em outro terminal Windows, abra um túnel até a Raspberry:

```powershell
ssh -o ExitOnForwardFailure=yes -R 8000:127.0.0.1:8000 igornathan@raspberrypi4
```

Mantenha ambos abertos. Com a API da Raspberry parada para liberar a porta 8000,
use a mesma api_url local na Raspberry e execute o coletor pelo SSH.
O túnel encaminha a porta 8000 da Raspberry para a API no Windows.

O receptor só escuta em 127.0.0.1. Não possui autenticação HTTP e não deve ser
exposto na rede ou na internet; para o teste remoto, utilize o túnel SSH.

## Dados e confirmação

POST /readings valida metadados, origem synthetic, limite de tamanho e assinatura
PNG. Guarda metadados e bytes da imagem no SQLite backend/runtime/received.sqlite3.
Não há decodificação completa de imagem ou processamento visual no receptor.
GET /health consulta disponibilidade e contagem, sem retornar imagens.

O par dispositivo/identificador é único. Reenviar o mesmo conteúdo confirma o
recebimento sem duplicar; reutilizar o identificador com outro conteúdo retorna
409 e mantém o item pendente no coletor. A confirmação ocorre após o commit.
O cliente marca sent apenas se receber accepted=true e os identificadores corretos.

Cada lote para na primeira falha, preservando a ordem. Um registro inválido pode
bloquear os seguintes: corrija o problema antes de repetir. Há timeout de 10s por
envio e nova tentativa no próximo ciclo; não há envio paralelo. O intervalo de
coleta inclui o tempo necessário para transmitir o lote anterior.

Esta versão transfere a indicação de alerta de cada medição, sem disparar
notificações. As imagens ficam tanto no coletor quanto no banco receptor.
Não há retenção automática. Faça backup com os programas parados.

## Testes

Com as pastas raspberry e backend presentes, execute:

```bash
cd ~/monitoramento_enchentes/raspberry
python3 -m unittest discover -s tests -v
```

O teste de integração abre uma porta temporária de loopback e cobre falha de
rede, recuperação, reenvio sem duplicação e conflito de conteúdo.
