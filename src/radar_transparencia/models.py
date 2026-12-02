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


@dataclass
class ResultadoOrgao:
    alvo: Alvo
    resultados: list[ResultadoCriterio] = field(default_factory=list)
    paginas_visitadas: list[str] = field(default_factory=list)
    erro: str = ""

    def nota(self, criterios: list[Criterio]) -> float:
        """Percentual (0 a 100) dos pesos atendidos."""
        pesos = {c.id: c.weight for c in criterios}
        total = sum(pesos.values())
        if not total or self.erro:
            return 0.0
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
        for item in dados["alvos"]
    ]
