"""Testes da plataforma web. Offline: SQLite temporário, DNS falso e a coleta de test_radar."""

from __future__ import annotations

import json
import os
import re
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text, update
from test_radar import PAGINAS_PETP, SITE, _matriz_teste, fetch_petp

from radar_transparencia.crawler import FalhaColeta, FalhaDeAcesso, Resposta, criar_fetcher
from radar_transparencia.plataforma import servicos, worker
from radar_transparencia.plataforma.app import criar_app
from radar_transparencia.plataforma.config import (
    Config,
    ConfiguracaoInvalida,
    carregar_config,
)
from radar_transparencia.plataforma.db import agora, migrar, sessao_de
from radar_transparencia.plataforma.modelos import FILA, RODANDO, Unidade, Verificacao
from radar_transparencia.plataforma.seguranca import (
    LimiteDeTentativas,
    hash_senha,
    verificar_senha,
)
from radar_transparencia.rede import EnderecoNaoPermitido, TransporteSeguro, validar_url

SENHA = "senha-de-teste-123"
IP_PUBLICO = "200.152.38.1"


def resolver_falso(host: str, porta: int) -> list[str]:
    internos = {"interno.se.gov.br": "10.0.0.5", "metadados.se.gov.br": "169.254.169.254"}
    return [internos.get(host, IP_PUBLICO)]


