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
from radar_transparencia.plataforma.db import agora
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


# --- painel --------------------------------------------------------------------------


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
    return {
        "unidade": unidade,
        "ultima": ultima,
        "andamento": servicos.em_andamento(sessao, unidade.id),
        "novos": novos,
        "variacao": variacao,
        "pendencias": len(unidade.pendencias),
    }


@rotas.get("/")
def painel(request: Request, sessao: SessaoDB, usuario: UsuarioAtual):
    unidades = servicos.unidades_do_orgao(sessao, usuario.orgao_id)
    resumos = [_resumo_unidade(sessao, u) for u in unidades]
    totais = {
        "unidades": len(resumos),
        "apontamentos": sum((r["ultima"].total_apontamentos or 0) for r in resumos if r["ultima"]),
        "novos": sum(len(r["novos"]) for r in resumos),
        "andamento": sum(1 for r in resumos if r["andamento"]),
    }
    return pagina(request, "painel.html", usuario=usuario, resumos=resumos, totais=totais)


# --- unidades ------------------------------------------------------------------------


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


@rotas.get("/unidades/nova")
def unidade_nova_form(request: Request, usuario: UsuarioAtual):
    return pagina(request, "unidade_form.html", usuario=usuario, unidade=None, valores={},
                  erros={}, dominios=request.app.state.config.dominios_permitidos)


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
        return pagina(request, "unidade_form.html", status_code=400, usuario=usuario,
                      unidade=None, valores=valores, erros=erros,
                      dominios=request.app.state.config.dominios_permitidos)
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


def _pontos_do_grafico(verificacoes) -> dict | None:
    """Coordenadas da linha do tempo de apontamentos (SVG), da mais antiga à mais recente."""
    serie = [v for v in reversed(verificacoes) if v.total_apontamentos is not None]
    if len(serie) < 2:
        return None
    largura, altura, margem = 600, 160, 24
    maximo = max(max(v.total_apontamentos for v in serie), 1)
    passo = (largura - 2 * margem) / (len(serie) - 1)
    pontos = []
    for i, v in enumerate(serie):
        x = margem + i * passo
        y = altura - margem - (v.total_apontamentos / maximo) * (altura - 2 * margem)
        pontos.append({"x": round(x, 1), "y": round(y, 1), "v": v})
    return {
        "largura": largura,
        "altura": altura,
        "linha": " ".join(f"{p['x']},{p['y']}" for p in pontos),
        "pontos": pontos,
        "maximo": maximo,
        "base": altura - margem,
    }


@rotas.get("/unidades/{unidade_id}")
def unidade_detalhe(request: Request, sessao: SessaoDB, usuario: UsuarioAtual, unidade_id: int):
    unidade = servicos.unidade_do_orgao(sessao, usuario.orgao_id, unidade_id) or None
    if unidade is None:
        raise _404()
    historico = servicos.verificacoes_da_unidade(sessao, unidade)
    feitas = servicos.concluidas(sessao, unidade.id)
    ultima = feitas[0] if feitas else None
    comparacao = None
    if len(feitas) > 1 and feitas[0].dados and feitas[1].dados:
        comparacao = servicos.comparar(feitas[1].dados, feitas[0].dados)
    return pagina(
        request, "unidade.html", usuario=usuario, unidade=unidade, historico=historico,
        ultima=ultima, comparacao=comparacao, grafico=_pontos_do_grafico(feitas),
        andamento=servicos.em_andamento(sessao, unidade.id),
        pendencias=servicos.pendencias_da_unidade(sessao, unidade.id),
    )


@rotas.get("/unidades/{unidade_id}/editar")
def unidade_editar_form(request: Request, sessao: SessaoDB, usuario: UsuarioAtual,
                        unidade_id: int):
    unidade = servicos.unidade_do_orgao(sessao, usuario.orgao_id, unidade_id)
    if unidade is None:
        raise _404()
    valores = {"nome": unidade.nome, "sitio": unidade.sitio, "portal": unidade.portal,
               "matriz": str(unidade.matriz), "agendada": unidade.agendada}
    return pagina(request, "unidade_form.html", usuario=usuario, unidade=unidade,
                  valores=valores, erros={},
                  dominios=request.app.state.config.dominios_permitidos)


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
        return pagina(request, "unidade_form.html", status_code=400, usuario=usuario,
                      unidade=unidade, valores=valores, erros=erros,
                      dominios=request.app.state.config.dominios_permitidos)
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
    return redirecionar("/")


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
                      unidade=unidade)
    pendencias = servicos.pendencias_para_plano(
        servicos.pendencias_da_unidade(sessao, unidade.id)
    )
    dados = aplicar_pendencias(verificacao.dados, pendencias)
    opcoes = Opcoes(
        link_json=f"/verificacoes/{verificacao.id}/dados.json",
        marcacoes_locais=False,
        link_pendencias=f"/unidades/{unidade.id}/pendencias",
        com_capa=False,
    )
    # plano_corpo escapa todo texto vindo do portal; por isso pode ir como Markup.
    corpo = Markup(plano_corpo(dados, _matriz(), opcoes))
    anterior = servicos.anterior_a(sessao, verificacao)
    comparacao = servicos.comparar(anterior.dados, verificacao.dados) if anterior else None
    mais_recente = servicos.concluidas(sessao, unidade.id, limite=1)
    return pagina(
        request, "verificacao.html", usuario=usuario, verificacao=verificacao, unidade=unidade,
        dados=dados, corpo=corpo, anterior=anterior, comparacao=comparacao,
        aviso_petp=AVISO_PETP,
        desatualizada=bool(mais_recente and mais_recente[0].id != verificacao.id),
        contagem=dados.get("resumo") or {},
    )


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


@rotas.get("/verificacoes/{verificacao_id}/comparacao")
def verificacao_comparacao(request: Request, sessao: SessaoDB, usuario: UsuarioAtual,
                           verificacao_id: int):
    verificacao = _verificacao(sessao, usuario, verificacao_id)
    if not verificacao.dados:
        raise _404()
    anterior = servicos.anterior_a(sessao, verificacao)
    comparacao = servicos.comparar(anterior.dados if anterior else None, verificacao.dados)
    return pagina(request, "comparacao.html", usuario=usuario, verificacao=verificacao,
                  anterior=anterior, comparacao=comparacao, unidade=verificacao.unidade,
                  classificacoes=CLASSIFICACOES)


# --- pendências ----------------------------------------------------------------------


@rotas.get("/unidades/{unidade_id}/pendencias")
def pendencias(request: Request, sessao: SessaoDB, usuario: UsuarioAtual, unidade_id: int,
               numero: str = ""):
    unidade = servicos.unidade_do_orgao(sessao, usuario.orgao_id, unidade_id)
    if unidade is None:
        raise _404()
    itens = servicos.pendencias_da_unidade(sessao, unidade.id)
    feitas = servicos.concluidas(sessao, unidade.id, limite=1)
    situacoes = {}
    if feitas and feitas[0].dados:
        situacoes = {c["numero"]: c.get("situacao") for c in feitas[0].dados["criterios"]}
    criterios = [c for c in _matriz().criterios if not c.matriz or c.matriz == unidade.matriz]
    existentes = {p.numero: p for p in itens}
    return pagina(request, "pendencias.html", usuario=usuario, unidade=unidade, itens=itens,
                  criterios=criterios, situacoes=situacoes, numero=numero,
                  selecionada=existentes.get(numero), erro="")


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
