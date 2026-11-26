# Drug-Food Checker

Sistema web em português baseado no TCC de Cauê Gaspar Macrini e João Pedro Alves Domingos (UDF). React + Vite, FastAPI + SQLAlchemy + RapidFuzz, grafo Cytoscape.js, PostgreSQL por Docker e SQLite para desenvolvimento local.

**Base de dados:** o sistema usa a **FooDrugs 4.0.0 completa** (IMDEA Food Institute, CC BY 4.0), importada integralmente do arquivo oficial: 10 tabelas e **30.797.702 registros**, incluindo **1.108.429 registros de mineração de texto**, **439.338 documentos** e **26.365.254 resultados moleculares**. Detalhes em [FOODRUGS-COMPLETA.md](FOODRUGS-COMPLETA.md).

**Demonstração pública:** https://drugfood.painel.host (modo demonstração, com entrada como visitante; ver [Demonstração pública](#demonstração-pública)).

**Apresentação:** consulte [APRESENTACAO.md](APRESENTACAO.md) para iniciar localmente, abrir o endereço público e seguir o roteiro. A última verificação está em [VERIFICACAO-2026-11-26.md](VERIFICACAO-2026-11-26.md); capturas de tela para o documento do TCC ficam em `capturas-tcc/` (geradas por `frontend/capturas.mjs`).

## Executar no Windows

Requer Python 3.12+, Node.js 22+ e, para a base completa, pelo menos 10 GB livres. Na pasta deste projeto:

```powershell
./setup.ps1
./Instalar-FooDrugs.ps1
./start.ps1
```

`Instalar-FooDrugs.ps1` baixa o arquivo oficial (1,56 GB), confere o checksum MD5, importa as dez tabelas, constrói os índices, classifica os registros pelas regras de risco e ativa a versão `foodrugs-4.0.0-completa`. É executado uma vez por computador e pode levar de vários minutos a mais de uma hora, conforme a conexão. Sem essa etapa, o sistema funciona com o catálogo complementar de 25 medicamentos descrito abaixo.

Se necessário, informe o executável: `./setup.ps1 -Python 'C:/caminho/python.exe'`.
Abra **http://127.0.0.1:8000**, clique em **Criar conta gratuita** e cadastre sua conta. Não há conta nem senha padrão. Contas e histórico são persistidos em `backend/drugfood.db`; a FooDrugs fica em `.local-data/foodrugs-v4.sqlite`. Mantenha o terminal de execução aberto; Ctrl+C encerra o servidor.

Administrador:

```powershell
cd backend
../.venv/Scripts/python.exe manage.py create-admin
```

A conta administrativa é criada de forma interativa, com senha própria e aceite. Ao entrar nela, aparece a opção Administração. Contas comuns não acessam as rotas administrativas.

## PostgreSQL e Docker

O projeto inclui a configuração; o Docker Engine precisa estar iniciado.

1. Copie `.env.example` para `.env`.
2. Preencha `POSTGRES_PASSWORD` e `JWT_SECRET` com valores aleatórios diferentes de pelo menos 32 caracteres. Para a senha do banco, use hexadecimal, evitando necessidade de escape na URL.
3. Execute `docker compose --profile dev up --build`.
4. Acesse http://127.0.0.1:8000. A caixa de e-mails de desenvolvimento fica em http://127.0.0.1:8025.
5. Crie um administrador com `docker compose exec app python manage.py create-admin`.

O banco não publica porta externa. Os dados permanecem no volume `postgres_data`. Não remova esse volume se desejar manter as contas.

A FooDrugs completa não é copiada para a imagem Docker (`.local-data` está no `.dockerignore`). Para usá-la no container, monte o arquivo `foodrugs-v4.sqlite` como volume somente leitura e aponte `FOODRUGS_DB` para ele.

