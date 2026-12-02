"""Rotas da plataforma. Toda busca por id passa pelo órgão de quem está logado."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, FastAPI, Form, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from markupsafe import Markup

from radar_transparencia.plano_web import Opcoes, aplicar_pendencias, plano_corpo
from radar_transparencia.plataforma import servicos
from radar_transparencia.plataforma.app import (
    Admin,
    Csrf,
    SessaoDB,
    UsuarioAtual,
    avisar,
    pagina,
    redirecionar,
)
from radar_transparencia.plataforma.apresentacao import ORDEM_EXIBICAO, SITUACOES, montar_visao
from radar_transparencia.plataforma.db import agora
from radar_transparencia.plataforma.graficos import barra_empilhada, linha_do_tempo, rosca
from radar_transparencia.plataforma.modelos import ADMIN, ERRO, MEMBRO, Unidade, Usuario
from radar_transparencia.plataforma.seguranca import (
    HASH_FICTICIO,
    hash_senha,
    problema_na_senha,
    senha_provisoria,
    token_csrf,
    verificar_senha,
)
from radar_transparencia.plataforma.worker import matriz_padrao
from radar_transparencia.rede import EnderecoNaoPermitido, validar_url
from radar_transparencia.relatorio_petp import AVISO_PETP, CLASSIFICACOES

rotas = APIRouter()
Campo = Annotated[str, Form()]
CampoOpcional = Annotated[str, Form()]


@lru_cache(maxsize=1)
def _matriz():
    return matriz_padrao()


def _404() -> HTTPException:
    return HTTPException(status_code=404)


def _destino_seguro(proximo: str | None) -> str:
    """Só aceita caminhos internos, para o login não virar redirecionamento aberto."""
    if not proximo or not proximo.startswith("/") or proximo.startswith("//"):
        return "/"
    if "\\" in proximo or urlsplit(proximo).netloc:
        return "/"
    return proximo


# --- entrar e sair -----------------------------------------------------------------


@rotas.get("/entrar")
def entrar_form(request: Request, proximo: str = "/"):
    if request.session.get("usuario_id"):
        return redirecionar(_destino_seguro(proximo))
    return pagina(request, "entrar.html", proximo=_destino_seguro(proximo), usuario=None)


@rotas.post("/entrar", dependencies=[Csrf])
def entrar(
    request: Request,
    sessao: SessaoDB,
    email: Campo,
    senha: Campo,
    proximo: Annotated[str, Form()] = "/",
):
    limite, limite_ip = request.app.state.limite_login, request.app.state.limite_ip
    ip = request.client.host if request.client else "?"
    chave = f"{ip}|{servicos.normalizar_email(email)}"
    if limite.bloqueado(chave) or limite_ip.bloqueado(ip):
        return pagina(
            request, "entrar.html", status_code=429, usuario=None, proximo=proximo,
            erro="Muitas tentativas. Espere alguns minutos e tente de novo.", email=email,
        )
    usuario = servicos.usuario_por_email(sessao, email)
    valido = verificar_senha(senha, usuario.senha_hash if usuario else HASH_FICTICIO)
    if not (usuario and valido and usuario.ativo):
        limite.registrar_falha(chave)
        limite_ip.registrar_falha(ip)
        return pagina(
            request, "entrar.html", status_code=400, usuario=None, proximo=proximo,
            erro="E-mail ou senha incorretos.", email=email,
        )
    limite.limpar(chave)
    request.session.clear()  # nova sessão a cada login
    request.session["usuario_id"] = usuario.id
    token_csrf(request.session)
    usuario.ultimo_acesso = agora()
    return redirecionar(_destino_seguro(proximo))


@rotas.post("/sair", dependencies=[Csrf])
def sair(request: Request):
    request.session.clear()
    return redirecionar("/entrar")


@rotas.get("/conta")
def conta_form(request: Request, usuario: UsuarioAtual):
    return pagina(request, "conta.html", usuario=usuario)


@rotas.post("/conta", dependencies=[Csrf])
def conta(
    request: Request,
    usuario: UsuarioAtual,
    nova: Campo,
    confirmacao: Campo,
    atual: Annotated[str, Form()] = "",
):
    erro = ""
    if not usuario.trocar_senha and not verificar_senha(atual, usuario.senha_hash):
        erro = "A senha atual está incorreta."
    elif nova != confirmacao:
        erro = "A confirmação não confere com a senha nova."
    else:
        erro = problema_na_senha(nova)
    if erro:
        return pagina(request, "conta.html", status_code=400, usuario=usuario, erro=erro)
    usuario.senha_hash = hash_senha(nova)
    usuario.trocar_senha = False
    avisar(request, "Senha alterada.")
    return redirecionar("/")


# --- painel e unidades ---------------------------------------------------------------


def _resumo_unidade(sessao, unidade: Unidade) -> dict:
    feitas = servicos.concluidas(sessao, unidade.id, limite=2)
    ultima = feitas[0] if feitas else None
    anterior = feitas[1] if len(feitas) > 1 else None
    novos = []
    if ultima and anterior and ultima.dados and anterior.dados:
        novos = servicos.comparar(anterior.dados, ultima.dados).novos
    variacao = None
    if ultima and anterior and None not in (ultima.total_apontamentos,
                                            anterior.total_apontamentos):
        variacao = ultima.total_apontamentos - anterior.total_apontamentos
    resumo = (ultima.dados or {}).get("resumo") or {} if ultima else {}
    essenciais = 0
    if ultima and ultima.dados:
        essenciais = sum(
            1 for c in ultima.dados.get("criterios") or []
            if c.get("classificacao") == "essencial" and c.get("situacao") in servicos.PROBLEMAS
        )
    return {
        "unidade": unidade,
        "ultima": ultima,
        "andamento": servicos.em_andamento(sessao, unidade.id),
        "novos": novos,
        "variacao": variacao,
        "pendencias": len(unidade.pendencias),
        "essenciais": essenciais,
        "barra": barra_empilhada(
            [("critico", resumo.get("sem_secao", 0)), ("pendente", resumo.get("pendente", 0)),
             ("conferir", resumo.get("conferir", 0)), ("ok", resumo.get("atende", 0)),
             ("fora", resumo.get("fora_da_matriz", 0))],
            f"{resumo.get('atende', 0)} sem apontamento, "
            f"{(ultima.total_apontamentos or 0) if ultima else 0} com apontamento",
        ) if resumo else "",
    }


def _resumos(sessao, usuario):
    unidades = servicos.unidades_do_orgao(sessao, usuario.orgao_id)
    return [_resumo_unidade(sessao, u) for u in unidades]


@rotas.get("/")
def painel(request: Request, sessao: SessaoDB, usuario: UsuarioAtual):
    resumos = _resumos(sessao, usuario)
    totais = {
        "unidades": len(resumos),
        "apontamentos": sum((r["ultima"].total_apontamentos or 0) for r in resumos if r["ultima"]),
        "essenciais": sum(r["essenciais"] for r in resumos),
        "novos": sum(len(r["novos"]) for r in resumos),
        "andamento": sum(1 for r in resumos if r["andamento"]),
    }
    # critérios com apontamento em mais unidades (na última verificação de cada uma)
    frequencia: dict[str, list] = {}
    for r in resumos:
        if r["ultima"] and r["ultima"].dados:
            for c in r["ultima"].dados.get("criterios") or []:
                if c.get("situacao") in servicos.PROBLEMAS:
                    frequencia.setdefault(c["numero"], [c.get("rotulo") or "", 0])[1] += 1
    frequentes = sorted(frequencia.items(), key=lambda x: (-x[1][1], x[0]))[:6]
    recentes = servicos.atividade_recente(sessao, usuario.orgao_id, limite=8)
    return pagina(request, "painel.html", usuario=usuario, resumos=resumos, totais=totais,
                  frequentes=frequentes, recentes=recentes, secao="painel")


@rotas.get("/unidades")
def unidades(request: Request, sessao: SessaoDB, usuario: UsuarioAtual):
    return pagina(request, "unidades.html", usuario=usuario, resumos=_resumos(sessao, usuario),
                  secao="unidades")


@rotas.get("/como-funciona")
def como_funciona(request: Request, usuario: UsuarioAtual):
    return pagina(request, "como_funciona.html", usuario=usuario, secao="ajuda",
                  situacoes=SITUACOES)


def _validar_unidade(request: Request, nome: str, sitio: str, portal: str, matriz: str):
    erros = {}
    dominios = request.app.state.config.dominios_permitidos
    resolver = request.app.state.resolver
    if not nome.strip():
        erros["nome"] = "Informe o nome da unidade."
    for campo, valor in (("sitio", sitio), ("portal", portal)):
        if campo == "portal" and not valor.strip():
            continue
        try:
            validar_url(valor, dominios, resolver)
        except EnderecoNaoPermitido as exc:
            mensagem = str(exc)
            erros[campo] = mensagem[:1].upper() + mensagem[1:] + "."
    if matriz not in ("1", "2"):
        erros["matriz"] = "Escolha a Matriz 1 ou 2."
    return erros


def _formulario(request, usuario, unidade, valores, erros, status_code=200):
    return pagina(request, "unidade_form.html", status_code=status_code, usuario=usuario,
                  unidade=unidade, valores=valores, erros=erros,
                  dominios=request.app.state.config.dominios_permitidos,
                  secao="nova" if unidade is None else "unidades")


@rotas.get("/unidades/nova")
def unidade_nova_form(request: Request, usuario: UsuarioAtual):
    return _formulario(request, usuario, None, {}, {})


@rotas.post("/unidades/nova", dependencies=[Csrf])
def unidade_nova(
    request: Request,
    sessao: SessaoDB,
    usuario: UsuarioAtual,
    nome: Campo,
    sitio: Campo,
    portal: Annotated[str, Form()] = "",
    matriz: Annotated[str, Form()] = "2",
    agendada: Annotated[str, Form()] = "",
    verificar_agora: Annotated[str, Form()] = "",
):
    valores = {"nome": nome, "sitio": sitio.strip(), "portal": portal.strip(),
               "matriz": matriz, "agendada": bool(agendada)}
    erros = _validar_unidade(request, nome, sitio, portal, matriz)
    if erros:
        return _formulario(request, usuario, None, valores, erros, 400)
    unidade = Unidade(orgao_id=usuario.orgao_id, nome=nome.strip(), sitio=sitio.strip(),
                      portal=portal.strip(), matriz=int(matriz), agendada=bool(agendada))
    sessao.add(unidade)
    sessao.flush()
    if verificar_agora:
        verificacao, _ = servicos.enfileirar(sessao, unidade, usuario)
        avisar(request, "Unidade cadastrada. A primeira verificação entrou na fila.")
        return redirecionar(f"/verificacoes/{verificacao.id}")
    avisar(request, "Unidade cadastrada.")
    return redirecionar(f"/unidades/{unidade.id}")


ABAS = (
    ("visao", "Visão geral", "painel", ""),
    ("apontamentos", "Apontamentos", "lista", "/apontamentos"),
    ("cartilha", "Mapa da cartilha", "mapa", "/cartilha"),
    ("historico", "Histórico", "historico", "/historico"),
    ("pendencias", "Pendências", "marcador", "/pendencias"),
)


def _contexto_unidade(sessao, usuario, unidade_id: int, verificacao_id: int | None, aba: str):
    unidade = servicos.unidade_do_orgao(sessao, usuario.orgao_id, unidade_id)
    if unidade is None:
        raise _404()
    feitas = servicos.concluidas(sessao, unidade.id)
    mais_recente = feitas[0] if feitas else None
    atual = mais_recente
    if verificacao_id is not None:
        atual = servicos.verificacao_do_orgao(sessao, usuario.orgao_id, verificacao_id)
        if atual is None or atual.unidade_id != unidade.id or not atual.resultado:
            raise _404()
    pendencias = servicos.pendencias_da_unidade(sessao, unidade.id)
    visao = None
    if atual and atual.dados:
        visao = montar_visao(atual.dados, _matriz(), servicos.pendencias_para_plano(pendencias))
    anterior = servicos.anterior_a(sessao, atual) if atual else None
    comparacao = None
    if anterior and atual and atual.dados:
        comparacao = servicos.comparar(anterior.dados, atual.dados)
    historica = bool(atual and mais_recente and atual.id != mais_recente.id)
    sufixo = f"?verificacao={atual.id}" if historica else ""
    abas = [
        {"chave": chave, "texto": texto, "icone": ic,
         "link": f"/unidades/{unidade.id}{caminho}{sufixo if chave != 'pendencias' else ''}"}
        for chave, texto, ic, caminho in ABAS
    ]
    return {
        "unidade": unidade,
        "atual": atual,
        "mais_recente": mais_recente,
        "historica": historica,
        "visao": visao,
        "anterior": anterior,
        "comparacao": comparacao,
        "andamento": servicos.em_andamento(sessao, unidade.id),
        "pendencias": pendencias,
        "abas": abas,
        "aba": aba,
        "secao": "unidades",
    }


@rotas.get("/unidades/{unidade_id}")
def unidade_visao(request: Request, sessao: SessaoDB, usuario: UsuarioAtual, unidade_id: int,
                  verificacao: int | None = None):
    ctx = _contexto_unidade(sessao, usuario, unidade_id, verificacao, "visao")
    grafico = None
    if ctx["visao"]:
        v = ctx["visao"]
        grafico = rosca(
            [(SITUACOES[s][0], v.contagem[s], SITUACOES[s][1]) for s in ORDEM_EXIBICAO],
            str(v.total_apontamentos), "apontamentos",
        )
    serie = list(reversed([x for x in servicos.concluidas(sessao, unidade_id, limite=12)
                           if x.total_apontamentos is not None]))
    linha = linha_do_tempo([(_data_curta(request, x.concluida_em), x.total_apontamentos,
                             f"/verificacoes/{x.id}") for x in serie])
    return pagina(request, "unidade_visao.html", usuario=usuario, rosca=grafico,
                  linha=linha, situacoes=SITUACOES, ordem=ORDEM_EXIBICAO, **ctx)


@rotas.get("/unidades/{unidade_id}/apontamentos")
def unidade_apontamentos(request: Request, sessao: SessaoDB, usuario: UsuarioAtual,
                         unidade_id: int, verificacao: int | None = None, ver: str = "",
                         criterio: str = ""):
    ctx = _contexto_unidade(sessao, usuario, unidade_id, verificacao, "apontamentos")
    itens = []
    if ctx["visao"]:
        v = ctx["visao"]
        filtros = {"novos": v.novos, "conhecidos": v.conhecidos,
                   "essenciais": [i for i in v.apontamentos if i.classificacao == "essencial"],
                   "todos": v.itens}
        itens = filtros.get(ver, v.apontamentos)
    selecionado = next((i for i in itens if i.numero == criterio), itens[0] if itens else None)
    return pagina(request, "unidade_apontamentos.html", usuario=usuario, itens=itens,
                  ver=ver or "abertos", selecionado=selecionado, **ctx)


@rotas.get("/unidades/{unidade_id}/cartilha")
def unidade_cartilha(request: Request, sessao: SessaoDB, usuario: UsuarioAtual,
                     unidade_id: int, verificacao: int | None = None):
    ctx = _contexto_unidade(sessao, usuario, unidade_id, verificacao, "cartilha")
    return pagina(request, "unidade_cartilha.html", usuario=usuario, situacoes=SITUACOES,
                  ordem=ORDEM_EXIBICAO, **ctx)


@rotas.get("/unidades/{unidade_id}/historico")
def unidade_historico(request: Request, sessao: SessaoDB, usuario: UsuarioAtual,
                      unidade_id: int, verificacao: int | None = None):
    ctx = _contexto_unidade(sessao, usuario, unidade_id, verificacao, "historico")
    historico = servicos.verificacoes_da_unidade(sessao, ctx["unidade"])
    serie = list(reversed([x for x in servicos.concluidas(sessao, unidade_id, limite=20)
                           if x.total_apontamentos is not None]))
    linha = linha_do_tempo([(_data_curta(request, x.concluida_em), x.total_apontamentos,
                             f"/verificacoes/{x.id}") for x in serie])
    return pagina(request, "unidade_historico.html", usuario=usuario, historico=historico,
                  linha=linha, **ctx)


def _data_curta(request: Request, valor) -> str:
    return request.app.state.templates.env.filters["datahora"](valor, "%d/%m")


@rotas.get("/unidades/{unidade_id}/editar")
def unidade_editar_form(request: Request, sessao: SessaoDB, usuario: UsuarioAtual,
                        unidade_id: int):
    unidade = servicos.unidade_do_orgao(sessao, usuario.orgao_id, unidade_id)
    if unidade is None:
        raise _404()
    valores = {"nome": unidade.nome, "sitio": unidade.sitio, "portal": unidade.portal,
               "matriz": str(unidade.matriz), "agendada": unidade.agendada}
    return _formulario(request, usuario, unidade, valores, {})


@rotas.post("/unidades/{unidade_id}/editar", dependencies=[Csrf])
def unidade_editar(
    request: Request,
    sessao: SessaoDB,
    usuario: UsuarioAtual,
    unidade_id: int,
    nome: Campo,
    sitio: Campo,
    portal: Annotated[str, Form()] = "",
    matriz: Annotated[str, Form()] = "2",
    agendada: Annotated[str, Form()] = "",
):
    unidade = servicos.unidade_do_orgao(sessao, usuario.orgao_id, unidade_id)
    if unidade is None:
        raise _404()
    valores = {"nome": nome, "sitio": sitio.strip(), "portal": portal.strip(),
               "matriz": matriz, "agendada": bool(agendada)}
    erros = _validar_unidade(request, nome, sitio, portal, matriz)
    if erros:
        return _formulario(request, usuario, unidade, valores, erros, 400)
    unidade.nome, unidade.sitio, unidade.portal = nome.strip(), sitio.strip(), portal.strip()
    unidade.matriz, unidade.agendada = int(matriz), bool(agendada)
    avisar(request, "Dados da unidade atualizados.")
    return redirecionar(f"/unidades/{unidade.id}")


@rotas.post("/unidades/{unidade_id}/excluir", dependencies=[Csrf])
def unidade_excluir(request: Request, sessao: SessaoDB, admin: Admin, unidade_id: int):
    unidade = servicos.unidade_do_orgao(sessao, admin.orgao_id, unidade_id)
    if unidade is None:
        raise _404()
    nome = unidade.nome
    sessao.delete(unidade)
    avisar(request, f"Unidade {nome} excluída, com o histórico e as pendências.")
    return redirecionar("/unidades")


@rotas.post("/unidades/{unidade_id}/verificar", dependencies=[Csrf])
def unidade_verificar(request: Request, sessao: SessaoDB, usuario: UsuarioAtual,
                      unidade_id: int):
    unidade = servicos.unidade_do_orgao(sessao, usuario.orgao_id, unidade_id)
    if unidade is None:
        raise _404()
    verificacao, criada = servicos.enfileirar(sessao, unidade, usuario)
    if not criada:
        avisar(request, "Já existe uma verificação em andamento para esta unidade.", "atencao")
    return redirecionar(f"/verificacoes/{verificacao.id}")


# --- verificações --------------------------------------------------------------------


def _verificacao(sessao, usuario, verificacao_id):
    verificacao = servicos.verificacao_do_orgao(sessao, usuario.orgao_id, verificacao_id)
    if verificacao is None:
        raise _404()
    return verificacao


@rotas.get("/verificacoes/{verificacao_id}")
def verificacao_detalhe(request: Request, sessao: SessaoDB, usuario: UsuarioAtual,
                        verificacao_id: int):
    verificacao = _verificacao(sessao, usuario, verificacao_id)
    unidade = verificacao.unidade
    if verificacao.em_andamento or verificacao.status == ERRO or not verificacao.dados:
        return pagina(request, "aguardando.html", usuario=usuario, verificacao=verificacao,
                      unidade=unidade, secao="unidades")
    recentes = servicos.concluidas(sessao, unidade.id, limite=1)
    if recentes and recentes[0].id == verificacao.id:
        return redirecionar(f"/unidades/{unidade.id}/apontamentos")
    return redirecionar(f"/unidades/{unidade.id}/apontamentos?verificacao={verificacao.id}")


@rotas.get("/verificacoes/{verificacao_id}/situacao")
def verificacao_situacao(sessao: SessaoDB, usuario: UsuarioAtual, verificacao_id: int):
    v = _verificacao(sessao, usuario, verificacao_id)
    return JSONResponse({"status": v.status, "paginas": v.paginas_visitadas,
                         "em_andamento": v.em_andamento})


@rotas.get("/verificacoes/{verificacao_id}/dados.json")
def verificacao_dados(sessao: SessaoDB, usuario: UsuarioAtual, verificacao_id: int):
    v = _verificacao(sessao, usuario, verificacao_id)
    if not v.resultado:
        raise _404()
    nome = f"plano-petp-{v.unidade_id}-{v.id}.json"
    return Response(
        json.dumps(v.dados, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )


@rotas.get("/verificacoes/{verificacao_id}/imprimir")
def verificacao_imprimir(request: Request, sessao: SessaoDB, usuario: UsuarioAtual,
                         verificacao_id: int):
    """Relatório completo, todos os critérios abertos, para imprimir ou salvar em PDF."""
    verificacao = _verificacao(sessao, usuario, verificacao_id)
    if not verificacao.dados:
        raise _404()
    unidade = verificacao.unidade
    pendencias = servicos.pendencias_para_plano(servicos.pendencias_da_unidade(sessao, unidade.id))
    dados = aplicar_pendencias(verificacao.dados, pendencias)
    opcoes = Opcoes(link_json=f"/verificacoes/{verificacao.id}/dados.json",
                    marcacoes_locais=False, com_capa=True)
    corpo = Markup(plano_corpo(dados, _matriz(), opcoes))  # plano_corpo já escapa tudo
    return pagina(request, "imprimir.html", usuario=None, corpo=corpo, unidade=unidade,
                  verificacao=verificacao, aviso_petp=AVISO_PETP)


@rotas.get("/verificacoes/{verificacao_id}/comparacao")
def verificacao_comparacao(request: Request, sessao: SessaoDB, usuario: UsuarioAtual,
                           verificacao_id: int):
    verificacao = _verificacao(sessao, usuario, verificacao_id)
    if not verificacao.dados:
        raise _404()
    ctx = _contexto_unidade(sessao, usuario, verificacao.unidade_id, verificacao.id, "historico")
    comparacao = servicos.comparar(ctx["anterior"].dados if ctx["anterior"] else None,
                                   verificacao.dados)
    ctx["comparacao"] = comparacao
    return pagina(request, "comparacao.html", usuario=usuario, classificacoes=CLASSIFICACOES,
                  situacoes=SITUACOES, **ctx)


# --- pendências ----------------------------------------------------------------------


@rotas.get("/unidades/{unidade_id}/pendencias")
def pendencias(request: Request, sessao: SessaoDB, usuario: UsuarioAtual, unidade_id: int,
               numero: str = ""):
    ctx = _contexto_unidade(sessao, usuario, unidade_id, None, "pendencias")
    situacoes = {}
    if ctx["visao"]:
        situacoes = {i.numero: i for i in ctx["visao"].itens}
    unidade = ctx["unidade"]
    criterios = [c for c in _matriz().criterios if not c.matriz or c.matriz == unidade.matriz]
    existentes = {p.numero: p for p in ctx["pendencias"]}
    return pagina(request, "unidade_pendencias.html", usuario=usuario, criterios=criterios,
                  itens_situacao=situacoes, numero=numero,
                  selecionada=existentes.get(numero), **ctx)


@rotas.post("/unidades/{unidade_id}/pendencias", dependencies=[Csrf])
def pendencia_salvar(
    request: Request,
    sessao: SessaoDB,
    usuario: UsuarioAtual,
    unidade_id: int,
    numero: Campo,
    justificativa: Campo,
    previsao: Annotated[str, Form()] = "",
    responsavel: Annotated[str, Form()] = "",
):
    unidade = servicos.unidade_do_orgao(sessao, usuario.orgao_id, unidade_id)
    if unidade is None:
        raise _404()
    numeros = {c.numero for c in _matriz().criterios}
    if numero not in numeros or not justificativa.strip():
        avisar(request, "Escolha um critério da cartilha e escreva a justificativa.", "erro")
        return redirecionar(f"/unidades/{unidade.id}/pendencias?numero={numero}")
    servicos.salvar_pendencia(sessao, unidade, usuario, numero, justificativa[:2000],
                              previsao[:100], responsavel[:200])
    avisar(request, f"Pendência do critério {numero} salva.")
    return redirecionar(f"/unidades/{unidade.id}/pendencias")


@rotas.post("/pendencias/{pendencia_id}/excluir", dependencies=[Csrf])
def pendencia_excluir(request: Request, sessao: SessaoDB, usuario: UsuarioAtual,
                      pendencia_id: int):
    pendencia = servicos.pendencia_do_orgao(sessao, usuario.orgao_id, pendencia_id)
    if pendencia is None:
        raise _404()
    unidade_id, numero = pendencia.unidade_id, pendencia.numero
    sessao.delete(pendencia)
    avisar(request, f"Pendência do critério {numero} removida.")
    return redirecionar(f"/unidades/{unidade_id}/pendencias")


# --- equipe --------------------------------------------------------------------------


@rotas.get("/equipe")
def equipe(request: Request, sessao: SessaoDB, admin: Admin):
    membros = sorted(admin.orgao.usuarios, key=lambda u: (not u.ativo, u.nome.lower()))
    return pagina(request, "equipe.html", usuario=admin, membros=membros,
                  provisoria=request.session.pop("senha_provisoria", None))


@rotas.post("/equipe", dependencies=[Csrf])
def equipe_convidar(
    request: Request,
    sessao: SessaoDB,
    admin: Admin,
    nome: Campo,
    email: Campo,
    papel: Annotated[str, Form()] = MEMBRO,
):
    email = servicos.normalizar_email(email)
    if not nome.strip() or "@" not in email:
        avisar(request, "Informe nome e e-mail válidos.", "erro")
        return redirecionar("/equipe")
    if servicos.usuario_por_email(sessao, email):
        avisar(request, "Já existe uma conta com esse e-mail.", "erro")
        return redirecionar("/equipe")
    senha = senha_provisoria()
    sessao.add(Usuario(orgao_id=admin.orgao_id, nome=nome.strip(), email=email,
                       senha_hash=hash_senha(senha), trocar_senha=True,
                       papel=ADMIN if papel == ADMIN else MEMBRO))
    request.session["senha_provisoria"] = {"email": email, "senha": senha}
    return redirecionar("/equipe")


@rotas.post("/equipe/{usuario_id}/ativo", dependencies=[Csrf])
def equipe_ativo(request: Request, sessao: SessaoDB, admin: Admin, usuario_id: int):
    membro = servicos.usuario_do_orgao(sessao, admin.orgao_id, usuario_id)
    if membro is None:
        raise _404()
    if membro.id == admin.id:
        avisar(request, "Você não pode desativar a própria conta.", "erro")
    else:
        membro.ativo = not membro.ativo
        avisar(request, f"{membro.nome} {'reativado' if membro.ativo else 'desativado'}.")
    return redirecionar("/equipe")


@rotas.post("/equipe/{usuario_id}/senha", dependencies=[Csrf])
def equipe_senha(request: Request, sessao: SessaoDB, admin: Admin, usuario_id: int):
    membro = servicos.usuario_do_orgao(sessao, admin.orgao_id, usuario_id)
    if membro is None:
        raise _404()
    senha = senha_provisoria()
    membro.senha_hash = hash_senha(senha)
    membro.trocar_senha = True
    request.session["senha_provisoria"] = {"email": membro.email, "senha": senha}
    return redirecionar("/equipe")


def registrar(app: FastAPI) -> None:
    app.include_router(rotas)
