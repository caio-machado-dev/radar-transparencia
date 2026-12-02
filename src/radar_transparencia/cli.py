"""Interface de linha de comando.

Exemplos:
    radar-transparencia avaliar https://portal.exemplo.gov.br
    radar-transparencia lote alvos/exemplo.yaml --saida resultados/
    radar-transparencia criterios
"""

from __future__ import annotations

import argparse
import sys
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlparse

from radar_transparencia import __version__
from radar_transparencia.checker import avaliar_orgao
from radar_transparencia.crawler import criar_fetcher
from radar_transparencia.models import Alvo, carregar_alvos, carregar_criterios
from radar_transparencia.report import para_csv, para_json, para_markdown

CRITERIOS_PADRAO = "nacional"


def caminho_criterios(valor: str) -> Path:
    """Aceita o nome de um conjunto embutido (ex.: 'nacional') ou o caminho de um YAML."""
    embutido = files("radar_transparencia") / "criterios" / f"{valor}.yaml"
    if embutido.is_file():
        return Path(str(embutido))
    caminho = Path(valor)
    if not caminho.is_file():
        raise SystemExit(f"Arquivo de critérios não encontrado: {valor}")
    return caminho


def salvar(resultados, criterios, saida: Path | None, formato: str) -> None:
    geradores = {"md": para_markdown, "json": para_json, "csv": para_csv}
    if saida is None:
        print(geradores[formato](resultados, criterios))
        return
    saida.mkdir(parents=True, exist_ok=True)
    for ext, gerar in geradores.items():
        (saida / f"relatorio.{ext}").write_text(gerar(resultados, criterios), encoding="utf-8")
    print(f"Relatórios salvos em {saida}/ (relatorio.md, relatorio.json, relatorio.csv)")


def cmd_avaliar(args) -> int:
    criterios = carregar_criterios(caminho_criterios(args.criterios))
    host = urlparse(args.url).netloc or args.url
    alvo = Alvo(id=host, name=args.nome or host, url=args.url)
    fetch = criar_fetcher(intervalo=args.intervalo)
    resultado = avaliar_orgao(alvo, criterios, fetch, max_paginas=args.max_paginas)
    salvar([resultado], criterios, args.saida, args.formato)
    return 1 if resultado.erro else 0


def cmd_lote(args) -> int:
    criterios = carregar_criterios(caminho_criterios(args.criterios))
    alvos = carregar_alvos(args.alvos)
    fetch = criar_fetcher(intervalo=args.intervalo)
    resultados = []
    for i, alvo in enumerate(alvos, 1):
        print(f"[{i}/{len(alvos)}] {alvo.name}", file=sys.stderr)
        resultados.append(avaliar_orgao(alvo, criterios, fetch, max_paginas=args.max_paginas))
    salvar(resultados, criterios, args.saida, args.formato)
    return 0


def cmd_criterios(args) -> int:
    criterios = carregar_criterios(caminho_criterios(args.criterios))
    total = sum(c.weight for c in criterios)
    for c in criterios:
        print(f"{c.id:<9} {c.weight:>4}  {c.title}  ({c.legal_basis})")
    print(f"\n{len(criterios)} critérios, peso total {total}")
    return 0


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="radar-transparencia",
        description="Avaliação automatizada de portais de transparência pública.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="comando", required=True)

    comum = argparse.ArgumentParser(add_help=False)
    comum.add_argument(
        "--criterios",
        default=CRITERIOS_PADRAO,
        help="conjunto embutido (nacional) ou caminho para um YAML próprio",
    )

    coleta = argparse.ArgumentParser(add_help=False)
    coleta.add_argument("--saida", type=Path, help="pasta onde salvar os relatórios")
    coleta.add_argument("--formato", choices=["md", "json", "csv"], default="md",
                        help="formato impresso no terminal quando --saida não é usado")
    coleta.add_argument("--max-paginas", type=int, default=10,
                        help="páginas visitadas por portal (padrão: 10)")
    coleta.add_argument("--intervalo", type=float, default=1.0,
                        help="segundos entre requisições (padrão: 1)")

    p = sub.add_parser("avaliar", parents=[comum, coleta], help="avalia um único portal")
    p.add_argument("url")
    p.add_argument("--nome", help="nome do órgão para o relatório")
    p.set_defaults(func=cmd_avaliar)

    p = sub.add_parser("lote", parents=[comum, coleta], help="avalia os portais de um YAML")
    p.add_argument("alvos", type=Path)
    p.set_defaults(func=cmd_lote)

    p = sub.add_parser("criterios", parents=[comum], help="lista os critérios e pesos")
    p.set_defaults(func=cmd_criterios)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = construir_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
