"""Gráficos em SVG montados no servidor (sem JavaScript e sem estilo embutido).

Só entram números e classes CSS fixas; rótulos passam por `escape`.
"""

from __future__ import annotations

import math
from html import escape

from markupsafe import Markup


def rosca(segmentos: list[tuple[str, int, str]], total_texto: str, legenda: str) -> Markup:
    """Gráfico de rosca. `segmentos`: (classe CSS, valor, rótulo acessível)."""
    total = sum(v for _, v, _ in segmentos)
    raio, espessura, centro = 52, 16, 64
    circunferencia = 2 * math.pi * raio
    partes, deslocamento = [], 0.0
    for classe, valor, _ in segmentos:
        if not valor or not total:
            continue
        comprimento = circunferencia * valor / total
        partes.append(
            f'<circle class="fatia {escape(classe)}" cx="{centro}" cy="{centro}" r="{raio}" '
            f'stroke-width="{espessura}" stroke-dasharray="{comprimento:.2f} '
            f'{circunferencia - comprimento:.2f}" stroke-dashoffset="{-deslocamento:.2f}" />'
        )
        deslocamento += comprimento
    descricao = ", ".join(f"{v} {escape(r)}" for _, v, r in segmentos if v)
    return Markup(
        f'<svg class="rosca" viewBox="0 0 128 128" role="img" aria-label="{escape(legenda)}: '
        f'{descricao}"><g transform="rotate(-90 {centro} {centro})">'
        f'<circle class="fatia-fundo" cx="{centro}" cy="{centro}" r="{raio}" '
        f'stroke-width="{espessura}" />{"".join(partes)}</g>'
        f'<text class="rosca-total" x="{centro}" y="{centro + 2}" text-anchor="middle">'
        f"{escape(total_texto)}</text>"
        f'<text class="rosca-rotulo" x="{centro}" y="{centro + 20}" text-anchor="middle">'
        f"{escape(legenda)}</text></svg>"
    )


def barra_empilhada(segmentos: list[tuple[str, int]], rotulo: str) -> Markup:
    total = sum(v for _, v in segmentos)
    if not total:
        return Markup("")
    x, partes = 0.0, []
    for classe, valor in segmentos:
        if not valor:
            continue
        largura = 100 * valor / total
        partes.append(
            f'<rect class="{escape(classe)}" x="{x:.2f}%" width="{largura:.2f}%" height="100%"/>'
        )
        x += largura
    return Markup(
        f'<svg class="barra-empilhada" role="img" aria-label="{escape(rotulo)}" '
        f'preserveAspectRatio="none">{"".join(partes)}</svg>'
    )


def linha_do_tempo(pontos: list[tuple[str, int, str]], largura: int = 640,
                   altura: int = 180) -> Markup:
    """Linha de apontamentos por verificação. `pontos`: (rótulo da data, valor, link)."""
    if len(pontos) < 2:
        return Markup("")
    margem_x, margem_topo, margem_base = 36, 24, 30
    maximo = max(max(v for _, v, _ in pontos), 1)
    passo = (largura - 2 * margem_x) / (len(pontos) - 1)
    base = altura - margem_base

    def y(valor: int) -> float:
        return base - (valor / maximo) * (base - margem_topo)

    coords = [(margem_x + i * passo, y(v)) for i, (_, v, _) in enumerate(pontos)]
    area = (
        f"M{coords[0][0]:.1f},{base} "
        + " ".join(f"L{x:.1f},{yy:.1f}" for x, yy in coords)
        + f" L{coords[-1][0]:.1f},{base} Z"
    )
    linha = " ".join(f"{x:.1f},{yy:.1f}" for x, yy in coords)
    grade = "".join(
        f'<line class="grade" x1="{margem_x}" x2="{largura - margem_x}" y1="{y(v):.1f}" '
        f'y2="{y(v):.1f}"/><text class="eixo" x="{margem_x - 8}" y="{y(v) + 4:.1f}" '
        f'text-anchor="end">{v}</text>'
        for v in sorted({0, maximo // 2, maximo})
    )
    marcas = []
    for (rotulo, valor, link), (x, yy) in zip(pontos, coords, strict=True):
        marcas.append(
            f'<a href="{escape(link)}"><circle class="ponto" cx="{x:.1f}" cy="{yy:.1f}" r="5">'
            f"<title>{escape(rotulo)}: {valor}</title></circle></a>"
            f'<text class="valor" x="{x:.1f}" y="{yy - 11:.1f}" text-anchor="middle">{valor}</text>'
            f'<text class="eixo" x="{x:.1f}" y="{altura - 8}" text-anchor="middle">'
            f"{escape(rotulo)}</text>"
        )
    return Markup(
        f'<svg class="linha-tempo" viewBox="0 0 {largura} {altura}" role="img" '
        f'aria-label="Apontamentos por verificação, da mais antiga para a mais recente">'
        f'{grade}<path class="area" d="{area}"/><polyline class="linha" points="{linha}"/>'
        f'{"".join(marcas)}</svg>'
    )
