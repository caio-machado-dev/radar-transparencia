from pathlib import Path

import httpx
import pytest

from radar_transparencia.checker import avaliar_orgao, verificar_criterio
from radar_transparencia.cli import caminho_criterios, main
from radar_transparencia.crawler import coletar, parse_pagina
from radar_transparencia.models import Alvo, Criterio, carregar_criterios
from radar_transparencia.report import para_csv, para_json, para_markdown
from radar_transparencia.text import contem, normalizar

FIXTURES = Path(__file__).parent / "fixtures" / "portal"
BASE = "https://exemplo.gov.br"

PAGINAS = {
    f"{BASE}/": (FIXTURES / "home.html").read_text(encoding="utf-8"),
    f"{BASE}/transparencia": (FIXTURES / "transparencia.html").read_text(encoding="utf-8"),
    f"{BASE}/institucional": "<html><body><h2>Estrutura organizacional</h2></body></html>",
}


def fake_fetch(url: str) -> str:
    if url in PAGINAS:
        return PAGINAS[url]
    raise httpx.HTTPStatusError("404", request=httpx.Request("GET", url), response=None)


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
    paginas = coletar(f"{BASE}/", fake_fetch)
    visitadas = [p.url for p in paginas]
    assert f"{BASE}/transparencia" in visitadas
    assert f"{BASE}/institucional" in visitadas
    assert f"{BASE}/noticias" not in visitadas  # não é link de transparência
    assert not any("outro-site" in u for u in visitadas)  # outro domínio
    # /ouvidoria dá 404 e não derruba a coleta
    assert f"{BASE}/ouvidoria" not in visitadas


def test_verificar_prefere_evidencia_em_link():
    paginas = coletar(f"{BASE}/", fake_fetch)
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
    assert resultado.nota([crit("a", "a")]) == 0.0


def test_relatorios_geram_todos_os_formatos():
    criterios = [crit("lic", "licitacoes")]
    res = avaliar_orgao(Alvo(id="ex", name="Exemplo", url=f"{BASE}/"), criterios, fake_fetch)
    assert '"nota": 100.0' in para_json([res], criterios)
    assert "Exemplo,100.0,lic" in para_csv([res], criterios)
    assert "Nota: 100.0 de 100" in para_markdown([res], criterios)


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
