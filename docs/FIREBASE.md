NOTA ATUAL: a versão estática usa data/static_data.json e bloqueia escritas.
O texto abaixo é referência futura; comentários/métodos antigos podem não existir
mais no serviço estático e não indicam integração implementada.

ATUALIZAÇÃO: a interface desta pasta agora funciona sem login. As orientações
abaixo descrevem uma integração FUTURA com autenticação. open_local_session
cria apenas um token técnico local e não deve autorizar operações reais no Firebase.

# Substituir os mocks pelo Firebase

Esta entrega mantém a integração real deliberadamente desativada. Procure comentários
`FIREBASE:` em `services/mock_backend.py`. Crie um adaptador com os mesmos métodos e
substitua a instanciação de `MockBackend` em `app.py` quando a infraestrutura estiver pronta.

## Autenticação e autorização

1. Habilite Email/Password no Firebase Authentication.
2. Faça o login com `pyrebase.auth().sign_in_with_email_and_password(email, password)`
   ou a API REST `accounts:signInWithPassword`. O SDK `firebase-admin` gerencia contas
   e verifica tokens; ele não realiza login com senha.
3. No servidor, use `firebase_admin.auth.verify_id_token(id_token, check_revoked=True)`.
   Derive ADM de uma custom claim `admin: true`. Claim ausente significa Visitante.
   Não aceite o perfil enviado pelo formulário como autorização.
4. Somente um servidor confiável, após verificar ADM, pode executar `auth.create_user`,
   `auth.delete_user` ou `auth.set_custom_user_claims`.
5. Implemente expiração/renovação de ID tokens, revogação e tratamento de erros de rede.
   Limpe tokens e dados privados no logout; nunca registre senha ou token em logs.
6. O Admin SDK possui privilégios que podem ignorar as regras do RTDB. Por isso,
   mantenha validação de identidade e permissão em **todas** as operações do serviço.
   Se usar acesso com token do cliente, configure também as Security Rules do banco.
7. Falha de credencial deve produzir “Acesso não permitido”; indisponibilidade de rede
   deve produzir mensagem de falha de conexão, sem liberar uma sessão de demonstração.

Guarde credenciais em `st.secrets`/variáveis do servidor. O arquivo
`.streamlit/secrets.toml` já está ignorado pelo Git. Nunca faça download da chave
de serviço para o navegador e não inclua a chave no repositório.

## Contratos de dados e vínculo com o TCC

O TCC usa `medicoes/{timestamp_iso}`, `alertas/{timestamp_iso}` e `configuracoes`.
Os comentários do protótipo sugerem uma extensão por dispositivo (`pi-001`), útil
para expansão, mas **não são um esquema implantado**. Pode-se preservar o esquema
original e adaptar os caminhos no serviço.

| Contrato do painel | Campo do TCC / conversão |
|---|---|
| `timestamp` | Instante UTC da chave ISO ou campo explícito; sugerido epoch ms para consultas |
| `nivel_cm` | `medicoes/.../nivel_cm` |
| `pixels_per_meter` | `configuracoes/calibracao/pixels_por_cm × 100` |
| `critical_level_cm` | `configuracoes/limiar_alerta_cm` |
| Referência física futura | `configuracoes/calibracao/linha_referencia_px` |
| URL de imagem | `medicoes/.../imagem_url` |
| Temperatura | `medicoes/.../metadados/temperatura_cpu` |
| Inferência | `medicoes/.../metadados/tempo_inferencia_ms` |

Não confundir limite crítico em centímetros com linha de referência em pixels.
Para escrever a escala de volta ao esquema do TCC, divida px/m por 100.
Valide a calibração da região de interesse na Raspberry Pi antes de produzir medidas.

Mantenha bytes de imagem no Cloud Storage/Firebase Storage; no RTDB armazene somente
metadados e caminho/URL. Faça leituras autorizadas no servidor, com limite de tamanho,
timeout e fallback visual; não suponha que URLs do bucket sejam públicas.
Troque `frame_image` por carregamento dos bytes retornados pelo adaptador e `avatar`
pela foto do perfil, com fallback para o avatar padrão.

Para histórico: use `order_by_child('timestamp')`, `start_at`, `end_at`, índices
`.indexOn` e paginação. Carregue quatro imagens recentes para Home e lotes limitados
de logs. Conserve timestamps UTC e converta apenas para apresentar ao usuário.
O status Online deve derivar de heartbeat recente, não de um valor fixo.

## Alertas e Raspberry Pi

A Raspberry Pi/FastAPI deve capturar e processar, salvar dados, comparar com o limite,
enviar alertas e registrar o resultado. O Streamlit apenas visualiza e configura.
Implemente deduplicação de alertas, fila offline e sincronização no dispositivo/backend;
nunca dependa de alguém manter o dashboard aberto para disparar uma notificação.

Logs de acesso devem ser persistidos no backend e não alteráveis por visitantes.
O pedido permite visitantes lerem esses logs; defina quais dados pessoais realmente
precisam aparecer antes de usar dados reais.

Referências: [Admin Auth](https://firebase.google.com/docs/auth/admin),
[ID tokens](https://firebase.google.com/docs/auth/admin/verify-id-tokens),
[custom claims](https://firebase.google.com/docs/auth/admin/custom-claims).
