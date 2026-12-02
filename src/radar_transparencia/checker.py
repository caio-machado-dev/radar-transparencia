"""Aplica os critérios às páginas coletadas."""

from __future__ import annotations

from datetime import UTC, datetime

from radar_transparencia.crawler import (
    BloqueadoPorRobots,
    FalhaColeta,
    Fetcher,
    Link,
    Pagina,
    coletar,
    eh_legislacao_externa,
    eh_noticia,
    rotulo,
)
from radar_transparencia.models import Alvo, Criterio, ResultadoCriterio, ResultadoOrgao
from radar_transparencia.text import contem

MINIMO_DE_LINKS = 5
# Link longo costuma ser manchete ou cartão com descrição: aí só vale o termo que está no começo.
MAXIMO_DE_PALAVRAS_NO_LINK = 12
PALAVRAS_DO_ROTULO = 6

AVISO_PAGINA_DINAMICA = (
    "Quase nenhum link foi encontrado no HTML. O portal pode montar as páginas com "
    "JavaScript, que ainda não é executado."
)


def _texto_que_vale(pagina: Pagina, link: Link) -> str:
    """Trecho do link que pode servir de evidência (vazio quando o link não serve)."""
    if eh_noticia(link.url) or eh_legislacao_externa(pagina.url, link.url):
        return ""
    if len(link.texto.split()) <= MAXIMO_DE_PALAVRAS_NO_LINK:
        return link.texto
    return rotulo(link.texto, PALAVRAS_DO_ROTULO)


def verificar_criterio(criterio: Criterio, paginas: list[Pagina]) -> ResultadoCriterio:
    """Procura as palavras-chave primeiro nos links (evidência mais forte), depois no texto."""
    for pagina in paginas:
        for link in pagina.links:
            texto = _texto_que_vale(pagina, link)
            for palavra in criterio.keywords:
                if contem(texto, palavra):
                    return ResultadoCriterio(criterio.id, "atendido", link.url, palavra, "link")
    for pagina in paginas:
        for palavra in criterio.keywords:
            if contem(pagina.texto, palavra):
                return ResultadoCriterio(criterio.id, "atendido", pagina.url, palavra, "texto")
    return ResultadoCriterio(criterio.id, "nao_encontrado")


def avaliar_orgao(
    alvo: Alvo,
    criterios: list[Criterio],
    fetch: Fetcher,
    max_paginas: int = 10,
) -> ResultadoOrgao:
    resultado = ResultadoOrgao(
        alvo=alvo, avaliado_em=datetime.now(UTC).isoformat(timespec="seconds")
    )
    try:
        coleta = coletar(alvo.url, fetch, max_paginas=max_paginas)
    except BloqueadoPorRobots as exc:
        resultado.bloqueado = str(exc)
        return resultado
    except FalhaColeta as exc:
        resultado.erro = str(exc)
        return resultado
    resultado.paginas_visitadas = [p.url for p in coleta.paginas]
    resultado.paginas_ignoradas = coleta.ignoradas
    if sum(len(p.links) for p in coleta.paginas) < MINIMO_DE_LINKS:
        resultado.inconclusivo = AVISO_PAGINA_DINAMICA
    resultado.resultados = [verificar_criterio(c, coleta.paginas) for c in criterios]
    return resultado
