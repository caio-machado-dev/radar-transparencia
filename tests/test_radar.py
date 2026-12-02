import json
import re
from pathlib import Path

import httpx
import pytest

from radar_transparencia import robots
from radar_transparencia.checker import avaliar_orgao, verificar_criterio
from radar_transparencia.cli import caminho_criterios, main
from radar_transparencia.crawler import (
    BloqueadoPorRobots,
    FalhaDeAcesso,
    Resposta,
    coletar,
    criar_fetcher,
    parse_pagina,
)
from radar_transparencia.models import Alvo, Criterio, carregar_alvos, carregar_criterios
from radar_transparencia.painel import gerar_painel
from radar_transparencia.report import para_csv, para_json, para_markdown
from radar_transparencia.text import contem, normalizar

FIXTURES = Path(__file__).parent / "fixtures" / "portal"
BASE = "https://exemplo.gov.br"

PAGINAS = {
    f"{BASE}/": (FIXTURES / "home.html").read_text(encoding="utf-8"),
    f"{BASE}/transparencia": (FIXTURES / "transparencia.html").read_text(encoding="utf-8"),
    f"{BASE}/institucional": "<html><body><h2>Estrutura organizacional</h2></body></html>",
}


def fake_fetch(url: str) -> Resposta:
    if url in PAGINAS:
        return Resposta(url, PAGINAS[url])
    raise FalhaDeAcesso("HTTP 404")


def crit(id_: str, *keywords: str, weight: float = 1) -> Criterio:
    return Criterio(id=id_, title=id_, legal_basis="", category="", keywords=keywords,
                    weight=weight)


def test_normalizar_remove_acentos_e_espacos():
    assert normalizar("  Licitações   e  CONTRATOS ") == "licitacoes e contratos"


def test_contem_respeita_palavra_inteira():
    assert contem("servico de informacao ao cidadao (sic)", "sic")
    assert not contem("musica classica", "sic")


def test_parse_ignora_script_e_links_irrelevantes():
    pagina = parse_pagina(f"{BASE}/", PAGINAS[f"{BASE}/"])
    assert "var x" not in pagina.texto
    urls = [link.url for link in pagina.links]
    assert f"{BASE}/transparencia" in urls
    assert not any(u.startswith("mailto:") for u in urls)


def test_coletar_segue_links_internos_de_transparencia():
    paginas = coletar(f"{BASE}/", fake_fetch).paginas
    visitadas = [p.url for p in paginas]
    assert f"{BASE}/transparencia" in visitadas
    assert f"{BASE}/institucional" in visitadas
    assert f"{BASE}/noticias" not in visitadas  # não é link de transparência
    assert not any("outro-site" in u for u in visitadas)  # outro domínio
    # /ouvidoria dá 404 e não derruba a coleta
    assert f"{BASE}/ouvidoria" not in visitadas


def test_verificar_prefere_evidencia_em_link():
    paginas = coletar(f"{BASE}/", fake_fetch).paginas
    r = verificar_criterio(crit("lic", "licitacoes"), paginas)
    assert r.status == "atendido"
    assert r.evidencia_url == f"{BASE}/transparencia/licitacoes"


def test_avaliacao_completa_e_nota():
    criterios = [
        crit("lic", "licitacoes", weight=3),
        crit("org", "estrutura organizacional", weight=1),
        crit("lgpd", "encarregado de dados", weight=1),
    ]
    alvo = Alvo(id="ex", name="Prefeitura Exemplo", url=f"{BASE}/")
    resultado = avaliar_orgao(alvo, criterios, fake_fetch)
    status = {r.criterio_id: r.status for r in resultado.resultados}
    assert status == {"lic": "atendido", "org": "atendido", "lgpd": "nao_encontrado"}
    assert resultado.nota(criterios) == 80.0


def test_portal_fora_do_ar_registra_erro():
    alvo = Alvo(id="x", name="Fora do ar", url="https://fora.gov.br/")
    resultado = avaliar_orgao(alvo, [crit("a", "a")], fake_fetch)
    assert resultado.erro
    assert resultado.nota([crit("a", "a")]) is None
    assert resultado.situacao == "erro"


def test_relatorios_geram_todos_os_formatos():
    criterios = [crit("lic", "licitacoes")]
    res = avaliar_orgao(Alvo(id="ex", name="Exemplo", url=f"{BASE}/"), criterios, fake_fetch)
    assert '"nota": 100.0' in para_json([res], criterios)
    assert "Exemplo,100.0,lic" in para_csv([res], criterios)
    assert "Nota indicativa: 100.0 de 100" in para_markdown([res], criterios)