def _banco_limpo(tmp_path) -> str:
    """SQLite temporário, ou o PostgreSQL de TEST_DATABASE_URL zerado (usado no CI)."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        return f"sqlite:///{tmp_path / 'radar.db'}"
    url = carregar_config({"DATABASE_URL": url}).database_url
    engine = create_engine(url)
    with engine.begin() as conexao:
        conexao.execute(text("DROP SCHEMA public CASCADE"))
        conexao.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    return url


@pytest.fixture
def plataforma(tmp_path):
    url = _banco_limpo(tmp_path)
    migrar(url)  # testa também as migrações num banco vazio
    config = Config(database_url=url, secret_key="x" * 40)
    app = criar_app(config, resolver=resolver_falso)
    fabrica = app.state.fabrica
    yield_app = app
    with sessao_de(fabrica) as sessao:
        orgao_a, admin_a = servicos.criar_orgao_com_admin(
            sessao, "Órgão A", "Ana", "ana@a.gov.br", SENHA
        )
        orgao_b, admin_b = servicos.criar_orgao_com_admin(
            sessao, "Órgão B", "Bia", "bia@b.gov.br", SENHA
        )
    yield yield_app, fabrica, config
    app.state.engine.dispose()


def _csrf(cliente: TestClient, caminho: str = "/entrar") -> str:
    html = cliente.get(caminho).text
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def entrar(app, email: str, senha: str = SENHA) -> TestClient:
    cliente = TestClient(app, follow_redirects=False)
    token = _csrf(cliente)
    resposta = cliente.post("/entrar", data={"email": email, "senha": senha, "csrf": token})
    assert resposta.status_code == 303, resposta.text[:300]
    return cliente


def post(cliente: TestClient, caminho: str, dados: dict | None = None, origem: str = "/"):
    return cliente.post(caminho, data={**(dados or {}), "csrf": _csrf(cliente, origem)})


def cadastrar(cliente: TestClient, verificar: bool = True) -> int:
    dados = {"nome": "Unidade A", "sitio": SITE, "matriz": "2", "agendada": "1"}
    if verificar:
        dados["verificar_agora"] = "1"
    resposta = post(cliente, "/unidades/nova", dados, "/unidades/nova")
    assert resposta.status_code == 303, resposta.text[:500]
    return resposta


def rodar_worker(fabrica, config, fetch=fetch_petp):
    return worker.processar_uma(fabrica, config, lambda _: fetch, _matriz_teste())


# --- autenticação -------------------------------------------------------------------


def test_paginas_exigem_login(plataforma):
    app, _, _ = plataforma
    cliente = TestClient(app, follow_redirects=False)
    resposta = cliente.get("/unidades/nova")
    assert resposta.status_code == 303
    assert resposta.headers["location"] == "/entrar?proximo=/unidades/nova"
    assert cliente.get("/saude").json() == {"status": "ok"}


def test_login_com_senha_errada_e_limite_de_tentativas(plataforma):
    app, _, _ = plataforma
    cliente = TestClient(app, follow_redirects=False)
    for _ in range(5):
        token = _csrf(cliente)
        r = cliente.post("/entrar", data={"email": "ana@a.gov.br", "senha": "x", "csrf": token})
        assert r.status_code == 400 and "incorretos" in r.text
    token = _csrf(cliente)
    r = cliente.post("/entrar", data={"email": "ana@a.gov.br", "senha": SENHA, "csrf": token})
    assert r.status_code == 429  # bloqueado mesmo com a senha certa


def test_erros_de_um_usuario_nao_bloqueiam_outro_no_mesmo_ip(plataforma):
    """Escritório atrás de um NAT (ou todos atrás do proxy) sai pelo mesmo IP."""
    app, _, _ = plataforma
    cliente = TestClient(app, follow_redirects=False)
    for _ in range(6):
        token = _csrf(cliente)
        cliente.post("/entrar", data={"email": "ana@a.gov.br", "senha": "x", "csrf": token})
    token = _csrf(cliente)
    r = cliente.post("/entrar", data={"email": "bia@b.gov.br", "senha": SENHA, "csrf": token})
    assert r.status_code == 303


def test_formulario_sem_csrf_e_recusado(plataforma):
    app, _, _ = plataforma
    cliente = TestClient(app, follow_redirects=False)
    r = cliente.post("/entrar", data={"email": "ana@a.gov.br", "senha": SENHA})
    assert r.status_code == 403


def test_login_nao_redireciona_para_fora(plataforma):
    app, _, _ = plataforma
    cliente = TestClient(app, follow_redirects=False)
    token = _csrf(cliente)
    r = cliente.post("/entrar", data={"email": "ana@a.gov.br", "senha": SENHA, "csrf": token,
                                      "proximo": "//malicioso.com/x"})
    assert r.headers["location"] == "/"


def test_cabecalhos_de_seguranca_e_sem_script_embutido(plataforma):
    app, _, _ = plataforma
    cliente = entrar(app, "ana@a.gov.br")
    cadastrar(cliente)
    rodar_worker(app.state.fabrica, app.state.config)
    paginas = ("/", "/unidades", "/unidades/nova", "/unidades/1", "/unidades/1/apontamentos",
               "/unidades/1/cartilha", "/unidades/1/historico", "/unidades/1/pendencias",
               "/unidades/1/editar", "/verificacoes/1/imprimir", "/verificacoes/1/comparacao",
               "/equipe", "/conta", "/como-funciona")
    for caminho in paginas:
        r = cliente.get(caminho)
        assert r.status_code == 200, caminho
        assert "default-src 'none'" in r.headers["content-security-policy"]
        assert r.headers["x-frame-options"] == "DENY"
        assert re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", r.text) == [], caminho
        assert " style=" not in r.text, caminho


# --- unidades e proteção de rede ----------------------------------------------------


@pytest.mark.parametrize(
    "sitio, mensagem",
    [
        ("https://exemplo.com", "não está na lista permitida"),
        ("http://127.0.0.1/", "não um endereço IP"),
        ("https://interno.se.gov.br", "rede interna"),
        ("https://metadados.se.gov.br", "rede interna"),
        ("ftp://orgao.se.gov.br", "http://"),
    ],
)
def test_cadastro_recusa_endereco_nao_permitido(plataforma, sitio, mensagem):
    app, _, _ = plataforma
    cliente = entrar(app, "ana@a.gov.br")
    r = post(cliente, "/unidades/nova", {"nome": "X", "sitio": sitio, "matriz": "2"},
             "/unidades/nova")
    assert r.status_code == 400
    assert mensagem in r.text


def test_validar_url_e_transporte_seguro():
    assert validar_url("https://orgao.se.gov.br/x", resolver=resolver_falso)
    with pytest.raises(EnderecoNaoPermitido):
        validar_url("https://user:senha@orgao.se.gov.br", resolver=resolver_falso)
    with pytest.raises(EnderecoNaoPermitido):
        validar_url("https://gov.br.evil.com", resolver=resolver_falso)
    transporte = TransporteSeguro(resolver=resolver_falso)
    with pytest.raises(httpx.ConnectError, match="endereço não permitido"):
        transporte.handle_request(httpx.Request("GET", "https://metadados.se.gov.br/latest"))


def test_redirecionamento_para_rede_interna_e_barrado_na_coleta():
    pedidos = []

    def portal(request: httpx.Request) -> httpx.Response:
        pedidos.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "https://metadados.se.gov.br/latest"})

    transporte = TransporteSeguro(resolver=resolver_falso, interno=httpx.MockTransport(portal))
    fetch = criar_fetcher(intervalo=0, transport=transporte, dormir=lambda _: None)
    with pytest.raises(FalhaColeta, match="endereço não permitido"):
        fetch("https://orgao.se.gov.br/")
    assert not any("metadados" in p for p in pedidos)  # nem chegou a conectar


# --- verificação, relatório e comparação -------------------------------------------


def test_fluxo_completo_verificar_relatorio_e_comparar(plataforma):
    app, fabrica, config = plataforma
    cliente = entrar(app, "ana@a.gov.br")
    r = cadastrar(cliente)
    assert r.headers["location"] == "/verificacoes/1"
    aguardando = cliente.get("/verificacoes/1")
    assert "Na fila" in aguardando.text
    assert cliente.get("/verificacoes/1/situacao").json()["status"] == FILA

    feita = rodar_worker(fabrica, config)
    assert feita.status == "concluida" and feita.total_apontamentos > 0
    assert cliente.get("/verificacoes/1").headers["location"] == "/unidades/1/apontamentos"
    relatorio = cliente.get("/unidades/1/apontamentos")
    assert 'id="c-4-1"' in relatorio.text and 'data-item="c-7-1"' in relatorio.text
    corpo = relatorio.text
    assert corpo.index('data-item="c-4-1"') < corpo.index('data-item="c-7-1"')  # essencial antes
    assert "data-marcar" not in relatorio.text  # sem caixas "salvas no navegador"
    impresso = cliente.get("/verificacoes/1/imprimir").text
    assert 'id="c-4-1"' in impresso and 'id="c-7-1"' in impresso  # tudo aberto para imprimir
    dados = cliente.get("/verificacoes/1/dados.json")
    assert dados.headers["content-disposition"].startswith("attachment")
    assert dados.json()["criterios"]

    # o portal publica a seção de diárias: o critério 7.1 deve aparecer como resolvido
    paginas = dict(PAGINAS_PETP)
    paginas[f"{SITE}/transparencia/Diarias/Relacao"] = (
        '<i serigySchema="https://serigy.tce.se.gov.br/comum/diarias.html">'
        '<b serigyItem="nomeBeneficiario">Ana</b></i>'
    )

    def fetch_melhor(url):
        if url in paginas:
            return Resposta(url, paginas[url])
        raise FalhaDeAcesso("HTTP 404")

    post(cliente, "/unidades/1/verificar", origem="/unidades/1")
    rodar_worker(fabrica, config, fetch_melhor)
    comparacao = cliente.get("/verificacoes/2/comparacao")
    assert comparacao.status_code == 200
    resolvidos = comparacao.text.split('id="resolvidos"')[1].split("</section>")[0]
    assert "7.1" in resolvidos
    painel = cliente.get("/")
    assert "Unidade A" in painel.text and 'id="tabela-unidades"' in painel.text
    unidade = cliente.get("/unidades/1")
    assert 'class="linha-tempo"' in unidade.text and 'class="rosca"' in unidade.text
    # a verificação antiga continua acessível, marcada como histórica
    antiga = cliente.get("/verificacoes/1")
    assert antiga.headers["location"] == "/unidades/1/apontamentos?verificacao=1"
    assert "Ir para a mais recente" in cliente.get(antiga.headers["location"]).text


def test_nao_cria_duas_verificacoes_ao_mesmo_tempo(plataforma):
    app, _, _ = plataforma
    cliente = entrar(app, "ana@a.gov.br")
    cadastrar(cliente)
    r = post(cliente, "/unidades/1/verificar", origem="/unidades/1")
    assert r.headers["location"] == "/verificacoes/1"


def test_pendencia_registrada_aparece_no_relatorio(plataforma):
    app, fabrica, config = plataforma
    cliente = entrar(app, "ana@a.gov.br")
    cadastrar(cliente)
    rodar_worker(fabrica, config)
    r = post(cliente, "/unidades/1/pendencias",
             {"numero": "7.1", "justificativa": "Sistema novo <b>em implantação</b>",
              "previsao": "março de 2027"}, "/unidades/1/pendencias")
    assert r.status_code == 303
    relatorio = cliente.get("/unidades/1/apontamentos?criterio=7.1").text
    assert "Pendência conhecida" in relatorio
    assert "Sistema novo &lt;b&gt;em implantação&lt;/b&gt;" in relatorio
    pagina = cliente.get("/unidades/1/pendencias").text
    assert "março de 2027" in pagina and "Ana" in pagina  # quem atualizou


def test_falha_no_portal_vira_erro_sem_derrubar_o_worker(plataforma):
    app, fabrica, config = plataforma
    cliente = entrar(app, "ana@a.gov.br")
    cadastrar(cliente)

    def fora_do_ar(url):
        raise FalhaDeAcesso("não foi possível conectar ao portal")

    feita = rodar_worker(fabrica, config, fora_do_ar)
    assert feita.status == "erro" and "não abriu" in feita.erro
    assert "Tentar de novo" in cliente.get("/verificacoes/1").text


def test_unidade_excluida_durante_a_verificacao_nao_derruba_o_worker(plataforma):
    app, fabrica, config = plataforma
    cliente = entrar(app, "ana@a.gov.br")
    cadastrar(cliente)
    excluiu = []

    def fetch_que_exclui(url):
        if not excluiu:
            excluiu.append(True)
            post(cliente, "/unidades/1/excluir", origem="/unidades/1/editar")
        return fetch_petp(url)

    assert rodar_worker(fabrica, config, fetch_que_exclui) is None
    assert excluiu and cliente.get("/unidades/1").status_code == 404


def test_conteudo_hostil_do_portal_e_escapado_em_todas_as_telas(plataforma):
    """Textos do resultado vêm de portais de terceiros e não podem virar HTML."""
    app, fabrica, config = plataforma
    cliente = entrar(app, "ana@a.gov.br")
    cadastrar(cliente, verificar=False)
    hostil = '<img src=x onerror=alert(1)>'
    dados = {
        "nome": hostil, "sitio": SITE, "portal": SITE, "avaliado_em": "2026-12-02T10:00:00",
        "matriz": "PETP 2026", "matriz_numero": 2, "invoker": False,
        "resumo": {"pendente": 1},
        "criterios": [{
            "numero": "4.1", "rotulo": hostil, "classificacao": "essencial",
            "situacao": "pendente", "problemas": [f"`{hostil}` e {hostil}"],
            "alertas": [hostil],
            "faltando": [{"item": hostil, "descricao": hostil, "url": "javascript:alert(1)"}],
            "secoes": ["javascript:alert(1)", "https://ok.se.gov.br/x"],
            "fundamentacao": hostil, "pagina_cartilha": 1,
        }],
        "paginas": {"javascript:alert(1)": hostil},
    }
    with sessao_de(fabrica) as sessao:
        sessao.add(Verificacao(orgao_id=1, unidade_id=1, status="concluida",
                               concluida_em=agora(), total_apontamentos=1,
                               resultado=json.dumps(dados)))
    for caminho in ("/", "/unidades/1", "/unidades/1/apontamentos", "/unidades/1/cartilha",
                    "/unidades/1/historico", "/unidades/1/pendencias",
                    "/verificacoes/1/imprimir", "/verificacoes/1/comparacao"):
        html = cliente.get(caminho).text
        assert "<img src=x" not in html, caminho
        assert 'href="javascript:' not in html, caminho
    apontamentos = cliente.get("/unidades/1/apontamentos").text
    assert "<code>&lt;img src=x onerror=alert(1)&gt;</code>" in apontamentos


# --- isolamento entre órgãos -------------------------------------------------------


def test_usuario_de_outro_orgao_recebe_404_em_tudo(plataforma):
    app, fabrica, config = plataforma
    ana = entrar(app, "ana@a.gov.br")
    cadastrar(ana)
    rodar_worker(fabrica, config)
    post(ana, "/unidades/1/pendencias", {"numero": "7.1", "justificativa": "x"},
         "/unidades/1/pendencias")

    bia = entrar(app, "bia@b.gov.br")
    for caminho in ("/unidades/1", "/unidades/1/editar", "/unidades/1/pendencias",
                    "/unidades/1/apontamentos", "/unidades/1/cartilha", "/unidades/1/historico",
                    "/unidades/1/apontamentos?verificacao=1", "/verificacoes/1",
                    "/verificacoes/1/situacao", "/verificacoes/1/dados.json",
                    "/verificacoes/1/comparacao", "/verificacoes/1/imprimir"):
        assert bia.get(caminho).status_code == 404, caminho
    for caminho in ("/unidades/1/verificar", "/unidades/1/excluir", "/pendencias/1/excluir",
                    "/unidades/1/editar", "/equipe/1/ativo"):
        assert post(bia, caminho, {"nome": "x", "sitio": SITE}).status_code == 404, caminho
    assert "Unidade A" not in bia.get("/").text
    with sessao_de(fabrica) as sessao:
        assert sessao.get(Unidade, 1) is not None


# --- equipe ------------------------------------------------------------------------


def test_admin_convida_membro_que_troca_a_senha_no_primeiro_acesso(plataforma):
    app, _, _ = plataforma
    ana = entrar(app, "ana@a.gov.br")
    post(ana, "/equipe", {"nome": "Caio", "email": "Caio@A.gov.br", "papel": "membro"},
         "/equipe")
    pagina = ana.get("/equipe").text
    provisoria = re.search(r"<code>([^<]+)</code>", pagina).group(1)
    assert "caio@a.gov.br" in pagina

    caio = entrar(app, "caio@a.gov.br", provisoria)
    assert caio.get("/").headers["location"] == "/conta"
    r = post(caio, "/conta", {"nova": "nova-senha-456", "confirmacao": "nova-senha-456"},
             "/conta")
    assert r.status_code == 303
    assert caio.get("/").status_code == 200
    assert caio.get("/equipe").status_code == 403  # membro não gerencia a equipe
    assert post(caio, "/unidades/1/excluir").status_code in (403, 404)


# --- worker ------------------------------------------------------------------------


def test_reserva_atomica_recupera_travadas_e_agenda(plataforma):
    app, fabrica, config = plataforma
    cliente = entrar(app, "ana@a.gov.br")
    cadastrar(cliente)
    with sessao_de(fabrica) as sessao:
        assert worker.reservar(sessao) == 1
        assert worker.reservar(sessao) is None  # ninguém pega a mesma tarefa
        sessao.execute(update(Verificacao).values(pulso_em=agora() - timedelta(hours=1)))
        sessao.commit()
        assert worker.recuperar_travadas(sessao) == 1
        assert sessao.get(Verificacao, 1).status == FILA
        # já há uma na fila: o agendamento não cria outra
        assert worker.agendar(sessao, timedelta(days=7)) == 0
    rodar_worker(fabrica, config)
    with sessao_de(fabrica) as sessao:
        assert worker.agendar(sessao, timedelta(days=7)) == 0  # verificada agora há pouco
        sessao.execute(update(Verificacao).values(criada_em=agora() - timedelta(days=8)))
        sessao.commit()
        assert worker.agendar(sessao, timedelta(days=7)) == 1
        assert sessao.get(Verificacao, 2).origem == "agendada"
        assert sessao.get(Verificacao, 2).status != RODANDO


# --- configuração e senhas -----------------------------------------------------------


def test_producao_exige_chave_secreta_forte():
    with pytest.raises(ConfiguracaoInvalida, match="SECRET_KEY"):
        carregar_config({"AMBIENTE": "producao"})
    config = carregar_config({"AMBIENTE": "producao", "SECRET_KEY": "k" * 40,
                              "DATABASE_URL": "postgres://u:s@db/radar"})
    assert config.database_url == "postgresql+psycopg://u:s@db/radar"
    assert carregar_config({"INTERVALO_ENTRE_REQUISICOES": "0.1"}).intervalo_entre_requisicoes == 1


def test_senha_com_scrypt_e_limite_de_tentativas():
    guardado = hash_senha("uma senha qualquer")
    assert guardado.startswith("scrypt$") and "uma senha" not in guardado
    assert verificar_senha("uma senha qualquer", guardado)
    assert not verificar_senha("outra", guardado)
    assert not verificar_senha("x", "lixo")
    instante = [0.0]
    limite = LimiteDeTentativas(maximo=2, janela_segundos=60, relogio=lambda: instante[0])
    limite.registrar_falha("k")
    limite.registrar_falha("k")
    assert limite.bloqueado("k")
    instante[0] = 61
    assert not limite.bloqueado("k")
