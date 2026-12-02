# Como contribuir

Obrigado pelo interesse! O Radar Transparência existe para facilitar o controle social, e toda ajuda conta.

## Preparando o ambiente

```bash
git clone https://github.com/caio-machado-dev/radar-transparencia.git
cd radar-transparencia
uv sync
uv run pytest
uv run ruff check .
```

## Tipos de contribuição

### Critérios

Os critérios ficam em `src/radar_transparencia/criterios/*.yaml`. Para propor um conjunto novo (por exemplo, o programa de transparência do seu estado):

1. Copie `nacional.yaml` com um nome novo (ex.: `petp-sergipe.yaml`).
2. Para cada critério, informe `id`, `title`, `legal_basis`, `category`, `weight` e `keywords`.
3. Cite a fonte pública da metodologia no topo do arquivo.
4. Rode `uv run radar-transparencia criterios --criterios seu-arquivo.yaml` para conferir.

### Falsos positivos e falsos negativos

Achou um portal em que o Radar errou? Abra uma issue com a URL, o critério e o que você esperava. Se puder, inclua um trecho do HTML como fixture de teste em `tests/fixtures/`.

### Código

1. Crie uma branch a partir da `main`.
2. Escreva testes que não dependam de internet (use as fixtures e o `fake_fetch` de `tests/test_radar.py`).
3. Garanta que `pytest` e `ruff check` passem.
4. Abra o pull request explicando o que muda e por quê.

## Regras importantes

- **Nunca envie dados, planilhas ou documentos internos de órgãos públicos.** Use apenas legislação e documentos já publicados oficialmente.
- Respeite os portais avaliados: não reduza o intervalo entre requisições nos padrões do projeto.
- Seja gentil nas discussões. Este é um projeto de interesse público.