def test_criterios_nacionais_sao_validos():
    criterios = carregar_criterios(caminho_criterios("nacional"))
    assert len(criterios) >= 20
    for c in criterios:
        assert c.keywords and c.legal_basis and c.weight > 0


def test_criterios_duplicados_sao_rejeitados(tmp_path):
    arquivo = tmp_path / "dup.yaml"
    arquivo.write_text(
        "criterios:\n"
        "  - {id: a, title: A, keywords: [x]}\n"
        "  - {id: a, title: B, keywords: [y]}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        carregar_criterios(arquivo)


def test_cli_lista_criterios(capsys):
    assert main(["criterios"]) == 0
    assert "lic-01" in capsys.readouterr().out


# --- robots.txt, coleta real (com transporte falso) e honestidade do resultado ---

HTML = {"content-type": "text/html; charset=utf-8"}


def portal_falso(rotas, robots_txt="", status_robots=200, pedidos=None):
    """Fetcher de verdade, com um servidor HTTP simulado em memória."""

    def responder(request):
        if pedidos is not None:
            pedidos.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(status_robots, text=robots_txt)
        resposta = rotas.get(str(request.url))
        return resposta or httpx.Response(404)

    esperas = []
    fetch = criar_fetcher(transport=httpx.MockTransport(responder), dormir=esperas.append)
    return fetch, esperas


@pytest.mark.parametrize(
    ("texto", "caminho", "permitido"),
    [
        ("", "/qualquer", True),
        ("User-agent: *\nDisallow: /", "/", False),
        ("User-agent: *\nDisallow:", "/", True),
        ("User-agent: *\nDisallow: /priv", "/privado", False),
        ("User-agent: *\nDisallow: /*.pdf$", "/a/doc.pdf", False),
        ("User-agent: *\nDisallow: /*.pdf$", "/a/doc.pdf?x=1", True),
        ("User-agent: *\nDisallow: /a\nAllow: /a/ok", "/a/ok", True),
        ("User-agent: *\nDisallow: /\nUser-agent: radartransparencia\nDisallow: /x", "/y", True),
        ("User-agent: outro\nUser-agent: *\nDisallow: /z", "/z", False),
    ],
)
def test_regras_do_robots(texto, caminho, permitido):
    regras = robots.interpretar(texto, "RadarTransparencia")
    assert regras.permite(f"{BASE}{caminho}") is permitido


def test_fetcher_nao_visita_endereco_proibido():
    pedidos = []
    fetch, _ = portal_falso({}, "User-agent: *\nDisallow: /", pedidos=pedidos)
    with pytest.raises(BloqueadoPorRobots):
        fetch(f"{BASE}/")
    assert pedidos == [f"{BASE}/robots.txt"]


@pytest.mark.parametrize(("status", "bloqueia"), [(404, False), (403, False), (503, True)])
def test_status_do_robots(status, bloqueia):
    rotas = {f"{BASE}/": httpx.Response(200, text="ok", headers=HTML)}
    fetch, _ = portal_falso(rotas, status_robots=status)
    if bloqueia:
        with pytest.raises(BloqueadoPorRobots):
            fetch(f"{BASE}/")
    else:
        assert fetch(f"{BASE}/").url == f"{BASE}/"


@pytest.mark.parametrize(("robots_txt", "minimo"), [("", 1.0), ("Crawl-delay: 5", 5.0),
                                                    ("Crawl-delay: 0.1", 1.0)])
def test_intervalo_nunca_fica_abaixo_do_padrao(robots_txt, minimo):
    rotas = {f"{BASE}/": httpx.Response(200, text="ok", headers=HTML)}
    fetch, esperas = portal_falso(rotas, f"User-agent: *\n{robots_txt}")
    fetch(f"{BASE}/")
    assert minimo - 0.1 < esperas[-1] <= minimo


def test_redirecionamento_consulta_o_robots_do_destino():
    pedidos = []
    rotas = {
        f"{BASE}/": httpx.Response(301, headers={"location": "https://novo.gov.br/inicio/"}),
        "https://novo.gov.br/inicio/": httpx.Response(
            200, text='<a href="ouvidoria">Ouvidoria</a>', headers=HTML
        ),
    }
    fetch, _ = portal_falso(rotas, pedidos=pedidos)
    paginas = coletar(f"{BASE}/", fetch).paginas
    assert "https://novo.gov.br/robots.txt" in pedidos
    assert paginas[0].url == "https://novo.gov.br/inicio/"
    assert paginas[0].links[0].url == "https://novo.gov.br/inicio/ouvidoria"


def test_pagina_que_nao_e_html_vira_falha():
    pdf = httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
    fetch, _ = portal_falso({f"{BASE}/doc": pdf})
    with pytest.raises(FalhaDeAcesso, match="application/pdf"):
        fetch(f"{BASE}/doc")


def test_charset_declarado_na_pagina_e_respeitado():
    html = '<meta charset="iso-8859-1"><p>Licitações</p>'.encode("iso-8859-1")
    assert "licitacoes" in parse_pagina(f"{BASE}/", html).texto


def test_parse_respeita_base_href_e_descarta_esquemas_estranhos():
    html = (
        '<base href="https://exemplo.gov.br/portal/">'
        '<a href="x">X</a><a href="data:text/html,oi">D</a><a href="JavaScript:f()">J</a>'
    )
    assert [link.url for link in parse_pagina(f"{BASE}/", html).links] == [f"{BASE}/portal/x"]


def test_resultado_distingue_link_de_mencao_no_texto():
    paginas = coletar(f"{BASE}/", fake_fetch).paginas
    assert verificar_criterio(crit("a", "licitacoes"), paginas).forca == "link"
    assert verificar_criterio(crit("b", "horario de atendimento"), paginas).forca == "texto"
    assert verificar_criterio(crit("c", "inexistente"), paginas).forca == ""


def test_portal_bloqueado_nao_recebe_nota():
    fetch, _ = portal_falso({}, "User-agent: *\nDisallow: /")
    alvo = Alvo(id="b", name="Bloqueado", url=f"{BASE}/")
    criterios = [crit("a", "a")]
    resultado = avaliar_orgao(alvo, criterios, fetch)
    assert resultado.situacao == "bloqueado"
    assert resultado.nota(criterios) is None
    assert resultado.avaliado_em
    assert "bloqueado pelo robots.txt" in para_markdown([resultado], criterios)


def test_pagina_quase_sem_links_e_inconclusiva():
    def fetch(url):
        return Resposta(url, '<div id="app"></div>')

    criterios = [crit("a", "licitacoes")]
    resultado = avaliar_orgao(Alvo(id="j", name="JS", url=f"{BASE}/"), criterios, fetch)
    assert resultado.situacao == "inconclusivo"
    assert resultado.nota(criterios) is None
    assert resultado.resultados


def test_paginas_ignoradas_sao_registradas():
    coleta = coletar(f"{BASE}/", fake_fetch)
    assert (f"{BASE}/ouvidoria", "HTTP 404") in coleta.ignoradas


def test_lote_continua_quando_um_portal_quebra(tmp_path, monkeypatch):
    def fetch(url):
        if "quebra" in url:
            raise RuntimeError("boom")
        return fake_fetch(url)

    monkeypatch.setattr("radar_transparencia.cli.criar_fetcher", lambda **_: fetch)
    alvos = tmp_path / "alvos.yaml"
    alvos.write_text(
        "alvos:\n"
        "  - {id: q, name: Quebrado, url: 'https://quebra.gov.br/'}\n"
        f"  - {{id: ok, name: Certo, url: '{BASE}/'}}\n",
        encoding="utf-8",
    )
    assert main(["lote", str(alvos), "--saida", str(tmp_path / "r")]) == 0
    texto = (tmp_path / "r" / "relatorio.json").read_text(encoding="utf-8")
    assert "falha inesperada" in texto and "Certo" in texto


# --- casos observados em portais reais ---


@pytest.mark.parametrize(
    "link",
    [
        '<a href="/noticia/prefeito-assina-obras">Obras</a>',
        '<a href="/Noticias.aspx?id=1">Obras</a>',
        '<a href="https://www.planalto.gov.br/ccivil_03/lei.htm">Obras</a>',
        '<a href="/x">Prefeito participa de solenidade e anuncia um grande pacote de obras para '
        "a cidade neste ano</a>",
    ],
)
def test_noticia_lei_e_manchete_nao_valem_como_link(link):
    pagina = parse_pagina(f"{BASE}/", link)
    assert verificar_criterio(crit("obr", "obras"), [pagina]).forca != "link"


def test_title_repetido_nao_alonga_o_texto_do_link():
    pagina = parse_pagina(f"{BASE}/", '<a href="/o" title="Obras" aria-label="obras">Obras</a>')
    assert pagina.links[0].texto == "obras"


def test_coleta_prioriza_transparencia_e_pula_noticias():
    home = (
        '<a href="/institucional">Institucional</a>'
        '<a href="/noticias/contratos">Contratos</a>'
        '<a href="/transparencia">Portal da Transparência</a>'
    )

    def fetch(url):
        return Resposta(url, home if url == f"{BASE}/" else "ok")

    visitadas = [p.url for p in coletar(f"{BASE}/", fetch, max_paginas=2).paginas]
    assert visitadas == [f"{BASE}/", f"{BASE}/transparencia"]


def test_cartao_com_descricao_longa_vale_pelo_comeco():
    html = (
        '<a href="/Receitas">Receitas <p>Relatório detalhado sobre tudo o que o município '
        "arrecadou, com origens, valores e datas. Veja mais!</p></a>"
    )
    pagina = parse_pagina(f"{BASE}/", html)
    assert verificar_criterio(crit("rec", "receitas"), [pagina]).forca == "link"


def test_descricao_que_cita_transparencia_nao_ganha_prioridade():
    home = (
        '<a href="/atas">Atas das sessões, registros oficiais que seguem a transparência</a>'
        '<a href="/transparencia">Transparência</a>'
    )

    def fetch(url):
        return Resposta(url, home if url == f"{BASE}/" else "ok")

    visitadas = [p.url for p in coletar(f"{BASE}/", fetch, max_paginas=2).paginas]
    assert visitadas[1] == f"{BASE}/transparencia"


# --- painel estático ---


def gerar(tmp_path, dados):
    relatorio = tmp_path / "relatorio.json"
    relatorio.write_text(dados, encoding="utf-8")
    assert main(["painel", str(relatorio), "--saida", str(tmp_path / "site")]) == 0
    return tmp_path / "site"


def test_painel_gera_paginas_sem_nota_nem_ranking(tmp_path):
    criterios = [crit("lic", "licitacoes"), crit("x", "inexistente")]
    fora = Alvo(id="a", name="Álfa", url="https://fora.gov.br/")
    resultados = [
        avaliar_orgao(Alvo(id="z", name="Zeta", url=f"{BASE}/"), criterios, fake_fetch),
        avaliar_orgao(fora, criterios, fake_fetch),
    ]
    site = gerar(tmp_path, para_json(resultados, criterios))

    indice = (site / "index.html").read_text(encoding="utf-8")
    assert indice.index("Álfa") < indice.index("Zeta")  # ordem alfabética, não por nota
    assert "Sem acesso" in indice
    assert "50.0" not in indice and "50%</" not in indice
    assert 'aria-label="Zeta, x: Não encontrado"' in indice
    detalhe = (site / "z.html").read_text(encoding="utf-8")
    assert "Termos procurados: inexistente" in detalhe
    assert f'href="{BASE}/transparencia/licitacoes"' in detalhe
    planilha = (site / "z.csv").read_text(encoding="utf-8-sig")
    assert planilha.splitlines()[0].startswith("Item;Tema;Base legal")
    assert not (site / "a.csv").exists()  # sem itens, sem planilha
    for nome in ("estilo.css", "app.js", "favicon.svg", "metodologia.html"):
        assert (site / nome).is_file()


def test_painel_so_carrega_arquivos_proprios_e_sem_codigo_embutido(tmp_path):
    site = gerar(tmp_path, "[]")
    for pagina in site.glob("*.html"):
        html = pagina.read_text(encoding="utf-8")
        assert "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'" in html
        assert re.findall(r"<script[^>]*>.*?</script>", html, re.S) == [
            '<script src="app.js" defer></script>'
        ]
        assert " style=" not in html  # a CSP bloquearia
    assert "innerHTML" not in (site / "app.js").read_text(encoding="utf-8")


def test_painel_escapa_conteudo_de_terceiros(tmp_path):
    criterio = {
        "id": '"><b>',
        "titulo": 'a"b',
        "categoria": '"><i x="',
        "status": "atendido",
        "forca": "link",
        "evidencia": "data:text/html,oi",
    }
    orgao = {"id": "../../index", "nome": "<script>x</script>", "url": "javascript:alert(1)"}
    relatorio = tmp_path / "r.json"
    relatorio.write_text(json.dumps([{"orgao": orgao, "criterios": [criterio]}]), encoding="utf-8")
    criados = gerar_painel(relatorio, tmp_path / "site")
    assert all(p.parent == tmp_path / "site" for p in criados)
    html = "".join(p.read_text(encoding="utf-8") for p in criados if p.suffix == ".html")
    assert "<script>x" not in html and '<b>"' not in html and '<i x="' not in html
    assert 'href="javascript:' not in html and 'href="data:' not in html
    assert 'a"b' not in html
    planilha = next(p for p in criados if p.suffix == ".csv").read_text(encoding="utf-8")
    assert "data:" not in planilha


@pytest.mark.parametrize("conteudo", ["alvos: []\n", "alvos:\n  # nada ainda\n"])
def test_lista_de_alvos_vazia(tmp_path, conteudo):
    arquivo = tmp_path / "alvos.yaml"
    arquivo.write_text(conteudo, encoding="utf-8")
    assert carregar_alvos(arquivo) == []


# --- PETP (TCE-SE) ---------------------------------------------------------------

from datetime import date  # noqa: E402

from radar_transparencia.petp import (  # noqa: E402
    ATENDE,
    CONFERIR,
    FORA_DA_MATRIZ,
    PENDENTE,
    SEM_SECAO,
    CriterioPETP,
    Dimensao,
    Marcacao,
    Matriz,
    avaliar_petp,
    carregar_matriz,
    ler_marcacoes,
)
from radar_transparencia.relatorio_petp import para_json_petp, para_markdown_petp  # noqa: E402

SCHEMA_DESP = "https://serigy.tce.se.gov.br/comum/despesas.html"
SCHEMA_LIC = "https://serigy.tce.se.gov.br/comum/licitacoes.html"
SCHEMA_SIC = "https://serigy.tce.se.gov.br/comum/sic.html"


def test_matriz_petp_embutida_tem_os_66_criterios_da_cartilha():
    matriz = carregar_matriz(caminho_criterios("petp-se-2026"))
    classes = [c.classificacao for c in matriz.criterios]
    assert len(matriz.criterios) == 66
    assert (classes.count("essencial"), classes.count("obrigatoria"),
            classes.count("recomendada")) == (7, 50, 9)
    assert {c.numero for c in matriz.criterios if c.classificacao == "essencial"} == {
        "1.1", "1.2", "3.1", "4.1", "4.2", "4.3", "10.4"
    }
    assert all(c.marcacoes and c.fundamentacao and c.pagina for c in matriz.criterios)
    texto = caminho_criterios("petp-se-2026").read_text(encoding="utf-8")
    assert "—" not in texto and "–" not in texto


def test_ler_marcacoes_aceita_as_tres_grafias_e_schema_do_ancestral_ou_da_pagina():
    html = f"""<html><head>
    <meta sc-camel-serigy-schema="{SCHEMA_SIC}">
    <meta sc-camel-serigy-item="invoker" sc-camel-serigy-value="abc123">
    </head><body>
    <div serigySchema="{SCHEMA_DESP}"><p><span serigyItem="valorPago">10</span></p></div>
    <span serigy-item="setorResponsavel">Ouvidoria</span>
    </body></html>"""
    pagina = ler_marcacoes("https://x.gov.br/", html)
    assert pagina.invoker
    assert pagina.ocorrencias("valorPago", SCHEMA_DESP)
    assert not pagina.ocorrencias("valorPago", SCHEMA_SIC)
    # sem schema no elemento: vale o schema declarado na página
    assert pagina.ocorrencias("setorResponsavel", SCHEMA_SIC)


def _matriz_teste() -> Matriz:
    def crit(numero, marcacoes, **extra):
        return CriterioPETP(
            numero=numero, dimensao=int(numero.split(".")[0]), rotulo=f"Critério {numero}",
            pergunta="Divulga?", classificacao=extra.pop("classificacao", "obrigatoria"),
            fundamentacao="LAI, art. 8º.", pagina=1,
            itens_verificacao=("disponibilidade", "atualidade", "série histórica"),
            orientacao="Publicar.", marcacoes=tuple(marcacoes), **extra,
        )
    return Matriz(
        nome="Teste (Matriz 2)", fonte="https://fonte", documentacao="https://doc",
        dimensoes={
            4: Dimensao(4, "Despesa", SCHEMA_DESP),
            7: Dimensao(7, "Diárias", "https://serigy.tce.se.gov.br/comum/diarias.html"),
            8: Dimensao(8, "Licitações", SCHEMA_LIC),
            10: Dimensao(10, "Planejamento", "https://p"),
            11: Dimensao(11, "SIC", SCHEMA_SIC),
        },
        criterios=(
            crit("4.1", [Marcacao("Despesas", i, i) for i in (
                "valorEmpenhado", "dataUltimaAtualizacao", "historicoExercicio",
                "salvarRelatorio")], classificacao="essencial", atualidade_dias=30),
            crit("7.1", [Marcacao("Diarias/Relacao", "nomeBeneficiario", "Nome")]),
            crit("8.2", [Marcacao("Licitacoes", "editalLicitacao", "Edital")]),
            crit("10.6", [Marcacao("Balancetes", "balanceteMensal", "Balancete")], matriz=2),
            crit("11.3", [Marcacao("SIC/eSIC", "cadastroESIC", "Link", grupo="a"),
                          Marcacao("SIC/eSIC/Cadastro", "cadastroESIC", "Form", grupo="b"),
                          Marcacao("SIC/eSIC/Cadastro", "nomeCadastro", "Nome", grupo="b")]),
        ),
    )


SITE = "https://orgao.se.gov.br"
PORTAL = f"{SITE}/transparencia"
PAGINAS_PETP = {
    SITE: f'<div serigySchema="x"><a serigyItem="acessoPortal" href="{PORTAL}">Portal</a></div>',
    PORTAL: '<meta serigyItem="invoker" serigyValue="hash">',
    f"{PORTAL}/Despesas": f"""<div serigySchema="{SCHEMA_DESP}">
        <span serigyItem="valorEmpenhado">1</span>
        <span serigyItem="dataUltimaAtualizacao">Atualizado em 01/10/2026</span>
        <select serigyItem="historicoExercicio"><option>2025</option><option>2024</option></select>
        <div serigyItem="salvarRelatorio"><button>PDF</button></div></div>""",
    f"{PORTAL}/Licitacoes": f"""<div serigySchema="{SCHEMA_LIC}">
        <button serigyExecuteWaitSection="tabela">Ver</button></div>""",
    f"{PORTAL}/SIC/eSIC/Cadastro": f"""<form serigySchema="{SCHEMA_SIC}">
        <div serigyItem="cadastroESIC"><input serigyItem="nomeCadastro"></div></form>""",
}


def fetch_petp(url: str) -> Resposta:
    if url in PAGINAS_PETP:
        return Resposta(url, PAGINAS_PETP[url])
    raise FalhaDeAcesso("HTTP 404")


def test_avaliar_petp_aponta_o_que_falta_e_por_que():
    avaliacao = avaliar_petp("Órgão", SITE, _matriz_teste(), fetch_petp,
                             numero_matriz=1, hoje=date(2026, 12, 2))
    por_numero = {r.criterio.numero: r for r in avaliacao.resultados}
    assert avaliacao.portal == PORTAL and avaliacao.invoker

    despesa = por_numero["4.1"]
    assert despesa.situacao == PENDENTE
    texto = " ".join(despesa.problemas)
    assert "desatualizada" in texto and "62 dias" in texto
    assert "2023" in texto  # série histórica sem o terceiro ano
    assert "não editável" in texto  # só PDF

    assert por_numero["7.1"].situacao == SEM_SECAO
    assert "não existe (HTTP 404)" in por_numero["7.1"].problemas[0]
    assert por_numero["8.2"].situacao == CONFERIR  # pode estar no detalhamento por clique
    assert por_numero["10.6"].situacao == FORA_DA_MATRIZ
    assert por_numero["11.3"].situacao == ATENDE  # basta a alternativa do formulário


def test_avaliar_petp_tenta_de_novo_pagina_lenta():
    chamadas = []

    def lento(url):
        chamadas.append(url)
        if url == f"{PORTAL}/Diarias/Relacao" and chamadas.count(url) == 1:
            raise FalhaDeAcesso("tempo de resposta esgotado")
        if url == f"{PORTAL}/Diarias/Relacao":
            return Resposta(url, '<i serigySchema="https://serigy.tce.se.gov.br/comum/diarias.html">'
                                 '<b serigyItem="nomeBeneficiario">Ana</b></i>')
        return fetch_petp(url)

    avaliacao = avaliar_petp("Órgão", SITE, _matriz_teste(), lento, hoje=date(2026, 12, 2))
    diarias = next(r for r in avaliacao.resultados if r.criterio.numero == "7.1")
    assert diarias.situacao == ATENDE
    assert chamadas.count(f"{PORTAL}/Diarias/Relacao") == 2
    assert chamadas.count(f"{PORTAL}/Licitacoes/Inexistente") == 0


def test_relatorio_petp_prioriza_essenciais_e_explica_como_corrigir():
    matriz = _matriz_teste()
    avaliacao = avaliar_petp("Órgão", SITE, matriz, fetch_petp, hoje=date(2026, 12, 2))
    texto = para_markdown_petp(avaliacao, matriz)
    assert "Atenção aos essenciais" in texto and "4.1" in texto
    prioridade = texto.split("## O que corrigir, por prioridade")[1].split("## Detalhe")[0]
    assert prioridade.index("| 4.1 ") < prioridade.index("| 7.1 ")
    assert 'serigyItem="balanceteMensal"' in texto  # exemplo de marcação
    assert "declaração expressa" in texto  # caminho quando o fato não ocorreu
    assert "não calcula o índice oficial" in texto.lower()
    assert "—" not in texto
    dados = json.loads(para_json_petp(avaliacao))
    assert dados["resumo"][SEM_SECAO] == 2  # diárias e balancetes (Matriz 2) dão 404


def test_relatorio_petp_hash_montado_por_javascript_nao_vira_acusacao():
    paginas = dict(PAGINAS_PETP)
    hash_ = "a" * 64
    paginas[PORTAL] = f'<script>self.__next_f.push([1,"{{\\"hash\\":\\"{hash_}\\"}}"])</script>'
    avaliacao = avaliar_petp(
        "Órgão", SITE, _matriz_teste(),
        lambda u: Resposta(u, paginas[u]) if u in paginas else fetch_petp(u),
        hoje=date(2026, 12, 2),
    )
    assert not avaliacao.invoker and avaliacao.invoker_em_script
    assert "código JavaScript" in para_markdown_petp(avaliacao, _matriz_teste())


def test_cli_petp_grava_plano(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("radar_transparencia.cli.criar_fetcher", lambda **_: fetch_petp)
    codigo = main(["petp", SITE, "--nome", "Órgão", "--saida", str(tmp_path)])
    assert codigo == 0
    plano = (tmp_path / "plano-petp.md").read_text(encoding="utf-8")
    assert plano.startswith("# Plano de adequação ao PETP 2026: Órgão")
    assert json.loads((tmp_path / "plano-petp.json").read_text(encoding="utf-8"))["criterios"]


def test_avaliar_petp_trata_pagina_de_erro_com_http_200_como_secao_ausente():
    paginas = dict(PAGINAS_PETP)
    paginas[f"{PORTAL}/Balancetes"] = (
        "<html><head><title>Não foi possível acessar esta página | Órgão</title></head></html>"
    )
    avaliacao = avaliar_petp(
        "Órgão", SITE, _matriz_teste(),
        lambda u: Resposta(u, paginas[u]) if u in paginas else fetch_petp(u),
        hoje=date(2026, 12, 2),
    )
    balancete = next(r for r in avaliacao.resultados if r.criterio.numero == "10.6")
    assert balancete.situacao == SEM_SECAO
    assert "mensagem de erro" in balancete.problemas[0]
    assert "Matriz 2" in balancete.alertas[0]


# --- plano do PETP em HTML e pendências conhecidas ---------------------------------

from radar_transparencia.pendencias import carregar_pendencias  # noqa: E402
from radar_transparencia.plano_web import gerar_plano, plano_html  # noqa: E402


def _pendencias(tmp_path, conteudo):
    arquivo = tmp_path / "pendencias.yaml"
    arquivo.write_text(conteudo, encoding="utf-8")
    return arquivo


def test_pendencias_conhecidas_saem_dos_apontamentos_novos(tmp_path):
    matriz = _matriz_teste()
    arquivo = _pendencias(tmp_path, 'pendencias:\n  - numero: "7.1"\n'
                          "    justificativa: Sistema novo em implantação\n"
                          "    previsao: março de 2027\n")
    pendencias = carregar_pendencias(arquivo)
    avaliacao = avaliar_petp("Órgão", SITE, matriz, fetch_petp, hoje=date(2026, 12, 2))
    texto = para_markdown_petp(avaliacao, matriz, pendencias)
    novos = texto.split("## O que corrigir, por prioridade")[1].split("## Pendências conhecidas")[0]
    conhecidas = texto.split("## Pendências conhecidas")[1].split("## Detalhe")[0]
    assert "| 7.1 " not in novos and "| 4.1 " in novos
    assert "| 7.1 " in conhecidas and "março de 2027" in conhecidas
    dados = json.loads(para_json_petp(avaliacao, pendencias))
    por_numero = {c["numero"]: c for c in dados["criterios"]}
    assert por_numero["7.1"]["pendencia"]["previsao"] == "março de 2027"
    assert por_numero["4.1"]["pendencia"] is None


def test_pendencia_repetida_e_recusada(tmp_path):
    arquivo = _pendencias(tmp_path, "pendencias:\n  - numero: '1.1'\n  - numero: '1.1'\n")
    with pytest.raises(ValueError, match="repetida"):
        carregar_pendencias(arquivo)


def test_plano_html_prioriza_explica_e_nao_tem_nota():
    matriz = _matriz_teste()
    avaliacao = avaliar_petp("Órgão", SITE, matriz, fetch_petp, hoje=date(2026, 12, 2))
    html = plano_html(json.loads(para_json_petp(avaliacao)), matriz)
    corrigir = html.split('id="t-corrigir"')[1].split('id="t-ok"')[0]
    assert corrigir.index('id="c-4-1"') < corrigir.index('id="c-7-1"')  # essencial primeiro
    assert "Essenciais com apontamento" in html
    assert "Publicar." in html  # orientação vinda da matriz
    assert "serigyItem=&quot;valorEmpenhado&quot;" not in html  # 4.1 tem a marcação
    assert "serigyItem=&quot;nomeBeneficiario&quot;" in html  # exemplo do que falta
    assert 'data-marcar="7.1:resolvido"' in html
    # sem nota: a única porcentagem é a regra do selo citada da cartilha
    assert re.findall(r"\d+(?:[.,]\d+)?%", html) == ["75%"]
    assert "—" not in html


def test_plano_html_escapa_texto_do_portal():
    dados = {
        "nome": "<script>x</script>",
        "sitio": "javascript:alert(1)",
        "portal": "https://ok.gov.br",
        "avaliado_em": "2026-12-02T10:00:00-03:00",
        "criterios": [
            {
                "numero": "1.1",
                "rotulo": '"><b>',
                "classificacao": "essencial",
                "situacao": "pendente",
                "problemas": ['<img src=x> `<i>`'],
                "alertas": [],
                "faltando": [{"item": '"><u>', "descricao": "d", "url": "data:x"}],
                "secoes": ["javascript:x"],
                "pendencia": {"numero": "1.1", "justificativa": "<em>j</em>"},
            }
        ],
        "paginas": {"javascript:void(0)": "ok"},
    }
    html = plano_html(dados)
    assert "<script>x" not in html and "<h3>\"><b>" not in html and "<img" not in html
    assert "<u>" not in html and "<em>j" not in html and "<i>" not in html
    assert 'href="javascript:' not in html and 'href="data:' not in html
    assert "<code>&lt;i&gt;</code>" in html  # crases viram código, já escapado


def test_cli_petp_grava_relatorio_html_com_csp(tmp_path, monkeypatch):
    monkeypatch.setattr("radar_transparencia.cli.criar_fetcher", lambda **_: fetch_petp)
    assert main(["petp", SITE, "--nome", "Órgão", "--saida", str(tmp_path)]) == 0
    html = (tmp_path / "plano-petp.html").read_text(encoding="utf-8")
    assert "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'" in html
    assert re.findall(r"<script[^>]*>.*?</script>", html, re.S) == [
        '<script src="app.js" defer></script>'
    ]
    assert " style=" not in html
    for nome in ("estilo.css", "app.js", "favicon.svg"):
        assert (tmp_path / nome).is_file()


def test_cli_plano_refaz_html_com_pendencias_sem_visitar_o_portal(tmp_path, monkeypatch):
    monkeypatch.setattr("radar_transparencia.cli.criar_fetcher", lambda **_: fetch_petp)
    assert main(["petp", SITE, "--nome", "Órgão", "--saida", str(tmp_path / "a")]) == 0

    def proibido(**_):
        raise AssertionError("o comando plano não deve acessar a internet")

    monkeypatch.setattr("radar_transparencia.cli.criar_fetcher", proibido)
    arquivo = _pendencias(tmp_path, 'pendencias:\n  - numero: "4.1"\n    justificativa: Em curso\n')
    destino = tmp_path / "b"
    assert main(["plano", str(tmp_path / "a" / "plano-petp.json"),
                 "--pendencias", str(arquivo), "--saida", str(destino)]) == 0
    html = (destino / "plano-petp.html").read_text(encoding="utf-8")
    assert "Pendência conhecida" in html and "Em curso" in html
    assert json.loads((destino / "plano-petp.json").read_text(encoding="utf-8"))["criterios"]


def test_arquivo_de_pendencias_vazio_limpa_as_antigas(tmp_path):
    dados = {"nome": "U", "criterios": [
        {"numero": "4.1", "rotulo": "D", "classificacao": "essencial", "situacao": "pendente",
         "pendencia": {"numero": "4.1", "justificativa": "Antiga"}}]}
    gerar_plano(dados, _matriz_teste(), tmp_path / "a")  # sem arquivo: mantém
    assert "Antiga" in (tmp_path / "a" / "plano-petp.html").read_text(encoding="utf-8")
    vazio = carregar_pendencias(_pendencias(tmp_path, "pendencias: []\n"))
    gerar_plano(dados, _matriz_teste(), tmp_path / "b", vazio)
    assert "Antiga" not in (tmp_path / "b" / "plano-petp.html").read_text(encoding="utf-8")


def test_gerar_plano_aceita_json_sem_campos_novos(tmp_path):
    """Planos salvos antes desta versão (sem `secoes`, `grupo` e `pendencia`) continuam abrindo."""
    dados = {"nome": "Antigo", "criterios": [
        {"numero": "8.2", "rotulo": "Editais", "classificacao": "obrigatoria",
         "situacao": "conferir", "problemas": ["Marcações não encontradas: `x`."],
         "faltando": [{"item": "x", "descricao": "X", "url": "https://a.gov.br/l"}]}]}
    criados = gerar_plano(dados, _matriz_teste(), tmp_path)
    assert (tmp_path / "plano-petp.html") in criados
