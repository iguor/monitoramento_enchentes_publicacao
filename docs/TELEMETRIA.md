# Atividade e configuração informada pelo coletor

O coletor contínuo envia um heartbeat a cada aproximadamente 10 segundos, em
uma thread separada da coleta e sincronização. A API registra seu próprio horário
de recebimento no SQLite e considera comunicação recente até 35 segundos.
Ausência de contato não prova desligamento: pode ser falha de rede ou do processo.
A API acessível também não prova que uma medição foi produzida com sucesso.

## Atualizar sem substituir configuração ou bancos

No PowerShell, na raiz do projeto, execute cada linha inteira:

```powershell
scp ./backend/server.py igornathan@raspberrypi4:~/monitoramento_enchentes/backend/
scp ./raspberry/main.py igornathan@raspberrypi4:~/monitoramento_enchentes/raspberry/
scp ./raspberry/heartbeat.py igornathan@raspberrypi4:~/monitoramento_enchentes/raspberry/
```

A instalação anterior da configuração remota é pré-requisito (config_store.py e
control-token.txt na API). O coletor lê a mesma chave no diretório backend/runtime,
na instalação atual com API e coletor na mesma Raspberry. Não é necessário copiar
novamente a chave do painel se ela não mudou. Nunca versione ou compartilhe a chave.

No SSH:

```bash
sudo systemctl restart enchentes-api enchentes-coletor
systemctl is-active enchentes-api enchentes-coletor
curl 'http://127.0.0.1:8000/heartbeat?device_id=pi-001'
```

## O que aparece no painel

Home e Informações do Dispositivo mostram API acessível, atividade recente,
último contato, intervalo e limite carregados, pendências e temperatura.
Esses dados aparecem mesmo que ainda não existam medições.

Configuração consulta periodicamente os valores desejados e informados pelo
coletor. A confirmação significa que os parâmetros foram carregados em memória;
não é confirmação de uma medição concluída. Após parar o coletor, uma confirmação
antiga deixa de valer quando o contato ultrapassa 35 segundos.

A fila e os parâmetros são amostrados pelo loop principal, com sampled_at. Durante
um envio demorado, o heartbeat continua, mas esses valores podem estar antigos.
A temperatura é lida do sistema a cada envio em
/sys/class/thermal/thermal_zone0/temp; sem sensor legível, retorna null.
Imagens e níveis permanecem sintéticos. Leituras de temperatura são do hardware.
--once e --sync-only não iniciam heartbeat contínuo.

## Verificação manual

1. Com API e coletor ligados, aguarde o heartbeat e a atualização do painel.
2. Salve outro intervalo e confira a confirmação na página Configuração.
3. Para testar ausência de atividade mantendo a API acessível, pare apenas o coletor
   com sudo systemctl stop enchentes-coletor; após 35 segundos mais a atualização
   do painel, deve aparecer sem comunicação recente.
4. Reative com sudo systemctl start enchentes-coletor.
5. Se parar também a API, o painel mostra API indisponível e não afirma estado do coletor.

POST /heartbeat exige a chave de controle; GET /heartbeat?device_id=... lê o estado.
A tabela heartbeats conserva apenas a última amostra por dispositivo. A API e o
painel continuam destinados ao protótipo local protegido por túnel SSH.
