"""Pendências conhecidas: critérios que a unidade já sabe que não atende, e por quê.

Exemplo de arquivo (YAML):

    pendencias:
      - numero: "10.6"
        justificativa: Balancetes em migração para o novo sistema contábil.
        previsao: março de 2027
        responsavel: Setor de contabilidade

Com ele, o plano separa o que é novo do que já está em andamento.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Pendencia:
    numero: str
    justificativa: str
    previsao: str = ""
    responsavel: str = ""

    def como_dict(self) -> dict:
        return asdict(self)


def carregar_pendencias(caminho: str | Path | None) -> dict[str, Pendencia] | None:
    """None quando não há arquivo; {} quando o arquivo existe mas está vazio."""
    if not caminho:
        return None
    dados = yaml.safe_load(Path(caminho).read_text(encoding="utf-8")) or {}
    pendencias: dict[str, Pendencia] = {}
    for item in dados.get("pendencias") or []:
        numero = str(item.get("numero") or "").strip()
        if not numero:
            raise ValueError(f"Pendência sem número em {caminho}")
        if numero in pendencias:
            raise ValueError(f"Pendência {numero} repetida em {caminho}")
        pendencias[numero] = Pendencia(
            numero=numero,
            justificativa=str(item.get("justificativa") or "").strip(),
            previsao=str(item.get("previsao") or "").strip(),
            responsavel=str(item.get("responsavel") or "").strip(),
        )
    return pendencias


def descrever(p: Pendencia) -> str:
    """Uma linha: justificativa, previsão e responsável, no que houver."""
    partes = [p.justificativa or "Sem justificativa registrada"]
    if p.previsao:
        partes.append(f"previsão: {p.previsao}")
    if p.responsavel:
        partes.append(f"responsável: {p.responsavel}")
    return "; ".join(partes) + "."
