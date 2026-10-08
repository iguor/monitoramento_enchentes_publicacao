# Sistema de Monitoramento de Enchentes

Repositório único do TCC, organizado por componente. Atualmente o painel é
funcional com dados e autenticação simulados em memória; Raspberry e backend
são pastas preparadas para desenvolvimento, sem integração ativa.

## Organização

```text
monitoramento_enchentes_publicacao/
├── app.py                  # Entrada do painel (compatibilidade)
├── requirements.txt        # Encaminha para dependências do painel
├── .streamlit/config.toml  # Configuração do Streamlit executado pela raiz
├── painel/
│   ├── app.py              # Login e navegação
│   ├── requirements.txt
│   ├── services/           # Serviço simulado
│   ├── ui/                 # Telas e componentes
│   ├── assets/             # Referências visuais antigas
│   ├── data/               # Referências estáticas antigas
│   └── tests/              # Testes do painel e serviço simulado
├── raspberry/              # Futuro programa do dispositivo
├── backend/                # Futura API
├── docs/                   # Integração e publicação
└── FUNCIONAMENTO.txt        # Descrição detalhada do painel
```

## Executar no Windows

No terminal da raiz deste repositório, usando um Python instalado:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Se já houver um ambiente válido, não é necessário criá-lo novamente. A pasta
`.venv` local não foi movida e não deve ser enviada ao GitHub. Um ambiente que
aponte para um Python removido precisa ser recriado com um interpretador válido.

| Perfil de teste | E-mail | Senha |
|---|---|---|
| ADM | adm@demo.com | Adm@12345 |
| Visitante | visitante@demo.com | Visita@12345 |

As contas são apenas do mock. Dados e cadastros não persistem entre sessões.
As imagens são geradas em memória. Os arquivos JSON e SVG antigos são referências
não utilizadas pelo painel atual.

## Testes

A partir da raiz, no PowerShell:

```powershell
Push-Location painel
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
Pop-Location
```

## GitHub e publicação

Continue usando este repositório e sincronize as adições, alterações e remoções.
O caminho de entrada no Streamlit continua sendo `app.py` na raiz; não é preciso
alterá-lo para `painel/app.py`. As dependências continuam acessíveis por
`requirements.txt` na raiz. Consulte `docs/PUBLICAR.md`.

Cada componente terá suas próprias dependências e execução. O programa da
Raspberry não depende de manter o navegador ou o painel abertos.

O `.gitignore` exclui ambientes, caches, segredos, bancos e arquivos de execução.
Ele não remove arquivos já rastreados pelo Git. Guarde futuras capturas e outros
artefatos de execução em `runtime/` dentro do componente correspondente.
