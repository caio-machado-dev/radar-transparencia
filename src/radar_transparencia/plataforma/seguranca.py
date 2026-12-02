"""Senhas, CSRF e limite de tentativas de login."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque

# scrypt: parâmetros recomendados pela OWASP para uso interativo
_N, _R, _P = 2**14, 8, 1
TAMANHO_MINIMO_SENHA = 10


def _b64(dados: bytes) -> str:
    return base64.b64encode(dados).decode("ascii")


def hash_senha(senha: str) -> str:
    sal = secrets.token_bytes(16)
    chave = hashlib.scrypt(senha.encode(), salt=sal, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${_b64(sal)}${_b64(chave)}"


def verificar_senha(senha: str, guardado: str) -> bool:
    try:
        metodo, n, r, p, sal, chave = guardado.split("$")
        if metodo != "scrypt":
            return False
        calculada = hashlib.scrypt(
            senha.encode(),
            salt=base64.b64decode(sal),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(base64.b64decode(chave)),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(calculada, base64.b64decode(chave))


# Usado quando o e-mail não existe, para o login levar o mesmo tempo nos dois casos.
HASH_FICTICIO = hash_senha(secrets.token_urlsafe(16))


def problema_na_senha(senha: str) -> str:
    """Mensagem para o usuário, ou vazio se a senha serve."""
    if len(senha) < TAMANHO_MINIMO_SENHA:
        return f"A senha precisa ter pelo menos {TAMANHO_MINIMO_SENHA} caracteres."
    if senha.isdigit() or senha.isalpha():
        return "Misture letras com números ou símbolos."
    return ""


def senha_provisoria() -> str:
    return secrets.token_urlsafe(12)


# --- CSRF -----------------------------------------------------------------------


def token_csrf(sessao: dict) -> str:
    if "csrf" not in sessao:
        sessao["csrf"] = secrets.token_urlsafe(32)
    return sessao["csrf"]


def csrf_valido(sessao: dict, enviado: str | None) -> bool:
    esperado = sessao.get("csrf")
    return bool(esperado and enviado) and hmac.compare_digest(esperado, enviado)


# --- limite de tentativas ---------------------------------------------------------


class LimiteDeTentativas:
    """Janela deslizante em memória: basta para uma instância. Atrás de várias réplicas,
    use também o limite do proxy (ex.: limit_req do nginx)."""

    def __init__(self, maximo: int = 5, janela_segundos: int = 900, relogio=time.monotonic):
        self.maximo = maximo
        self.janela = janela_segundos
        self.relogio = relogio
        self._registros: dict[str, deque[float]] = defaultdict(deque)

    def _limpar(self, chave: str) -> deque[float]:
        registros = self._registros[chave]
        limite = self.relogio() - self.janela
        while registros and registros[0] < limite:
            registros.popleft()
        return registros

    def bloqueado(self, chave: str) -> bool:
        return len(self._limpar(chave)) >= self.maximo

    def registrar_falha(self, chave: str) -> None:
        self._limpar(chave).append(self.relogio())

    def limpar(self, chave: str) -> None:
        self._registros.pop(chave, None)
