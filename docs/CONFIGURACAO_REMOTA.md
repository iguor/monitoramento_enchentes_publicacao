# Configuração remota do coletor

Administradores podem salvar intervalo (1 a 86400 segundos) e limite crítico
(0,01 a 100000 cm, maior que a histerese) na página Configuração do modo conectado.
A API grava raspberry/config.json atomicamente e preserva os demais campos.
O formulário detecta alterações concorrentes feitas por outro painel: recarregue
antes de reenviar. Evite editar manualmente o arquivo durante uma gravação remota.

## Atualização na Raspberry

No Windows, na raiz do projeto, copie somente os arquivos de código. Não substitua
config.json nem as pastas runtime:

```powershell
scp ./backend/server.py ./backend/config_store.py igornathan@raspberrypi4:~/monitoramento_enchentes/backend/
scp ./raspberry/main.py igornathan@raspberrypi4:~/monitoramento_enchentes/raspberry/
```

No SSH:

```bash
sudo systemctl restart enchentes-api enchentes-coletor
systemctl is-active enchentes-api enchentes-coletor
```

A API cria backend/runtime/control-token.txt com uma chave aleatória e permissão
0600 no Linux. Ela não é exibida nas telas nem deve ser enviada ao GitHub.

No PowerShell, na raiz do projeto:

```powershell
New-Item -ItemType Directory -Force runtime | Out-Null
scp igornathan@raspberrypi4:~/monitoramento_enchentes/backend/runtime/control-token.txt ./runtime/api-token.txt
```

Não cole o conteúdo dessa chave no chat. A pasta runtime é ignorada pelo Git.
O servidor do painel lê a chave local automaticamente, inclusive usando o atalho.
Mantenha API, túnel e painel funcionando e entre como ADM.

## Uso

Abra Configuração, ajuste os campos e clique em Salvar no coletor. Sucesso confirma
que o arquivo foi salvo, não que o coletor já executou uma nova medição.
O coletor ativo verifica o arquivo a cada dois segundos durante a espera entre
ciclos. Usa o limite na próxima coleta. O intervalo é contado desde o fim do ciclo
anterior; diminuir o intervalo pode antecipar a coleta seguinte.
Envios em andamento podem atrasar a adoção. Um coletor parado aplica ao iniciar.
O argumento --interval de uma execução manual tem prioridade sobre o arquivo;
os serviços fornecidos não usam esse argumento.

Histerese e estado do alerta são preservados. Histórico e limites de registros
anteriores não são recalculados. Identidade, destino da API, pasta de armazenamento
e cenário não são alterados remotamente. A calibração pixel/metro ainda não está
implementada no coletor. A confirmação dos parâmetros carregados agora é feita por heartbeat; consulte TELEMETRIA.md.

Visitantes não veem o formulário e não podem executá-lo. A API exige a chave de
controle para escrita; ela confia no painel como cliente autorizado. A autenticação
de usuários do painel continua sendo de protótipo, sem Firebase. A API permanece
restrita a loopback e túnel SSH e não deve ser publicada na internet.

## Falhas

- Sem chave: copie o arquivo conforme acima.
- Chave inválida: copie novamente a chave da API atualmente em uso.
- Configuração mudou: clique em Recarregar configuração e revise os valores.
- API antiga: atualize os arquivos e reinicie o serviço.
- Para outra instalação: a API aceita --config para indicar o arquivo do coletor.
  O padrão é a pasta raspberry ao lado de backend. Este controle pressupõe API e
  coletor na mesma máquina, como na instalação atual.
