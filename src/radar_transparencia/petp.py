"""Verificação de um portal contra a matriz do PETP (TCE-SE).

O robô oficial do TCE-SE (Serigy) lê marcações no HTML (`serigySchema`, `serigyItem`) em
seções com caminho definido. Aqui o Radar visita essas mesmas seções e aponta, critério por
critério, o que falta: seção ausente, marcação ausente, data de atualização antiga, histórico
incompleto ou exportação só em formato não editável.

É uma triagem. Não calcula o índice oficial nem substitui a homologação no Invoker do TCE-SE.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import yaml
from bs4 import BeautifulSoup

from radar_transparencia.crawler import BloqueadoPorRobots, FalhaColeta, Fetcher

SITIO = "@sitio"
TODAS = "*"
FORMATOS_EDITAVEIS = {
    "csv", "xls", "xlsx", "ods", "odt", "txt", "json", "xml", "rtf", "doc", "docx", "calc",
}
DATA = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b|\b(\d{4})-(\d{2})-(\d{2})\b")
ANO = re.compile(r"\b(20\d{2})\b")
# Hash do Invoker passado a um componente que roda no navegador (ex.: Next.js).
HASH_EM_SCRIPT = re.compile(r'\\?"hash\\?"\s*:\s*\\?"[0-9a-f]{32,}', re.IGNORECASE)
# Página de erro entregue com HTTP 200 ("soft 404").
TITULO_DE_ERRO = re.compile(
    r"n[ãa]o foi poss[íi]vel acessar|p[áa]gina n[ãa]o encontrada|not found|\b404\b|"
    r"erro interno|indispon[íi]vel",
    re.IGNORECASE,
)
TENTATIVAS = 2  # página lenta ou fora do ar ganha mais uma chance
PAGINA_DE_ERRO = "abre com a mensagem de erro"


# --- matriz -------------------------------------------------------------------


@dataclass(frozen=True)
class Marcacao:
    caminho: str
    item: str
    descricao: str
    grupo: str = ""
    matriz: int = 0  # 2 quando só vale na Matriz 2


@dataclass(frozen=True)
class CriterioPETP:
    numero: str
    dimensao: int
    rotulo: str
    pergunta: str
    classificacao: str  # essencial | obrigatoria | recomendada
    fundamentacao: str
    pagina: int
    itens_verificacao: tuple[str, ...]
    orientacao: str
    marcacoes: tuple[Marcacao, ...]
    atualidade_dias: int | None = None
    atualidade: str = ""
    filtro_minimo: str = ""
    matriz: int = 0


@dataclass(frozen=True)
class Dimensao:
    numero: int
    nome: str
    schema: str


@dataclass(frozen=True)
class Matriz:
    nome: str
    fonte: str
    documentacao: str
    dimensoes: dict[int, Dimensao]
    criterios: tuple[CriterioPETP, ...]


def carregar_matriz(caminho: str | Path) -> Matriz:
    dados = yaml.safe_load(Path(caminho).read_text(encoding="utf-8"))
    dimensoes = {
        d["numero"]: Dimensao(d["numero"], d["nome"], d["schema"]) for d in dados["dimensoes"]
    }
    criterios = []
    for c in dados["criterios"]:
        if c["dimensao"] not in dimensoes:
            raise ValueError(
                f"Critério {c['numero']} cita a dimensão {c['dimensao']}, que não existe"
            )
        criterios.append(
            CriterioPETP(
                numero=str(c["numero"]),
                dimensao=c["dimensao"],
                rotulo=c["rotulo"],
                pergunta=c["pergunta"],
                classificacao=c["classificacao"],
                fundamentacao=c.get("fundamentacao", ""),
                pagina=c.get("pagina", 0),
                itens_verificacao=tuple(c.get("itens_verificacao") or ()),
                orientacao=c.get("orientacao", ""),
                marcacoes=tuple(Marcacao(**m) for m in c.get("marcacoes") or ()),
                atualidade_dias=c.get("atualidade_dias"),
                atualidade=c.get("atualidade", ""),
                filtro_minimo=c.get("filtro_minimo", ""),
                matriz=c.get("matriz", 0),
            )
        )
    numeros = [c.numero for c in criterios]
    if len(numeros) != len(set(numeros)):
        raise ValueError(f"Números de critério repetidos em {caminho}")
    return Matriz(
        nome=dados.get("nome", ""),
        fonte=dados.get("fonte", ""),
        documentacao=dados.get("documentacao", ""),
        dimensoes=dimensoes,
        criterios=tuple(criterios),
    )


# --- leitura das marcações ----------------------------------------------------


def _nome(atributo: str) -> str:
    """serigyItem, serigy-item e sc-camel-serigy-item viram 'serigyitem'."""
    return atributo.lower().removeprefix("sc-camel-").replace("-", "")


@dataclass
class Ocorrencia:
    schema: str  # vazio quando não há schema no elemento nem acima dele
    texto: str
    valores: list[str]


@dataclass
class PaginaSerigy:
    url: str
    schemas: set[str] = field(default_factory=set)
    itens: dict[str, list[Ocorrencia]] = field(default_factory=dict)
    carrega_por_clique: bool = False  # serigyLoadSection / serigyExecuteWaitSection
    invoker: bool = False
    invoker_em_script: bool = False  # o hash só aparece no código JavaScript da página
    erro: str = ""  # título de página de erro entregue com HTTP 200
    links_mapa: list[str] = field(default_factory=list)

    def ocorrencias(self, item: str, schema: str) -> list[Ocorrencia]:
        """Ocorrências do item com o schema certo (ou sem schema, se a página declara o schema)."""
        return [
            o
            for o in self.itens.get(item.lower(), [])
            if o.schema == schema or (not o.schema and schema in self.schemas)
        ]

    def tem_sem_schema(self, item: str) -> bool:
        return any(not o.schema for o in self.itens.get(item.lower(), []))


def ler_marcacoes(url: str, html: str | bytes, charset: str | None = None) -> PaginaSerigy:
    opcoes = {"from_encoding": charset} if isinstance(html, bytes) and charset else {}
    soup = BeautifulSoup(html, "html.parser", **opcoes)
    pagina = PaginaSerigy(url=url)
    bruto = html.decode("utf-8", "replace") if isinstance(html, bytes) else html
    pagina.invoker_em_script = HASH_EM_SCRIPT.search(bruto) is not None
    titulo = soup.title.get_text(" ", strip=True) if soup.title else ""
    if TITULO_DE_ERRO.search(titulo):
        pagina.erro = titulo
    for el in soup.find_all(True):
        atributos = {_nome(k): v for k, v in el.attrs.items() if "serigy" in k.lower()}
        if not atributos:
            continue
        schema = atributos.get("serigyschema")
        if isinstance(schema, str) and schema.strip():
            pagina.schemas.add(schema.strip())
        if "serigyloadsection" in atributos or "serigyexecutewaitsection" in atributos:
            pagina.carrega_por_clique = True
        item = atributos.get("serigyitem")
        if not isinstance(item, str) or not item.strip():
            continue
        item = item.strip()
        if item.lower() == "invoker":
            pagina.invoker = bool(str(atributos.get("serigyvalue", "")).strip())
            continue
        dono = el if schema else el.find_parent(
            lambda p: any(_nome(k) == "serigyschema" for k in p.attrs)
        )
        schema_item = ""
        if dono is not None:
            schema_item = next(
                str(v).strip() for k, v in dono.attrs.items() if _nome(k) == "serigyschema"
            )
        valores = [
            str(v.get(k))
            for v in [el, *el.find_all(True)]
            for k in list(v.attrs)
            if _nome(k) in ("serigyvalue", "value", "href", "serigylink", "content")
        ]
        ocorrencia = Ocorrencia(schema_item, el.get_text(" ", strip=True)[:2000], valores)
        pagina.itens.setdefault(item.lower(), []).append(ocorrencia)
        if item == "acessibilidadeMapaSite":
            pagina.links_mapa += [urljoin(url, v) for v in valores if v and not v.startswith("#")]
    return pagina


# --- verificações finas -------------------------------------------------------


def _datas(ocorrencias: list[Ocorrencia]) -> list[date]:
    datas = []
    for o in ocorrencias:
        for texto in [o.texto, *o.valores]:
            for m in DATA.finditer(texto or ""):
                d, mes, a, a2, mes2, d2 = m.groups()
                try:
                    datas.append(
                        date(int(a), int(mes), int(d)) if a else date(int(a2), int(mes2), int(d2))
                    )
                except ValueError:
                    continue
    return datas


def _anos(ocorrencias: list[Ocorrencia]) -> set[int]:
    return {
        int(a)
        for o in ocorrencias
        for texto in [o.texto, *o.valores]
        for a in ANO.findall(texto or "")
    }


def _formatos(ocorrencias: list[Ocorrencia]) -> set[str]:
    achados = set()
    for o in ocorrencias:
        for texto in [o.texto, *o.valores]:
            for palavra in re.findall(r"\b[a-z]{2,5}\b", (texto or "").lower()):
                if palavra in FORMATOS_EDITAVEIS | {"pdf"}:
                    achados.add(palavra)
    return achados


# --- resultado ----------------------------------------------------------------

ATENDE = "atende"  # todas as marcações achadas, sem alerta
PENDENTE = "pendente"  # falta marcação ou há alerta
CONFERIR = "conferir"  # pode estar no detalhamento que abre com clique
SEM_SECAO = "sem_secao"  # a página do caminho esperado não abriu
FORA_DA_MATRIZ = "fora_da_matriz"


@dataclass
class Achado:
    """Uma marcação esperada e o que foi visto no portal."""

    marcacao: Marcacao
    url: str
    encontrada: bool
    sem_schema: bool = False


@dataclass
class ResultadoPETP:
    criterio: CriterioPETP
    situacao: str
    achados: list[Achado] = field(default_factory=list)
    problemas: list[str] = field(default_factory=list)  # por que não atende
    alertas: list[str] = field(default_factory=list)  # pontos de atenção que não reprovam
    secoes: dict[str, str] = field(default_factory=dict)  # caminho -> url visitada

    @property
    def faltando(self) -> list[Achado]:
        return [a for a in self.achados if not a.encontrada]


@dataclass
class AvaliacaoPETP:
    nome: str
    sitio: str
    portal: str
    avaliado_em: str
    matriz_nome: str
    matriz_numero: int
    resultados: list[ResultadoPETP] = field(default_factory=list)
    invoker: bool = False
    invoker_em_script: bool = False
    paginas: dict[str, str] = field(default_factory=dict)  # url -> "ok" ou motivo da falha
    erro: str = ""


# --- verificação --------------------------------------------------------------


def _url_da_secao(portal: str, sitio: str, caminho: str) -> list[str]:
    if caminho == SITIO:
        return [sitio]
    if caminho == TODAS:
        return list(dict.fromkeys([sitio, portal]))
    if not caminho:
        return [portal]
    return [portal.rstrip("/") + "/" + caminho]


def _acha_portal(sitio: PaginaSerigy, html_sitio: BeautifulSoup) -> str:
    """O link marcado como acessoPortal; na falta dele, o primeiro link de transparência."""
    for o in sitio.itens.get("acessoportal", []):
        for v in o.valores:
            if v and v.startswith(("http", "/")):
                return urljoin(sitio.url, v)
    for a in html_sitio.find_all("a", href=True):
        if "transparencia" in a["href"].lower() or "transparência" in a.get_text().lower():
            return urljoin(sitio.url, a["href"])
    return ""


def avaliar_petp(
    nome: str,
    sitio: str,
    matriz: Matriz,
    fetch: Fetcher,
    portal: str = "",
    numero_matriz: int = 2,
    hoje: date | None = None,
) -> AvaliacaoPETP:
    hoje = hoje or date.today()
    avaliacao = AvaliacaoPETP(
        nome=nome,
        sitio=sitio,
        portal=portal,
        avaliado_em=datetime.now().astimezone().isoformat(timespec="seconds"),
        matriz_nome=matriz.nome,
        matriz_numero=numero_matriz,
    )
    paginas: dict[str, PaginaSerigy | None] = {}

    def baixar(url: str):
        for tentativa in range(TENTATIVAS):
            try:
                return fetch(url)
            except BloqueadoPorRobots:
                raise
            except FalhaColeta as exc:
                # 404 e afins não mudam com nova tentativa; tempo esgotado e queda de conexão, sim.
                if tentativa + 1 == TENTATIVAS or str(exc).startswith("HTTP 4"):
                    raise

    def abrir(url: str) -> PaginaSerigy | None:
        if url in paginas:
            return paginas[url]
        try:
            resposta = baixar(url)
        except FalhaColeta as exc:
            avaliacao.paginas[url] = str(exc)
            paginas[url] = None
            return None
        pagina = ler_marcacoes(resposta.url, resposta.html, resposta.charset)
        if pagina.erro:
            avaliacao.paginas[url] = f"{PAGINA_DE_ERRO} \"{pagina.erro}\""
            paginas[url] = None
            return None
        avaliacao.paginas[url] = "ok"
        paginas[url] = pagina
        return pagina

    try:
        resposta = baixar(sitio)
    except FalhaColeta as exc:
        avaliacao.erro = f"o site não abriu: {exc}"
        return avaliacao
    pagina_sitio = ler_marcacoes(resposta.url, resposta.html, resposta.charset)
    paginas[sitio] = pagina_sitio
    avaliacao.paginas[sitio] = "ok"
    if not portal:
        soup = BeautifulSoup(resposta.html, "html.parser")
        portal = _acha_portal(pagina_sitio, soup)
    avaliacao.portal = portal or sitio
    abrir(avaliacao.portal)

    for criterio in matriz.criterios:
        avaliacao.resultados.append(
            _verificar(criterio, matriz, avaliacao, abrir, numero_matriz, hoje)
        )
    # O hash vale na página principal do site ou do portal.
    principais = [p for p in (paginas.get(sitio), paginas.get(avaliacao.portal)) if p]
    avaliacao.invoker = any(p.invoker for p in principais)
    avaliacao.invoker_em_script = any(p.invoker_em_script for p in principais)
    return avaliacao


def _verificar(criterio, matriz, avaliacao, abrir, numero_matriz, hoje) -> ResultadoPETP:
    resultado = ResultadoPETP(criterio=criterio, situacao=ATENDE)
    if criterio.matriz and criterio.matriz != numero_matriz:
        resultado.situacao = FORA_DA_MATRIZ
        return resultado
    schema = matriz.dimensoes[criterio.dimensao].schema
    marcacoes = [m for m in criterio.marcacoes if not m.matriz or m.matriz == numero_matriz]
    secao_faltando, clique = False, False
    ocorrencias: dict[str, list[Ocorrencia]] = {}
    for m in marcacoes:
        for url in _url_da_secao(avaliacao.portal, avaliacao.sitio, m.caminho):
            resultado.secoes.setdefault(m.caminho or "(início do portal)", url)
            pagina = abrir(url)
            if pagina is None:
                secao_faltando = True
                resultado.achados.append(Achado(m, url, False))
                continue
            achadas = pagina.ocorrencias(m.item, schema)
            ocorrencias.setdefault(m.item, []).extend(achadas)
            sem_schema = not achadas and pagina.tem_sem_schema(m.item)
            resultado.achados.append(Achado(m, pagina.url, bool(achadas), sem_schema))
            clique = clique or (not achadas and pagina.carrega_por_clique)

    # Alternativas (ex.: e-SIC por link ao Fala.BR ou por formulário próprio): basta um grupo.
    grupos = {a.marcacao.grupo for a in resultado.achados if a.marcacao.grupo}
    if grupos:
        completos = [
            g for g in grupos
            if all(a.encontrada for a in resultado.achados if a.marcacao.grupo == g)
        ]
        if completos:
            resultado.achados = [
                a for a in resultado.achados
                if not a.marcacao.grupo or a.marcacao.grupo == completos[0]
            ]
            secao_faltando = False

    for a in resultado.faltando:
        if a.sem_schema:
            resultado.problemas.append(
                f"`{a.marcacao.item}` aparece em {a.url}, mas sem o serigySchema da dimensão "
                f"({schema})."
            )
    if resultado.faltando:
        if secao_faltando and not any(a.encontrada for a in resultado.achados):
            resultado.situacao = SEM_SECAO
            motivos = {
                a.url: avaliacao.paginas.get(a.url, "não abriu")
                for a in resultado.faltando
                if avaliacao.paginas.get(a.url, "ok") != "ok"
            }
            for url, motivo in sorted(motivos.items()):
                if motivo.startswith(PAGINA_DE_ERRO):
                    texto = (
                        f"A página {url} {motivo}. Para o robô, a seção não existe ou está "
                        "fora do ar."
                    )
                elif motivo.startswith(("HTTP 404", "HTTP 410")):
                    texto = (
                        f"A página {url} não existe ({motivo}). O Serigy procura a seção "
                        "nesse caminho."
                    )
                else:
                    texto = (
                        f"A página {url} não respondeu ({motivo}), mesmo depois de nova "
                        "tentativa. Rode a verificação de novo; se repetir, a página pode estar "
                        "lenta demais também para o robô do TCE-SE."
                    )
                resultado.problemas.append(texto)
        elif clique:
            resultado.situacao = CONFERIR
        else:
            resultado.situacao = PENDENTE
        nomes = ", ".join(f"`{a.marcacao.item}`" for a in resultado.faltando)
        if resultado.situacao != SEM_SECAO:
            resultado.problemas.append(f"Marcações não encontradas: {nomes}.")
        if resultado.situacao == CONFERIR:
            resultado.alertas.append(
                "A página carrega detalhes com clique (serigyLoadSection). As marcações que "
                "faltam podem estar nesse detalhamento: confira no Invoker do TCE-SE."
            )

    # Atualidade: data informada mais recente versus o prazo da cartilha.
    datas = _datas(ocorrencias.get("dataUltimaAtualizacao", []))
    if datas:
        recente = max(datas)
        dias = (hoje - recente).days
        texto = f"atualizado em {recente:%d/%m/%Y}, há {_plural(dias, 'dia', 'dias')}"
        if criterio.atualidade_dias and dias > criterio.atualidade_dias:
            resultado.problemas.append(
                f"Informação desatualizada: {texto}; o prazo é de {criterio.atualidade_dias} dias."
            )
        else:
            resultado.alertas.append(texto.capitalize())
    elif "dataUltimaAtualizacao" in ocorrencias and ocorrencias["dataUltimaAtualizacao"]:
        resultado.alertas.append(
            "Há marcação de última atualização, mas sem data no formato dd/mm/aaaa."
        )

    # Série histórica: os 3 anos anteriores ao da consulta.
    historico = ocorrencias.get("historicoExercicio")
    if historico:
        esperados = {hoje.year - 3, hoje.year - 2, hoje.year - 1}
        faltam = sorted(esperados - _anos(historico))
        if faltam:
            resultado.problemas.append(
                "Série histórica incompleta: não achei os exercícios "
                + ", ".join(map(str, faltam)) + "."
            )

    # Gravação de relatórios: pelo menos um formato editável.
    gravacao = ocorrencias.get("salvarRelatorio")
    if gravacao:
        formatos = _formatos(gravacao)
        if formatos and not formatos & FORMATOS_EDITAVEIS:
            resultado.problemas.append(
                "Exportação só em formato não editável (" + ", ".join(sorted(formatos))
                + "). A cartilha pede ao menos um editável, como CSV ou XLSX."
            )

    if resultado.problemas and resultado.situacao == ATENDE:
        resultado.situacao = PENDENTE
    so_matriz2 = criterio.matriz == 2 or any(a.marcacao.matriz == 2 for a in resultado.faltando)
    if resultado.situacao != ATENDE and so_matriz2:
        resultado.alertas.insert(
            0, "Este ponto só vale para unidades da Matriz 2. Confirme com o TCE-SE a matriz da "
            "unidade; na Matriz 1 ele não é cobrado."
        )
    return resultado


def _plural(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


def resumo(avaliacao: AvaliacaoPETP) -> dict[str, int]:
    contagem = {ATENDE: 0, PENDENTE: 0, CONFERIR: 0, SEM_SECAO: 0, FORA_DA_MATRIZ: 0}
    for r in avaliacao.resultados:
        contagem[r.situacao] += 1
    return contagem


def host(url: str) -> str:
    return urlsplit(url).netloc or url
