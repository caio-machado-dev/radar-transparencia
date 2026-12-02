"""Aplica os critérios às páginas coletadas."""

from __future__ import annotations

import httpx

from radar_transparencia.crawler import Fetcher, Pagina, coletar
from radar_transparencia.models import Alvo, Criterio, ResultadoCriterio, ResultadoOrgao
from radar_transparencia.text import contem


def verificar_criterio(criterio: Criterio, paginas: list[Pagina]) -> ResultadoCriterio:
    """Procura as palavras-chave primeiro nos links (evidência mais forte), depois no texto."""
    for pagina in paginas:
        for link in pagina.links:
            for palavra in criterio.keywords:
                if contem(link.texto, palavra):
                    return ResultadoCriterio(criterio.id, "atendido", link.url, palavra)
    for pagina in paginas:
        for palavra in criterio.keywords:
            if contem(pagina.texto, palavra):
                return ResultadoCriterio(criterio.id, "atendido", pagina.url, palavra)
    return ResultadoCriterio(criterio.id, "nao_encontrado")


def avaliar_orgao(
    alvo: Alvo,
    criterios: list[Criterio],
    fetch: Fetcher,
    max_paginas: int = 10,
) -> ResultadoOrgao:
    resultado = ResultadoOrgao(alvo=alvo)
    try:
        paginas = coletar(alvo.url, fetch, max_paginas=max_paginas)
    except httpx.HTTPError as exc:
        resultado.erro = f"{type(exc).__name__}: {exc}"
        return resultado
    resultado.paginas_visitadas = [p.url for p in paginas]
    resultado.resultados = [verificar_criterio(c, paginas) for c in criterios]
    return resultado
