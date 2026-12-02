# Roadmap

## v0.1 (atual)
- [x] Critérios em YAML com base legal e pesos
- [x] Coleta da página inicial e dos links internos de transparência
- [x] Verificação por palavras-chave (links e texto)
- [x] Nota ponderada de 0 a 100
- [x] Relatórios em Markdown, JSON e CSV
- [x] Avaliação em lote a partir de um YAML de órgãos

## Próximos passos (boas primeiras issues)
- [x] Respeitar o `robots.txt` de cada portal
- [x] Matriz do PETP Sergipe 2026 (cartilha pública do TCE-SE e documentação do Serigy) e comando `petp` com plano de adequação
- [x] PETP: registrar pendências conhecidas (ex.: "em andamento até março") para o plano separá-las das novas
- [x] PETP: relatório em HTML com mapa da cartilha, cartões por apontamento e versão para imprimir
- [ ] PETP: ler o detalhamento que abre com clique (`serigyLoadSection`) para fechar os itens "conferir"
- [ ] Opção `--verbose` mostrando cada página visitada
- [ ] Mais fixtures de portais reais para testes

## Médio prazo
- [ ] Renderização de páginas com JavaScript (Playwright, como dependência opcional)
- [ ] Verificar itens de qualidade: série histórica, filtros e exportação em formatos abertos
- [x] Guardar avaliações e comparar a evolução de cada órgão no tempo (plataforma web)
- [x] Plataforma web com login, fila de verificações e verificação agendada
- [ ] Plataforma: verificações nacionais (critérios da LAI) além do PETP
- [ ] Plataforma: exportar o relatório em PDF no servidor
- [ ] Plataforma: recuperação de senha por e-mail
- [x] Painel web estático, sem ranking, com matriz de órgãos por item
- [ ] Medir precisão e recall com portais conferidos à mão
- [ ] Publicação no PyPI