Para ambiente público, configure `APP_ENV=production`, `DOMAIN` com domínio sob seu controle, `APP_ORIGIN=https://seu-dominio` e SMTP real. Use `docker compose --profile production up --build -d`. O Caddy fornece HTTPS, e os cookies tornam-se Secure. A configuração de produção exige segredo e origem HTTPS; não configure o perfil de e-mail de teste para envio real. Esse perfil (PostgreSQL, Caddy e SMTP real) não foi validado em servidor; o endereço público atual usa o caminho descrito abaixo.

## Demonstração pública

Endereço: **https://drugfood.painel.host**. Alternativo: https://drugfood.tail7a6e28.ts.net (Tailscale Funnel).

A instância pública roda no computador da apresentação, na porta 8002, com a FooDrugs completa e em modo demonstração (`DEMO_MODE=true`): o acesso é pelo botão "Entrar como visitante", e cadastro, recuperação de senha, administração e exclusão de conta ficam desativados. Uma faixa pede para não informar dados reais de saúde. O acesso externo passa por um túnel nomeado da Cloudflare (`drugfood`), sem abrir portas no roteador; a configuração do túnel fica em `%USERPROFILE%/.cloudflared/drugfood.yml`, fora do repositório. `APP_ORIGIN` aceita mais de uma origem separada por vírgula; a primeira é usada nos links de e-mail.

`Servidor-24h.ps1` pode ser executado várias vezes sem efeito colateral: a tarefa agendada "Drug-Food Checker - servidor 24h" o chama no logon e a cada 5 minutos (por `Servidor-24h.vbs`, sem abrir janela), e ele liga apenas o que estiver fora do ar: aplicação, túnel e funnel. O registro fica em `.local-run/servidor-24h.log`. `backend/backup_db.py` copia o banco de contas com a API de backup do SQLite, confere a cópia com `PRAGMA integrity_check` e mantém as 14 mais recentes em `backups/drugfood/`.

Não é hospedagem gerenciada: o endereço depende desse computador ligado e conectado.

## Funcionalidades

- Cadastro, consentimento versionado, login, logout e recuperação de senha.
- Perfil opcional com idade, peso, altura, IMC, condições, doença renal/hepática, medicamentos, suplementos e álcool.
- Autocompletar sobre os 161.495 termos de medicamentos e 50.796 termos alimentares da FooDrugs, com cerca de 90 sinônimos em português para os medicamentos e alimentos mais comuns (ex.: sinvastatina → Simvastatin, cafeína → Caffeine, toranja → Grapefruit, leite → MILK, chá verde → Green Tea). A consulta exige selecionar o termo, evitando substituição silenciosa de medicamentos.
- Busca por nome comercial: marcas da lista de preços da CMED/ANVISA (dados públicos, `data/cmed-marcas.csv`) apontam para o princípio ativo indexado na FooDrugs. Marcas sem correspondência exata ficam de fora, sem adivinhação.
- Resultado com **indicador de risco por cores** (vermelho: risco elevado; âmbar: atenção; cinza: nenhuma interação identificada; contorno tracejado: sem registro na base) e resposta direta em português ("Evite…", "Pode haver interação…", "Sem interação identificada"), explicação simplificada de como a interação acontece e a seção "Por que esta classificação", com as regras e contagens que levaram à cor. Detalhes em [CLASSIFICACAO-RISCO.md](CLASSIFICACAO-RISCO.md).
- Ajuste do nível pelo perfil clínico com os quatro modificadores da Tabela 2 do TCC.
- Resultado inferido: quando o par literal não tem registro ou não descreve interação, relações curadas de sinônimos, classes e componentes (ex.: Alcohol = Ethanol, fenelzina → IMAO, espinafre → vitamina K, queijo → tiramina) trazem a evidência indireta, rotulada como inferida e limitada a Atenção (`backend/term_links.py`).
- Meus remédios: lista pessoal de até 15 medicamentos, guardada no perfil clínico (entra na exportação e é apagada com a conta). Um alimento pode ser conferido contra todos eles, e a tela agrupa os alimentos que pedem atenção.
- Evidências paginadas sobre todos os registros textuais do par: trechos que indicam interação aparecem primeiro, cada um marcado como "Indica interação", "Apenas menciona os dois" ou "Sem efeito observado", com trecho original, identificadores, link para a referência e versão da base.
- Base de conhecimento com busca por medicamento/alimento/sinônimo, alimentos associados paginados e abertura direta da consulta.
- Tela **Dados FooDrugs**: contagem e integridade por tabela, explorador das 10 tabelas originais e busca de relações moleculares (escore tau) com o estudo de origem.
- Grafo interativo com medicamento, alimento, composto, mecanismo e fonte; seleção também disponível por botões.
- Histórico individual, filtros por risco/período e reabertura do resultado original.
- Visualização/exportação JSON e exclusão com confirmação e senha.
- Administração: importar uma versão JSON, consultar e ativar versões, auditoria e ativar/desativar/excluir contas comuns.

