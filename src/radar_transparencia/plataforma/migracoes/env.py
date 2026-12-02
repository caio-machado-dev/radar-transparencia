"""Ambiente do Alembic. A URL vem de DATABASE_URL (ou da configuração passada por `migrar`)."""

from __future__ import annotations

from alembic import context

from radar_transparencia.plataforma import modelos  # noqa: F401  (registra as tabelas)
from radar_transparencia.plataforma.config import carregar_config
from radar_transparencia.plataforma.db import Base, criar_engine

config = context.config
url = config.get_main_option("sqlalchemy.url") or carregar_config().database_url


def offline() -> None:
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True,
                      render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def online() -> None:
    engine = criar_engine(url)
    with engine.connect() as conexao:
        # render_as_batch permite ALTER TABLE no SQLite
        context.configure(connection=conexao, target_metadata=Base.metadata,
                          render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    offline()
else:
    online()
