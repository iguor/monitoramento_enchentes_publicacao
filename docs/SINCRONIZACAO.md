# Tentativas de envio independentes da coleta

Durante a espera entre coletas, o serviço tenta transmitir pendências a cada
15 segundos após a tentativa anterior. Não cria imagens ou medições adicionais.
Mantém um único fluxo de acesso ao SQLite e não deve ser executado junto com
outro coletor ou --sync-only no mesmo banco.

Cada tentativa tem orçamento aproximado de 5 segundos e até 50 registros.
Operações de rede usam timeout limitado pelo tempo restante; rede lenta pode
ultrapassar esse orçamento, pois timeout não é um prazo absoluto de toda a resposta.
Uma fila grande é esvaziada em várias tentativas. Falhas mantêm o registro pendente.
O intervalo de coleta continua contado após o fim do ciclo; o envio pode causar
pequenos atrasos. A atualização remota do intervalo continua disponível.

## Atualizar

No PowerShell da pasta principal, execute uma linha por vez:

```powershell
scp ./raspberry/main.py igornathan@raspberrypi4:~/monitoramento_enchentes/raspberry/
scp ./raspberry/sync.py igornathan@raspberrypi4:~/monitoramento_enchentes/raspberry/
```

No SSH:

```bash
sudo systemctl restart enchentes-coletor
journalctl -u enchentes-coletor -f -o cat
```

Não precisa alterar config.json, API, painel nem serviços systemd. O período de
15 segundos é uma constante do programa, não um campo editável no painel.

## Validar

Com coleta a cada 600 segundos, pare apenas a API e aguarde uma coleta pendente.
Inicie a API novamente. Sem esperar outra coleta, a fila deve diminuir na próxima
tentativa (normalmente em cerca de 15 segundos, mais rede e tempo de processamento).
Nos logs aparece Sincronização independente: N registro(s) enviado(s).
A quantidade de medições deve permanecer igual enquanto só as pendências diminuem.
O painel leva até sua próxima atualização para mostrar o resultado.
