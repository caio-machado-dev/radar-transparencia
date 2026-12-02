"""Proteção contra SSRF para coletas disparadas por usuários de um servidor.

Na plataforma, quem digita a URL é um usuário, e quem acessa é o servidor. Sem limite, um
endereço como http://169.254.169.254/ (metadados da nuvem) ou http://localhost:5432/ faria o
servidor acessar a própria rede interna. Por isso cada requisição, inclusive redirecionamentos
e o robots.txt, passa por `validar_url`:

- só http e https;
- o domínio precisa terminar com um dos sufixos permitidos (ex.: .gov.br);
- todos os IPs do domínio precisam ser públicos.

A CLI, rodando na máquina de quem a usa, não aplica essa verificação.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit

import httpx

DOMINIOS_PADRAO = (".gov.br", ".leg.br", ".jus.br", ".mp.br", ".def.br", ".tc.br")

Resolver = Callable[[str, int], list[str]]


class EnderecoNaoPermitido(ValueError):
    """A URL aponta para fora dos domínios permitidos ou para uma rede interna."""


def _resolver_dns(host: str, porta: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, porta, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise EnderecoNaoPermitido(f"o domínio {host} não foi encontrado") from exc
    return [info[4][0] for info in infos]


def dominio_permitido(host: str, dominios: Iterable[str]) -> bool:
    host = host.lower().rstrip(".")
    for sufixo in dominios:
        sufixo = sufixo.lower().strip()
        if not sufixo:
            continue
        nome = sufixo.lstrip(".")
        if host == nome or host.endswith("." + nome):
            return True
    return False


def validar_url(
    url: str, dominios: Iterable[str] = DOMINIOS_PADRAO, resolver: Resolver = _resolver_dns
) -> str:
    """Devolve a URL se ela puder ser acessada; senão, levanta `EnderecoNaoPermitido`."""
    try:
        partes = urlsplit(url.strip())
        porta = partes.port
    except ValueError as exc:
        raise EnderecoNaoPermitido("endereço inválido") from exc
    if partes.scheme not in ("http", "https"):
        raise EnderecoNaoPermitido("use um endereço que comece com http:// ou https://")
    host = partes.hostname or ""
    if not host:
        raise EnderecoNaoPermitido("endereço sem domínio")
    if partes.username or partes.password:
        raise EnderecoNaoPermitido("endereço com usuário e senha não é aceito")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise EnderecoNaoPermitido("use o domínio do portal, não um endereço IP")
    dominios = tuple(dominios)
    if not dominio_permitido(host, dominios):
        lista = ", ".join(dominios)
        raise EnderecoNaoPermitido(f"o domínio {host} não está na lista permitida ({lista})")
    porta = porta or (443 if partes.scheme == "https" else 80)
    enderecos = resolver(host, porta)
    if not enderecos:
        raise EnderecoNaoPermitido(f"o domínio {host} não tem endereço")
    for endereco in enderecos:
        ip = ipaddress.ip_address(endereco.split("%")[0])
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast:
            raise EnderecoNaoPermitido(f"o domínio {host} aponta para uma rede interna")
    return url


class TransporteSeguro(httpx.BaseTransport):
    """Transport do httpx que valida cada requisição antes de abrir a conexão.

    Como todo pedido do cliente passa por aqui (página, redirecionamento e robots.txt),
    um redirecionamento para a rede interna também é barrado. `interno` é o transporte que
    de fato conecta (padrão: httpx.HTTPTransport); nos testes, um httpx.MockTransport.
    """

    def __init__(
        self,
        dominios: Iterable[str] = DOMINIOS_PADRAO,
        resolver: Resolver = _resolver_dns,
        interno: httpx.BaseTransport | None = None,
    ) -> None:
        self.dominios = tuple(dominios)
        self.resolver = resolver
        self.interno = interno or httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        try:
            validar_url(str(request.url), self.dominios, self.resolver)
        except EnderecoNaoPermitido as exc:
            raise httpx.ConnectError(f"endereço não permitido: {exc}", request=request) from exc
        return self.interno.handle_request(request)

    def close(self) -> None:
        self.interno.close()
