# Radar Transparência

[![CI](https://github.com/caio-machado-dev/radar-transparencia/actions/workflows/ci.yml/badge.svg)](https://github.com/caio-machado-dev/radar-transparencia/actions/workflows/ci.yml)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)

**Avaliação automatizada de portais de transparência pública no Brasil.**

[English version below](#english)

Hoje, avaliar se um portal de transparência cumpre a Lei de Acesso à Informação é um trabalho manual: alguém abre o site, procura item por item (licitações, contratos, despesas, SIC, ouvidoria...) e preenche uma planilha. O Radar Transparência faz essa primeira varredura automaticamente e aponta onde olhar primeiro.

Pensado para controladorias, tribunais de contas, observatórios sociais, jornalistas, pesquisadores e qualquer cidadão.

> **Aviso:** o Radar faz uma **triagem por palavras-chave**. Ele não substitui a verificação humana nem a avaliação oficial do PNTP, do PETP ou de qualquer tribunal de contas. Um link encontrado não garante que a informação esteja completa e atualizada.

## Como funciona

1. **Coleta:** visita a página inicial do portal e segue os links internos ligados à transparência (até 10 páginas, com 1 segundo entre requisições e um User-Agent identificado).
2. **Verificação:** para cada critério, procura as palavras-chave primeiro nos links (evidência mais forte) e depois no texto das páginas.
3. **Nota:** calcula uma nota de 0 a 100 ponderada pelos pesos dos critérios.
4. **Relatório:** gera Markdown, JSON e CSV, com o link da evidência de cada critério.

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

# Listar os critérios e pesos
uv run radar-transparencia criterios

# Usar seus próprios critérios
uv run radar-transparencia avaliar https://portal.exemplo.gov.br --criterios meus-criterios.yaml
```

Exemplo de saída:

```
## Prefeitura Exemplo
Nota: 72.5 de 100 (16 de 23 critérios encontrados, 8 páginas visitadas)

| Critério                 | Base legal                         | Situação       | Evidência |
| Licitações               | LAI, art. 8º, §1º, IV; ...          | Encontrado     | [link]    |
| Encarregado de dados     | LGPD, art. 41, §1º                 | Não encontrado |           |
```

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
- Ainda não respeita automaticamente o `robots.txt` (planejado).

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
