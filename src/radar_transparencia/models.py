"""Modelos de dados e carregamento dos arquivos YAML."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Criterio:
    """Um item verificável de transparência (ex.: 'publica licitações')."""

    id: str
    title: str
    legal_basis: str
    category: str
    keywords: tuple[str, ...]
    weight: float = 1.0
    description: str = ""
    rotulo: str = ""  # nome curto, usado no painel


@dataclass(frozen=True)
class Alvo:
    """Um órgão público a ser avaliado."""

    id: str
    name: str
    url: str
    sphere: str = ""  # ex.: estadual, municipal
    uf: str = ""


@dataclass
class ResultadoCriterio:
    criterio_id: str
    status: str  # "atendido" | "nao_encontrado"
    evidencia_url: str = ""
    palavra_encontrada: str = ""
    forca: str = ""  # "link" (mais forte) | "texto" (só menção) | "" (não encontrado)


@dataclass
class ResultadoOrgao:
    alvo: Alvo
    resultados: list[ResultadoCriterio] = field(default_factory=list)
    paginas_visitadas: list[str] = field(default_factory=list)
    paginas_ignoradas: list[tuple[str, str]] = field(default_factory=list)  # (url, motivo)
    erro: str = ""
    bloqueado: str = ""  # robots.txt não permitiu a visita
    inconclusivo: str = ""  # coletou, mas não dá para confiar no resultado
    avaliado_em: str = ""

    @property
    def situacao(self) -> str:
        if self.bloqueado:
            return "bloqueado"
        if self.erro:
            return "erro"
        if self.inconclusivo:
            return "inconclusivo"
        return "avaliado"

    @property
    def motivo(self) -> str:
        """Por que o portal não recebeu nota (vazio quando foi avaliado)."""
        return self.bloqueado or self.erro or self.inconclusivo

    def nota(self, criterios: list[Criterio]) -> float | None:
        """Percentual (0 a 100) dos pesos atendidos; `None` se não foi possível avaliar."""
        if self.situacao != "avaliado":
            return None
        pesos = {c.id: c.weight for c in criterios}
        total = sum(pesos.values())
        if not total:
            return None
        atendidos = sum(
            pesos.get(r.criterio_id, 0) for r in self.resultados if r.status == "atendido"
        )
        return round(100 * atendidos / total, 1)


def carregar_criterios(caminho: str | Path) -> list[Criterio]:
    dados = yaml.safe_load(Path(caminho).read_text(encoding="utf-8"))
    criterios = []
    for item in dados["criterios"]:
        criterios.append(
            Criterio(
                id=item["id"],
                title=item["title"],
                legal_basis=item.get("legal_basis", ""),
                category=item.get("category", ""),
                keywords=tuple(item["keywords"]),
                weight=float(item.get("weight", 1.0)),
                description=item.get("description", ""),
                rotulo=item.get("rotulo", ""),
            )
        )
    ids = [c.id for c in criterios]
    if len(ids) != len(set(ids)):
        raise ValueError(f"IDs de critério duplicados em {caminho}")
    return criterios


def carregar_alvos(caminho: str | Path) -> list[Alvo]:
    dados = yaml.safe_load(Path(caminho).read_text(encoding="utf-8"))
    return [
        Alvo(
            id=item["id"],
            name=item["name"],
            url=item["url"],
            sphere=item.get("sphere", ""),
            uf=item.get("uf", ""),
        )
        for item in dados.get("alvos") or []
    ]
