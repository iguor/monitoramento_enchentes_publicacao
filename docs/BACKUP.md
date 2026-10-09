# Backup e espaço em disco

O backup inclui o banco do coletor (medições, alertas e estado), o banco da API
(com imagens recebidas), config.json e arquivos de imagens ainda pendentes.
Cópias locais de imagens já confirmadas não são incluídas: seus bytes estão no
banco da API. Arquivos órfãos, logs, código e chaves de controle não são incluídos.
O código deve estar guardado no GitHub. O backup não é criptografado.

## Instalação

No PowerShell, na raiz do projeto:

```powershell
scp ./deploy/backup.py igornathan@raspberrypi4:~/monitoramento_enchentes/deploy/
scp ./raspberry/heartbeat.py igornathan@raspberrypi4:~/monitoramento_enchentes/raspberry/
```

Reinicie o coletor para enviar o espaço livre:

```bash
sudo systemctl restart enchentes-coletor
```

Home e Informações do Dispositivo exibem espaço livre em GiB. Há aviso abaixo de
10% livre; é uma leitura do volume inteiro, não só do projeto. Dados sem contato
recente representam a última amostra. A temperatura e os demais indicadores permanecem.

## Criar backup consistente

Pare ambos os serviços durante o backup para evitar divergência entre os dois
bancos e a limpeza de imagens enquanto a cópia ocorre. Não altere configurações
ou execute outro coletor nesse período. No SSH:

```bash
cd ~/monitoramento_enchentes
sudo systemctl stop enchentes-coletor enchentes-api
python3 deploy/backup.py
sudo systemctl start enchentes-api enchentes-coletor
```

Confira a mensagem antes de considerar o backup concluído. Mesmo em falha,
reinicie os serviços. O script não para nem inicia serviços automaticamente.
Usa a API de backup do SQLite, verifica integridade dos bancos e hashes SHA-256
dos arquivos. Somente ao concluir renomeia o ZIP temporário para o nome final.
Imagem pendente ausente causa falha em vez de produzir um backup incompleto.
O horário no nome do ZIP é UTC. Não há limpeza automática de backups.

O arquivo fica em runtime/backups/enchentes-DATA-ID.zip na raiz do projeto.
É necessário espaço para os bancos temporários e o ZIP: reserve mais que duas
vezes o tamanho dos bancos e imagens pendentes. Uma falha de energia pode deixar
temporários. Não remova arquivos do runtime do coletor ao limpar backups.

## Copiar para o Windows

Na raiz do projeto no PowerShell:

```powershell
New-Item -ItemType Directory -Force runtime/backups | Out-Null
scp 'igornathan@raspberrypi4:~/monitoramento_enchentes/runtime/backups/*.zip' ./runtime/backups/
```

A pasta runtime não é versionada. Uma cópia apenas no mesmo cartão não protege
contra falha do cartão: guarde também em outro dispositivo.

Para verificar uma cópia, substitua NOME pelo nome do arquivo criado:

```powershell
.\.venv\Scripts\python.exe deploy/backup.py --verify runtime/backups/NOME.zip
```

## Restauração manual

Com serviços parados, faça uma cópia dos dados atuais antes de substituir arquivos.
Extraia um ZIP confiável para uma pasta separada e verifique-o primeiro.

- collector.sqlite3 vai para a pasta runtime do coletor como monitoramento.sqlite3.
- api.sqlite3 vai para backend/runtime/received.sqlite3.
- collector/images contém imagens pendentes; copie-as para a pasta images do coletor.
- config.json vai para raspberry/config.json; confira runtime_dir e api_url.

Não apague os bancos atuais sem guardar sua cópia. Preserve permissões do usuário
igornathan. As chaves existentes devem ser mantidas; em máquina nova, a API gera
outra chave e será necessário copiar a nova chave para o painel. O acesso às imagens
confirmadas continua pelo banco da API; não se recriam todas as cópias locais antigas.
Após reiniciar, confira health, status do coletor e leitura das imagens no painel.
Não há restauração automática nesta versão.


## Backup pelo menu

Atualize deploy/controle.py e deploy/backup.py na Raspberry. Abra o menu com
python3 ~/monitoramento_enchentes/deploy/controle.py e use:

1. Opção 3: parar API e coletor.
2. Opção 8: criar backup. O menu recusa se o estado de algum serviço não for inactive.
3. Opção 2: retomar os serviços, mesmo se o backup falhar.
4. Opção 9: verificar o ZIP mais recente em runtime/backups (pode ser feito com serviços ativos).

A opção 9 escolhe pela data de modificação e confere o conteúdo; não restaura nem
apaga dados. Processos Python manuais não são detectados pelo estado dos serviços:
encerre-os antes. A verificação dos serviços não impede que outro terminal os inicie;
não faça alterações durante a cópia. Nenhum backup é enviado ao Windows automaticamente.
