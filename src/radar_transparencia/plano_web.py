"""Plano de adequação ao PETP em HTML: o que falta no portal, por quê e como corrigir.

A página é montada a partir do `plano-petp.json` salvo pelo comando `petp`, completado com a
matriz da cartilha (pergunta, orientação, prazos). Assim dá para refazer o HTML sem visitar o
portal de novo, e as pendências conhecidas podem ser atualizadas a qualquer momento.

Como o painel, a página é estática, sem nota e sem nada carregado de fora. Ela também serve de
relatório impresso: o botão "Imprimir" gera uma versão em papel com caixas para marcar.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html import escape
from pathlib import Path

from radar_transparencia.marca import NOME_PRODUTO
from radar_transparencia.pendencias import Pendencia
from radar_transparencia.petp import (
    ATENDE,
    CONFERIR,
    FORA_DA_MATRIZ,
    PENDENTE,
    SEM_SECAO,
    CriterioPETP,
    Matriz,
)
from radar_transparencia.relatorio_petp import (
    AVISO_PETP,
    CLASSIFICACOES,
    NAO_OCORRENCIA,
    ORDEM_CLASSE,
    ORDEM_SITUACAO,
)
from radar_transparencia.web import ancora, arquivos_fixos, data, gravar, pagina, seguro

ARQUIVO = "plano-petp.html"

# situação: (classe CSS, nome curto, nome no plural, explicação)
SITUACOES = {
    SEM_SECAO: (
        "sem-secao",
        "Seção não abriu",
        "Seção não abriu",
        "A página da seção não existe no caminho esperado ou abre com erro.",
    ),
    PENDENTE: (
        "pendente",
        "Pendente",
        "Pendentes",
        "Falta marcação, a data está fora do prazo ou o histórico está incompleto.",
    ),
    CONFERIR: (
        "conferir",
        "Conferir",
        "Para conferir",
        "A marcação pode estar no detalhamento que abre com clique. Confira à mão.",
    ),
    ATENDE: (
        "atende",
        "Sem apontamento",
        "Sem apontamento",
        "Todas as marcações esperadas foram encontradas.",
    ),
    FORA_DA_MATRIZ: (
        "fora",
        "Não se aplica",
        "Não se aplicam",
        "O critério não é cobrado na matriz desta unidade.",
    ),
}
PROBLEMAS = (SEM_SECAO, PENDENTE, CONFERIR)


@dataclass(frozen=True)
class Opcoes:
    """Diferenças entre o arquivo gerado pela CLI e o relatório dentro da plataforma."""

    link_json: str = "plano-petp.json"
    # caixas de marcar salvas no navegador: só no arquivo local, de uso individual
    marcacoes_locais: bool = True
    # endereço para editar as pendências (na plataforma); vazio esconde o link
    link_pendencias: str = ""
    # na plataforma o cabeçalho da página já mostra a unidade
    com_capa: bool = True
NAO_CONFERE = (
    "Se o conteúdo está completo e correto: a ferramenta vê marcações, não lê os dados.",
    "Se os filtros têm os parâmetros mínimos e se a busca traz resultados relevantes.",
    "Se PDFs são pesquisáveis e se os links de documentos abrem.",
    "Conteúdo que só aparece depois de clicar ou de executar JavaScript.",
)


# --- utilidades ---------------------------------------------------------------


def _numero(numero: str) -> tuple[int, ...]:
    try:
        return tuple(int(p) for p in numero.split("."))
    except ValueError:
        return (999,)


def _ident(numero: str) -> str:
    return "c-" + re.sub(r"[^0-9a-z]+", "-", numero.lower()).strip("-")


def _texto(texto: str) -> str:
    """Escapa e transforma `trechos entre crases` em <code>, como no Markdown."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", escape(texto))


def _selo(classe: str, texto: str) -> str:
    return f'<span class="selo selo-{classe}">{escape(texto)}</span>'


