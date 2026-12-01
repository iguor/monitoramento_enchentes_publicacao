# Propostas para decisão do Igor: retenção na nuvem (item 6) e regras do alerta por e-mail (item 8)

01/12/2026. Só proposta: nenhum código mudou. Medições só de leitura, autorizadas pelo Igor em 01/12/2026: leitura rasa de `galeria`, `previews`, `analises` e `eventos` de `pi-campo-01` e `pi-001`, amostra de até 20 itens por nó, e listagem com nome e tamanho de `originais/` (e de `mascaras/`, vazia). Lidos ~1,3 MB do RTDB e 9 páginas de listagem do Storage; nada foi baixado além da amostra nem gravado.

## C1. Retenção na nuvem (item 6)

### Tamanho atual (medido em 01/12/2026)

| Onde | pi-campo-01 | pi-001 | Total |
|---|---|---|---|
| RTDB `galeria` (miniatura + metadados) | 6.162 × 16,8 KB ≈ 103,5 MB | 1.614 × 5,8 KB ≈ 9,4 MB | ≈ 112,9 MB |
| RTDB `analises` | 6.162 × 1,8 KB ≈ 11,1 MB | 2.613 × 1,25 KB ≈ 3,3 MB | ≈ 14,4 MB |
| RTDB `previews` (4 por dispositivo) | 4 × 22,5 KB | 4 × 9,9 KB | ≈ 0,13 MB |
| RTDB `eventos` | 30 × 0,3 KB | 7 × 0,3 KB | ≈ 0,01 MB |
| Storage `originais/` | 6.158 objetos, 2.147,5 MB (média 349 KB) | 1.011 objetos, 58,7 MB | 2.225 MB (com 89 objetos e 19,2 MB do `pi-teste-nuvem`) |
| Storage `mascaras/` | 0 | 0 | 0 (começa com o item 19) |

- Bytes em convenção decimal (1 MB = 1.000.000), como as cotas do Firebase.
- Não medidos (fora da autorização): `galeria_tempos` (estimado em ~0,4 MB), `medicoes`, `alertas`, `logs`, `resumo`, `dispositivos`, `configuracoes`, `notificacoes` e os nós do `pi-teste-nuvem`.
- Uso estimado hoje: RTDB ~130 MB de 1 GB sem custo (13%); Storage ~2,2 GB de 5 GB-mês sem custo (45%). Com a Pi desligada desde 25/11, nada cresce.

### Crescimento com a Pi em operação (720 capturas por dia, tamanhos do campo)

| Onde | Por dia | Por mês (30 dias) |
|---|---|---|
| RTDB `galeria` | ~12,1 MB | ~363 MB |
| RTDB `analises` (+ campos da máscara) | ~1,4 MB | ~43 MB |
| Storage `originais/` | ~251 MB | ~7,5 GB |
| Storage `mascaras/` (item 19) | ~0,9 MB | ~27 MB |
| Uploads no Storage (originais + máscaras) | 1.440 | ~43.200 |

- **RTDB:** passa de 1 GB em ~64 dias de operação. A `galeria` (as miniaturas) responde por ~90% do crescimento.
- **Storage:** passa de 5 GB em ~11 dias de operação, mas o excedente é barato (abaixo).

### Preços (páginas oficiais lidas em 01/12/2026)

- **Firebase, plano Blaze** (firebase.google.com/pricing; a página não mostra data de atualização):
  - RTDB: 1 GB armazenado sem custo e depois US$ 5/GB; 360 MB/dia baixados sem custo e depois US$ 1/GB.
  - Storage (`*.firebasestorage.app` em us-central1): sem custo até 5 GB-mês, 100 GB/mês baixados, 5 mil uploads/mês e 50 mil downloads/mês; acima disso, preço do Cloud Storage.
- **Cloud Storage, us-central1** (cloud.google.com/storage/pricing, página em português, lida pelo navegador):
  - Armazenamento por GiB-hora: Standard US$ 0,000027397 (≈ US$ 0,020/GiB-mês); Nearline 0,000013699 (≈ 0,010); Coldline 0,000005479 (≈ 0,004); Archive 0,000001644 (≈ 0,0012).
  - Classe A por mil operações: Standard US$ 0,005; Nearline 0,01; Coldline 0,02; Archive 0,05.
  - Classe B por mil operações: Standard US$ 0,0004; Nearline 0,001; Coldline 0,01; Archive 0,05.
  - Recuperação por GiB: Nearline US$ 0,01; Coldline 0,02; Archive 0,05.
  - Duração mínima: Nearline 30 dias; Coldline 90; Archive 365.
  - Trocar de classe pelo ciclo de vida conta uma operação de classe A da classe de destino, sem cobrança de exclusão antecipada.

### Três políticas (custo estimado para 12 meses de operação contínua, 720 capturas por dia)

**P1. Sem retenção (como hoje)**
- RTDB: o excedente sobre 1 GB a US$ 5/GB-mês soma ~US$ 108 no ano (~US$ 20/mês no 12º mês).
- Storage Standard: ~US$ 11 no ano (~92 GB no fim).
- Uploads acima da cota: ~US$ 2,3 no ano.
- Total: **~US$ 120 por ano**, quase todo pelas miniaturas no RTDB.
- Prós: nada a fazer; histórico completo.
- Contras: custo crescente e sem teto.

