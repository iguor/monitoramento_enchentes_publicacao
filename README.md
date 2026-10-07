# Monitoramento de Enchentes — dados estáticos

Home direta, sem login. Todas as telas leem `data/static_data.json`.
Datas e valores não mudam com o relógio, navegação ou reinício. Referência:
05/10/2026 às 12:00 de Brasília. Imagens são desenhos de registros fixos.
Configurações e cadastros são somente leitura; período e exportação também estão desativados.
Firebase e hardware não estão conectados. Consulte `FUNCIONAMENTO.txt`.

Execute nesta pasta:
```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```
Reinicie o servidor após atualizar os arquivos. O ZIP não inclui `.venv`.
Para alterar o cenário intencionalmente, edite o JSON e reinicie.

Testes:
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Gráfico conceitual em assets/dashboard.svg, sem menu de ações. Tabelas estáticas.
Somente navegação, abas e expansores são interativos.
