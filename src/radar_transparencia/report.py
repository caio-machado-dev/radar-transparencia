"""Geração de relatórios em JSON, CSV e Markdown."""

from __future__ import annotations

import csv
import io
import json

from radar_transparencia.marca import NOME_PRODUTO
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
        "avaliado_em": resultado.avaliado_em or None,
        "situacao": resultado.situacao,
        "motivo": resultado.motivo or None,
        "nota": resultado.nota(criterios),
        "erro": resultado.erro or None,
        "paginas_visitadas": resultado.paginas_visitadas,
        "paginas_ignoradas": [
            {"url": url, "motivo": motivo} for url, motivo in resultado.paginas_ignoradas
        ],
        "criterios": [
            {
                "id": r.criterio_id,
                "titulo": por_id[r.criterio_id].title,
                "rotulo": por_id[r.criterio_id].rotulo or None,
                "categoria": por_id[r.criterio_id].category,
                "base_legal": por_id[r.criterio_id].legal_basis,
                "peso": por_id[r.criterio_id].weight,
                "termos": list(por_id[r.criterio_id].keywords),
                "status": r.status,
                "forca": r.forca or None,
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
    campos = [
        "orgao_id", "orgao", "nota", "criterio_id", "titulo", "status", "evidencia",
        "forca", "situacao",
    ]
    escritor = csv.DictWriter(saida, fieldnames=campos)
    escritor.writeheader()
    por_id = {c.id: c for c in criterios}
    for res in resultados:
        comum = {
            "orgao_id": res.alvo.id,
            "orgao": res.alvo.name,
            "nota": res.nota(criterios),
            "situacao": res.situacao,
        }
        if not res.resultados:
            escritor.writerow(comum)
            continue
        for r in res.resultados:
            escritor.writerow(
                comum
                | {
                    "criterio_id": r.criterio_id,
                    "titulo": por_id[r.criterio_id].title,
                    "status": r.status,
                    "evidencia": r.evidencia_url,
                    "forca": r.forca,
                }
            )
    return saida.getvalue()


SITUACOES = {"link": "Link encontrado", "texto": "Só menção no texto", "": "Não encontrado"}
SEM_NOTA = {
    "bloqueado": "bloqueado pelo robots.txt",
    "erro": "erro de acesso",
    "inconclusivo": "inconclusivo",
}


def _link(url: str) -> str:
    seguro = url.replace(" ", "%20").replace(")", "%29").replace("|", "%7C")
    return f"[link]({seguro})"


def para_markdown(resultados: list[ResultadoOrgao], criterios: list[Criterio]) -> str:
    por_id = {c.id: c for c in criterios}
    linhas = [f"# Relatório do {NOME_PRODUTO}", "", f"> {AVISO}", ""]

    if len(resultados) > 1:
        linhas += ["## Resumo", "", "| Órgão | Nota indicativa |", "| --- | --- |"]
        for res in resultados:
            nota = res.nota(criterios)
            texto = SEM_NOTA[res.situacao] if nota is None else f"{nota:.1f}"
            linhas.append(f"| {res.alvo.name} | {texto} |")
        linhas.append("")

    for res in resultados:
        linhas += [f"## {res.alvo.name}", "", f"Portal: {res.alvo.url}", ""]
        if res.situacao != "avaliado":
            linhas += [f"**Sem nota ({SEM_NOTA[res.situacao]}):** {res.motivo}", ""]
        if not res.resultados:
            continue
        nota = res.nota(criterios)
        links = sum(1 for r in res.resultados if r.forca == "link")
        textos = sum(1 for r in res.resultados if r.forca == "texto")
        resumo = (
            f"{links} com link, {textos} só com menção no texto, "
            f"{len(res.resultados) - links - textos} não encontrados, "
            f"{len(res.paginas_visitadas)} páginas visitadas"
        )
        if nota is not None:
            resumo = f"**Nota indicativa: {nota:.1f} de 100** ({resumo})"
        linhas += [
            resumo,
            "",
            "| Critério | Base legal | Situação | Evidência |",
            "| --- | --- | --- | --- |",
        ]
        for r in res.resultados:
            c = por_id[r.criterio_id]
            evidencia = _link(r.evidencia_url) if r.evidencia_url else ""
            linhas.append(f"| {c.title} | {c.legal_basis} | {SITUACOES[r.forca]} | {evidencia} |")
        linhas.append("")
        if res.paginas_ignoradas:
            linhas += ["Páginas não visitadas:", ""]
            linhas += [f"- {url}: {motivo}" for url, motivo in res.paginas_ignoradas]
            linhas.append("")
    return "\n".join(linhas)
