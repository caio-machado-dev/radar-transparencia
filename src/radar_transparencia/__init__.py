"""Radar Transparência: avaliação automatizada de portais de transparência pública."""

from radar_transparencia.checker import avaliar_orgao
from radar_transparencia.models import Alvo, Criterio, ResultadoCriterio, ResultadoOrgao

__all__ = ["Alvo", "Criterio", "ResultadoCriterio", "ResultadoOrgao", "avaliar_orgao"]
__version__ = "0.1.0"
