"""Utilitários de normalização de texto (sem acentos, minúsculo, espaços únicos)."""

import re
import unicodedata


def normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", sem_acento.lower()).strip()


def contem(texto_normalizado: str, palavra: str) -> bool:
    """Verifica se a palavra-chave aparece como termo inteiro no texto já normalizado."""
    alvo = re.escape(normalizar(palavra))
    return re.search(rf"(?<![a-z0-9]){alvo}(?![a-z0-9])", texto_normalizado) is not None
