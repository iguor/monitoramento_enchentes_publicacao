Esta versão lê dados fixos em data/static_data.json. Inclua a pasta data no repositório.

# Publicar no Streamlit Community Cloud

Esta versão abre diretamente na Home, sem login, e usa dados fictícios.
Todas as páginas, inclusive Configuração e Recursos, ficam acessíveis.
Cadastros e configurações não são compartilhados nem persistidos entre sessões.

## Conteúdo do repositório

Coloque `app.py`, `requirements.txt`, `.gitignore`, `.streamlit/config.toml`,
`assets/`, `data/`, `services/`, `ui/`, `tests/`, `docs/`, `README.md` e `VERIFICACAO.md` na raiz
do repositório. Preserve os arquivos `__init__.py` e a pasta `.streamlit`.

Não envie `.venv`, `__pycache__`, PDFs de referência, chaves Firebase ou
`.streamlit/secrets.toml`. O pacote `monitoramento_enchentes_publicacao.zip`
contém apenas os arquivos selecionados para publicação; extraia antes de enviar.
Não envie apenas o ZIP ao GitHub: o Streamlit precisa encontrar `app.py` no repositório.

## Configuração do deploy

1. Entre no GitHub e crie ou abra o repositório escolhido para este projeto.
2. Envie o conteúdo do pacote e salve na branch escolhida (por exemplo, `main`).
3. Entre em https://share.streamlit.io/ e conecte a sua conta GitHub.
4. Crie um aplicativo a partir do repositório e selecione a branch publicada.
5. Configure **Main file path** como `app.py` se os arquivos estiverem na raiz.
6. Em **Advanced settings**, selecione Python 3.12. O mock não precisa de secrets.
7. Clique em **Deploy** e acompanhe os logs de instalação.
8. Verifique o link público, teste as seis páginas e confira a configuração de compartilhamento.

Se enviar a pasta `monitoramento_enchentes` inteira, o caminho principal será
`monitoramento_enchentes/app.py`; prefira o conteúdo diretamente na raiz para
que o tema `.streamlit/config.toml` seja descoberto corretamente.

Não há credenciais de entrada nesta versão. Não use dados reais
nesta versão. Para produção, implemente o adaptador Firebase documentado em `FIREBASE.md`.

Documentação oficial:
https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy
