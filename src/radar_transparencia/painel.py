"""Gera um site estático a partir do relatório em JSON.

Todo o conteúdo é montado aqui, em HTML. O `app.js` só filtra e imprime, então o site
continua legível sem JavaScript. De propósito, não há nota nem ranking de órgãos.
"""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from datetime import datetime
from html import escape
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit

from radar_transparencia.marca import NOME_PRODUTO
from radar_transparencia.report import AVISO

INDEPENDENCIA = (
    "Projeto independente de código aberto, sem vínculo com a Atricon, com o Radar da "
    "Transparência Pública ou com tribunais de contas."
)
REPOSITORIO = "https://github.com/caio-machado-dev/radar-transparencia"
CSP = "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'"
ARQUIVOS_FIXOS = ("estilo.css", "app.js", "favicon.svg")
PAGINAS_RESERVADAS = {"index", "metodologia"}

# estado: (nome, no plural, orientação). A ordem é a de conferência.
ESTADOS = {
    "nao": (
        "Não encontrado",
        "Não encontrados",
        "Confira primeiro: publique o item ou deixe-o visível no portal.",
    ),
    "texto": (
        "Só menção no texto",
        "Só menção no texto",
        "O tema aparece, mas não achamos um link para ele. Confirme no portal.",
    ),
    "link": (
        "Link encontrado",
        "Com link",
        "Abra e confira se o conteúdo está completo e atualizado.",
    ),
}
CATEGORIAS = {
    "institucional": "Institucional",
    "planejamento": "Planejamento e contas",
    "receitas": "Receitas",
    "despesas": "Despesas",
    "pessoal": "Pessoal",
    "licitacoes": "Licitações",
    "contratos": "Contratos",
    "obras": "Obras",
    "acesso-a-informacao": "Acesso à informação",
    "ouvidoria": "Ouvidoria",
    "usabilidade": "Usabilidade e dados",
    "lgpd": "Proteção de dados",
}
SITUACOES = {
    "avaliado": "Avaliado",
    "inconclusivo": "Inconclusivo",
    "bloqueado": "Bloqueado pelo robots.txt",
    "erro": "Sem acesso",
}

MARCA_SVG = (
    '<svg class="marca" viewBox="0 0 24 24" width="24" height="24" '
    'aria-hidden="true" focusable="false">'
    '<path d="M12 2a10 10 0 1 0 10 10" /><path d="M12 7a5 5 0 1 0 5 5" />'
    '<path d="M12 12 20 4" /><circle cx="12" cy="12" r="1.6" /></svg>'
)


# --- utilidades ---------------------------------------------------------------


def _estado(criterio: dict) -> str:
    if criterio.get("status") != "atendido":
        return "nao"
    return "link" if criterio.get("forca") == "link" else "texto"


def _contagem(criterios: list[dict]) -> dict[str, int]:
    estados = [_estado(c) for c in criterios]
    return {chave: estados.count(chave) for chave in ESTADOS}


def _plural(quantidade: int, singular: str, plural: str) -> str:
    return f"{quantidade} {singular if quantidade == 1 else plural}"


def _categoria(chave: str | None) -> str:
    chave = chave or ""
    return CATEGORIAS.get(chave, chave.replace("-", " ").capitalize() or "Outros")


def _rotulo(criterio: dict) -> str:
    return criterio.get("rotulo") or criterio.get("titulo") or ""


def _busca(*partes: str) -> str:
    """Texto sem acentos e em minúsculas, para a busca do app.js."""
    texto = unicodedata.normalize("NFKD", " ".join(filter(None, partes)))
    return texto.encode("ascii", "ignore").decode("ascii").lower()


def _seguro(url: str | None) -> bool:
    """Endereços vêm do HTML de terceiros: só http e https viram link."""
    try:
        return bool(url) and urlsplit(url).scheme in ("http", "https")
    except ValueError:
        return False


def _ancora(url: str | None, texto: str, classe: str = "") -> str:
    if not _seguro(url):
        return escape(url or "")
    classe = f' class="{classe}"' if classe else ""
    return f'<a{classe} href="{escape(url)}" rel="noopener noreferrer nofollow">{escape(texto)}</a>'


def _data(iso: str | None) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return "data não informada"


