# Verificação — 26/11/2026

- `backend`: `python -m pytest -q -p no:cacheprovider` (Python 3.13): **77 aprovados**, com banco temporário isolado.
- `frontend`: `npm ci` e `npm run build`: compilação de produção concluída.
- A classe `Reset` passou a se chamar `PasswordReset` em `models.py`, `main.py` e `test_app.py`. A tabela continua `recuperacao_senha`, então bancos existentes não precisam de migração. O nome agora é o mesmo do diagrama de classes do TCC.
- Documentação revisada: endereço público e modo demonstração, servidor 24h e backup, busca por nome comercial, Meus remédios, resultado inferido, escala de cores como aparece na tela (vermelho, âmbar, cinza e contorno tracejado para par sem registro) e referências ao TCC pela numeração atual (Tabela 2, Figura 17, RF020 a RF022).

Não executado nesta revisão: E2E no Chrome, que exigem a FooDrugs completa na porta 8000, e nova conferência do endereço público, verificado pela última vez em 20/11/2026.
