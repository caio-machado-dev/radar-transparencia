"""Plataforma web do Radar Transparência.

Aplicação FastAPI com login por órgão, cadastro de unidades, verificações do PETP em fila
(executadas por um worker separado), histórico, comparação entre verificações, pendências
conhecidas e verificação agendada. Requer o extra `web`: `uv sync --extra web`.
"""
