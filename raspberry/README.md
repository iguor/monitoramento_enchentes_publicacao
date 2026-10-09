# Coletor da Raspberry Pi — protótipo

Programa Python sem interface gráfica, câmera ou modelo treinado. Usa apenas a
biblioteca padrão do Python (3.10 ou superior), sem instalação de pacotes.
Picamera2 pode continuar instalado, mas não é utilizado nesta etapa.

## Funcionalidades

- Gera imagens PNG ilustrativas e níveis de água predefinidos.
- Salva identificador único, dispositivo, horário UTC, nível e imagem no SQLite.
- Identifica todas as medições com origem `synthetic`.
- Retoma o contador e o estado dos alertas após reiniciar.
- Registra um alerta ao atingir o limite e evita repetições enquanto continua alto.
- Registra falhas, tenta novamente no modo contínuo e mantém logs com rotação.

O nível determina o desenho da imagem; não há inferência. Há envio opcional à API local; não há transmissão ao Firebase, notificação
externa ou comunicação com o painel nesta versão.

## Transferir os arquivos

No PowerShell do Windows, na raiz do repositório:

```powershell
scp -r ./raspberry igornathan@raspberrypi4:~/monitoramento_enchentes/
```

Se o nome raspberrypi4 não resolver, use o mesmo IP utilizado no SSH.
Em cópias posteriores, não transfira uma pasta runtime com dados locais de teste.
Como alternativa, sincronize esta atualização com o GitHub e atualize um clone
na Raspberry. Os comandos abaixo pressupõem a cópia pelo SCP no caminho indicado.

## Primeiro teste por SSH

```bash
cd ~/monitoramento_enchentes
source .venv/bin/activate
python raspberry/main.py --once
python raspberry/main.py --status
```

Em uma instalação nova: uma medição de 120 cm, zero alertas e um envio pendente.
O comando status consulta os totais sem coletar. É possível usar python3 sem
ativar um ambiente, pois esta versão não depende de bibliotecas externas.

## Execução contínua

```bash
python raspberry/main.py
```

O intervalo padrão é 120 segundos entre o fim de um ciclo e o início do próximo.
Para uma apresentação acelerada:

```bash
python raspberry/main.py --scenario subida --interval 5
```

Pressione Ctrl+C para encerrar. Na execução manual, mantenha o SSH aberto. Para executar sem terminal, instale
os serviços conforme [o guia](../docs/SERVICOS.md). Execute apenas uma instância por pasta
runtime, para preservar a sequência e a ordem dos alertas.

## Configuração

Edite config.json com o programa parado:

| Campo | Significado / padrão |
|---|---|
| device_id | Identificador do dispositivo: pi-001 |
| interval_seconds | Intervalo entre ciclos: 120 segundos |
| scenario | normal, subida ou transbordamento |
| critical_level_cm | Limite crítico: 270 cm |
| hysteresis_cm | Margem para rearmar o alerta: 10 cm |
| runtime_dir | Pasta de dados, relativa ao arquivo de configuração |

| Cenário | Níveis em cm, repetidos em ciclo |
|---|---|
| normal | 120, 125, 130, 125 |
| subida | 120, 180, 240, 275, 290, 280, 250, 180 |
| transbordamento | 280, 300, 320, 300 |

O contador continua após reiniciar e também ao trocar de cenário. Com limite
270 e histerese 10, o alerta dispara ao atingir 270 e só é rearmado quando o nível
fica abaixo de 260. Se a primeira leitura já estiver alta, há um evento.
Os nomes dos cenários não mudam o limite configurado.

Use --config caminho/config.json para outro arquivo. --scenario e --interval
substituem opções apenas na execução atual, sem modificar o arquivo.

## Armazenamento

```text
raspberry/runtime/
├── monitoramento.sqlite3
├── images/
└── collector.log
```

O SQLite contém readings (medições), alerts (eventos) e state (estado do coletor).
image_path é relativo à pasta runtime. sync_status=pending reserva o registro
para sincronização. Com api_url preenchida, até 50 itens são enviados por ciclo,
e somente confirmações válidas mudam o estado para sent.

Os logs têm limite de aproximadamente 1 MB por arquivo, com três backups.
Imagens e medições ainda não têm limpeza automática: acompanhe o espaço livre,
especialmente com ciclos acelerados. Faça backup com o programa parado.
A pasta runtime é ignorada pelo Git.

Falhas de gravação são registradas e o modo contínuo tenta novamente após o
intervalo. --once retorna código 1 em caso de falha. Uma queda abrupta de energia
entre salvar a imagem e confirmar o banco pode deixar uma imagem sem registro;
não há reconciliação automática desses arquivos nesta etapa.

## Testes

Na pasta raspberry, execute:

```bash
python -m unittest discover -s tests -v
```

Os testes usam pastas temporárias e verificam persistência, alertas, validação de
configuração e limpeza de imagem em falha de banco.

## Próxima etapa

Integrar a API com o painel e o Firebase. Depois,
substituir a fonte de teste por Picamera2, adicionar inferência e instalar um
serviço de execução automática. Não é necessário instalar Streamlit na Raspberry
para executar este programa.

## Envio para a API

Preencha api_url para ativar o envio; vazia mantém o modo somente local.
Use --sync-only para transmitir um lote sem coletar. Consulte o
[manual da API](../backend/README.md) para o teste completo e túnel SSH.
O teste de integração requer a pasta backend ao lado de raspberry.


Sincronização independente: o coletor agora tenta enviar a fila durante a espera
entre coletas, a cada 15 segundos após a tentativa anterior. Não exige uma nova
medição. Consulte docs/SINCRONIZACAO.md na raiz do projeto.


Retenção local: cópias de imagens confirmadas com mais de 10 dias são limpas
na inicialização do coletor contínuo e a cada 24 horas. Medições, alertas e
pendências são preservados. Guia: docs/RETENCAO.md na raiz do projeto.