def _local(orgao: dict) -> str:
    return ", ".join(filter(None, [(orgao.get("esfera") or "").capitalize(), orgao.get("uf")]))


def _slug(texto: str, usados: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", texto.lower()).strip("-") or "orgao"
    slug, n = base, 2
    while slug in usados or slug in PAGINAS_RESERVADAS:
        slug, n = f"{base}-{n}", n + 1
    usados.add(slug)
    return slug


def _marca(estado: str) -> str:
    return f'<i class="c {estado}" aria-hidden="true"></i>'


def _barra(total: dict[str, int]) -> str:
    """Barra empilhada em SVG (atributos de largura, sem estilo embutido)."""
    soma = sum(total.values())
    if not soma:
        return ""
    x, trechos = 0.0, []
    for estado in ("link", "texto", "nao"):
        largura = 100 * total[estado] / soma
        if largura:
            trechos.append(
                f'<rect class="b-{estado}" x="{x:.2f}%" width="{largura:.2f}%" height="100%"/>'
            )
        x += largura
    descricao = ", ".join(f"{total[e]} {ESTADOS[e][1].lower()}" for e in ("link", "texto", "nao"))
    return f'<svg class="barra" role="img" aria-label="{descricao}">{"".join(trechos)}</svg>'


def _legenda() -> str:
    itens = "".join(f"<li>{_marca(e)} {ESTADOS[e][0]}</li>" for e in ("link", "texto", "nao"))
    return f'<ul class="legenda">{itens}</ul>'


# --- moldura ------------------------------------------------------------------


def _pagina(titulo: str, corpo: str, atual: str = "") -> str:
    def menu(destino: str, texto: str, chave: str) -> str:
        marcado = ' aria-current="page"' if chave == atual else ""
        return f'<a href="{destino}"{marcado}>{texto}</a>'

    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="referrer" content="no-referrer">
<title>{escape(titulo)}</title>
<link rel="icon" href="favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="estilo.css">
<script src="app.js" defer></script>
</head>
<body>
<a class="pular" href="#conteudo">Pular para o conteúdo</a>
<header class="topo">
<div class="largura">
<a class="nome" href="index.html">{MARCA_SVG}<span>{escape(NOME_PRODUTO)}</span></a>
<nav aria-label="Principal">
{menu("index.html", "Órgãos", "indice")}
{menu("metodologia.html", "Como funciona", "metodologia")}
{menu("relatorio.json", "Dados", "dados")}
<a href="{REPOSITORIO}">Código</a>
</nav>
</div>
</header>
<main id="conteudo">
{corpo}
</main>
<footer>
<div class="largura">
<p>{escape(AVISO)}</p>
<p>{escape(INDEPENDENCIA)}</p>
</div>
</footer>
</body>
</html>
"""


# --- página inicial -----------------------------------------------------------


def _colunas(dados: list[tuple[str, dict]]) -> list[dict]:
    """Os critérios presentes no relatório, na ordem em que aparecem."""
    colunas: dict[str, dict] = {}
    for _, dado in dados:
        for criterio in dado.get("criterios") or []:
            colunas.setdefault(criterio.get("id") or criterio["titulo"], criterio)
    return list(colunas.values())


def _chave(criterio: dict) -> str:
    return criterio.get("id") or criterio["titulo"]


def _linha(slug: str, dado: dict, colunas: list[dict]) -> str:
    orgao, criterios = dado["orgao"], dado.get("criterios") or []
    situacao = dado.get("situacao", "avaliado")
    nome = orgao["nome"]
    selo = ""
    if situacao != "avaliado":
        selo = f'<span class="selo">{SITUACOES.get(situacao, "Sem avaliação")}</span>'
    cabecalho = (
        f'<th scope="row"><a href="{slug}.html">{escape(nome)}</a>'
        f"<small>{escape(_local(orgao))}</small>{selo}</th>"
    )
    atributos = (
        f'data-nome="{escape(_busca(nome))}" data-uf="{escape(orgao.get("uf") or "")}" '
        f'data-esfera="{escape(orgao.get("esfera") or "")}" data-situacao="{escape(situacao)}"'
    )
    if not criterios:
        return (
            f"<tr {atributos}>{cabecalho}"
            f'<td class="motivo" colspan="{len(colunas) + 3}">'
            f'Sem resultado. <a href="{slug}.html">Ver motivo</a></td></tr>'
        )
    por_chave = {_chave(c): c for c in criterios}
    celulas, anterior = [], None
    for coluna in colunas:
        classe = "cel" if coluna.get("categoria") == anterior else "cel grupo"
        anterior = coluna.get("categoria")
        criterio = por_chave.get(_chave(coluna))
        if criterio is None:
            celulas.append(f'<td class="{classe}"></td>')
            continue
        estado = _estado(criterio)
        dica = escape(f"{nome}, {criterio['titulo']}: {ESTADOS[estado][0]}")
        celulas.append(
            f'<td class="{classe}"><a href="{slug}.html#{escape(_ident(criterio))}" '
            f'tabindex="-1" title="{dica}" aria-label="{dica}">{_marca(estado)}</a></td>'
        )
    total = _contagem(criterios)
    numeros = "".join(f'<td class="num n-{e}">{total[e]}</td>' for e in ("link", "texto", "nao"))
    return f"<tr {atributos}>{cabecalho}{''.join(celulas)}{numeros}</tr>"


def _matriz(dados: list[tuple[str, dict]]) -> str:
    colunas = _colunas(dados)
    cabecalhos, anterior = [], None
    for coluna in colunas:
        classe = "item" if coluna.get("categoria") == anterior else "item grupo"
        anterior = coluna.get("categoria")
        dica = escape(f"{_categoria(coluna.get('categoria'))}: {coluna['titulo']}")
        cabecalhos.append(
            f'<th scope="col" class="{classe}" title="{dica}">'
            f"<span>{escape(_rotulo(coluna))}</span></th>"
        )
    totais = "".join(
        f'<th scope="col" class="num" title="{ESTADOS[e][1]}">{_marca(e)}'
        f'<span class="oculto">{ESTADOS[e][1]}</span></th>'
        for e in ("link", "texto", "nao")
    )
    linhas = "".join(_linha(slug, dado, colunas) for slug, dado in dados)
    return f"""<div class="rolagem" tabindex="0" role="region"
 aria-label="Matriz de órgãos e itens">
<table class="matriz">
<thead><tr><th scope="col" class="canto">Órgão</th>{"".join(cabecalhos)}{totais}</tr></thead>
<tbody>{linhas}</tbody>
</table>
</div>"""


def _opcoes(rotulo: str, filtro: str, valores: dict[str, str]) -> str:
    if len(valores) < 2:
        return ""
    itens = "".join(
        f'<option value="{escape(v)}">{escape(t)}</option>' for v, t in sorted(valores.items())
    )
    return (
        f'<label>{rotulo}<select data-filtro="{filtro}">'
        f'<option value="">Todas</option>{itens}</select></label>'
    )


def _ausentes(dados: list[tuple[str, dict]]) -> str:
    avaliados = [d for _, d in dados if d.get("situacao", "avaliado") == "avaliado"]
    if len(avaliados) < 2:
        return ""
    faltas: dict[str, list] = {}
    for dado in avaliados:
        for criterio in dado.get("criterios") or []:
            registro = faltas.setdefault(_chave(criterio), [0, criterio])
            registro[0] += _estado(criterio) == "nao"
    ordenadas = sorted((f for f in faltas.values() if f[0]), key=lambda f: -f[0])[:8]
    if not ordenadas:
        return ""
    itens = "".join(
        f"<li><span>{escape(c['titulo'])}</span>"
        f'<svg class="barra fina" aria-hidden="true">'
        f'<rect class="b-nao" width="{100 * n / len(avaliados):.1f}%" height="100%"/></svg>'
        f"<b>{n} de {len(avaliados)}</b></li>"
        for n, c in ordenadas
    )
    return f"""<section class="ausentes" aria-labelledby="t-ausentes">
<h2 id="t-ausentes">Itens que mais faltam</h2>
<p>Em quantos dos órgãos avaliados o item não foi encontrado.</p>
<ol>{itens}</ol>
</section>"""


def _indice(dados: list[tuple[str, dict]]) -> str:
    avaliados = [d for _, d in dados if d.get("situacao", "avaliado") == "avaliado"]
    criterios = [c for d in avaliados for c in d.get("criterios") or []]
    total = _contagem(criterios)
    sem_nota = len(dados) - len(avaliados)
    resumo = [
        (len(avaliados), "portal avaliado" if len(avaliados) == 1 else "portais avaliados"),
        (len(criterios), "itens verificados"),
        (total["texto"] + total["nao"], "itens para conferir"),
    ]
    if sem_nota:
        resumo.append((sem_nota, "sem avaliação"))
    numeros = "".join(f"<div><dt>{texto}</dt><dd>{n}</dd></div>" for n, texto in resumo)

    if not dados:
        conteudo = "<p>Nenhum órgão avaliado ainda.</p>"
    else:
        ufs = {d["orgao"]["uf"]: d["orgao"]["uf"] for _, d in dados if d["orgao"].get("uf")}
        esferas = {
            d["orgao"]["esfera"]: d["orgao"]["esfera"].capitalize()
            for _, d in dados
            if d["orgao"].get("esfera")
        }
        situacoes = {
            d.get("situacao", "avaliado"): SITUACOES.get(d.get("situacao", "avaliado"), "Outra")
            for _, d in dados
        }
        conteudo = f"""<div class="filtros so-js">
<label class="largo">Buscar órgão<input type="search" data-filtro="nome"
 placeholder="Nome do órgão" autocomplete="off"></label>
{_opcoes("UF", "uf", ufs)}
{_opcoes("Esfera", "esfera", esferas)}
{_opcoes("Situação", "situacao", situacoes)}
</div>
<div class="barra-legenda">
<p class="contador" aria-live="polite">{_plural(len(dados), "órgão", "órgãos")}</p>
{_legenda()}
</div>
{_matriz(dados)}
<p class="vazio" hidden>Nenhum órgão corresponde aos filtros.</p>"""

    corpo = f"""<div class="capa">
<div class="largura">
<h1>O que conferir no portal de transparência</h1>
<p>Um robô percorre cada portal, procura os itens previstos em lei e mostra onde achou
cada um. Use como ponto de partida da sua conferência.</p>
<dl class="resumo">{numeros}</dl>
</div>
</div>
<div class="largura">
<h2>Órgãos e itens</h2>
<p>Cada linha é um órgão, em ordem alfabética. Clique em um quadrado para ver o item.</p>
{conteudo}
{_ausentes(dados)}
</div>"""
    return _pagina(NOME_PRODUTO, corpo, "indice")


# --- página do órgão ----------------------------------------------------------


def _ident(criterio: dict) -> str:
    return "item-" + re.sub(r"[^a-z0-9]+", "-", _chave(criterio).lower()).strip("-")


def _item(criterio: dict) -> str:
    estado = _estado(criterio)
    termos = ", ".join(criterio.get("termos") or [])
    base = criterio.get("base_legal") or ""
    categoria = _categoria(criterio.get("categoria"))
    acao, detalhe = "", ""
    if estado == "nao":
        if termos:
            detalhe = f"<p class='termos'>Termos procurados: {escape(termos)}</p>"
    else:
        acao = _ancora(criterio.get("evidencia"), "Abrir página", "botao")
        achado = criterio.get("palavra_encontrada") or ""
        detalhe = f"<p class='termos'>Encontrado pelo termo: {escape(achado)}</p>"
    busca = _busca(criterio["titulo"], base, categoria, termos)
    return (
        f'<li id="{escape(_ident(criterio))}" data-estado="{estado}" '
        f'data-categoria="{escape(criterio.get("categoria") or "")}" '
        f'data-busca="{escape(busca)}">{_marca(estado)}'
        f'<div class="texto-item"><h3>{escape(criterio["titulo"])}</h3>'
        f'<p class="base"><span>{escape(categoria)}</span>{escape(base)}</p>'
        f"{detalhe}</div>{acao}</li>"
    )


def _temas(criterios: list[dict]) -> str:
    temas: dict[str, list[dict]] = {}
    for criterio in criterios:
        temas.setdefault(criterio.get("categoria") or "", []).append(criterio)
    linhas = []
    for chave, itens in temas.items():
        marcas = "".join(_marca(_estado(c)) for c in itens)
        total = _contagem(itens)
        descricao = ", ".join(f"{total[e]} {ESTADOS[e][1].lower()}" for e in total if total[e])
        linhas.append(
            f'<li><button type="button" data-tema="{escape(chave)}" aria-pressed="false" '
            f'aria-label="{escape(_categoria(chave))}: {descricao}">'
            f"<span>{escape(_categoria(chave))}</span><span class='marcas'>{marcas}</span>"
            f"</button></li>"
        )
    return f'<h2>Por tema</h2><ul class="temas">{"".join(linhas)}</ul>'


def _controles(criterios: list[dict]) -> str:
    total = _contagem(criterios)
    opcoes = [
        ("tudo", "Tudo", len(criterios)),
        ("falta", "Falta conferir", total["nao"] + total["texto"]),
        *((e, ESTADOS[e][1], total[e]) for e in ESTADOS),
    ]
    botoes = "".join(
        f'<button type="button" data-ver="{valor}" aria-pressed="{str(valor == "tudo").lower()}">'
        f"{texto} <b>{n}</b></button>"
        for valor, texto, n in opcoes
    )
    return f"""<div class="controles so-js">
<div class="segmentos" role="group" aria-label="Filtrar por situação do item">{botoes}</div>
<label class="largo">Buscar item<input type="search" data-busca-item
 placeholder="Licitações, LGPD, art. 48..." autocomplete="off"></label>
</div>"""


def _detalhe(slug: str, dado: dict) -> str:
    orgao, criterios = dado["orgao"], dado.get("criterios") or []
    situacao = dado.get("situacao", "avaliado")
    visitadas = dado.get("paginas_visitadas") or []
    ignoradas = dado.get("paginas_ignoradas") or []
    local = _local(orgao)

    alerta = ""
    if situacao != "avaliado":
        alerta = (
            f'<p class="alerta"><strong>{SITUACOES.get(situacao, "Sem avaliação")}.</strong> '
            f"{escape(dado.get('motivo') or '')}</p>"
        )

    acoes = ""
    if criterios:
        acoes = (
            '<p class="acoes"><button type="button" class="botao principal so-js" data-imprimir>'
            "Imprimir checklist</button>"
            f'<a class="botao" href="{slug}.csv" download>Baixar planilha (CSV)</a></p>'
        )

    cabecalho = f"""<div class="capa compacta">
<div class="largura">
<p class="voltar"><a href="index.html">Todos os órgãos</a></p>
<h1>{escape(orgao["nome"])}</h1>
<p>{escape(local) + ". " if local else ""}{_ancora(orgao["url"], orgao["url"])}</p>
<p class="meta">Coletado em {_data(dado.get("avaliado_em"))}.
{_plural(len(visitadas), "página visitada", "páginas visitadas")}.</p>
{acoes}
</div>
</div>"""

    paginas = ""
    if visitadas or ignoradas:
        linhas = [f"<li>{_ancora(u, u)}</li>" for u in visitadas]
        linhas += [
            f"<li>{escape(p['url'])} (não visitada: {escape(p['motivo'])})</li>" for p in ignoradas
        ]
        paginas = (
            '<details class="paginas"><summary>Páginas consultadas</summary>'
            f"<ul>{''.join(linhas)}</ul></details>"
        )

    if not criterios:
        corpo = f'{cabecalho}<div class="largura">{alerta}{paginas}</div>'
        return _pagina(f"{orgao['nome']} | {NOME_PRODUTO}", corpo)

    total = _contagem(criterios)
    numeros = "".join(
        f"<li>{_marca(e)}<span>{ESTADOS[e][1]}</span><b>{total[e]}</b></li>"
        for e in ("link", "texto", "nao")
    )
    grupos = []
    for estado, (_, titulo, orientacao) in ESTADOS.items():
        itens = sorted(
            (c for c in criterios if _estado(c) == estado), key=lambda c: -c.get("peso", 1)
        )
        if not itens:
            continue
        grupos.append(
            f'<section class="grupo-{estado}"><h2>{titulo} <small>{len(itens)}</small></h2>'
            f'<p>{orientacao}</p><ul class="itens">{"".join(map(_item, itens))}</ul></section>'
        )

    corpo = f"""{cabecalho}
<div class="largura">
{alerta}
<div class="colunas">
<aside aria-label="Resumo do órgão">
<h2>Resumo</h2>
{_barra(total)}
<ul class="totais">{numeros}</ul>
{_temas(criterios)}
</aside>
<div class="lista">
{_controles(criterios)}
{"".join(grupos)}
<p class="vazio" hidden>Nenhum item corresponde aos filtros.</p>
{paginas}
</div>
</div>
</div>"""
    return _pagina(f"{orgao['nome']} | {NOME_PRODUTO}", corpo)


def _planilha(dado: dict) -> str:
    """CSV com ponto e vírgula e BOM, para abrir direto no Excel em português."""
    saida = io.StringIO()
    saida.write("﻿")
    escritor = csv.writer(saida, delimiter=";")
    escritor.writerow(["Item", "Tema", "Base legal", "Situação", "Evidência", "Conferido?"])
    ordem = list(ESTADOS)
    for c in sorted(dado.get("criterios") or [], key=lambda c: ordem.index(_estado(c))):
        evidencia = c.get("evidencia") if _seguro(c.get("evidencia")) else ""
        escritor.writerow(
            [
                c["titulo"],
                _categoria(c.get("categoria")),
                c.get("base_legal") or "",
                ESTADOS[_estado(c)][0],
                evidencia,
                "",
            ]
        )
    return saida.getvalue()


# --- metodologia --------------------------------------------------------------


def _metodologia() -> str:
    estados = "".join(
        f"<li>{_marca(e)}<div><h3>{ESTADOS[e][0]}</h3><p>{texto}</p></div></li>"
        for e, texto in (
            (
                "link",
                "Há um link no portal cujo texto cita o item. É o indício mais forte, mas não "
                "garante que a informação esteja completa e atualizada.",
            ),
            ("texto", "O termo aparece no texto de uma página, sem um link próprio."),
            (
                "nao",
                "Nenhum termo foi achado nas páginas visitadas. O item pode existir em outro "
                "lugar do portal.",
            ),
        )
    )
    corpo = f"""<div class="capa compacta"><div class="largura">
<h1>Como funciona</h1>
<p>O que o robô faz, o que cada situação significa e onde ele erra.</p>
</div></div>
<div class="largura prosa">
<h2>A coleta</h2>
<p>O robô visita a página inicial e até nove páginas internas ligadas à transparência, só as que
aparecem na página inicial. Ele respeita o robots.txt, espera pelo menos um segundo entre
requisições e se identifica. Os critérios vêm de leis federais e cada um mostra sua base legal.</p>
<h2>As três situações</h2>
<ul class="itens">{estados}</ul>
<p>Links de notícias e de textos de lei não contam como link encontrado.</p>
<h2>Limites</h2>
<p>A busca é por palavras-chave e a taxa de acerto ainda não foi medida. Há casos de termo
parecido contando como se fosse o item. Páginas montadas por JavaScript não são lidas, e alguns
portais recusam acessos automáticos.</p>
<h2>Por que não há nota nem ranking</h2>
<p>Enquanto a precisão não for medida, uma nota poderia prejudicar um órgão por um erro do robô.
O painel mostra indícios para uma pessoa conferir.</p>
<p><a href="{REPOSITORIO}">Ver o código e propor correções</a></p>
</div>"""
    return _pagina(f"Como funciona | {NOME_PRODUTO}", corpo, "metodologia")


# --- geração ------------------------------------------------------------------


def gerar_painel(relatorio: Path, saida: Path) -> list[Path]:
    """Lê o `relatorio.json` e grava o site em `saida`. Devolve os arquivos criados."""
    texto = Path(relatorio).read_text(encoding="utf-8")
    usados: set[str] = set()
    dados = [
        (_slug(d["orgao"]["id"], usados), d)
        for d in sorted(json.loads(texto), key=lambda d: _busca(d["orgao"]["nome"]))
    ]
    pacote = files("radar_transparencia")
    arquivos = {
        nome: pacote.joinpath(nome).read_text(encoding="utf-8") for nome in ARQUIVOS_FIXOS
    }
    arquivos |= {
        "index.html": _indice(dados),
        "metodologia.html": _metodologia(),
        "relatorio.json": texto,
    }
    for slug, dado in dados:
        arquivos[f"{slug}.html"] = _detalhe(slug, dado)
        if dado.get("criterios"):
            arquivos[f"{slug}.csv"] = _planilha(dado)

    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=True)
    criados = []
    for nome, conteudo in arquivos.items():
        destino = saida / nome
        destino.write_text(conteudo, encoding="utf-8")
        criados.append(destino)
    return criados