## Bases e interpretação dos resultados

### FooDrugs 4.0.0 completa (base ativa)

Importação integral de `FinalFooDrugs_v4.sql` (1.561.331.208 bytes, MD5 `3c8f26240dd571ded1e4b100d1dfc9d2`), sem amostragem e sem executar o SQL baixado:

| Tabela | Registros | Conteúdo |
|---|---:|---|
| `TM_interactions` | 1.108.429 | Associações medicamento–alimento extraídas de textos |
| `texts` | 439.338 | Documentos e trechos de origem |
| `cmap_foodrugs` | 26.365.254 | Resultados moleculares (escore tau) |
| `topTable` | 2.799.422 | Expressão gênica diferencial |
| `cmap` | 70.895 | Compostos, genes e linhagens celulares |
| `misc_sample` | 6.846 | Atributos das amostras |
| `sample` | 4.559 | Amostras experimentais |
| `nodes` | 2.617 | Nós dos estudos |
| `misc_study` | 192 | Atributos dos estudos |
| `study` | 150 | Estudos de expressão gênica |

Os registros textuais formam 632.092 pares medicamento–alimento distintos. Todos os registros textuais têm documento correspondente e são pesquisáveis. A contagem de termos não equivale ao número de medicamentos comercializados: nomes podem representar classes, compostos ou erros de extração.

A FooDrugs registra que um medicamento e um alimento aparecem juntos em um trecho, mas **não informa a gravidade**. O sistema deriva o nível de risco do TCC (0, 1 ou 2) com **regras explícitas e auditáveis** que leem cada trecho: gravidade declarada nas monografias do Drugs.com incluídas na base, alterações farmacocinéticas ou de efeito descritas nos estudos, recomendações como "evitar" e estudos que não observaram efeito. Não há modelo treinado (o TCC justifica regras explícitas por rastreabilidade e pela falta de dados rotulados). As regras, os critérios de cada cor e o desempenho medido estão em [CLASSIFICACAO-RISCO.md](CLASSIFICACAO-RISCO.md). O escore tau dos dados moleculares não é convertido em risco. A classificação é heurística, sem validação clínica, e a base não cobre todas as interações existentes.