**P2. Miniaturas no Storage (recomendada)**
- A API passa a gravar a miniatura em `miniaturas/{d}/{dia UTC}/{id}.jpg` (como a máscara); `galeria/{d}/{id}` fica só com os metadados (~0,4 KB). Uma migração única leva as ~7.800 miniaturas atuais (~113 MB) do RTDB para o Storage.
- RTDB: cresce ~1,7 MB/dia, chega a 1 GB em ~1,5 ano, US$ 0 no ano.
- Storage: +~0,26 GB/mês (miniatura de ~12 KB em binário), ~US$ 12 no ano; mais 21.600 uploads/mês (~US$ 0,11/mês, ~US$ 1,3 no ano).
- Galeria: 24 downloads por página, dentro dos 50 mil sem custo (~2.000 páginas por mês).
- Total: **~US$ 15 por ano**, sem apagar nada.
- Prós: histórico completo; o RTDB deixa de ser o gargalo; mesmo padrão da máscara e do original.
- Contras: código na API e no painel e um script de migração; a Galeria passa a depender do Storage.

**P3. Retenção curta**
- Miniaturas no RTDB só por 30 dias: uma tarefa diária apaga `thumbnail_base64` das mais antigas e mantém os metadados e `galeria_tempos`.
- Originais apagados no Storage depois de 180 dias, por regra de ciclo de vida, com cópia antes pelo lote do ADM.
- RTDB estável em ~0,45 GB; Storage estável em ~45 GB (~US$ 0,8/mês).
- Total: **~US$ 6 por ano**.
- Prós: custo com teto.
- Contras: a Galeria perde as imagens com mais de 30 dias e os originais somem depois de 6 meses (o item 11, reprocessamento, depende deles); a cópia local precisa de disciplina; a tarefa diária precisa rodar em algum lugar (sincronizador da Pi ou Cloud Scheduler).

Mover os originais para Coldline ou Archive não compensa neste volume: são muitos objetos pequenos (~349 KB), e a troca de classe custa US$ 0,02 a 0,05 por mil objetos, perto da economia de armazenamento de alguns meses. Fica como opção só se o Storage passar de dezenas de GB.

## C2. Regras do alerta por e-mail (item 8)

### Comportamento atual (`api/notificacao.py` e `api/servicos.py`)

- **Gatilho:** alerta de nível na medição calibrada (nível ≥ limite crítico), com histerese de 10 cm. Hoje nenhum alerta real foi possível, porque o `pi-campo-01` nunca teve calibração confirmada; só houve alertas de teste.
- **Anti-spam:** no máximo 1 e-mail de alerta a cada 15 min por dispositivo (`INTERVALO_ALERTA_S`). Um alerta dentro da janela fica `suprimida` e **não é enviado depois**.
- **Nível normalizado:** quando o nível cai abaixo de limite − histerese, sai um e-mail de "nível normalizado". Ele fica fora do limite de 15 min.
- **Teste:** botão do ADM, no máximo 1 por minuto (`INTERVALO_TESTE_S`).
- **Tentativas:** até 3 (na hora, +60 s e +5 min; `TENTATIVAS` e `ESPERAS_S`). Depois disso, `falhou`.
- **Relógio dos reenvios:** os pedidos da Pi (heartbeat a cada 60 s e medições). Com a Pi sem rede, os reenvios esperam, mas aí também não há alertas novos.
- **Destinatários:** até 5, em `configuracoes/{d}/notificacao_email`.

### Opções

1. **Resumo das suprimidas.** Ao fim da janela de 15 min, um e-mail com os alertas suprimidos (quantos, nível máximo e último horário).
   - Prós: ninguém perde a informação de que o nível continuou alto.
   - Contras: mais um tipo de e-mail; precisa de um gatilho no fim da janela (o próximo pedido da Pi serve).
2. **Janela configurável pelo ADM** (por exemplo 5, 15, 30 ou 60 min) em `configuracoes/{d}`, com 15 min de padrão.
   - Prós: ajuste ao comportamento do rio sem deploy.
   - Contras: uma janela pequena gera muito e-mail numa cheia.
3. **Normalizado opcional:** uma caixa "avisar quando normalizar", ligada por padrão.
   - Prós: quem só quer alarmes recebe menos.
   - Contras: sem o aviso, quem recebeu o alerta não sabe que passou.
4. **Mais tentativas** (por exemplo 5, até ~30 min) e um evento `email_falhou` em Logs quando esgotar.
   - Prós: resiste a uma queda mais longa do SMTP; a falha fica visível no painel.
   - Contras: um alerta pode chegar atrasado (o RNF é de até 5 min, e só a 1ª e a 2ª tentativa ficam dentro dele).
5. **Manter como está.**
   - Prós: já testado de ponta a ponta (e-mail em 2,1 s, 11/11).
   - Contras: um alerta suprimido some.

Recomendação: **1 + 4 (só o evento `email_falhou`, mantendo 3 tentativas)**, deixando a janela fixa em 15 min. É a menor mudança que evita perder informação, e as duas dependem de calibração confirmada para serem testadas com alerta real (o teste do ADM cobre o envio).
