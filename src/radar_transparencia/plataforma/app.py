"""Aplicação FastAPI: fábrica, middlewares de segurança, modelos de página e dependências."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

import radar_transparencia
from radar_transparencia.marca import NOME_PRODUTO
from radar_transparencia.petp import (
    ATENDE,
    CONFERIR,
    FORA_DA_MATRIZ,
    PENDENTE,
    SEM_SECAO,
)
from radar_transparencia.plataforma.config import Config, carregar_config
from radar_transparencia.plataforma.db import criar_engine, criar_fabrica, sessao_de
from radar_transparencia.plataforma.modelos import CONCLUIDA, ERRO, FILA, RODANDO, Usuario
from radar_transparencia.plataforma.seguranca import LimiteDeTentativas, csrf_valido, token_csrf
from radar_transparencia.rede import _resolver_dns

AQUI = Path(__file__).parent
PACOTE = Path(radar_transparencia.__file__).parent
CSP = (
    "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; font-src 'self'; "
    "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)
RECURSOS_DO_PACOTE = {"estilo.css": "text/css", "app.js": "text/javascript",
                      "favicon.svg": "image/svg+xml"}

SITUACOES_CRITERIO = {
    SEM_SECAO: ("sem-secao", "Seção não abriu"),
    PENDENTE: ("pendente", "Pendente"),
    CONFERIR: ("conferir", "Conferir"),
    ATENDE: ("atende", "Sem apontamento"),
    FORA_DA_MATRIZ: ("fora", "Não se aplica"),
    None: ("fora", "Não avaliado"),
}
STATUS_VERIFICACAO = {
    FILA: ("fila", "Na fila"),
    RODANDO: ("rodando", "Verificando"),
    CONCLUIDA: ("concluida", "Concluída"),
    ERRO: ("erro", "Não concluída"),
}


class NaoAutenticado(Exception):
    pass


class PrecisaTrocarSenha(Exception):
    pass


# --- dependências ------------------------------------------------------------------


def sessao_db(request: Request) -> Iterator[Session]:
    with sessao_de(request.app.state.fabrica) as sessao:
        yield sessao


SessaoDB = Annotated[Session, Depends(sessao_db)]


def usuario_atual(request: Request, sessao: SessaoDB) -> Usuario:
    uid = request.session.get("usuario_id")
    usuario = sessao.get(Usuario, uid) if uid else None
    if usuario is None or not usuario.ativo:
        request.session.pop("usuario_id", None)
        raise NaoAutenticado()
    if usuario.trocar_senha and request.url.path not in ("/conta", "/sair"):
        raise PrecisaTrocarSenha()
    return usuario


UsuarioAtual = Annotated[Usuario, Depends(usuario_atual)]


def exigir_admin(usuario: UsuarioAtual) -> Usuario:
    if not usuario.admin:
        raise HTTPException(status_code=403, detail="Só administradores do órgão.")
    return usuario


Admin = Annotated[Usuario, Depends(exigir_admin)]


async def exigir_csrf(request: Request) -> None:
    formulario = await request.form()
    if not csrf_valido(request.session, formulario.get("csrf")):
        raise HTTPException(
            status_code=403,
            detail="O formulário expirou. Volte, recarregue a página e tente de novo.",
        )


Csrf = Depends(exigir_csrf)


def avisar(request: Request, texto: str, tipo: str = "ok") -> None:
    request.session.setdefault("avisos", []).append({"texto": texto, "tipo": tipo})


def redirecionar(destino: str) -> RedirectResponse:
    return RedirectResponse(destino, status_code=303)


# --- modelos de página -------------------------------------------------------------


def _com_codigo(texto: str | None) -> Markup:
    """Escapa o texto e só então troca `trechos entre crases` por <code>."""
    seguro = str(escape(texto or ""))
    return Markup(re.sub(r"`([^`]+)`", r"<code>\1</code>", seguro))


def _criar_templates(config: Config) -> Jinja2Templates:
    templates = Jinja2Templates(directory=str(AQUI / "templates"))
    fuso = ZoneInfo(config.fuso)

    def local(valor: datetime | None) -> datetime | None:
        if valor is None:
            return None
        return valor.replace(tzinfo=ZoneInfo("UTC")).astimezone(fuso)

    def datahora(valor: datetime | None, formato: str = "%d/%m/%Y às %H:%M") -> str:
        convertido = local(valor)
        return convertido.strftime(formato) if convertido else "sem data"

    def duracao(inicio: datetime | None, fim: datetime | None) -> str:
        if not inicio or not fim:
            return ""
        segundos = int((fim - inicio).total_seconds())
        return f"{segundos // 60} min {segundos % 60:02d} s" if segundos >= 60 else f"{segundos} s"

    def plural(n: int, singular: str, plural_: str) -> str:
        return f"{n} {singular if n == 1 else plural_}"

    ambiente = templates.env
    ambiente.filters.update(datahora=datahora, duracao=duracao)
    ambiente.globals.update(
        nome_produto=NOME_PRODUTO,
        plural=plural,
        situacao_criterio=lambda s: SITUACOES_CRITERIO.get(s, SITUACOES_CRITERIO[None]),
        status_verificacao=lambda s: STATUS_VERIFICACAO.get(s, ("fila", s)),
        csrf=lambda request: token_csrf(request.session),
        quote=quote,
        instituicao=config.instituicao_nome,
        tem_logo=bool(config.instituicao_logo),
    )
    ambiente.filters["codigo"] = _com_codigo
    return templates


def pagina(request: Request, modelo: str, status_code: int = 200, **contexto) -> HTMLResponse:
    avisos = request.session.pop("avisos", [])
    return request.app.state.templates.TemplateResponse(
        request, modelo, {"avisos": avisos, **contexto}, status_code=status_code
    )


# --- fábrica -----------------------------------------------------------------------


def criar_app(config: Config | None = None, resolver=_resolver_dns) -> FastAPI:
    config = config or carregar_config()
    app = FastAPI(
        title=NOME_PRODUTO,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    engine = criar_engine(config.database_url)
    app.state.config = config
    app.state.engine = engine
    app.state.fabrica = criar_fabrica(engine)
    app.state.templates = _criar_templates(config)
    app.state.resolver = resolver
    # por e-mail e IP: 5 erros em 15 min. Só por IP, bem mais folgado: um escritório inteiro
    # (ou todos os usuários atrás do mesmo proxy) pode sair pelo mesmo IP.
    app.state.limite_login = LimiteDeTentativas(maximo=5)
    app.state.limite_ip = LimiteDeTentativas(maximo=50)

    @app.middleware("http")
    async def cabecalhos_de_seguranca(request: Request, chamar_proximo):
        resposta: Response = await chamar_proximo(request)
        resposta.headers.setdefault("Content-Security-Policy", CSP)
        resposta.headers["X-Content-Type-Options"] = "nosniff"
        resposta.headers["X-Frame-Options"] = "DENY"
        resposta.headers["Referrer-Policy"] = "same-origin"
        resposta.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if config.producao:
            resposta.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.url.path not in ("/saude",) and not request.url.path.startswith(
            ("/static/", "/recursos/")
        ):
            resposta.headers.setdefault("Cache-Control", "no-store")
        return resposta

    app.add_middleware(
        SessionMiddleware,
        secret_key=config.secret_key,
        session_cookie="radar_sessao",
        max_age=8 * 60 * 60,
        same_site="lax",
        https_only=config.producao,
    )
    app.mount("/static", StaticFiles(directory=str(AQUI / "static")), name="static")

    @app.get("/recursos/{nome}", include_in_schema=False)
    def recurso(nome: str):
        if nome not in RECURSOS_DO_PACOTE:
            raise HTTPException(status_code=404)
        return FileResponse(PACOTE / nome, media_type=RECURSOS_DO_PACOTE[nome])

    @app.get("/marca/logo", include_in_schema=False)
    def logo_instituicao():
        if not config.instituicao_logo:
            raise HTTPException(status_code=404)
        tipos = {".png": "image/png", ".svg": "image/svg+xml", ".webp": "image/webp"}
        caminho = Path(config.instituicao_logo)
        return FileResponse(caminho, media_type=tipos[caminho.suffix.lower()])

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(PACOTE / "favicon.svg", media_type="image/svg+xml")

    @app.get("/saude", include_in_schema=False)
    def saude(sessao: SessaoDB):
        sessao.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.exception_handler(NaoAutenticado)
    async def _nao_autenticado(request: Request, _exc):
        destino = request.url.path
        if request.url.query:
            destino += "?" + request.url.query
        return redirecionar(f"/entrar?proximo={quote(destino)}")

    @app.exception_handler(PrecisaTrocarSenha)
    async def _trocar_senha(request: Request, _exc):
        avisar(request, "Defina uma senha nova para continuar.", "atencao")
        return redirecionar("/conta")

    @app.exception_handler(StarletteHTTPException)
    async def _erro_http(request: Request, exc: StarletteHTTPException):
        mensagens = {404: "Página não encontrada.", 403: "Acesso não permitido."}
        detalhe = exc.detail if isinstance(exc.detail, str) and exc.status_code != 404 else ""
        return pagina(
            request,
            "erro.html",
            status_code=exc.status_code,
            codigo=exc.status_code,
            titulo=mensagens.get(exc.status_code, "Algo deu errado."),
            detalhe=detalhe,
            usuario=None,
        )

    from radar_transparencia.plataforma.rotas import registrar

    registrar(app)
    return app
