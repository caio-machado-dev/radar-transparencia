# Changelog

Todas as mudanças relevantes deste projeto. O formato segue o
[Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e as versões seguem o
[Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

### Adicionado
- Plataforma web (FastAPI): login por órgão com administradores e membros, cadastro de
  unidades, verificação do PETP em fila executada por um worker, relatório, histórico,
  comparação entre verificações, pendências editadas na tela e verificação semanal com aviso
  por e-mail.
- Proteção contra SSRF nas coletas disparadas pelo servidor (`rede.py`): só domínios
  permitidos e IPs públicos, inclusive em redirecionamentos.
- `Dockerfile`, `compose.yaml` (web, worker, PostgreSQL e migração) e `docs/DEPLOY.md`.
- Comandos `servidor`, `worker`, `migrar` e `criar-admin`; dependências no extra `web`.
- Relatório do PETP em HTML (`plano-petp.html`): sinais de alerta, mapa da cartilha, um cartão
  por apontamento com motivo, correção e exemplo de marcação, filtros, caixas "Resolvido" e
  versão para imprimir.
- Pendências conhecidas (`--pendencias arquivo.yaml`): o plano separa o que é novo do que já
  está em andamento.
- Comando `plano`: refaz o relatório HTML a partir do `plano-petp.json`, sem visitar o portal.

### Alterado
- Novo visual do painel e do plano, com tema claro e escuro.
- O JSON do PETP passa a guardar as seções visitadas, os grupos de alternativas e as pendências.

## [0.1.0] - 2026-12-02

### Adicionado
- Critérios nacionais em YAML com base legal e pesos indicativos.
- Coleta da página inicial e dos links internos de transparência, respeitando o `robots.txt`.
- Relatórios em Markdown, JSON e CSV e avaliação em lote.
- Comando `petp`: plano de adequação ao PETP 2026 (TCE-SE) a partir da cartilha pública.
- Painel web estático, sem nota nem ranking, com publicação no GitHub Pages.
