# Conferência do protótipo com o TCC — 10/10/2026

Base: 07_09_CC_2026_1.pdf, seções 3.3–3.5 e 4. Não é uma declaração de conclusão dos requisitos.

## Firebase verificado

Projeto `iarah-c569a`, Realtime Database `https://iarah-c569a-default-rtdb.firebaseio.com/`.
Consulta efetiva nesta revisão: 39 análises e quatro prévias em `pi-001`, configuração e telemetria presentes; nenhuma medição física. Conta do responsável habilitada com claim ADM. Índices `timestamp_ms` existentes em análises/medições. Leitura/escrita públicas da raiz bloqueadas.

| Elemento do TCC | Implementação / limite atual |
|---|---|
| Medições: nível, horário, metadados | `medicoes/{device}/{id}`; cm/m e limiar apenas com calibração válida. IDs estáveis evitam duplicação no reenvio. Sem medições fictícias para preencher o banco. |
| Metadados | Inferência disponível em `analysis`; novos envios também têm `metadados` conforme o TCC. Temperatura/luminosidade ausentes por medição ficam sem valor; temperatura do dispositivo existe na telemetria, não se presume contemporânea à captura. |
| Alertas | `alertas/{device}/{id}`, vínculo `id_medicao`; novos envios também têm `id` e `timestamp_alerta`. Registrar alerta não equivale a enviar notificação. |
| Configuração | `configuracoes/{device}`: `critical_level_cm`, `interval_seconds`, `calibration`; correspondem ao limiar, intervalo e calibração do exemplo do TCC. Estrutura por dispositivo é uma extensão do exemplo JSON, não um segundo banco. |
| Imagem/URL | Storage previsto no código, mas bucket não configurado. Novos registros com bucket terão URL de objeto privado; SDK autenticado faz a leitura. Sem bucket, prévias das últimas quatro análises no RTDB e imagens processadas no SQLite local. Isso NÃO cumpre o arquivo completo de imagens brutas/modelos no Cloud Storage. |
| Histórico de análises | `analises/{device}/{id}` separado de medições: segmentação sem calibração não significa nível em cm. |
| Notificações | E-mail e FCM não implementados. Não existem entregas confirmadas nem registros fictícios de notificações. |

## Outros requisitos

- Coleta configurável, IA local, quatro máscaras, painel, controle ADM/Visitante, filas locais e reenvio estão implementados. Câmera preparada, ainda não conectada/testada.
- Testes recebidos são reproduções de imagens do relatório, não capturas atuais do rio.
- Calibração física e erro <=5 cm não validados. Não preencher centímetros até existir referência conhecida.
- Inferência medida anteriormente na Pi: aproximadamente 6,9 s. Meta <=200 ms NÃO atendida.
- Disponibilidade >=99%, operação de campo por sete dias, chuva/iluminação e sete dias offline não comprovados pelos testes atuais.
- API atual é HTTP local em Python, com sincronizador Firebase; não é FastAPI/Docker/Cloud Run como descrito. É necessário implementar essa arquitetura ou ajustar a descrição metodológica com o orientador.
- Publicação do painel no Streamlit Cloud ainda precisa ser concluída; ter `cloud_app.py` não significa implantação pública.
- Retenção existente protege pendências de imagens do coletor; não demonstra uma política completa de retenção dos blobs de análises e do Storage.

O texto também tem divergências internas: seção 3.5.2 pede inferência <=200 ms, mas a tabela de resultados esperados usa 380 ms; alerta aparece com limites de cinco e três minutos; menciona Telegram e depois e-mail/FCM. Esses pontos precisam ser uniformizados, sem tratar resultados esperados como resultados medidos.

## Login nesta revisão

Raspberry respondeu por IPv4 ao domínio de autenticação e expirou por IPv6. `deploy/ajustar_rede.py` prioriza IPv4 em `/etc/gai.conf`, mantendo backup e IPv6 habilitado. Essa prioridade afeta novas conexões da Raspberry como um todo.
O painel agora exibe carregamento, limita a tentativa a 30 s e descarta sessões que retornarem após o prazo. Oculta a barra lateral enquanto deslogado. Login real deve ser confirmado na Raspberry depois da atualização e reinício; testes automatizados não verificam a senha real do usuário.

Diagnóstico sem segredos: `.venv/bin/python deploy/firebase_diagnostico.py`.
Índices (preserva dados/permissões): `.venv/bin/python deploy/firebase_database.py --apply-indexes`.
