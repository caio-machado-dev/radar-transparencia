# Roadmap

## v0.1 (atual)
- [x] Critérios em YAML com base legal e pesos
- [x] Coleta da página inicial e dos links internos de transparência
- [x] Verificação por palavras-chave (links e texto)
- [x] Nota ponderada de 0 a 100
- [x] Relatórios em Markdown, JSON e CSV
- [x] Avaliação em lote a partir de um YAML de órgãos

## Próximos passos (boas primeiras issues)
- [ ] Respeitar o `robots.txt` de cada portal
- [ ] Conjunto de critérios do PETP Sergipe (a partir da cartilha pública do TCE-SE)
- [ ] Opção `--verbose` mostrando cada página visitada
- [ ] Mais fixtures de portais reais para testes

## Médio prazo
- [ ] Renderização de páginas com JavaScript (Playwright, como dependência opcional)
- [ ] Verificar itens de qualidade: série histórica, filtros e exportação em formatos abertos
- [ ] Guardar avaliações e comparar a evolução de cada órgão no tempo
- [ ] Painel web simples com o ranking dos órgãos avaliados
- [ ] Publicação no PyPI