def _plural(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


def _pagina_cartilha(fonte: str, numero_pagina: int | None) -> str:
    if not numero_pagina:
        return "Cartilha PETP 2026"
    texto = f"Cartilha PETP 2026, p. {numero_pagina}"
    if seguro(fonte):
        return ancora(f"{fonte}#page={numero_pagina}", texto)
    return escape(texto)


def _exemplo(faltando: list[dict], schema: str) -> str:
    linhas, vistos = [f'<div serigySchema="{schema}">'], set()
    for f in faltando:
        item = f.get("item") or ""
        if item in vistos:
            continue
        vistos.add(item)
        valor = "dd/mm/aaaa" if item == "dataUltimaAtualizacao" else "..."
        linhas.append(f'  <span serigyItem="{item}">{valor}</span>')
    linhas.append("</div>")
    return "\n".join(linhas)


# --- dados de cada critério (fonte única para o HTML e para a plataforma) ------


def guia_criterio(
    c: dict, criterio: CriterioPETP | None, matriz: Matriz | None, fonte: str = ""
) -> dict:
    """O que a tela precisa saber de um critério: orientação, o que publicar, prazos,
    exemplo de marcação e onde está na cartilha. Textos crus: quem exibe faz o escape."""
    faltando, vistos = [], set()
    for f in c.get("faltando") or []:
        chave = (f.get("item"), f.get("url"))
        if chave in vistos:
            continue
        vistos.add(chave)
        faltando.append(
            {
                "descricao": f.get("descricao") or "",
                "item": f.get("item") or "",
                "grupo": f.get("grupo") or "",
                "url": f.get("url") or "",
            }
        )
    extras = []
    if criterio:
        if criterio.filtro_minimo:
            extras.append(f"Filtro mínimo exigido: {criterio.filtro_minimo}.")
        if criterio.atualidade_dias:
            extras.append(
                f"Atualidade: a informação mais recente pode ter no máximo "
                f"{criterio.atualidade_dias} dias, com a data da última atualização na página."
            )
        elif criterio.atualidade:
            extras.append(f"Atualidade: {criterio.atualidade}")
        if "série histórica" in criterio.itens_verificacao:
            extras.append("Série histórica: manter os 3 exercícios anteriores ao da consulta.")
        if "gravação de relatórios" in criterio.itens_verificacao:
            extras.append(
                "Gravação: permitir baixar o resultado em formato editável (CSV, XLSX, ODS, JSON "
                "ou similar), além do PDF se quiser."
            )
        if len(criterio.itens_verificacao) > 1:
            extras.append(NAO_OCORRENCIA)
    exemplo = ""
    dimensao_nome = ""
    if matriz and criterio and criterio.dimensao in matriz.dimensoes:
        dimensao_nome = matriz.dimensoes[criterio.dimensao].nome
        if faltando:
            exemplo = _exemplo(faltando, matriz.dimensoes[criterio.dimensao].schema)
    pagina_cartilha = c.get("pagina_cartilha") or (criterio.pagina if criterio else 0)
    link = f"{fonte}#page={pagina_cartilha}" if pagina_cartilha and seguro(fonte) else ""
    return {
        "pergunta": criterio.pergunta if criterio else "",
        "orientacao": criterio.orientacao if criterio else "",
        "secoes": [u for u in c.get("secoes") or [] if seguro(u)],
        "faltando": faltando,
        "tem_alternativas": any(f["grupo"] for f in faltando),
        "extras": extras,
        "exemplo": exemplo,
        "base_legal": (c.get("fundamentacao") or "").rstrip(" .,;"),
        "itens": ", ".join(criterio.itens_verificacao) if criterio else "",
        "pagina_cartilha": pagina_cartilha,
        "link_cartilha": link,
        "dimensao": criterio.dimensao if criterio else _numero(c.get("numero", "0"))[0],
        "dimensao_nome": dimensao_nome,
    }


# --- partes da página ---------------------------------------------------------


def _capa(dados: dict, conta: dict[str, int], fonte: str, opcoes: Opcoes) -> str:
    matriz = (dados.get("matriz") or "PETP").split("(")[0].strip()
    numero_matriz = dados.get("matriz_numero")
    rotulo_matriz = f"{matriz}, Matriz {numero_matriz}" if numero_matriz else matriz
    total = sum(conta[s] for s in PROBLEMAS)
    links = " · ".join(
        filter(
            None,
            [
                ancora(dados.get("sitio"), "Site institucional"),
                ancora(dados.get("portal"), "Portal da transparência"),
            ],
        )
    )
    paginas = len(dados.get("paginas") or {})
    numeros = "".join(
        f'<li class="n-{SITUACOES[s][0]}"><b>{conta[s]}</b><span>{SITUACOES[s][2]}</span></li>'
        for s in (SEM_SECAO, PENDENTE, CONFERIR, ATENDE)
    )
    if total:
        destaque = (
            f'<p class="destaque"><b>{total}</b> '
            f"{'critério com apontamento' if total == 1 else 'critérios com apontamento'}</p>"
        )
    else:
        destaque = '<p class="destaque"><b>0</b> critérios com apontamento</p>'
    cartilha = ancora(fonte, "Ver a cartilha (PDF)", "botao") if seguro(fonte) else ""
    return f"""<div class="capa capa-plano">
<div class="largura">
<p class="sobretitulo">Plano de adequação · {escape(rotulo_matriz)}</p>
<h1>{escape(dados.get("nome") or "Unidade gestora")}</h1>
<p class="links-capa">{links}</p>
<p class="meta">Verificado em {data(dados.get("avaliado_em"), com_hora=True)}.
{_plural(paginas, "página consultada", "páginas consultadas")}.</p>
<div class="placar">
{destaque}
<ul class="contagem">{numeros}</ul>
</div>
<p class="acoes">
<button type="button" class="botao principal so-js" data-imprimir>Imprimir relatório</button>
<a class="botao" href="{escape(opcoes.link_json)}" download>Baixar dados (JSON)</a>
{cartilha}
</p>
</div>
</div>"""


def _sinais(dados: dict, criterios: list[dict]) -> str:
    essenciais = [c for c in criterios if c.get("classificacao") == "essencial"]
    ruins = [c for c in essenciais if c.get("situacao") not in (ATENDE, FORA_DA_MATRIZ)]
    if ruins:
        numeros = ", ".join(escape(c["numero"]) for c in ruins)
        essencial = (
            "ruim",
            "Essenciais com apontamento",
            f"{len(ruins)} de {len(essenciais)} critérios essenciais têm apontamento ({numeros}). "
            "Um essencial não atendido tira o selo, mesmo com índice acima de 75% "
            "(cartilha, p. 18).",
        )
    else:
        essencial = (
            "bom",
            "Essenciais sem apontamento",
            f"Os {len(essenciais)} critérios essenciais tiveram todas as marcações encontradas. "
            "Confira o conteúdo na homologação do Invoker.",
        )
    if dados.get("invoker"):
        invoker = ("bom", "HASH do Invoker publicado", "Encontrado na página principal.")
    elif dados.get("invoker_em_script"):
        invoker = (
            "atencao",
            "HASH do Invoker inserido por JavaScript",
            "O hash não está no HTML entregue pelo servidor, mas aparece no código da página. "
            "Confirme na homologação do Invoker que o Serigy consegue lê-lo (o erro seria "
            '"Hash inválido ou não informado").',
        )
    else:
        invoker = (
            "ruim",
            "HASH do Invoker não encontrado",
            "Sem ele o Serigy não avalia a URL da unidade (cartilha, p. 16). Gere o código em "
            'Serigy > Invoker e publique <meta serigyItem="invoker" serigyValue="..."> na '
            "página principal do portal.",
        )
    cartoes = "".join(
        f'<li class="sinal sinal-{tom}"><i aria-hidden="true"></i>'
        f"<div><h2>{escape(titulo)}</h2><p>{escape(texto)}</p></div></li>"
        for tom, titulo, texto in (essencial, invoker)
    )
    return f'<ul class="sinais">{cartoes}</ul>'


def _mapa(criterios: list[dict], matriz: Matriz | None) -> str:
    por_dimensao: dict[int, list[dict]] = {}
    for c in criterios:
        por_dimensao.setdefault(_numero(c["numero"])[0], []).append(c)
    linhas = []
    for dimensao in sorted(por_dimensao):
        itens = sorted(por_dimensao[dimensao], key=lambda c: _numero(c["numero"]))
        nome = f"Dimensão {dimensao}"
        if matriz and dimensao in matriz.dimensoes:
            nome = matriz.dimensoes[dimensao].nome
        celulas = "".join(
            f'<a class="ponto p-{SITUACOES[c["situacao"]][0]}" href="#{_ident(c["numero"])}" '
            f'title="{escape(c["numero"])} {escape(c.get("rotulo") or "")}: '
            f'{SITUACOES[c["situacao"]][1]}">{escape(c["numero"].split(".")[-1])}</a>'
            for c in itens
            if c.get("situacao") in SITUACOES
        )
        problemas = sum(c.get("situacao") in PROBLEMAS for c in itens)
        resumo = _plural(problemas, "apontamento", "apontamentos") if problemas else "ok"
        linhas.append(
            f'<li><span class="dim-num">{dimensao}</span>'
            f'<span class="dim-nome">{escape(nome)}</span>'
            f'<span class="pontos">{celulas}</span>'
            f'<span class="dim-resumo{" tem" if problemas else ""}">{resumo}</span></li>'
        )
    legenda = "".join(
        f'<li><i class="ponto p-{SITUACOES[s][0]}" aria-hidden="true"></i>{SITUACOES[s][1]}</li>'
        for s in (SEM_SECAO, PENDENTE, CONFERIR, ATENDE, FORA_DA_MATRIZ)
    )
    return f"""<section class="mapa" aria-labelledby="t-mapa">
<div class="titulo-secao">
<h2 id="t-mapa">Mapa da cartilha</h2>
<p>Os {len(criterios)} critérios, por dimensão. Clique em um número para ir ao critério.</p>
</div>
<ul class="legenda">{legenda}</ul>
<ol class="dimensoes">{"".join(linhas)}</ol>
</section>"""


def _como_corrigir(c: dict, guia: dict, opcoes: Opcoes) -> str:
    passos = []
    if guia["orientacao"]:
        passos.append(f"<p>{escape(guia['orientacao'])}</p>")
    if guia["secoes"]:
        links = ", ".join(ancora(u, u) for u in guia["secoes"])
        passos.append(f'<p class="secao-esperada">Seção esperada: {links}</p>')
    if guia["faltando"]:
        itens = []
        for f in guia["faltando"]:
            grupo = f" (alternativa {escape(f['grupo'])})" if f["grupo"] else ""
            texto = (
                f"<span>{escape(f['descricao'])}{grupo} <code>{escape(f['item'])}</code></span>"
            )
            if opcoes.marcacoes_locais:
                marca = escape(f"{c['numero']}:{f['item']}:{f['url']}")
                texto = f'<label><input type="checkbox" data-marcar="{marca}">{texto}</label>'
            itens.append(f"<li>{texto}</li>")
        aviso = ""
        if guia["tem_alternativas"]:
            aviso = '<p class="nota">Basta uma das alternativas completa.</p>'
        passos.append(
            f'<p class="rotulo-lista">Publique e marque:</p><ul class="checklist">'
            f'{"".join(itens)}</ul>{aviso}'
        )
    if guia["extras"]:
        passos.append(
            '<ul class="extras">'
            + "".join(f"<li>{escape(e)}</li>" for e in guia["extras"])
            + "</ul>"
        )
    return "".join(passos) or "<p>Veja a orientação da cartilha.</p>"


def _cartao(
    c: dict, criterio: CriterioPETP | None, matriz: Matriz | None, fonte: str, opcoes: Opcoes
) -> str:
    situacao = c["situacao"]
    classe_sit, nome_sit = SITUACOES[situacao][0], SITUACOES[situacao][1]
    classificacao = c.get("classificacao") or ""
    selos = _selo(f"classe-{classificacao}", CLASSIFICACOES.get(classificacao, classificacao))
    selos += _selo(classe_sit, nome_sit)
    pendencia = c.get("pendencia")
    if pendencia:
        selos += _selo("conhecida", "Pendência conhecida")
    guia = guia_criterio(c, criterio, matriz, fonte)
    pergunta = f'<p class="pergunta">{escape(guia["pergunta"])}</p>' if guia["pergunta"] else ""

    nota_pendencia = ""
    if pendencia:
        campos = [("Justificativa", pendencia.get("justificativa") or "Não registrada")]
        if pendencia.get("previsao"):
            campos.append(("Previsão", pendencia["previsao"]))
        if pendencia.get("responsavel"):
            campos.append(("Responsável", pendencia["responsavel"]))
        editar = ""
        if opcoes.link_pendencias:
            editar = f'<a class="editar" href="{escape(opcoes.link_pendencias)}">Editar</a>'
        nota_pendencia = (
            '<dl class="nota-pendencia">'
            + "".join(f"<div><dt>{t}</dt><dd>{escape(v)}</dd></div>" for t, v in campos)
            + f"{editar}</dl>"
        )

    motivos = [_texto(p) for p in c.get("problemas") or []] or ["Sem detalhe adicional."]
    motivos += [f"<strong>Atenção:</strong> {_texto(a)}" for a in c.get("alertas") or []]
    porque = "".join(f"<li>{m}</li>" for m in motivos)

    codigo = ""
    if guia["exemplo"]:
        exemplo = guia["exemplo"]
        codigo = (
            '<div class="codigo"><div class="codigo-topo"><span>Exemplo de marcação '
            "(ajuste ao seu HTML)</span>"
            '<button type="button" class="copiar so-js" data-copiar>Copiar</button></div>'
            f"<pre><code>{escape(exemplo)}</code></pre></div>"
        )

    base, itens = guia["base_legal"], guia["itens"]
    rodape = [f"Base legal: {escape(base)}." if base else ""]
    if itens:
        rodape.append(f"Itens avaliados: {escape(itens)}.")
    rodape.append(_pagina_cartilha(fonte, c.get("pagina_cartilha")))

    busca = " ".join([c["numero"], c.get("rotulo") or "", base]).lower()
    resolvido = ""
    if opcoes.marcacoes_locais:
        marca = escape(f"{c['numero']}:resolvido")
        resolvido = (
            f'<label class="resolvido"><input type="checkbox" data-marcar="{marca}">'
            "<span>Resolvido</span></label>"
        )
    elif opcoes.link_pendencias and not pendencia:
        resolvido = (
            f'<a class="resolvido" href="{escape(opcoes.link_pendencias)}?numero='
            f'{escape(c["numero"])}#nova">Registrar pendência</a>'
        )
    return f"""<li class="cartao" id="{_ident(c["numero"])}" data-situacao="{classe_sit}"
 data-classe="{escape(classificacao)}" data-conhecida="{"sim" if pendencia else "nao"}"
 data-busca="{escape(busca)}">
<div class="cartao-topo">
<span class="numero">{escape(c["numero"])}</span>
<div class="cartao-titulo"><h3>{escape(c.get("rotulo") or "")}</h3>{pergunta}</div>
{resolvido}
</div>
<p class="selos">{selos}</p>
{nota_pendencia}
<div class="cartao-corpo">
<div class="bloco bloco-porque"><h4>Por que foi apontado</h4><ul>{porque}</ul></div>
<div class="bloco bloco-como"><h4>Como corrigir</h4>{_como_corrigir(c, guia, opcoes)}</div>
</div>
{codigo}
<p class="cartao-rodape">{" ".join(filter(None, rodape))}</p>
</li>"""


def _filtros(problemas: list[dict], opcoes: Opcoes) -> str:
    def conta(chave: str, valor: str) -> int:
        return sum(1 for c in problemas if c.get(chave) == valor)

    escolhas = [("tudo", "Todos", len(problemas))]
    escolhas += [
        (SITUACOES[s][0], SITUACOES[s][2], conta("situacao", s))
        for s in PROBLEMAS
        if conta("situacao", s)
    ]
    botoes = "".join(
        f'<button type="button" data-ver="{v}" aria-pressed="{str(v == "tudo").lower()}">'
        f"{escape(t)} <b>{n}</b></button>"
        for v, t, n in escolhas
    )
    classes = "".join(
        f'<option value="{k}">{escape(v)}</option>'
        for k, v in CLASSIFICACOES.items()
        if conta("classificacao", k)
    )
    conhecidas = ""
    if any(c.get("pendencia") for c in problemas):
        conhecidas = (
            '<label class="alternar"><input type="checkbox" data-esconder-conhecidas>'
            "<span>Esconder pendências conhecidas</span></label>"
        )
    return f"""<div class="controles so-js">
<div class="segmentos" role="group" aria-label="Filtrar por situação">{botoes}</div>
<label>Classificação<select data-classe-filtro><option value="">Todas</option>{classes}
</select></label>
<label class="largo">Buscar critério<input type="search" data-busca-item
 placeholder="Número, nome ou base legal" autocomplete="off"></label>
{conhecidas}
</div>
{'<p class="progresso so-js" aria-live="polite" data-progresso></p>'
 if opcoes.marcacoes_locais else ""}"""


def _sem_apontamento(criterios: list[dict], matriz: Matriz | None) -> str:
    ok = sorted(
        (c for c in criterios if c.get("situacao") in (ATENDE, FORA_DA_MATRIZ)),
        key=lambda c: _numero(c["numero"]),
    )
    if not ok:
        return ""
    itens = []
    for c in ok:
        notas = [escape(a) for a in c.get("alertas") or []]
        if c.get("pendencia") and c.get("situacao") == ATENDE:
            notas.append("registrado como pendência, mas sem apontamento: pode sair da lista")
        nota = f'<small>{"; ".join(notas)}</small>' if notas else ""
        situacao = SITUACOES[c["situacao"]]
        itens.append(
            f'<li id="{_ident(c["numero"])}"><i class="ponto p-{situacao[0]}" aria-hidden="true">'
            f'</i><span class="numero">{escape(c["numero"])}</span>'
            f"<span>{escape(c.get('rotulo') or '')}{nota}</span>"
            f'<span class="oculto">{situacao[1]}</span></li>'
        )
    return f"""<section aria-labelledby="t-ok">
<div class="titulo-secao">
<h2 id="t-ok">Sem apontamento <small>{len(ok)}</small></h2>
<p>As marcações esperadas foram encontradas. Isso não garante que o conteúdo esteja completo:
confira os elementos mínimos de cada um.</p>
</div>
<ul class="lista-ok">{"".join(itens)}</ul>
</section>"""


def _rodape_tecnico(dados: dict) -> str:
    paginas = dados.get("paginas") or {}
    linhas = "".join(
        f"<li>{ancora(u, u)}{'' if estado == 'ok' else f' (não abriu: {escape(estado)})'}</li>"
        for u, estado in paginas.items()
    )
    limites = "".join(f"<li>{escape(t)}</li>" for t in NAO_CONFERE)
    return f"""<section class="limites" aria-labelledby="t-limites">
<h2 id="t-limites">O que o Radar não confere</h2>
<ul>{limites}</ul>
</section>
<details class="paginas"><summary>Páginas consultadas ({len(paginas)})</summary>
<ul>{linhas}</ul></details>"""


# --- montagem -----------------------------------------------------------------


def aplicar_pendencias(dados: dict, pendencias: dict[str, Pendencia] | None) -> dict:
    """Troca as pendências guardadas no JSON pelas do arquivo atual.

    Sem arquivo (None), mantém as do JSON. Arquivo vazio ({}) limpa todas.
    """
    if pendencias is None:
        return dados
    novo = dict(dados)
    novo["criterios"] = [
        {
            **c,
            "pendencia": (
                pendencias[c["numero"]].como_dict() if c.get("numero") in pendencias else None
            ),
        }
        for c in dados.get("criterios") or []
    ]
    return novo


def plano_corpo(dados: dict, matriz: Matriz | None = None, opcoes: Opcoes | None = None) -> str:
    """Conteúdo do relatório, sem a moldura da página. Todo texto já sai escapado."""
    opcoes = opcoes or Opcoes()
    criterios = [c for c in dados.get("criterios") or [] if c.get("situacao") in SITUACOES]
    por_numero = {c.numero: c for c in matriz.criterios} if matriz else {}
    fonte = matriz.fonte if matriz else ""
    conta = {s: sum(c["situacao"] == s for c in criterios) for s in SITUACOES}
    capa = _capa(dados, conta, fonte, opcoes) if opcoes.com_capa else ""

    if dados.get("erro"):
        return f"""{capa}
<div class="largura"><p class="alerta"><strong>Não foi possível verificar.</strong>
{escape(dados["erro"])}</p></div>"""

    problemas = sorted(
        (c for c in criterios if c["situacao"] in PROBLEMAS),
        key=lambda c: (
            ORDEM_CLASSE.get(c.get("classificacao"), 9),
            ORDEM_SITUACAO[c["situacao"]],
            _numero(c["numero"]),
        ),
    )
    if problemas:
        cartoes = "".join(
            _cartao(c, por_numero.get(c["numero"]), matriz, fonte, opcoes) for c in problemas
        )
        lista = f"""{_filtros(problemas, opcoes)}
<ol class="cartoes">{cartoes}</ol>
<p class="vazio" hidden>Nenhum critério corresponde aos filtros.</p>"""
    else:
        lista = '<p class="tudo-certo">Nenhum apontamento. Confira o conteúdo no Invoker.</p>'

    nota = (
        " As caixas de marcar ficam salvas só neste navegador."
        if opcoes.marcacoes_locais
        else " Depois de corrigir, rode uma nova verificação para confirmar."
    )
    chave = escape(f"{dados.get('portal') or dados.get('sitio')}|{dados.get('avaliado_em')}")
    return f"""{capa}
<div class="largura" data-plano="{chave}">
{_sinais(dados, criterios)}
{_mapa(criterios, matriz)}
<section aria-labelledby="t-corrigir">
<div class="titulo-secao">
<h2 id="t-corrigir">O que corrigir <small>{len(problemas)}</small></h2>
<p>Em ordem de prioridade: essenciais, depois obrigatórios, depois recomendados.{nota}</p>
</div>
{lista}
</section>
{_sem_apontamento(criterios, matriz)}
{_rodape_tecnico(dados)}
</div>"""


def plano_html(dados: dict, matriz: Matriz | None = None) -> str:
    """Página completa do relatório, para abrir como arquivo."""
    titulo = f"Plano PETP: {dados.get('nome') or 'unidade'} | {NOME_PRODUTO}"
    menu = [
        (ARQUIVO, "Plano", True),
        ("#t-mapa", "Mapa", False),
        ("#t-corrigir", "O que corrigir", False),
        ("#t-ok", "Sem apontamento", False),
    ]
    return pagina(titulo, plano_corpo(dados, matriz), menu, [AVISO_PETP], "plano", ARQUIVO)


def gerar_plano(json_plano: Path | dict, matriz: Matriz | None, saida: Path,
                pendencias: dict[str, Pendencia] | None = None) -> list[Path]:
    """Grava `plano-petp.html` (e o CSS, JS e ícone) na pasta `saida`."""
    if isinstance(json_plano, dict):
        dados = json_plano
    else:
        dados = json.loads(Path(json_plano).read_text(encoding="utf-8"))
    dados = aplicar_pendencias(dados, pendencias)
    arquivos = arquivos_fixos()
    arquivos[ARQUIVO] = plano_html(dados, matriz)
    arquivos["plano-petp.json"] = json.dumps(dados, ensure_ascii=False, indent=2)
    return gravar(saida, arquivos)
