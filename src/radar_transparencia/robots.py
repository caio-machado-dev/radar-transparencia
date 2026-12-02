"""Leitura do robots.txt segundo a RFC 9309.

Não usamos `urllib.robotparser` porque, antes do Python 3.13, ele ignora os curingas
`*` e `$` e acabaria visitando páginas que o portal pediu para não visitar.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit


@dataclass(frozen=True)
class Regra:
    permite: bool
    caminho: str


@dataclass
class Regras:
    """Regras do robots.txt que valem para o nosso robô."""

    regras: list[Regra] = field(default_factory=list)
    intervalo: float = 0.0  # Crawl-delay, quando informado

    def permite(self, url: str) -> bool:
        """A regra mais específica (mais longa) vence; no empate, a permissão vence."""
        partes = urlsplit(url)
        caminho = unquote(partes.path or "/")
        if caminho == "/robots.txt":
            return True
        if partes.query:
            caminho += "?" + unquote(partes.query)
        casadas = [r for r in self.regras if _casa(r.caminho, caminho)]
        if not casadas:
            return True
        return max(casadas, key=lambda r: (len(r.caminho), r.permite)).permite


def _casa(padrao: str, caminho: str) -> bool:
    ate_o_fim = padrao.endswith("$")
    corpo = padrao[:-1] if ate_o_fim else padrao
    expressao = ".*".join(re.escape(trecho) for trecho in corpo.split("*"))
    return re.match(expressao + ("$" if ate_o_fim else ""), caminho) is not None


def interpretar(texto: str, agente: str) -> Regras:
    """Extrai o grupo do `agente`; se não houver, o grupo `*`."""
    agente = agente.lower()
    grupos: dict[str, Regras] = {}
    agentes: list[str] = []
    lendo_agentes = False

    for linha in texto.splitlines():
        campo, separador, valor = linha.split("#", 1)[0].partition(":")
        if not separador:
            continue
        campo, valor = campo.strip().lower(), valor.strip()
        if campo == "user-agent":
            if not lendo_agentes:
                agentes = []
            agentes.append(valor.lower())
            grupos.setdefault(valor.lower(), Regras())
            lendo_agentes = True
            continue
        if campo not in ("allow", "disallow", "crawl-delay"):
            continue
        lendo_agentes = False
        for nome in agentes:
            if campo == "crawl-delay":
                try:
                    grupos[nome].intervalo = max(float(valor), 0.0)
                except ValueError:
                    pass
            elif valor:  # "Disallow:" vazio significa que nada é proibido
                grupos[nome].regras.append(Regra(campo == "allow", unquote(valor)))

    return grupos.get(agente) or grupos.get("*") or Regras()
