"""Configuração lida de variáveis de ambiente (veja `.env.example`)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from radar_transparencia.rede import DOMINIOS_PADRAO

CHAVE_DE_DESENVOLVIMENTO = "troque-esta-chave-em-producao"


class ConfiguracaoInvalida(RuntimeError):
    pass


@dataclass(frozen=True)
class Config:
    database_url: str = "sqlite:///./radar.db"
    secret_key: str = CHAVE_DE_DESENVOLVIMENTO
    ambiente: str = "desenvolvimento"  # desenvolvimento | producao
    dominios_permitidos: tuple[str, ...] = DOMINIOS_PADRAO
    intervalo_agendamento_dias: int = 7
    intervalo_entre_requisicoes: float = 1.0
    url_base: str = "http://localhost:8000"
    smtp_host: str = ""
    smtp_porta: int = 587
    smtp_usuario: str = ""
    smtp_senha: str = ""
    smtp_remetente: str = ""
    fuso: str = "America/Sao_Paulo"
    # Identificação de quem instala (ex.: "Governo de Sergipe · Controladoria-Geral do Estado")
    # e o caminho de um logo (PNG, SVG ou WebP) para o cabeçalho. Vazios no projeto aberto.
    instituicao_nome: str = ""
    instituicao_logo: str = ""

    @property
    def producao(self) -> bool:
        return self.ambiente == "producao"

    @property
    def email_ativo(self) -> bool:
        return bool(self.smtp_host and self.smtp_remetente)


def _lista(valor: str) -> tuple[str, ...]:
    return tuple(p.strip() for p in valor.split(",") if p.strip())


def carregar_config(env: Mapping[str, str] | None = None) -> Config:
    env = os.environ if env is None else env
    padrao = Config()
    try:
        config = Config(
            database_url=env.get("DATABASE_URL", padrao.database_url),
            secret_key=env.get("SECRET_KEY", padrao.secret_key),
            ambiente=env.get("AMBIENTE", padrao.ambiente).strip().lower(),
            dominios_permitidos=_lista(env.get("DOMINIOS_PERMITIDOS", ""))
            or padrao.dominios_permitidos,
            intervalo_agendamento_dias=int(
                env.get("INTERVALO_AGENDAMENTO_DIAS", padrao.intervalo_agendamento_dias)
            ),
            intervalo_entre_requisicoes=max(
                1.0, float(env.get("INTERVALO_ENTRE_REQUISICOES", "1.0"))
            ),
            url_base=env.get("URL_BASE", padrao.url_base).rstrip("/"),
            smtp_host=env.get("SMTP_HOST", ""),
            smtp_porta=int(env.get("SMTP_PORTA", padrao.smtp_porta)),
            smtp_usuario=env.get("SMTP_USUARIO", ""),
            smtp_senha=env.get("SMTP_SENHA", ""),
            smtp_remetente=env.get("SMTP_REMETENTE", ""),
            fuso=env.get("FUSO", padrao.fuso),
            instituicao_nome=env.get("INSTITUICAO_NOME", "").strip(),
            instituicao_logo=env.get("INSTITUICAO_LOGO", "").strip(),
        )
    except ValueError as exc:
        raise ConfiguracaoInvalida(f"Variável de ambiente com valor inválido: {exc}") from exc

    # O ajuste do banco para o driver psycopg 3 evita exigir o psycopg2.
    url = config.database_url
    if url.startswith("postgres://"):
        url = "postgresql://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url.removeprefix("postgresql://")
    if url != config.database_url:
        config = Config(**{**config.__dict__, "database_url": url})

    if config.ambiente not in ("desenvolvimento", "producao"):
        raise ConfiguracaoInvalida("AMBIENTE deve ser 'desenvolvimento' ou 'producao'")
    if config.producao and (
        config.secret_key == CHAVE_DE_DESENVOLVIMENTO or len(config.secret_key) < 32
    ):
        raise ConfiguracaoInvalida(
            "Em produção, defina SECRET_KEY com pelo menos 32 caracteres aleatórios "
            "(ex.: python -c \"import secrets; print(secrets.token_urlsafe(48))\")."
        )
    if config.instituicao_logo:
        from pathlib import Path

        logo = Path(config.instituicao_logo)
        if logo.suffix.lower() not in (".png", ".svg", ".webp") or not logo.is_file():
            raise ConfiguracaoInvalida(
                "INSTITUICAO_LOGO deve apontar para um arquivo .png, .svg ou .webp existente"
            )
    if config.intervalo_agendamento_dias < 1:
        raise ConfiguracaoInvalida("INTERVALO_AGENDAMENTO_DIAS deve ser 1 ou mais")
    return config
