# Radar Transparência

[![CI](https://github.com/caio-machado-dev/radar-transparencia/actions/workflows/ci.yml/badge.svg)](https://github.com/caio-machado-dev/radar-transparencia/actions/workflows/ci.yml)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)

**Avaliação automatizada de portais de transparência pública no Brasil.**

[English version below](#english)

Hoje, avaliar se um portal de transparência cumpre a Lei de Acesso à Informação é um trabalho manual: alguém abre o site, procura item por item (licitações, contratos, despesas, SIC, ouvidoria...) e preenche uma planilha. O Radar Transparência faz essa primeira varredura automaticamente e aponta onde olhar primeiro.

Pensado para controladorias, tribunais de contas, observatórios sociais, jornalistas, pesquisadores e qualquer cidadão.

> **Aviso:** o Radar faz uma **triagem por palavras-chave**. Ele não substitui a verificação humana nem a avaliação oficial do PNTP, do PETP ou de qualquer tribunal de contas. Um link encontrado não garante que a informação esteja completa e atualizada.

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

Leia o [CONTRIBUTING.md](CONTRIBUTING.md). **Nunca envie dados ou documentos internos de órgãos públicos**: use apenas legislação e documentos já publicados.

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

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). License: MIT.
