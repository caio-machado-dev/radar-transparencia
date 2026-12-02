"""Regras da plataforma, separadas das rotas para poder testar e reaproveitar no worker.

Isolamento entre órgãos: toda busca por id recebe o `orgao_id` de quem está logado e filtra
por ele. Um id de outro órgão devolve None, e a rota responde 404.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from radar_transparencia.pendencias import Pendencia as PendenciaPlano
from radar_transparencia.petp import ATENDE, CONFERIR, FORA_DA_MATRIZ, PENDENTE, SEM_SECAO
from radar_transparencia.plataforma.modelos import (
    ADMIN,
    CONCLUIDA,
    ERRO,
    FILA,
    RODANDO,
    Orgao,
    Pendencia,
    Unidade,
    Usuario,
    Verificacao,
)
from radar_transparencia.plataforma.seguranca import hash_senha

PROBLEMAS = (SEM_SECAO, PENDENTE, CONFERIR)


# --- órgãos e usuários ------------------------------------------------------------


def normalizar_email(email: str) -> str:
    return email.strip().lower()


def criar_orgao_com_admin(sessao: Session, orgao: str, nome: str, email: str, senha: str):
    novo = Orgao(nome=orgao.strip())
    sessao.add(novo)
    sessao.flush()
    admin = Usuario(
        orgao_id=novo.id,
        nome=nome.strip(),
        email=normalizar_email(email),
        senha_hash=hash_senha(senha),
        papel=ADMIN,
    )
    sessao.add(admin)
    sessao.flush()
    return novo, admin


def usuario_por_email(sessao: Session, email: str) -> Usuario | None:
    return sessao.scalar(select(Usuario).where(Usuario.email == normalizar_email(email)))


def usuario_do_orgao(sessao: Session, orgao_id: int, usuario_id: int) -> Usuario | None:
    return sessao.scalar(
        select(Usuario).where(Usuario.id == usuario_id, Usuario.orgao_id == orgao_id)
    )


# --- unidades ----------------------------------------------------------------------


def unidades_do_orgao(sessao: Session, orgao_id: int) -> list[Unidade]:
    return list(
        sessao.scalars(
            select(Unidade).where(Unidade.orgao_id == orgao_id).order_by(Unidade.nome)
        )
    )


def unidade_do_orgao(sessao: Session, orgao_id: int, unidade_id: int) -> Unidade | None:
    return sessao.scalar(
        select(Unidade).where(Unidade.id == unidade_id, Unidade.orgao_id == orgao_id)
    )


# --- verificações ------------------------------------------------------------------


def verificacao_do_orgao(sessao: Session, orgao_id: int, verificacao_id: int):
    return sessao.scalar(
        select(Verificacao).where(
            Verificacao.id == verificacao_id, Verificacao.orgao_id == orgao_id
        )
    )


def verificacoes_da_unidade(sessao: Session, unidade: Unidade, limite: int = 50):
    return list(
        sessao.scalars(
            select(Verificacao)
            .where(Verificacao.unidade_id == unidade.id)
            .order_by(Verificacao.criada_em.desc(), Verificacao.id.desc())
            .limit(limite)
        )
    )


def atividade_recente(sessao: Session, orgao_id: int, limite: int = 8) -> list[Verificacao]:
    return list(
        sessao.scalars(
            select(Verificacao)
            .where(Verificacao.orgao_id == orgao_id)
            .order_by(Verificacao.criada_em.desc(), Verificacao.id.desc())
            .limit(limite)
        )
    )


def em_andamento(sessao: Session, unidade_id: int) -> Verificacao | None:
    return sessao.scalar(
        select(Verificacao).where(
            Verificacao.unidade_id == unidade_id, Verificacao.status.in_((FILA, RODANDO))
        )
    )


def enfileirar(
    sessao: Session, unidade: Unidade, usuario: Usuario | None = None, origem: str = "manual"
) -> tuple[Verificacao, bool]:
    """Cria uma verificação na fila. Se já houver uma na fila ou rodando, devolve essa."""
    atual = em_andamento(sessao, unidade.id)
    if atual:
        return atual, False
    nova = Verificacao(
        orgao_id=unidade.orgao_id,
        unidade_id=unidade.id,
        status=FILA,
        origem=origem,
        solicitada_por_id=usuario.id if usuario else None,
    )
    sessao.add(nova)
    sessao.flush()
    return nova, True


def concluidas(sessao: Session, unidade_id: int, limite: int = 30) -> list[Verificacao]:
    """Verificações com resultado, da mais recente para a mais antiga."""
    return list(
        sessao.scalars(
            select(Verificacao)
            .where(
                Verificacao.unidade_id == unidade_id,
                Verificacao.status.in_((CONCLUIDA, ERRO)),
                Verificacao.resultado.is_not(None),
            )
            .order_by(Verificacao.concluida_em.desc(), Verificacao.id.desc())
            .limit(limite)
        )
    )


def anterior_a(sessao: Session, verificacao: Verificacao) -> Verificacao | None:
    """A verificação concluída imediatamente antes desta, para comparar."""
    return sessao.scalar(
        select(Verificacao)
        .where(
            Verificacao.unidade_id == verificacao.unidade_id,
            Verificacao.status == CONCLUIDA,
            Verificacao.resultado.is_not(None),
            Verificacao.id < verificacao.id,
        )
        .order_by(Verificacao.id.desc())
        .limit(1)
    )


def contar_apontamentos(dados: dict | None) -> int | None:
    if not dados or dados.get("erro"):
        return None
    return sum(1 for c in dados.get("criterios") or [] if c.get("situacao") in PROBLEMAS)


# --- comparação entre verificações -------------------------------------------------


@dataclass
class Mudanca:
    numero: str
    rotulo: str
    classificacao: str
    antes: str | None
    depois: str | None


@dataclass
class Comparacao:
    novos: list[Mudanca] = field(default_factory=list)  # passou a ter apontamento
    resolvidos: list[Mudanca] = field(default_factory=list)  # deixou de ter
    persistentes: list[Mudanca] = field(default_factory=list)  # continua com apontamento
    mudaram: list[Mudanca] = field(default_factory=list)  # continua, mas mudou de situação

    @property
    def tem_mudanca(self) -> bool:
        return bool(self.novos or self.resolvidos or self.mudaram)


def _chave_numero(numero: str) -> tuple:
    try:
        return tuple(int(p) for p in numero.split("."))
    except ValueError:
        return (999,)


def comparar(antes: dict | None, depois: dict) -> Comparacao:
    """Compara critério a critério (pelo número da cartilha)."""
    anteriores = {c["numero"]: c for c in (antes or {}).get("criterios") or []}
    resultado = Comparacao()
    for c in sorted(depois.get("criterios") or [], key=lambda c: _chave_numero(c["numero"])):
        velho = anteriores.get(c["numero"])
        sit_antes = velho.get("situacao") if velho else None
        sit_depois = c.get("situacao")
        mudanca = Mudanca(
            c["numero"], c.get("rotulo") or "", c.get("classificacao") or "", sit_antes, sit_depois
        )
        problema_antes = sit_antes in PROBLEMAS
        problema_depois = sit_depois in PROBLEMAS
        if problema_depois and not problema_antes:
            resultado.novos.append(mudanca)
        elif problema_antes and not problema_depois and sit_depois in (ATENDE, FORA_DA_MATRIZ):
            resultado.resolvidos.append(mudanca)
        elif problema_antes and problema_depois:
            resultado.persistentes.append(mudanca)
            if sit_antes != sit_depois:
                resultado.mudaram.append(mudanca)
    return resultado


# --- pendências --------------------------------------------------------------------


def pendencias_da_unidade(sessao: Session, unidade_id: int) -> list[Pendencia]:
    itens = sessao.scalars(select(Pendencia).where(Pendencia.unidade_id == unidade_id))
    return sorted(itens, key=lambda p: _chave_numero(p.numero))


def pendencia_do_orgao(sessao: Session, orgao_id: int, pendencia_id: int) -> Pendencia | None:
    return sessao.scalar(
        select(Pendencia).where(Pendencia.id == pendencia_id, Pendencia.orgao_id == orgao_id)
    )


def pendencias_para_plano(pendencias: list[Pendencia]) -> dict[str, PendenciaPlano]:
    return {
        p.numero: PendenciaPlano(
            numero=p.numero,
            justificativa=p.justificativa,
            previsao=p.previsao,
            responsavel=p.responsavel,
        )
        for p in pendencias
    }


def salvar_pendencia(
    sessao: Session,
    unidade: Unidade,
    usuario: Usuario,
    numero: str,
    justificativa: str,
    previsao: str = "",
    responsavel: str = "",
) -> Pendencia:
    """Cria ou atualiza a pendência do critério `numero` na unidade."""
    numero = numero.strip()
    existente = sessao.scalar(
        select(Pendencia).where(Pendencia.unidade_id == unidade.id, Pendencia.numero == numero)
    )
    pendencia = existente or Pendencia(
        orgao_id=unidade.orgao_id, unidade_id=unidade.id, numero=numero
    )
    pendencia.justificativa = justificativa.strip()
    pendencia.previsao = previsao.strip()
    pendencia.responsavel = responsavel.strip()
    pendencia.atualizada_por_id = usuario.id
    if not existente:
        sessao.add(pendencia)
    sessao.flush()
    return pendencia
