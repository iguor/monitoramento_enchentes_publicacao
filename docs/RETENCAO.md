# Retenção local de imagens — 10 dias

O coletor contínuo executa a limpeza na inicialização e a cada 24 horas enquanto
estiver em execução. Remove apenas PNGs diretamente na pasta runtime/images,
registrados no SQLite, com todas as referências confirmadas como sent e idade
superior a 10 dias desde a captura (horário UTC). Pendências, arquivos recentes,
referências inválidas e caminhos externos são preservados. Links simbólicos são
recusados. Arquivos órfãos não são removidos automaticamente.

Medições e alertas continuam no banco. image_path pode apontar para uma cópia local
já removida. As imagens recebidas pela API continuam no banco do backend e no
painel. Como a API também roda no cartão da Raspberry, esta limpeza reduz apenas
as cópias locais; o banco da API e o histórico SQLite continuam crescendo.
Mantenha backup do backend: sent significa que a API confirmou a gravação, não
que existe backup externo. A política não revalida cada imagem remota antes de apagar.

## Atualizar

No Windows, na raiz do projeto, execute uma linha por vez:

```powershell
scp ./raspberry/retention.py igornathan@raspberrypi4:~/monitoramento_enchentes/raspberry/
scp ./raspberry/main.py igornathan@raspberrypi4:~/monitoramento_enchentes/raspberry/
```

Antes de reiniciar, consulte a previsão no SSH (não apaga nada):

```bash
cd ~/monitoramento_enchentes
python3 raspberry/retention.py
```

candidates e candidate_bytes indicam o que poderá ser removido; protected indica
referências mantidas pela regra; missing são cópias elegíveis já ausentes; unsafe
são caminhos recusados; disk_free_bytes informa espaço livre no volume.

Para ativar no coletor atualizado:

```bash
sudo systemctl restart enchentes-coletor
journalctl -u enchentes-coletor -n 30 --no-pager
```

Os logs mostram Retenção local com totais e eventuais erros. A primeira limpeza
ocorre ao iniciar. Nenhum arquivo da Raspberry foi removido pelo assistente.
--apply permite limpeza manual, mas deve ser usado apenas com o coletor parado.
Não execute duas instâncias do coletor ou limpeza simultânea sobre a mesma pasta.
Datas incorretas no relógio afetam a retenção; mantenha a hora da Raspberry correta.
