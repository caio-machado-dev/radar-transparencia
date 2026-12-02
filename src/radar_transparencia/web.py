"""Peças comuns às páginas HTML geradas (painel e plano do PETP).

As páginas são estáticas e seguem uma CSP restrita: nada de `<script>` ou `style=` embutido,
nada carregado de fora. Todo texto vindo de portais de terceiros passa por `escape` e só vira
link quando o endereço é http ou https.
"""

from __future__ import annotations

from datetime import datetime
from html import escape
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit

from radar_transparencia.marca import NOME_PRODUTO

REPOSITORIO = "https://github.com/caio-machado-dev/radar-transparencia"
CSP = "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'"
ARQUIVOS_FIXOS = ("estilo.css", "app.js", "favicon.svg")

MARCA_SVG = (
    '<svg class="marca" viewBox="0 0 24 24" width="24" height="24" '
    'aria-hidden="true" focusable="false">'
    '<path d="M12 2a10 10 0 1 0 10 10" /><path d="M12 7a5 5 0 1 0 5 5" />'
    '<path d="M12 12 20 4" /><circle cx="12" cy="12" r="1.6" /></svg>'
)


def seguro(url: str | None) -> bool:
    """Endereços vêm do HTML de terceiros: só http e https viram link."""
    try:
        return bool(url) and urlsplit(url).scheme in ("http", "https")
    except ValueError:
        return False


def ancora(url: str | None, texto: str, classe: str = "") -> str:
    if not seguro(url):
        return escape(url or "")
    classe = f' class="{classe}"' if classe else ""
    return f'<a{classe} href="{escape(url)}" rel="noopener noreferrer nofollow">{escape(texto)}</a>'


def data(iso: str | None, com_hora: bool = False) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y" + (" às %H:%M" if com_hora else ""))
    except (TypeError, ValueError):
        return "data não informada"


def pagina(
    titulo: str,
    corpo: str,
    menu: list[tuple[str, str, bool]],
    rodape: list[str],
    classe: str = "",
    inicio: str = "index.html",
) -> str:
    """Moldura comum. `menu` traz (destino, texto, é a página atual); `rodape`, parágrafos."""
    marcado = ' aria-current="page"'
    itens = "".join(
        f'<a href="{escape(destino)}"{marcado if atual else ""}>{escape(texto)}</a>'
        for destino, texto, atual in menu
    )
    notas = "".join(f"<p>{escape(p)}</p>" for p in rodape)
    corpo_classe = f' class="{classe}"' if classe else ""
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="referrer" content="no-referrer">
<meta name="color-scheme" content="light dark">
<title>{escape(titulo)}</title>
<link rel="icon" href="favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="estilo.css">
<script src="app.js" defer></script>
</head>
<body{corpo_classe}>
<a class="pular" href="#conteudo">Pular para o conteúdo</a>
<header class="topo">
<div class="largura">
<a class="nome" href="{escape(inicio)}">{MARCA_SVG}<span>{escape(NOME_PRODUTO)}</span></a>
<nav aria-label="Principal">{itens}</nav>
</div>
</header>
<main id="conteudo">
{corpo}
</main>
<footer class="rodape">
<div class="largura">
<p class="rodape-nome">{MARCA_SVG}<span>{escape(NOME_PRODUTO)}</span></p>
{notas}
<p><a href="{REPOSITORIO}">Código aberto (MIT)</a></p>
</div>
</footer>
</body>
</html>
"""


def arquivos_fixos() -> dict[str, str]:
    """CSS, JS e ícone empacotados, prontos para gravar ao lado das páginas."""
    pacote = files("radar_transparencia")
    return {nome: pacote.joinpath(nome).read_text(encoding="utf-8") for nome in ARQUIVOS_FIXOS}


def gravar(saida: Path, arquivos: dict[str, str]) -> list[Path]:
    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=True)
    criados = []
    for nome, conteudo in arquivos.items():
        destino = saida / nome
        destino.write_text(conteudo, encoding="utf-8")
        criados.append(destino)
    return criados