Fonte e atribuição: Piette Gómez, Lacruz Pleguezuelos e colaboradores, IMDEA Food Institute, [FooDrugs 4.0.0 no Zenodo](https://doi.org/10.5281/zenodo.8192515), licença CC BY 4.0. [Artigo original](https://doi.org/10.1093/database/baad075). As tabelas originais são preservadas; as modificações consistem em índices de busca e sinônimos em português.

### Catálogo complementar

Sem executar a instalação FooDrugs, o banco novo usa um catálogo demonstrativo de **25 medicamentos, 19 alimentos/bebidas e 49 associações**, em `data/catalogo-oficial.json`. São sínteses em português de **23 referências da FDA e do MedlinePlus/ASHP**, consultadas em 08/10/2026. Cada registro informa fonte, orientação de consumo e data de consulta. As orientações não foram validadas por revisão clínica independente e não recebem automaticamente uma gravidade numérica. Consulte [CATALOGO.md](CATALOGO.md) para escopo e procedência. Com a FooDrugs instalada, o catálogo continua disponível como versão inativa na Administração.

O arquivo `data/starter.json` preserva a amostra FDA anterior (cinco associações). `data/foodrugs-example.json` contém 100 registros reais da `TM_interactions`, usados nos testes do conversor de recortes. Bancos já existentes não são sobrescritos na inicialização. O histórico mantém as evidências da data de cada consulta.

### Conversor de recortes (não é a instalação integral)

`backend/foodrugs_import.py` converte uma parte do dump em JSON importável pela Administração (até 10 mil registros / 8 MB por versão). Serve apenas para recortes e testes:

```powershell
cd backend
../.venv/Scripts/python.exe foodrugs_import.py C:/dados/FinalFooDrugs_v4.sql --output ../data/minha-base.json --limit 5000 --version foodrugs-4-recorte-5000
```

Ativar um JSON pela Administração troca a versão ativa. Para voltar à base completa, use **Ativar versão** em `foodrugs-4.0.0-completa`.

### Classificação revisada

O contrato JSON está em `data/starter.json` e na documentação da API `/docs`. Para habilitar um risco, o registro precisa de `base_risk` (0, 1 ou 2), `reviewed: true` e `risk_basis` não vazio. Esse campo é uma declaração do administrador; o software não verifica a qualificação clínica do revisor. Não marque registros como revisados sem uma revisão efetiva. Sem esses campos o risco fica nulo. Nunca se converte automaticamente um escore molecular em risco clínico.

Os quatro modificadores da Tabela 2 do TCC estão em `backend/services.py`, limitados a 0–2. Eles são uma heurística acadêmica, não um modelo validado. Com a FooDrugs, os modificadores são aplicados ao nível base derivado pelas regras, quando o usuário ativa "Considerar meu perfil clínico". As propriedades do medicamento usadas pela Tabela 2 (metabolismo por CYP450, excreção renal, hepatotoxicidade) vêm de listas explícitas em `backend/risk_rules.py` e do mecanismo detectado nos trechos. Um par ausente da base recebe nível 0, sem modificadores, conforme o fluxo alternativo do caso de uso Consultar Interação Medicamento-Alimento, e aparece com contorno tracejado e a indicação "Sem registro na base", para não sugerir segurança. Peso, IMC, doenças livres e suplementos são armazenados, mas não geram modificadores além daqueles definidos no TCC.

## Segurança e privacidade implementadas

BCrypt custo 12, JWT de 8 horas em cookie HttpOnly/SameSite Strict, revogação de sessões no logout, mudança de senha e desativação. Tokens de recuperação expiram em 30 minutos, são armazenados com hash e consumidos uma vez. O cliente usa JSON e a API valida origem para reduzir CSRF. Limitação de taxa local por IP: 20 solicitações/minuto para autenticação e 120/minuto para as demais rotas.

Histórico vinculado por UUID mensal, com mapa de propriedade separado. Logs usam HMAC do identificador, sem conteúdo clínico. Exclusão remove a conta e seus dados associados no banco ativo. A FooDrugs é aberta somente para leitura e não contém dados de usuários. SQLite de desenvolvimento e arquivos de e-mail não são criptografados; backup, retenção, governança, criptografia em repouso e revisão jurídica/clínica devem ser definidos para operação real. Não se declara conformidade integral com a LGPD apenas por implementar essas funções.

Sem SMTP, em desenvolvimento, a recuperação grava o link em `backend/outbox/`, sem expô-lo na API. Em produção, configure SMTP; falhas de entrega geram evento técnico genérico no servidor. Nunca distribua `.env`, `.local-secret`, bancos locais ou `outbox`.

## Desenvolvimento e testes

Frontend com atualização automática: `cd frontend; npm run dev`. Nesse caso inicie a API com `APP_ORIGIN=http://127.0.0.1:5173` e porta 8000. A proxy do Vite encaminha `/api`.

```powershell
cd backend
../.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
../.venv/Scripts/python.exe validate_risk.py   # desempenho das regras de risco (requer a FooDrugs instalada)
cd ../frontend
npm run build
node foodrugs.e2e.mjs
node e2e.mjs
node library.e2e.mjs
```

Os E2E precisam da aplicação na porta 8000 e do Google Chrome. `foodrugs.e2e.mjs` exige a FooDrugs completa ativa; `e2e.mjs` e `library.e2e.mjs` foram escritos para o catálogo complementar. Os testes criam apenas contas de teste próprias. O backend usa banco temporário isolado nos testes. Capturas: `preview-foodrugs-resultado.png`, `preview-foodrugs-evidencia.png`, `preview-foodrugs-completa.png` e `preview-foodrugs-mobile.png`. Se o build falhar por restrição de leitura de diretórios em ambientes Windows isolados, use `npm run build -- --configLoader runner`.

Última verificação em 26/11/2026 ([VERIFICACAO-2026-11-26.md](VERIFICACAO-2026-11-26.md)): 77 testes Python aprovados e build de produção. Validação completa em 11/10/2026 ([VERIFICACAO-2026-10-11.md](VERIFICACAO-2026-10-11.md)): E2E da FooDrugs completa no Chrome (desktop e mobile) sem erros JavaScript. Regras de risco: 80% das interações do Drugs.com reconhecidas só pelos artigos; 88,5% das interações do catálogo FDA/MedlinePlus não ficam verdes; em avaliação cega de 60 pares realistas, precisão de 86,7% e sensibilidade de 70,3% (detalhes e limitações em [CLASSIFICACAO-RISCO.md](CLASSIFICACAO-RISCO.md)). Tempo das consultas na camada de dados: busca de termos de 2 a 5 ms, evidências de um par de 4 a 16 ms, busca molecular cerca de 0,2 s, todas abaixo da meta de 3 s do TCC (medição de 10/10/2026). Não foi feito teste de carga com usuários simultâneos nem teste em PostgreSQL/Docker.

## Organização

- `backend/main.py`: API e segurança; `models.py`: persistência; `schemas.py`: contratos e validação; `services.py`: busca, consulta e regras do catálogo.
- `backend/risk_rules.py`: regras de classificação de risco e textos do resultado; `classify_foodrugs.py`: aplica as regras a todos os registros; `validate_risk.py`: mede o desempenho das regras e gera a amostra para revisão humana.
- `backend/download_foodrugs.py`: download retomável com verificação MD5; `foodrugs_full.py`: leitor do dump sem executar SQL; `index_foodrugs.py`: índices e sinônimos; `install_foodrugs.py`: instalação e ativação; `foodrugs_store.py`: consultas somente leitura à base completa; `foodrugs_import.py`: conversor de recortes.
- `backend/cmed_marcas.py`: nomes comerciais da CMED; `term_links.py`: sinônimos, classes e componentes usados na inferência; `term_filter.py`: termos ocultos por não serem alimentos ou medicamentos; `pt_names.py`: nomes exibidos em português; `backup_db.py`: backup do banco de contas.
- `backend/avaliacao/`: amostras, scripts e kits das avaliações (cega, por farmacêuticos e por bulas); ver `LEIAME.md` na pasta.
- `frontend/src/`: interface (`main.jsx`, `Library.jsx`, `Foodrugs.jsx` para a tela Dados FooDrugs, `Molecular.jsx` para relações moleculares).
- `data/`: catálogo, exemplos e `foodrugs-full-manifest.json` (contagens e checksum da importação). `.local-data/`: dump e banco FooDrugs (fora do Git).

- Raiz: `setup.ps1`, `start.ps1` e `Instalar-FooDrugs.ps1` (instalação e execução), `Apresentar.ps1`/`Parar-Apresentacao.ps1` (apresentação local), `Servidor-24h.ps1` e `Publicar-Tailscale.ps1` (endereço público). `capturas-tcc/`: scripts e capturas de tela usadas no TCC.

O diagrama de classes e o DER do TCC foram feitos a partir de `backend/models.py`. Listas clínicas e metadados de evidência ficam em campos JSON.

Veja `REQUISITOS.md` para a correspondência entre os requisitos do documento e a implementação.
