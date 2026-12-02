"""Interface de linha de comando.

Exemplos:
    radar-transparencia avaliar https://portal.exemplo.gov.br
    radar-transparencia lote alvos/exemplo.yaml --saida resultados/
    radar-transparencia painel resultados/relatorio.json --saida site/
    radar-transparencia criterios
    radar-transparencia petp https://orgao.se.gov.br --nome "Órgão" --saida resultados/
    radar-transparencia plano resultados/plano-petp.json --pendencias pendencias.yaml
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlparse

from radar_transparencia import __version__
from radar_transparencia.checker import avaliar_orgao
from radar_transparencia.crawler import criar_fetcher
from radar_transparencia.models import Alvo, ResultadoOrgao, carregar_alvos, carregar_criterios
from radar_transparencia.painel import gerar_painel
from radar_transparencia.pendencias import carregar_pendencias
from radar_transparencia.petp import avaliar_petp, carregar_matriz
from radar_transparencia.plano_web import gerar_plano
from radar_transparencia.relatorio_petp import para_json_petp, para_markdown_petp
from radar_transparencia.report import para_csv, para_json, para_markdown

CRITERIOS_PADRAO = "nacional"
MATRIZ_PETP = "petp-se-2026"


def caminho_criterios(valor: str) -> Path:
    """Aceita o nome de um conjunto embutido (ex.: 'nacional') ou o caminho de um YAML."""
    embutido = files("radar_transparencia") / "criterios" / f"{valor}.yaml"
    if embutido.is_file():
        return Path(str(embutido))
    caminho = Path(valor)
    if not caminho.is_file():
        raise SystemExit(f"Arquivo de critérios não encontrado: {valor}")
    return caminho


def salvar(resultados, criterios, saida: Path | None, formato: str) -> None:
    geradores = {"md": para_markdown, "json": para_json, "csv": para_csv}
    if saida is None:
        print(geradores[formato](resultados, criterios))
        return
    saida.mkdir(parents=True, exist_ok=True)
    for ext, gerar in geradores.items():
        (saida / f"relatorio.{ext}").write_text(gerar(resultados, criterios), encoding="utf-8")
    print(f"Relatórios salvos em {saida}/ (relatorio.md, relatorio.json, relatorio.csv)")


def cmd_avaliar(args) -> int:
    criterios = carregar_criterios(caminho_criterios(args.criterios))
    host = urlparse(args.url).netloc or args.url
    alvo = Alvo(id=host, name=args.nome or host, url=args.url)
    fetch = criar_fetcher(intervalo=args.intervalo)
    resultado = avaliar_orgao(alvo, criterios, fetch, max_paginas=args.max_paginas)
    salvar([resultado], criterios, args.saida, args.formato)
    return 0 if resultado.resultados else 1


def cmd_lote(args) -> int:
    criterios = carregar_criterios(caminho_criterios(args.criterios))
    alvos = carregar_alvos(args.alvos)
    fetch = criar_fetcher(intervalo=args.intervalo)
    resultados = []
    for i, alvo in enumerate(alvos, 1):
        print(f"[{i}/{len(alvos)}] {alvo.name}", file=sys.stderr)
        try:
            resultado = avaliar_orgao(alvo, criterios, fetch, max_paginas=args.max_paginas)
        except Exception as exc:  # um portal com problema não derruba o lote
            resultado = ResultadoOrgao(
                alvo=alvo,
                erro=f"falha inesperada: {type(exc).__name__}: {exc}",
                avaliado_em=datetime.now(UTC).isoformat(timespec="seconds"),
            )
        if resultado.motivo:
            print(f"    {resultado.situacao}: {resultado.motivo}", file=sys.stderr)
        resultados.append(resultado)
    salvar(resultados, criterios, args.saida, args.formato)
    # Se nenhum portal respondeu, sinaliza falha para a pipeline não publicar um site vazio.
    return 0 if any(r.resultados for r in resultados) else 1


def cmd_criterios(args) -> int:
    criterios = carregar_criterios(caminho_criterios(args.criterios))
    total = sum(c.weight for c in criterios)
    for c in criterios:
        print(f"{c.id:<9} {c.weight:>4}  {c.title}  ({c.legal_basis})")
    print(f"\n{len(criterios)} critérios, peso total {total}")
    return 0


def cmd_painel(args) -> int:
    if not args.relatorio.is_file():
        raise SystemExit(f"Relatório não encontrado: {args.relatorio}")
    criados = gerar_painel(args.relatorio, args.saida)
    print(f"Painel salvo em {args.saida}/ ({len(criados)} arquivos).")
    print(f"Para ver: python -m http.server -d {args.saida} 8000 e abra http://localhost:8000")
    return 0


def cmd_petp(args) -> int:
    matriz = carregar_matriz(caminho_criterios(args.criterios))
    pendencias = carregar_pendencias(args.pendencias)
    nome = args.nome or urlparse(args.url).netloc or args.url
    # Seções com tabelas grandes (folha, diárias) podem demorar: o tempo limite é maior.
    fetch = criar_fetcher(timeout=60.0, intervalo=args.intervalo)
    print(f"Verificando {args.url} contra {matriz.nome}...", file=sys.stderr)
    avaliacao = avaliar_petp(
        nome, args.url, matriz, fetch, portal=args.portal or "", numero_matriz=args.matriz
    )
    texto = para_markdown_petp(avaliacao, matriz, pendencias)
    if args.saida is None:
        print(texto)
    else:
        args.saida.mkdir(parents=True, exist_ok=True)
        (args.saida / "plano-petp.md").write_text(texto, encoding="utf-8")
        dados = json.loads(para_json_petp(avaliacao, pendencias))
        gerar_plano(dados, matriz, args.saida)
        print(f"Plano salvo em {args.saida}/ (plano-petp.html, plano-petp.md, plano-petp.json)")
        print(f"Abra {args.saida / 'plano-petp.html'} no navegador.")
    return 1 if avaliacao.erro else 0


def cmd_plano(args) -> int:
    if not args.json.is_file():
        raise SystemExit(f"Plano não encontrado: {args.json}")
    matriz = carregar_matriz(caminho_criterios(args.criterios))
    pendencias = carregar_pendencias(args.pendencias)
    saida = args.saida or args.json.parent
    gerar_plano(args.json, matriz, saida, pendencias)
    print(f"Relatório salvo em {saida / 'plano-petp.html'} (e plano-petp.json atualizado).")
    print("O plano-petp.md não muda: para refazê-lo, rode o comando petp de novo.")
    return 0


# --- plataforma web (requer o extra "web") -----------------------------------------


def _plataforma():
    try:
        from radar_transparencia.plataforma import config, db  # noqa: F401
    except ImportError as exc:
        raise SystemExit(
            "A plataforma precisa das dependências web: uv sync --extra web "
            f"(faltou: {exc.name})"
        ) from exc
    from radar_transparencia.plataforma.config import ConfiguracaoInvalida, carregar_config

    try:
        return carregar_config()
    except ConfiguracaoInvalida as exc:
        raise SystemExit(str(exc)) from exc


def cmd_migrar(args) -> int:
    config = _plataforma()
    from radar_transparencia.plataforma.db import migrar

    migrar(config.database_url)
    print("Banco de dados atualizado.")
    return 0


def cmd_criar_admin(args) -> int:
    import getpass
    import os

    config = _plataforma()
    from radar_transparencia.plataforma import servicos
    from radar_transparencia.plataforma.db import criar_engine, criar_fabrica, sessao_de
    from radar_transparencia.plataforma.seguranca import problema_na_senha

    senha = os.environ.get("RADAR_SENHA_ADMIN") or getpass.getpass("Senha do administrador: ")
    if problema := problema_na_senha(senha):
        raise SystemExit(problema)
    fabrica = criar_fabrica(criar_engine(config.database_url))
    with sessao_de(fabrica) as sessao:
        if servicos.usuario_por_email(sessao, args.email):
            raise SystemExit(f"Já existe uma conta com o e-mail {args.email}.")
        orgao, admin = servicos.criar_orgao_com_admin(
            sessao, args.orgao, args.nome, args.email, senha
        )
        print(f"Órgão \"{orgao.nome}\" criado. Entre com {admin.email}.")
    return 0


def cmd_servidor(args) -> int:
    config = _plataforma()
    import uvicorn

    if args.migrar:
        from radar_transparencia.plataforma.db import migrar

        migrar(config.database_url)
    uvicorn.run(
        "radar_transparencia.plataforma.app:criar_app",
        factory=True,
        host=args.host,
        port=args.porta,
        reload=args.recarregar,
        proxy_headers=True,
        forwarded_allow_ips=args.proxies,
    )
    return 0


def cmd_worker(args) -> int:
    import logging

    config = _plataforma()
    from radar_transparencia.plataforma.db import criar_engine, criar_fabrica
    from radar_transparencia.plataforma.worker import rodar

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rodar(criar_fabrica(criar_engine(config.database_url)), config)
    return 0


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="radar-transparencia",
        description="Avaliação automatizada de portais de transparência pública.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="comando", required=True)

    comum = argparse.ArgumentParser(add_help=False)
    comum.add_argument(
        "--criterios",
        default=CRITERIOS_PADRAO,
        help="conjunto embutido (nacional) ou caminho para um YAML próprio",
    )

    coleta = argparse.ArgumentParser(add_help=False)
    coleta.add_argument("--saida", type=Path, help="pasta onde salvar os relatórios")
    coleta.add_argument("--formato", choices=["md", "json", "csv"], default="md",
                        help="formato impresso no terminal quando --saida não é usado")
    coleta.add_argument("--max-paginas", type=int, default=10,
                        help="páginas visitadas por portal (padrão: 10)")
    coleta.add_argument("--intervalo", type=float, default=1.0,
                        help="segundos entre requisições (padrão: 1)")

    p = sub.add_parser("avaliar", parents=[comum, coleta], help="avalia um único portal")
    p.add_argument("url")
    p.add_argument("--nome", help="nome do órgão para o relatório")
    p.set_defaults(func=cmd_avaliar)

    p = sub.add_parser("lote", parents=[comum, coleta], help="avalia os portais de um YAML")
    p.add_argument("alvos", type=Path)
    p.set_defaults(func=cmd_lote)

    p = sub.add_parser("painel", help="gera um site estático a partir do relatorio.json")
    p.add_argument("relatorio", type=Path)
    p.add_argument("--saida", type=Path, default=Path("site"), help="pasta do site (padrão: site)")
    p.set_defaults(func=cmd_painel)

    p = sub.add_parser("criterios", parents=[comum], help="lista os critérios e pesos")
    p.set_defaults(func=cmd_criterios)

    p = sub.add_parser(
        "petp",
        help="aponta o que falta no portal segundo a cartilha do PETP (TCE-SE)",
        description="Visita as seções que o robô Serigy do TCE-SE avalia e gera um plano de "
        "adequação: critérios não atendidos, por quê e como corrigir.",
    )
    p.add_argument("url", help="endereço do site institucional (ex.: https://orgao.se.gov.br)")
    p.add_argument("--portal", help="endereço do portal da transparência, se não for achado "
                   "pelo link do site")
    p.add_argument("--nome", help="nome da unidade gestora para o relatório")
    p.add_argument("--matriz", type=int, choices=[1, 2], default=2,
                   help="matriz do PETP da unidade (padrão: 2, a mais abrangente)")
    p.add_argument("--criterios", default=MATRIZ_PETP,
                   help=f"matriz embutida ({MATRIZ_PETP}) ou caminho para um YAML próprio")
    p.add_argument("--saida", type=Path,
                   help="pasta onde salvar o plano (plano-petp.html, .md e .json)")
    p.add_argument("--pendencias", type=Path,
                   help="YAML com pendências já conhecidas (número, justificativa, previsão)")
    p.add_argument("--intervalo", type=float, default=1.0,
                   help="segundos entre requisições (padrão: 1)")
    p.set_defaults(func=cmd_petp)

    p = sub.add_parser(
        "plano",
        help="refaz o relatório HTML do PETP a partir de um plano-petp.json",
        description="Gera de novo o plano-petp.html sem visitar o portal, por exemplo depois "
        "de atualizar o arquivo de pendências conhecidas.",
    )
    p.add_argument("json", type=Path, help="caminho do plano-petp.json")
    p.add_argument("--pendencias", type=Path,
                   help="YAML com pendências já conhecidas (número, justificativa, previsão)")
    p.add_argument("--criterios", default=MATRIZ_PETP,
                   help=f"matriz embutida ({MATRIZ_PETP}) ou caminho para um YAML próprio")
    p.add_argument("--saida", type=Path, help="pasta do relatório (padrão: a pasta do JSON)")
    p.set_defaults(func=cmd_plano)

    p = sub.add_parser("servidor", help="inicia a plataforma web (requer o extra web)")
    p.add_argument("--host", default="127.0.0.1", help="endereço (padrão: 127.0.0.1)")
    p.add_argument("--porta", type=int, default=8000, help="porta (padrão: 8000)")
    p.add_argument("--migrar", action="store_true", help="aplica as migrações antes de iniciar")
    p.add_argument("--recarregar", action="store_true", help="recarrega ao mudar o código")
    p.add_argument("--proxies", default=None,
                   help="IPs do proxy reverso confiáveis para X-Forwarded-* (padrão: variável "
                   "FORWARDED_ALLOW_IPS ou 127.0.0.1)")
    p.set_defaults(func=cmd_servidor)

    p = sub.add_parser("worker", help="executa as verificações da fila e as agendadas")
    p.set_defaults(func=cmd_worker)

    p = sub.add_parser("migrar", help="cria ou atualiza as tabelas do banco da plataforma")
    p.set_defaults(func=cmd_migrar)

    p = sub.add_parser("criar-admin", help="cria um órgão e o primeiro administrador",
                       description="A senha é pedida no terminal ou lida de RADAR_SENHA_ADMIN.")
    p.add_argument("--orgao", required=True, help="nome do órgão")
    p.add_argument("--nome", required=True, help="nome do administrador")
    p.add_argument("--email", required=True, help="e-mail de acesso")
    p.set_defaults(func=cmd_criar_admin)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = construir_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
