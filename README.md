# Monitoramento de Enchentes — painel funcional

Login, ADM/Visitante, seis páginas, gráfico interativo, períodos, CSV, atualização,
calibração, cadastro e remoção restaurados. Firebase continua simulado, com dados
em memória por sessão e imagens ilustrativas. Consulte FUNCIONAMENTO.txt.

| Perfil | E-mail | Senha local |
|---|---|---|
| ADM | adm@demo.com | Adm@12345 |
| Visitante | visitante@demo.com | Visita@12345 |

No terminal desta pasta, após parar o servidor anterior:
```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

A sessão não persiste em banco. Cadastros podem ser testados após Sair na mesma
sessão, sem recarregar o navegador. O ZIP não contém o ambiente .venv.

Testes:
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Os dados JSON e SVG antigos são referências não utilizadas. A publicação permanece adiada.
