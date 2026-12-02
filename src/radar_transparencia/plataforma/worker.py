"""Worker: executa as verificações da fila e agenda as semanais.

Roda em processo separado do web (`radar-transparencia worker`), porque uma verificação leva
minutos e não pode morrer junto com uma requisição. A fila é a própria tabela `verificacoes`:

- reserva atômica com `UPDATE ... WHERE status='fila'`, que funciona em SQLite e PostgreSQL
  e permite mais de um worker sem pegar a mesma tarefa;
- pulso (`pulso_em`) atualizado durante a coleta; tarefa "rodando" sem pulso há muito tempo
  (worker reiniciado no meio) volta para a fila.
"""

from __future__ import annotations

import json
import logging
import signal
import smtplib
import time
from collections.abc import Callable
from datetime import timedelta
from email.message import EmailMessage
from importlib.resources import files

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from radar_transparencia.crawler import Fetcher, criar_fetcher
from radar_transparencia.petp import Matriz, avaliar_petp, carregar_matriz
from radar_transparencia.plataforma import servicos
from radar_transparencia.plataforma.config import Config
from radar_transparencia.plataforma.db import agora, sessao_de
from radar_transparencia.plataforma.modelos import (
    CONCLUIDA,
    ERRO,
    FILA,
    RODANDO,
    Unidade,
    Usuario,
    Verificacao,
)
from radar_transparencia.rede import TransporteSeguro
from radar_transparencia.relatorio_petp import para_json_petp

log = logging.getLogger("radar.worker")

MATRIZ_PADRAO = "petp-se-2026"
PULSO_A_CADA = timedelta(seconds=30)
TRAVADA_APOS = timedelta(minutes=15)

CriarFetch = Callable[[Config], Fetcher]


def matriz_padrao() -> Matriz:
    return carregar_matriz(files("radar_transparencia") / "criterios" / f"{MATRIZ_PADRAO}.yaml")


def fetch_seguro(config: Config) -> Fetcher:
    """Fetcher do crawler com a proteção de rede (só domínios permitidos e IPs públicos)."""
    # Seções com tabelas grandes (folha, diárias) podem demorar: o tempo limite é maior.
    return criar_fetcher(
        timeout=60.0,
        intervalo=config.intervalo_entre_requisicoes,
        transport=TransporteSeguro(config.dominios_permitidos),
    )


# --- fila --------------------------------------------------------------------------


def reservar(sessao: Session) -> int | None:
    """Pega a tarefa mais antiga da fila. Devolve o id, ou None se a fila estiver vazia."""
    candidatas = sessao.scalars(
        select(Verificacao.id)
        .where(Verificacao.status == FILA)
        .order_by(Verificacao.criada_em, Verificacao.id)
        .limit(5)
    ).all()
    for vid in candidatas:
        instante = agora()
        resultado = sessao.execute(
            update(Verificacao)
            .where(Verificacao.id == vid, Verificacao.status == FILA)
            .values(status=RODANDO, iniciada_em=instante, pulso_em=instante)
        )
        sessao.commit()
        if resultado.rowcount == 1:
            return vid
    return None


def recuperar_travadas(sessao: Session, limite: timedelta = TRAVADA_APOS) -> int:
    """Devolve à fila as tarefas que estão "rodando" sem dar sinal de vida."""
    resultado = sessao.execute(
        update(Verificacao)
        .where(Verificacao.status == RODANDO, Verificacao.pulso_em < agora() - limite)
        .values(status=FILA, iniciada_em=None, pulso_em=None)
    )
    sessao.commit()
    return resultado.rowcount or 0


def agendar(sessao: Session, intervalo: timedelta) -> int:
    """Põe na fila as unidades agendadas cuja última verificação passou do intervalo."""
    criadas = 0
    limite = agora() - intervalo
    for unidade in sessao.scalars(select(Unidade).where(Unidade.agendada.is_(True))):
        if servicos.em_andamento(sessao, unidade.id):
            continue
        ultima = sessao.scalar(
            select(func.max(Verificacao.criada_em)).where(Verificacao.unidade_id == unidade.id)
        )
        if ultima is None or ultima < limite:
            servicos.enfileirar(sessao, unidade, origem="agendada")
            criadas += 1
    sessao.commit()
    return criadas


# --- execução ----------------------------------------------------------------------


