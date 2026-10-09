# Operação simplificada

## Menu na Raspberry

Os serviços systemd devem estar instalados conforme SERVICOS.md.
No Windows, na raiz do projeto, copie somente o menu:

```powershell
scp ./deploy/controle.py igornathan@raspberrypi4:~/monitoramento_enchentes/deploy/controle.py
```

No SSH:

```bash
python3 ~/monitoramento_enchentes/deploy/controle.py
```

Escolha o número da operação. Iniciar, parar, reiniciar e configurar o início
no boot podem solicitar sua senha sudo. O menu não altera bancos ou config.json.
Sair não interrompe os serviços. Ctrl+C durante os logs volta ao menu.

Ativar/desativar início automático muda apenas o próximo boot; iniciar/parar
muda o estado atual. O status de um serviço parado pode retornar código diferente
de zero: leia a mensagem apresentada pelo systemctl.

## Abrir o painel no Windows

1. Feche os processos manuais do Streamlit e do túnel para liberar as portas.
2. Na pasta principal, dê dois cliques em **Abrir painel.cmd**.
3. Na janela SSH que abrir, informe a senha da Raspberry. Em primeiro acesso,
   confirme a identidade do servidor somente após conferir que é sua Raspberry.
4. O atalho aguarda a API e abre o navegador quando o painel estiver pronto.
5. Para fechar, volte à janela principal e pressione Enter. Isso encerra apenas
   o painel e o túnel iniciados por esse atalho; não para a coleta na Raspberry.

Mantenha as duas janelas abertas durante o uso. Fechar apenas o navegador não
encerra os processos. Utilize Enter para encerramento controlado; fechar a janela
pelo X pode deixar processos ativos. Se a conexão cair, encerre com Enter e abra
o atalho novamente. Não há reconexão automática do atalho nesta versão.

O atalho não guarda senhas nem instala dependências. Ele precisa do OpenSSH do
Windows e de uma .venv válida na raiz com Streamlit instalado. A janela do painel
fica oculta; os logs ficam em runtime/windows/painel.out.log e painel.err.log.
Esses logs são substituídos na próxima abertura. A janela SSH permanece visível
para permitir autenticação por senha. Chaves SSH já configuradas também funcionam.

O arquivo deploy/windows/config.local.json é criado na primeira execução a partir
do exemplo. Edite-o para mudar usuário/endereço, portas e identificador:

```json
{
  "ssh_target": "igornathan@raspberrypi4",
  "local_api_port": 8001,
  "remote_api_port": 8000,
  "panel_port": 8501,
  "device_id": "pi-001"
}
```

Use usuario@IPv4 se o nome não resolver. O arquivo local é ignorado pelo Git.
Nenhuma variável global do Windows é alterada. O atalho inicia o painel restrito
à própria máquina (127.0.0.1). Não serve para publicar a aplicação na internet.
Se uma porta estiver ocupada, o atalho avisa e não encerra processos existentes.

## Limites da validação

Sintaxe PowerShell e encaminhamento de ações do menu foram verificados localmente.
A abertura interativa do SSH e o gerenciamento real pelo systemd precisam ser
validados na máquina Windows e na Raspberry do usuário. Não foram alterados os
serviços ativos pelo assistente.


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
