"""Banco de dados: SQLite por padrão, PostgreSQL em produção (via DATABASE_URL)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

MIGRACOES = Path(__file__).parent / "migracoes"


class Base(DeclarativeBase):
    pass


def agora() -> datetime:
    """Instante atual em UTC, sem fuso (o banco guarda tudo em UTC)."""
    return datetime.now(UTC).replace(tzinfo=None)


def criar_engine(url: str) -> Engine:
    opcoes: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        opcoes["connect_args"] = {"check_same_thread": False, "timeout": 30}
    engine = create_engine(url, **opcoes)
    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _pragmas(conexao, _):
            cursor = conexao.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")  # web e worker ao mesmo tempo
            cursor.close()

    return engine


def criar_fabrica(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def sessao_de(fabrica: sessionmaker[Session]) -> Iterator[Session]:
    sessao = fabrica()
    try:
        yield sessao
        sessao.commit()
    except Exception:
        sessao.rollback()
        raise
    finally:
        sessao.close()


def migrar(url: str) -> None:
    """Aplica as migrações do Alembic até a versão mais recente."""
    from alembic import command
    from alembic.config import Config as AlembicConfig

    config = AlembicConfig()
    config.set_main_option("script_location", str(MIGRACOES))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "head")