def executar(
    fabrica: sessionmaker[Session],
    verificacao_id: int,
    fetch: Fetcher,
    matriz: Matriz,
    config: Config | None = None,
) -> Verificacao | None:
    with sessao_de(fabrica) as sessao:
        verificacao = sessao.get(Verificacao, verificacao_id)
        if verificacao is None:  # a unidade foi excluída depois da reserva
            return None
        unidade = verificacao.unidade
        nome, sitio, portal, numero_matriz = (
            unidade.nome, unidade.sitio, unidade.portal, unidade.matriz
        )

    ultimo_pulso = [agora()]
    visitadas = [0]

    def com_pulso(url: str):
        visitadas[0] += 1
        if agora() - ultimo_pulso[0] >= PULSO_A_CADA:
            ultimo_pulso[0] = agora()
            with sessao_de(fabrica) as s:
                s.execute(
                    update(Verificacao)
                    .where(Verificacao.id == verificacao_id)
                    .values(pulso_em=ultimo_pulso[0], paginas_visitadas=visitadas[0])
                )
        return fetch(url)

    try:
        avaliacao = avaliar_petp(
            nome, sitio, matriz, com_pulso, portal=portal, numero_matriz=numero_matriz
        )
        dados = json.loads(para_json_petp(avaliacao))
        erro = avaliacao.erro
    except Exception as exc:  # o worker não pode cair por causa de um portal
        log.exception("Falha na verificação %s", verificacao_id)
        dados, erro = None, f"erro inesperado na verificação: {type(exc).__name__}"

    with sessao_de(fabrica) as sessao:
        verificacao = sessao.get(Verificacao, verificacao_id)
        if verificacao is None:  # a unidade foi excluída durante a coleta
            log.info("Verificação %s descartada: a unidade foi excluída", verificacao_id)
            return None
        verificacao.status = ERRO if erro else CONCLUIDA
        verificacao.erro = erro or ""
        verificacao.resultado = json.dumps(dados, ensure_ascii=False) if dados else None
        verificacao.total_apontamentos = servicos.contar_apontamentos(dados)
        verificacao.paginas_visitadas = len((dados or {}).get("paginas") or {})
        verificacao.matriz_nome = matriz.nome
        verificacao.concluida_em = agora()
        verificacao.pulso_em = verificacao.concluida_em
        sessao.flush()
        if config and verificacao.status == CONCLUIDA and verificacao.origem == "agendada":
            avisar_novidades(sessao, verificacao, config)
        sessao.expunge(verificacao)
    return verificacao


def avisar_novidades(sessao: Session, verificacao: Verificacao, config: Config) -> None:
    """Na verificação agendada, avisa a equipe por e-mail se surgir apontamento novo."""
    if not config.email_ativo:
        return
    anterior = servicos.anterior_a(sessao, verificacao)
    if anterior is None:
        return
    comparacao = servicos.comparar(anterior.dados, verificacao.dados)
    if not comparacao.novos:
        return
    destinatarios = [
        u.email
        for u in sessao.scalars(
            select(Usuario).where(
                Usuario.orgao_id == verificacao.orgao_id, Usuario.ativo.is_(True)
            )
        )
    ]
    if not destinatarios:
        return
    unidade = verificacao.unidade
    linhas = [f"- {m.numero} {m.rotulo}" for m in comparacao.novos]
    mensagem = EmailMessage()
    mensagem["Subject"] = f"[Radar] {len(comparacao.novos)} apontamento(s) novo(s): {unidade.nome}"
    mensagem["From"] = config.smtp_remetente
    mensagem["To"] = config.smtp_remetente
    mensagem["Bcc"] = ", ".join(destinatarios)
    mensagem.set_content(
        f"A verificação semanal de {unidade.nome} encontrou apontamentos novos:\n\n"
        + "\n".join(linhas)
        + f"\n\nVeja o relatório: {config.url_base}/verificacoes/{verificacao.id}\n"
    )
    try:
        with smtplib.SMTP(config.smtp_host, config.smtp_porta, timeout=30) as smtp:
            smtp.starttls()
            if config.smtp_usuario:
                smtp.login(config.smtp_usuario, config.smtp_senha)
            smtp.send_message(mensagem)
    except (OSError, smtplib.SMTPException):
        log.exception("Não foi possível enviar o aviso por e-mail")


def processar_uma(
    fabrica: sessionmaker[Session],
    config: Config,
    criar_fetch: CriarFetch = fetch_seguro,
    matriz: Matriz | None = None,
) -> Verificacao | None:
    """Executa a próxima tarefa da fila, se houver."""
    with sessao_de(fabrica) as sessao:
        vid = reservar(sessao)
    if vid is None:
        return None
    log.info("Iniciando verificação %s", vid)
    return executar(fabrica, vid, criar_fetch(config), matriz or matriz_padrao(), config)


def rodar(
    fabrica: sessionmaker[Session],
    config: Config,
    espera: float = 5.0,
    agendar_a_cada: timedelta = timedelta(minutes=10),
) -> None:
    """Laço principal. Encerra com SIGTERM ou SIGINT depois da tarefa em curso."""
    parar = [False]

    def encerrar(*_):
        log.info("Encerrando depois da tarefa atual...")
        parar[0] = True

    signal.signal(signal.SIGTERM, encerrar)
    signal.signal(signal.SIGINT, encerrar)
    matriz = matriz_padrao()
    intervalo = timedelta(days=config.intervalo_agendamento_dias)
    proximo_agendamento = agora()
    log.info("Worker iniciado")
    while not parar[0]:
        try:
            with sessao_de(fabrica) as sessao:
                if n := recuperar_travadas(sessao):
                    log.warning("%s verificação(ões) travada(s) voltaram para a fila", n)
                if agora() >= proximo_agendamento:
                    if n := agendar(sessao, intervalo):
                        log.info("%s verificação(ões) agendada(s)", n)
                    proximo_agendamento = agora() + agendar_a_cada
            if processar_uma(fabrica, config, matriz=matriz) is None:
                time.sleep(espera)
        except Exception:  # banco fora do ar por instantes etc.: registra e segue
            log.exception("Erro no laço do worker; nova tentativa em %s s", espera * 6)
            time.sleep(espera * 6)
