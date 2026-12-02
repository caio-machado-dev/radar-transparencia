"""Coleta de páginas: página inicial + páginas internas ligadas à transparência."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from radar_transparencia.text import contem, normalizar

USER_AGENT = (
    "RadarTransparencia/0.1 (+https://github.com/caio-machado-dev/radar-transparencia; "
    "ferramenta de civic tech, sem fins lucrativos)"
)

# Termos que indicam que um link leva a conteúdo de transparência e vale ser visitado.
TERMOS_DE_NAVEGACAO = (
    "transparencia",
    "acesso a informacao",
    "lei de acesso",
    "sic",
    "e-sic",
    "ouvidoria",
    "dados abertos",
    "licitacoes",
    "contratos",
    "despesas",
    "receitas",
    "institucional",
)

Fetcher = Callable[[str], str]


@dataclass
class Link:
    texto: str  # texto do link, normalizado
    url: str


@dataclass
class Pagina:
    url: str
    texto: str  # texto visível, normalizado
    links: list[Link] = field(default_factory=list)


def criar_fetcher(timeout: float = 20.0, intervalo: float = 1.0) -> Fetcher:
    """Retorna uma função que baixa HTML respeitando um intervalo entre requisições."""
    cliente = httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=timeout,
        follow_redirects=True,
    )
    ultimo = [0.0]

    def fetch(url: str) -> str:
        espera = intervalo - (time.monotonic() - ultimo[0])
        if espera > 0:
            time.sleep(espera)
        resposta = cliente.get(url)
        ultimo[0] = time.monotonic()
        resposta.raise_for_status()
        return resposta.text

    return fetch


def parse_pagina(url: str, html: str) -> Pagina:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        partes = [a.get_text(" "), a.get("title", ""), a.get("aria-label", "")]
        texto = " ".join(filter(None, partes))
        links.append(Link(texto=normalizar(texto), url=urljoin(url, href)))
    return Pagina(url=url, texto=normalizar(soup.get_text(" ")), links=links)


def _mesmo_dominio(url_base: str, url: str) -> bool:
    base = urlparse(url_base).netloc.removeprefix("www.")
    host = urlparse(url).netloc.removeprefix("www.")
    return host == base or host.endswith("." + base)


def coletar(url_inicial: str, fetch: Fetcher, max_paginas: int = 10) -> list[Pagina]:
    """Visita a página inicial e até `max_paginas - 1` páginas internas relevantes.

    A profundidade é 1: só segue os links que aparecem na página inicial.
    """
    inicial = parse_pagina(url_inicial, fetch(url_inicial))
    paginas = [inicial]
    vistos = {url_inicial.rstrip("/")}

    for link in inicial.links:
        if len(paginas) >= max_paginas:
            break
        chave = link.url.split("#")[0].rstrip("/")
        if chave in vistos or not _mesmo_dominio(url_inicial, link.url):
            continue
        if not any(contem(link.texto, termo) for termo in TERMOS_DE_NAVEGACAO):
            continue
        vistos.add(chave)
        try:
            paginas.append(parse_pagina(link.url, fetch(link.url)))
        except httpx.HTTPError:
            continue  # página quebrada não derruba a avaliação inteira
    return paginas
