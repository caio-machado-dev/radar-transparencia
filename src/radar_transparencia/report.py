"""Geração de relatórios em JSON, CSV e Markdown."""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime

from radar_transparencia.models import Criterio, ResultadoOrgao

AVISO = (
    "Avaliação automatizada por palavras-chave. Serve como triagem e não substitui "
    "a verificação humana nem a avaliação oficial de tribunais de contas."
)


def para_dict(resultado: ResultadoOrgao, criterios: list[Criterio]) -> dict:
    por_id = {c.id: c for c in criterios}
    return {
        "orgao": {
            "id": resultado.alvo.id,
            "nome": resultado.alvo.name,
            "url": resultado.alvo.url,
            "esfera": resultado.alvo.sphere,
            "uf": resultado.alvo.uf,
        },
        "avaliado_em": datetime.now(UTC).isoformat(timespec="seconds"),
        "nota": resultado.nota(criterios),
        "erro": resultado.erro or None,
        "paginas_visitadas": resultado.paginas_visitadas,
        "criterios": [
            {
                "id": r.criterio_id,
                "titulo": por_id[r.criterio_id].title,
                "categoria": por_id[r.criterio_id].category,
                "base_legal": por_id[r.criterio_id].legal_basis,
                "peso": por_id[r.criterio_id].weight,
                "status": r.status,
                "evidencia": r.evidencia_url or None,
                "palavra_encontrada": r.palavra_encontrada or None,
            }
            for r in resultado.resultados
        ],
        "aviso": AVISO,
    }


def para_json(resultados: list[ResultadoOrgao], criterios: list[Criterio]) -> str:
    dados = [para_dict(r, criterios) for r in resultados]
    return json.dumps(dados, ensure_ascii=False, indent=2)


def para_csv(resultados: list[ResultadoOrgao], criterios: list[Criterio]) -> str:
    saida = io.StringIO()
    campos = ["orgao_id", "orgao", "nota", "criterio_id", "titulo", "status", "evidencia"]
    escritor = csv.DictWriter(saida, fieldnames=campos)
    escritor.writeheader()
    por_id = {c.id: c for c in criterios}
    for res in resultados:
        nota = res.nota(criterios)
        if res.erro:
            escritor.writerow(
                {"orgao_id": res.alvo.id, "orgao": res.alvo.name, "nota": nota, "status": "erro"}
            )
            continue
        for r in res.resultados:
            escritor.writerow(
                {
                    "orgao_id": res.alvo.id,
                    "orgao": res.alvo.name,
                    "nota": nota,
                    "criterio_id": r.criterio_id,
                    "titulo": por_id[r.criterio_id].title,
                    "status": r.status,
                    "evidencia": r.evidencia_url,
                }
            )
    return saida.getvalue()


def para_markdown(resultados: list[ResultadoOrgao], criterios: list[Criterio]) -> str:
    por_id = {c.id: c for c in criterios}
    linhas = ["# Relatório do Radar Transparência", "", f"> {AVISO}", ""]

    if len(resultados) > 1:
        linhas += ["## Ranking", "", "| Posição | Órgão | Nota |", "| --- | --- | --- |"]
        ordenados = sorted(resultados, key=lambda r: r.nota(criterios), reverse=True)
        for pos, res in enumerate(ordenados, 1):
            nota = "erro" if res.erro else f"{res.nota(criterios):.1f}"
            linhas.append(f"| {pos} | {res.alvo.name} | {nota} |")
        linhas.append("")

    for res in resultados:
        linhas += [f"## {res.alvo.name}", "", f"Portal: {res.alvo.url}", ""]
        if res.erro:
            linhas += [f"Não foi possível acessar o portal: `{res.erro}`", ""]
            continue
        atendidos = sum(1 for r in res.resultados if r.status == "atendido")
        linhas += [
            f"**Nota: {res.nota(criterios):.1f} de 100** "
            f"({atendidos} de {len(res.resultados)} critérios encontrados, "
            f"{len(res.paginas_visitadas)} páginas visitadas)",
            "",
            "| Critério | Base legal | Situação | Evidência |",
            "| --- | --- | --- | --- |",
        ]
        for r in res.resultados:
            c = por_id[r.criterio_id]
            situacao = "Encontrado" if r.status == "atendido" else "Não encontrado"
            evidencia = f"[link]({r.evidencia_url})" if r.evidencia_url else ""
            linhas.append(f"| {c.title} | {c.legal_basis} | {situacao} | {evidencia} |")
        linhas.append("")
    return "\n".join(linhas)
