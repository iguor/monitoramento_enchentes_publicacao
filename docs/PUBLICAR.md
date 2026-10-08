# Publicação do painel

A versão funcional usa autenticação e dados locais simulados. Antes de publicar
com dados reais, implemente o adaptador Firebase e remova as contas de exemplo.

Envie os arquivos do aplicativo para um repositório GitHub, sem .venv, caches,
chaves de serviço ou secrets.toml. No Streamlit Community Cloud selecione o
repositório, branch, caminho app.py (na raiz) e Python 3.12. O mock não exige secrets.

Referência: https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy

A entrada da raiz encaminha para painel/app.py. Mantenha o requirements.txt
da raiz e painel/requirements.txt versionados, assim como .streamlit/config.toml.
A reorganização local não realiza commit, push nem implantação automática.
