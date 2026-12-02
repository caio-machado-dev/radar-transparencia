# Radar Transparência

[![CI](https://github.com/caio-machado-dev/radar-transparencia/actions/workflows/ci.yml/badge.svg)](https://github.com/caio-machado-dev/radar-transparencia/actions/workflows/ci.yml)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)

**Avaliação automatizada de portais de transparência pública no Brasil.**

[English version below](#english)

Hoje, avaliar se um portal de transparência cumpre a Lei de Acesso à Informação é um trabalho manual: alguém abre o site, procura item por item (licitações, contratos, despesas, SIC, ouvidoria...) e preenche uma planilha. O Radar Transparência faz essa primeira varredura automaticamente e aponta onde olhar primeiro.

Pensado para controladorias, tribunais de contas, observatórios sociais, jornalistas, pesquisadores e qualquer cidadão.

> **Aviso:** o Radar faz uma **triagem por palavras-chave**. Ele não substitui a verificação humana nem a avaliação oficial do PNTP, do PETP ou de qualquer tribunal de contas. Um link encontrado não garante que a informação esteja completa e atualizada.

## Plataforma web

Além da linha de comando, o Radar roda como **plataforma web para a equipe de controle interno**:

- **login por órgão**, com administradores e membros; cada órgão vê só as próprias unidades;
- **cadastro das unidades** gestoras (site, portal e matriz do PETP);
- **verificação em segundo plano**: o botão "Verificar agora" coloca na fila, e um worker visita o portal sem travar a tela;
- **relatório** com o que corrigir, por quê e como, pronto para imprimir;
- **histórico e comparação**: o que é novo, o que foi resolvido e a linha do tempo de apontamentos;
- **pendências conhecidas** registradas na tela, com justificativa, previsão, responsável e quem alterou;
- **verificação semanal automática**, com aviso por e-mail quando surgir apontamento novo.

Para subir num servidor com Docker (web, worker e PostgreSQL):

```bash
cp .env.example .env          # preencha SECRET_KEY e POSTGRES_PASSWORD
docker compose up -d --build
docker compose run --rm web radar-transparencia criar-admin --orgao "Órgão" --nome "Nome" --email voce@orgao.gov.br
```

Para rodar na sua máquina, sem Docker:

```bash
uv sync --extra web
uv run radar-transparencia migrar
uv run radar-transparencia criar-admin --orgao "Órgão" --nome "Nome" --email voce@orgao.gov.br
uv run radar-transparencia servidor      # http://localhost:8000
uv run radar-transparencia worker        # em outro terminal
```

Detalhes de implantação (HTTPS, Railway, Render, Fly.io, backup e variáveis): [docs/DEPLOY.md](docs/DEPLOY.md).

## Como funciona

1. **Coleta:** visita a página inicial do portal e segue os links internos ligados à transparência (até 10 páginas, com pelo menos 1 segundo entre requisições e um User-Agent identificado). O `robots.txt` é respeitado, inclusive o `Crawl-delay`.
2. **Verificação:** para cada critério, procura as palavras-chave primeiro nos links e depois no texto das páginas. O resultado distingue **link encontrado**, **só menção no texto** e **não encontrado**. Links de notícias e de textos de lei não contam como link encontrado.
3. **Nota indicativa:** de 0 a 100, ponderada pelos pesos. Portal bloqueado, fora do ar ou com resultado inconclusivo fica **sem nota**, e não com zero.
4. **Relatório:** gera Markdown, JSON e CSV, com o link da evidência de cada critério.
5. **Painel:** transforma o JSON em um site estático, sem nota nem ranking.

Os critérios ficam em arquivos YAML: dá para criar um conjunto para o seu estado ou município sem mexer em código.

## Instalação

Requer Python 3.11+. Recomendamos o [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/caio-machado-dev/radar-transparencia.git
cd radar-transparencia
uv sync
```

## Uso

```bash
# Avaliar um portal e ver o relatório no terminal
uv run radar-transparencia avaliar https://portal.exemplo.gov.br --nome "Prefeitura Exemplo"

# Avaliar vários portais e salvar os relatórios (md, json e csv)
uv run radar-transparencia lote alvos/exemplo.yaml --saida resultados/

# Gerar o painel a partir do relatório
uv run radar-transparencia painel resultados/relatorio.json --saida site/
uv run python -m http.server -d site 8000   # abra http://localhost:8000

# Listar os critérios e pesos
uv run radar-transparencia criterios

# Usar seus próprios critérios
uv run radar-transparencia avaliar https://portal.exemplo.gov.br --criterios meus-criterios.yaml
```

Exemplo de saída:

```
## Prefeitura Exemplo
**Nota indicativa: 72.5 de 100** (14 com link, 2 só com menção no texto, 7 não encontrados, 8 páginas visitadas)

| Critério                 | Base legal              | Situação        | Evidência |
| Licitações               | LAI, art. 8º, §1º, IV   | Link encontrado | [link]    |
| Encarregado de dados     | LGPD, art. 41, §1º      | Não encontrado  |           |
```

## Plano de adequação ao PETP (TCE-SE)

Para unidades avaliadas pelo Programa Estadual de Transparência Pública de Sergipe, o comando `petp` compara o portal com a [cartilha do ciclo 2026](https://www.tce.se.gov.br/SitePages/cartilhas.aspx) e gera um plano do que corrigir.

```bash
uv run radar-transparencia petp https://orgao.se.gov.br --nome "Órgão" --saida resultados/orgao
```

O robô do TCE-SE (Serigy) avalia o portal pelas marcações `serigySchema` e `serigyItem` publicadas no HTML de cada seção. O Radar visita as mesmas seções e aponta, para cada um dos 66 critérios:

- seção que não abre no caminho esperado (ex.: `/transparencia/Diarias/Relacao`);
- marcações que faltam, com exemplo de código para corrigir;
- data de atualização acima do prazo da cartilha, série histórica sem os 3 exercícios anteriores e exportação só em PDF;
- se o HASH do Invoker está publicado.

Os apontamentos vêm em ordem de prioridade (essenciais primeiro: um essencial não atendido tira o selo), com a base legal e a página da cartilha. A matriz padrão é a 2; use `--matriz 1` se for o caso da unidade. O plano não calcula o índice oficial: confirme cada correção na homologação do Invoker.

### Relatório em HTML

Além do Markdown e do JSON, o comando grava `plano-petp.html`, que abre direto no navegador:

- **sinais de alerta** no topo: critérios essenciais e HASH do Invoker;
- **mapa da cartilha** com os 66 critérios por dimensão, coloridos pela situação;
- **um cartão por apontamento**, com "por que foi apontado", "como corrigir", a lista de marcações para publicar e o exemplo de código com botão de copiar;
- filtros por situação, classificação e texto, e caixas "Resolvido" para acompanhar a correção (ficam salvas só no navegador);
- **versão para imprimir**, que vira o relatório em papel com caixas para marcar.

### Pendências conhecidas

Tem coisa que a unidade já sabe que não atende e está em andamento? Registre num YAML ([exemplo](docs/exemplos/pendencias.yaml)) com número do critério, justificativa, previsão e responsável. O plano separa os apontamentos **novos** das **pendências conhecidas**, e avisa quando uma pendência registrada já não tem apontamento.

```bash
uv run radar-transparencia petp https://orgao.se.gov.br --nome "Órgão" \
  --pendencias pendencias.yaml --saida resultados/orgao

# Atualizou as pendências? Refaça o relatório sem visitar o portal de novo:
uv run radar-transparencia plano resultados/orgao/plano-petp.json --pendencias pendencias.yaml
```

O plano de uma unidade é gerado só na sua máquina. Ele não vai para o painel público.

## Painel

O painel mostra uma matriz de órgãos por item, uma página por órgão (com checklist para imprimir e planilha CSV) e a explicação do método. É HTML estático, sem fontes ou arquivos de terceiros.

Para publicar no GitHub Pages:

1. Em **Settings > Pages**, escolha **GitHub Actions** como fonte.
2. Liste os órgãos em [`alvos/painel.yaml`](alvos/painel.yaml), que começa vazio.
3. O workflow **Painel** roda toda segunda-feira e também pode ser disparado à mão na aba Actions.

Alguns portais podem recusar acessos vindos de servidores na nuvem. Confira a primeira execução.

## Critérios

O conjunto embutido `nacional` tem 23 critérios baseados na legislação federal:

| Tema | Exemplos | Base legal |
| --- | --- | --- |
| Institucional | estrutura, contatos, FAQ | LAI, art. 8º, §1º |
| Planejamento | PPA, LDO, LOA, RREO, RGF | LRF, art. 48 |
| Receitas e despesas | empenho, liquidação, pagamento, diárias | LRF, art. 48-A |
| Pessoal | servidores e remuneração | STF, Tema 483 |
| Licitações, contratos e obras | editais, aditivos, obras | LAI e Lei 14.133/2021 |
| Acesso à informação e ouvidoria | SIC, e-SIC, carta de serviços | LAI e Lei 13.460/2017 |
| Usabilidade | pesquisa, formatos abertos, acessibilidade | LAI, art. 8º, §3º |
| LGPD | encarregado, política de privacidade | Lei 13.709/2018 |

Os pesos são indicativos e **não** reproduzem a pontuação oficial de nenhum programa. Veja o arquivo [`nacional.yaml`](src/radar_transparencia/criterios/nacional.yaml) para o formato.

## Limitações conhecidas

- Portais que carregam tabelas por JavaScript podem gerar falsos negativos (planejado: suporte a Playwright).
- A verificação é por presença de termos: não confere se os dados estão atualizados, completos ou com série histórica.
- A taxa de acerto ainda não foi medida. Já foram vistos falsos positivos de termo parecido (ex.: uma comissão de obras contando como "Obras públicas").
- Alguns portais recusam acessos automáticos e aparecem como sem acesso.
- O painel não guarda histórico entre execuções (planejado).

Veja o [roadmap](docs/ROADMAP.md).

## Como contribuir

Contribuições são muito bem-vindas, principalmente de quem trabalha com transparência pública. Você pode:

- propor critérios ou conjuntos para o seu estado ou município;
- reportar portais em que o Radar erra (falso positivo ou falso negativo);
- pegar uma issue marcada como `good first issue`.

As branches seguem o GitFlow: `main` (versões lançadas), `develop` (integração) e `feature/*`, `release/*` e `hotfix/*`. Pull requests vão para a `develop`. Leia o [CONTRIBUTING.md](CONTRIBUTING.md). **Nunca envie dados ou documentos internos de órgãos públicos**: use apenas legislação e documentos já publicados.

## Licença

[MIT](LICENSE)

---

<a id="english"></a>

## English

**Radar Transparência** is an open-source tool that automatically screens Brazilian public transparency portals against the requirements of Brazil's Access to Information Law (LAI), Fiscal Responsibility Law (LRF), procurement law and LGPD.

It crawls a portal's homepage and its transparency-related internal pages, checks each criterion by keyword (links first, then page text), computes a weighted 0 to 100 score and exports Markdown, JSON and CSV reports with an evidence link per criterion. Criteria live in YAML files, so any state or city can define its own set without touching code.

It is a **screening tool**: it does not replace human review or official evaluations by audit courts.

```bash
uv sync
uv run radar-transparencia avaliar https://portal.example.gov.br
```

For units audited by Sergipe's state transparency program (PETP, TCE-SE), the `petp` command checks the portal against the 66 criteria of the public 2026 guide and writes an action plan (`plano-petp.html`, `.md`, `.json`): what is missing, why, and how to fix it, ordered by priority, with a printable version. Known pending items can be registered in a YAML file so the plan separates them from new findings.

Contributions are welcome. Branches follow GitFlow (`main`, `develop`, `feature/*`, `release/*`, `hotfix/*`). See [CONTRIBUTING.md](CONTRIBUTING.md). License: MIT.
