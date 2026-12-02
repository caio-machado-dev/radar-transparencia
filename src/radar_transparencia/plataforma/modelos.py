"""Tabelas da plataforma. Todo dado pertence a um órgão (multi-tenant)."""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from radar_transparencia.plataforma.db import Base, agora

# Situações de uma verificação
FILA = "fila"
RODANDO = "rodando"
CONCLUIDA = "concluida"
ERRO = "erro"

ADMIN = "admin"
MEMBRO = "membro"


class Orgao(Base):
    __tablename__ = "orgaos"

    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(200))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)

    usuarios: Mapped[list[Usuario]] = relationship(back_populates="orgao")
    unidades: Mapped[list[Unidade]] = relationship(back_populates="orgao")


class Usuario(Base):
    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(primary_key=True)
    orgao_id: Mapped[int] = mapped_column(ForeignKey("orgaos.id", ondelete="CASCADE"), index=True)
    nome: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    senha_hash: Mapped[str] = mapped_column(String(300))
    papel: Mapped[str] = mapped_column(String(20), default=MEMBRO)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    trocar_senha: Mapped[bool] = mapped_column(Boolean, default=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    ultimo_acesso: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    orgao: Mapped[Orgao] = relationship(back_populates="usuarios")

    @property
    def admin(self) -> bool:
        return self.papel == ADMIN


class Unidade(Base):
    """Unidade gestora cujo portal é verificado (ex.: a própria CGE)."""

    __tablename__ = "unidades"

    id: Mapped[int] = mapped_column(primary_key=True)
    orgao_id: Mapped[int] = mapped_column(ForeignKey("orgaos.id", ondelete="CASCADE"), index=True)
    nome: Mapped[str] = mapped_column(String(200))
    sitio: Mapped[str] = mapped_column(String(500))
    portal: Mapped[str] = mapped_column(String(500), default="")
    matriz: Mapped[int] = mapped_column(Integer, default=2)
    agendada: Mapped[bool] = mapped_column(Boolean, default=True)
    criada_em: Mapped[datetime] = mapped_column(DateTime, default=agora)

    orgao: Mapped[Orgao] = relationship(back_populates="unidades")
    verificacoes: Mapped[list[Verificacao]] = relationship(
        back_populates="unidade", cascade="all, delete-orphan", passive_deletes=True
    )
    pendencias: Mapped[list[Pendencia]] = relationship(
        back_populates="unidade", cascade="all, delete-orphan", passive_deletes=True
    )


class Verificacao(Base):
    """Uma execução da verificação do PETP. O web cria; o worker executa."""

    __tablename__ = "verificacoes"

    id: Mapped[int] = mapped_column(primary_key=True)
    orgao_id: Mapped[int] = mapped_column(ForeignKey("orgaos.id", ondelete="CASCADE"), index=True)
    unidade_id: Mapped[int] = mapped_column(
        ForeignKey("unidades.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), default=FILA, index=True)
    origem: Mapped[str] = mapped_column(String(20), default="manual")  # manual | agendada
    solicitada_por_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    criada_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)
    iniciada_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    concluida_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    pulso_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    paginas_visitadas: Mapped[int] = mapped_column(Integer, default=0)
    total_apontamentos: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resultado: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON do plano
    erro: Mapped[str] = mapped_column(Text, default="")
    matriz_nome: Mapped[str] = mapped_column(String(200), default="")

    unidade: Mapped[Unidade] = relationship(back_populates="verificacoes")
    solicitada_por: Mapped[Usuario | None] = relationship()

    @property
    def dados(self) -> dict | None:
        return json.loads(self.resultado) if self.resultado else None

    @property
    def em_andamento(self) -> bool:
        return self.status in (FILA, RODANDO)


class Pendencia(Base):
    """Critério que a unidade já sabe que não atende, com justificativa e previsão."""

    __tablename__ = "pendencias"
    __table_args__ = (UniqueConstraint("unidade_id", "numero", name="uq_pendencia_numero"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    orgao_id: Mapped[int] = mapped_column(ForeignKey("orgaos.id", ondelete="CASCADE"), index=True)
    unidade_id: Mapped[int] = mapped_column(
        ForeignKey("unidades.id", ondelete="CASCADE"), index=True
    )
    numero: Mapped[str] = mapped_column(String(10))
    justificativa: Mapped[str] = mapped_column(Text, default="")
    previsao: Mapped[str] = mapped_column(String(100), default="")
    responsavel: Mapped[str] = mapped_column(String(200), default="")
    atualizada_em: Mapped[datetime] = mapped_column(DateTime, default=agora, onupdate=agora)
    atualizada_por_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )

    unidade: Mapped[Unidade] = relationship(back_populates="pendencias")
    atualizada_por: Mapped[Usuario | None] = relationship()
