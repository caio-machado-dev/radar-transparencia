"""Coleta de páginas: página inicial + páginas internas ligadas à transparência."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from radar_transparencia import robots
from radar_transparencia.text import contem, normalizar

AGENTE = "RadarTransparencia"
USER_AGENT = (
    f"{AGENTE}/0.1 (+https://github.com/caio-machado-dev/radar-transparencia; "
    "ferramenta de civic tech, sem fins lucrativos)"
)

MAX_BYTES = 3_000_000  # por página; o excedente é descartado
MAX_REDIRECIONAMENTOS = 5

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


# Notícias e leis citam os temas sem publicar a informação do órgão.
CAMINHO_DE_NOTICIA = re.compile(r"/(noticias?|news|blog)([/._-]|$)", re.IGNORECASE)
SITES_DE_LEGISLACAO = ("planalto.gov.br", "lexml.gov.br")


class FalhaColeta(Exception):
    """Uma página não pôde ser coletada."""


class BloqueadoPorRobots(FalhaColeta):
    """O robots.txt do portal não permite a visita."""


class FalhaDeAcesso(FalhaColeta):
    """Erro de rede, de certificado, de HTTP ou de conteúdo."""


@dataclass
class Resposta:
    url: str  # URL final, depois dos redirecionamentos
    html: str | bytes
    charset: str | None = None  # informado pelo servidor


Fetcher = Callable[[str], Resposta]


@dataclass
class Link:
    texto: str  # texto do link, normalizado
    url: str


@dataclass
class Pagina:
    url: str
    texto: str  # texto visível, normalizado
    links: list[Link] = field(default_factory=list)


@dataclass
class Coleta:
    paginas: list[Pagina]
    ignoradas: list[tuple[str, str]] = field(default_factory=list)  # (url, motivo)


def _descrever(exc: httpx.HTTPError) -> str:
    if str(exc).startswith("endereço não permitido"):
        return str(exc)  # barrado pela proteção de rede da plataforma (rede.py)
    if "CERTIFICATE_VERIFY_FAILED" in str(exc):
        return "certificado SSL não validado (cadeia incompleta, expirado ou inválido)"
    if isinstance(exc, httpx.TimeoutException):
        return "tempo de resposta esgotado"
    if isinstance(exc, httpx.RemoteProtocolError):
        return "o portal encerrou a conexão sem responder (pode recusar acessos automáticos)"
    if isinstance(exc, httpx.ConnectError):
        return "não foi possível conectar ao portal"
    return f"{type(exc).__name__}: {exc}"


def criar_fetcher(
    timeout: float = 20.0,
    intervalo: float = 1.0,
    transport: httpx.BaseTransport | None = None,
    dormir: Callable[[float], None] = time.sleep,
) -> Fetcher:
    """Retorna uma função que baixa HTML respeitando o robots.txt e um intervalo mínimo."""
    cliente = httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=timeout,
        transport=transport,
    )
    ultimo = [float("-inf")]
    cache: dict[str, robots.Regras | str] = {}  # str = motivo do bloqueio total

    def esperar(minimo: float) -> None:
        espera = minimo - (time.monotonic() - ultimo[0])
        if espera > 0:
            dormir(espera)
        ultimo[0] = time.monotonic()

    def regras_de(url: str) -> robots.Regras:
        partes = urlsplit(url)
        origem = f"{partes.scheme}://{partes.netloc}"
        if origem not in cache:
            esperar(intervalo)
            resposta = cliente.get(f"{origem}/robots.txt", follow_redirects=True)
            # RFC 9309: erro 4xx libera tudo; erro 5xx bloqueia tudo.
            # Falha de rede sobe como erro de acesso, para não parecer um bloqueio.
            if resposta.status_code >= 500:
                cache[origem] = f"robots.txt indisponível (HTTP {resposta.status_code})"
            elif resposta.status_code >= 400:
                cache[origem] = robots.Regras()
            else:
                texto = resposta.content[:500_000].decode("utf-8", errors="replace")
                cache[origem] = robots.interpretar(texto.lstrip("﻿"), AGENTE)
        guardado = cache[origem]
        if isinstance(guardado, str):
            raise BloqueadoPorRobots(guardado)
        return guardado

    def baixar(url: str) -> Resposta:
        for _ in range(MAX_REDIRECIONAMENTOS + 1):
            regras = regras_de(url)
            if not regras.permite(url):
                raise BloqueadoPorRobots("o robots.txt não permite visitar este endereço")
            esperar(max(intervalo, regras.intervalo))
            with cliente.stream("GET", url) as resposta:
                if resposta.has_redirect_location:
                    url = urljoin(url, resposta.headers["location"])
                    continue
                if resposta.status_code in (401, 403, 405, 429):
                    raise FalhaDeAcesso(
                        f"o portal recusou o acesso automático (HTTP {resposta.status_code})"
                    )
                if resposta.status_code >= 400:
                    raise FalhaDeAcesso(f"HTTP {resposta.status_code}")
                tipo = resposta.headers.get("content-type", "").split(";")[0].strip().lower()
                if tipo and "html" not in tipo:
                    raise FalhaDeAcesso(f"conteúdo não é uma página HTML ({tipo})")
                corpo = bytearray()
                for pedaco in resposta.iter_bytes():
                    corpo += pedaco
                    if len(corpo) >= MAX_BYTES:
                        break
                return Resposta(url, bytes(corpo[:MAX_BYTES]), resposta.charset_encoding)
        raise FalhaDeAcesso("redirecionamentos em excesso")

    def fetch(url: str) -> Resposta:
        try:
            return baixar(url)
        except httpx.HTTPError as exc:
            raise FalhaDeAcesso(_descrever(exc)) from exc
        except httpx.InvalidURL as exc:
            raise FalhaDeAcesso(f"endereço inválido: {exc}") from exc

    return fetch


def parse_pagina(url: str, html: str | bytes, charset: str | None = None) -> Pagina:
    # Com bytes, o BeautifulSoup também lê o charset declarado na própria página.
    opcoes = {"from_encoding": charset} if isinstance(html, bytes) and charset else {}
    soup = BeautifulSoup(html, "html.parser", **opcoes)
    base = soup.find("base", href=True)
    raiz = urljoin(url, base["href"]) if base else url
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith("#"):
            continue
        try:
            destino = urljoin(raiz, href)
            esquema = urlsplit(destino).scheme
        except ValueError:
            continue  # endereço malformado no HTML do portal
        if esquema not in ("http", "https"):
            continue  # descarta mailto:, tel:, javascript:, data: etc.
        partes = [a.get_text(" "), a.get("title", ""), a.get("aria-label", "")]
        # title e aria-label costumam repetir o texto do link
        texto = " ".join(dict.fromkeys(filter(None, map(normalizar, partes))))
        links.append(Link(texto=texto, url=destino))
    return Pagina(url=url, texto=normalizar(soup.get_text(" ")), links=links)


def _mesmo_dominio(url_base: str, url: str) -> bool:
    base = urlsplit(url_base).netloc.removeprefix("www.")
    host = urlsplit(url).netloc.removeprefix("www.")
    return host == base or host.endswith("." + base)


def eh_noticia(url: str) -> bool:
    return CAMINHO_DE_NOTICIA.search(urlsplit(url).path) is not None


def eh_legislacao_externa(pagina_url: str, url: str) -> bool:
    return any(
        _mesmo_dominio(f"https://{site}", url) and not _mesmo_dominio(f"https://{site}", pagina_url)
        for site in SITES_DE_LEGISLACAO
    )


def _chave(url: str) -> str:
    return url.split("#")[0].rstrip("/")


def rotulo(texto: str, palavras: int) -> str:
    """Início do texto de um link, onde fica o nome do item (o resto costuma ser descrição)."""
    return " ".join(texto.split()[:palavras])


def _prioridade(link: Link) -> int:
    """Menor é melhor: páginas de transparência e de acesso à informação vêm primeiro."""
    caminho = urlsplit(link.url).path.lower()
    if "transparencia" in rotulo(link.texto, 4) or "transparencia" in caminho:
        return 0
    if any(contem(link.texto, t) for t in ("acesso a informacao", "lei de acesso", "sic")):
        return 1
    return 2


def coletar(url_inicial: str, fetch: Fetcher, max_paginas: int = 10) -> Coleta:
    """Visita a página inicial e até `max_paginas - 1` páginas internas relevantes.

    A profundidade é 1: só segue os links que aparecem na página inicial.
    Falha na página inicial sobe como `FalhaColeta`; nas demais, é apenas registrada.
    """
    resposta = fetch(url_inicial)
    inicial = parse_pagina(resposta.url, resposta.html, resposta.charset)
    coleta = Coleta(paginas=[inicial])
    vistos = {_chave(url_inicial), _chave(inicial.url)}

    for link in sorted(inicial.links, key=_prioridade):
        if len(coleta.paginas) >= max_paginas:
            break
        chave = _chave(link.url)
        if chave in vistos or not _mesmo_dominio(inicial.url, link.url):
            continue
        if eh_noticia(link.url):
            continue
        if not any(contem(link.texto, termo) for termo in TERMOS_DE_NAVEGACAO):
            continue
        vistos.add(chave)
        try:
            resposta = fetch(link.url)
        except FalhaColeta as exc:
            coleta.ignoradas.append((link.url, str(exc)))
            continue
        final = _chave(resposta.url)
        if final != chave and final in vistos:
            continue  # redirecionou para uma página já visitada
        vistos.add(final)
        coleta.paginas.append(parse_pagina(resposta.url, resposta.html, resposta.charset))
    return coleta
