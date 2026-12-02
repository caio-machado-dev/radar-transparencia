"""Relatório do PETP: o que falta no portal, por quê e como corrigir."""

from __future__ import annotations

import json
from datetime import datetime

from radar_transparencia.marca import NOME_PRODUTO
from radar_transparencia.pendencias import Pendencia, descrever
from radar_transparencia.petp import (
    ATENDE,
    CONFERIR,
    FORA_DA_MATRIZ,
    PENDENTE,
    SEM_SECAO,
    AvaliacaoPETP,
    Matriz,
    ResultadoPETP,
    resumo,
)

AVISO_PETP = (
    "Triagem automática feita pelo Radar Transparência, projeto independente sem vínculo com o "
    "TCE-SE. Não calcula o índice oficial nem substitui a avaliação do Serigy: antes de dar um "
    "item por resolvido, confirme na homologação do Invoker (Portal do TCE, menu Serigy)."
)
SITUACOES = {
    ATENDE: "Marcações encontradas",
    PENDENTE: "Pendente",
    CONFERIR: "Conferir no detalhamento",
    SEM_SECAO: "Seção não abriu",
    FORA_DA_MATRIZ: "Não se aplica a esta matriz",
}
CLASSIFICACOES = {
    "essencial": "Essencial",
    "obrigatoria": "Obrigatória",
    "recomendada": "Recomendada",
}
ORDEM_CLASSE = {"essencial": 0, "obrigatoria": 1, "recomendada": 2}
ORDEM_SITUACAO = {SEM_SECAO: 0, PENDENTE: 1, CONFERIR: 2, ATENDE: 3, FORA_DA_MATRIZ: 4}
NAO_OCORRENCIA = (
    "Se o fato não ocorreu no período, publique na mesma seção uma declaração expressa com o "
    "período coberto e a data de atualização (ex.: \"Não houve ocorrências de janeiro de 2024 a "
    "novembro de 2026. Atualizado em 01/12/2026.\"). Seção vazia ou link sem conteúdo não "
    "atende (cartilha, p. 19)."
)


def _numero(r: ResultadoPETP) -> tuple[int, int]:
    a, b = r.criterio.numero.split(".")
    return int(a), int(b)


def _ordem_prioridade(r: ResultadoPETP):
    return (ORDEM_CLASSE.get(r.criterio.classificacao, 9), ORDEM_SITUACAO[r.situacao], _numero(r))


def _celula(texto: str) -> str:
    return texto.replace("|", "\\|").replace("\n", " ")


def _exemplo(r: ResultadoPETP, schema: str) -> str:
    linhas = [f'<div serigySchema="{schema}">']
    for a in r.faltando:
        valor = "dd/mm/aaaa" if a.marcacao.item == "dataUltimaAtualizacao" else "..."
        linhas.append(f'  <span serigyItem="{a.marcacao.item}">{valor}</span>')
    linhas.append("</div>")
    return "\n".join(linhas)


def _detalhe(r: ResultadoPETP, matriz: Matriz, pendencia: Pendencia | None = None) -> list[str]:
    c = r.criterio
    schema = matriz.dimensoes[c.dimensao].schema
    saida = [
        f"### {c.numero} {c.rotulo}",
        "",
        f"**{CLASSIFICACOES.get(c.classificacao, c.classificacao)}, "
        f"{SITUACOES[r.situacao].lower()}.** {c.pergunta}",
        "",
    ]
    if pendencia:
        saida += [f"> **Pendência conhecida:** {descrever(pendencia)}", ""]
    saida += [
        "**Por que foi apontado**",
        "",
        *(f"- {p}" for p in r.problemas or ["Sem detalhe adicional."]),
        *(f"- Atenção: {a}" for a in r.alertas),
        "",
        "**Como corrigir**",
        "",
        f"- {c.orientacao}",
    ]
    secoes = sorted(set(r.secoes.values()))
    if secoes:
        saida.append("- Seção esperada: " + ", ".join(secoes))
    if r.faltando:
        saida.append("- Publique e marque estes elementos:")
        vistos = set()
        for a in r.faltando:
            chave = (a.marcacao.item, a.url)
            if chave in vistos:
                continue
            vistos.add(chave)
            grupo = f" (alternativa {a.marcacao.grupo})" if a.marcacao.grupo else ""
            saida.append(f"  - [ ] {a.marcacao.descricao} (`{a.marcacao.item}`){grupo}, em {a.url}")
        if any(a.marcacao.grupo for a in r.faltando):
            saida.append("  - Basta uma das alternativas completa.")
    if c.filtro_minimo:
        saida.append(f"- Filtro mínimo exigido: {c.filtro_minimo}.")
    if c.atualidade_dias:
        saida.append(f"- Atualidade: a informação mais recente pode ter no máximo "
                     f"{c.atualidade_dias} dias, com a data da última atualização na página.")
    elif c.atualidade:
        saida.append(f"- Atualidade: {c.atualidade}")
    if "série histórica" in c.itens_verificacao:
        saida.append("- Série histórica: manter os 3 exercícios anteriores ao da consulta.")
    if "gravação de relatórios" in c.itens_verificacao:
        saida.append("- Gravação: permitir baixar o resultado em formato editável (CSV, XLSX, "
                     "ODS, JSON ou similar), além do PDF se quiser.")
    if len(c.itens_verificacao) > 1:
        saida.append(f"- {NAO_OCORRENCIA}")
    if r.faltando:
        saida += ["", "Exemplo de marcação (ajuste ao seu HTML):", "", "```html",
                  _exemplo(r, schema), "```"]
    saida += [
        "",
        f"Base legal: {c.fundamentacao.rstrip(' .,;')}. "
        f"Itens avaliados: {', '.join(c.itens_verificacao)}. "
        f"Cartilha PETP 2026, p. {c.pagina}.",
        "",
    ]
    return saida


def para_markdown_petp(
    avaliacao: AvaliacaoPETP, matriz: Matriz, pendencias: dict[str, Pendencia] | None = None
) -> str:
    pendencias = pendencias or {}
    try:
        quando = datetime.fromisoformat(avaliacao.avaliado_em).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        quando = avaliacao.avaliado_em
    linhas = [
        f"# Plano de adequação ao PETP 2026: {avaliacao.nome}",
        "",
        f"- Site: {avaliacao.sitio}",
        f"- Portal da transparência: {avaliacao.portal}",
        f"- Verificado em: {quando}",
        f"- Matriz considerada: {avaliacao.matriz_nome.split('(')[0].strip()}, "
        f"Matriz {avaliacao.matriz_numero}",
        "",
        f"> {AVISO_PETP}",
        "",
    ]
    if avaliacao.erro:
        linhas += ["## Não foi possível verificar", "", avaliacao.erro, ""]
        return "\n".join(linhas)

    conta = resumo(avaliacao)
    aplicaveis = len(avaliacao.resultados) - conta[FORA_DA_MATRIZ]
    essenciais = [r for r in avaliacao.resultados if r.criterio.classificacao == "essencial"]
    essenciais_ruins = [r for r in essenciais if r.situacao not in (ATENDE, FORA_DA_MATRIZ)]
    linhas += [
        "## Resumo",
        "",
        f"De {aplicaveis} critérios aplicáveis:",
        "",
        f"- {conta[ATENDE]} sem apontamento (todas as marcações encontradas)",
        f"- {conta[PENDENTE]} pendentes (falta marcação, dado desatualizado ou histórico "
        "incompleto)",
        f"- {conta[CONFERIR]} para conferir no detalhamento que abre com clique",
        f"- {conta[SEM_SECAO]} com a seção fora do ar ou ausente no caminho esperado",
        "",
    ]
    if essenciais_ruins:
        linhas.append(
            f"**Atenção aos essenciais:** {len(essenciais_ruins)} de {len(essenciais)} critérios "
            "essenciais têm apontamento ("
            + ", ".join(r.criterio.numero for r in essenciais_ruins)
            + "). Se um essencial não for atendido, a unidade perde o selo mesmo com índice "
            "acima de 75% (cartilha, p. 18)."
        )
    else:
        linhas.append(
            f"**Essenciais:** os {len(essenciais)} critérios essenciais tiveram todas as "
            "marcações encontradas. Ainda assim, confira o conteúdo no Invoker."
        )
    if avaliacao.invoker:
        hash_invoker = "encontrado na página principal do site ou do portal."
    elif avaliacao.invoker_em_script:
        hash_invoker = (
            "não está no HTML entregue pelo servidor, mas há um hash no código JavaScript da "
            "página, que provavelmente insere a marcação no navegador. Confirme na homologação "
            "do Invoker que o Serigy está lendo o hash (a mensagem de erro seria \"Hash inválido "
            "ou não informado\")."
        )
    else:
        hash_invoker = (
            "não encontrado no site nem na página principal do portal. Sem ele o Serigy não "
            "avalia a URL da unidade (cartilha, p. 16): gere o código em Serigy > Invoker e "
            'publique `<meta serigyItem="invoker" serigyValue="...">` na página principal do '
            "portal."
        )
    linhas += ["", f"**HASH do Invoker:** {hash_invoker}", ""]

    problemas = sorted(
        (r for r in avaliacao.resultados if r.situacao in (PENDENTE, CONFERIR, SEM_SECAO)),
        key=_ordem_prioridade,
    )
    novos = [r for r in problemas if r.criterio.numero not in pendencias]
    conhecidos = [r for r in problemas if r.criterio.numero in pendencias]
    if problemas:
        linhas += [
            "## O que corrigir, por prioridade",
            "",
            "Ordem: essenciais, depois obrigatórios, depois recomendados.",
            "",
        ]
        if pendencias:
            linhas += [
                f"{len(novos)} apontamento(s) novo(s) e {len(conhecidos)} já registrado(s) como "
                "pendência conhecida (veja a seção seguinte).",
                "",
            ]
        if novos:
            linhas += [
                "| Nº | Critério | Classificação | Situação | Principal motivo |",
                "| --- | --- | --- | --- | --- |",
            ]
        for r in novos:
            motivo = r.problemas[0] if r.problemas else ""
            if len(motivo) > 140:
                motivo = motivo[:137].rstrip() + "..."
            linhas.append(
                f"| {r.criterio.numero} | {_celula(r.criterio.rotulo)} | "
                f"{CLASSIFICACOES.get(r.criterio.classificacao, '')} | {SITUACOES[r.situacao]} | "
                f"{_celula(motivo)} |"
            )
        if conhecidos:
            linhas += [
                "",
                "## Pendências conhecidas",
                "",
                "Registradas pela unidade como em andamento ou ainda sem condição de atender.",
                "",
                "| Nº | Critério | Classificação | Justificativa | Previsão |",
                "| --- | --- | --- | --- | --- |",
            ]
            for r in conhecidos:
                p = pendencias[r.criterio.numero]
                linhas.append(
                    f"| {r.criterio.numero} | {_celula(r.criterio.rotulo)} | "
                    f"{CLASSIFICACOES.get(r.criterio.classificacao, '')} | "
                    f"{_celula(p.justificativa)} | {_celula(p.previsao)} |"
                )
        linhas += ["", "## Detalhe dos apontamentos", ""]
        for r in problemas:
            linhas += _detalhe(r, matriz, pendencias.get(r.criterio.numero))

    ok = sorted((r for r in avaliacao.resultados if r.situacao == ATENDE), key=_numero)
    if ok:
        linhas += [
            "## Critérios sem apontamento",
            "",
            "As marcações esperadas foram encontradas. Isso não garante que o conteúdo esteja "
            "completo: confira os elementos mínimos de cada um.",
            "",
        ]
        for r in ok:
            extra = f" ({'; '.join(r.alertas)})" if r.alertas else ""
            if r.criterio.numero in pendencias:
                extra += " (registrado como pendência, mas sem apontamento: pode sair da lista)"
            linhas.append(f"- {r.criterio.numero} {r.criterio.rotulo}{extra}")
        linhas.append("")

    fora = [r for r in avaliacao.resultados if r.situacao == FORA_DA_MATRIZ]
    if fora:
        linhas += [
            f"Fora da Matriz {avaliacao.matriz_numero}: "
            + ", ".join(f"{r.criterio.numero} {r.criterio.rotulo}" for r in fora) + ".",
            "",
        ]

    linhas += [
        "## O que o Radar não confere",
        "",
        "- Se o conteúdo está completo e correto: a ferramenta vê marcações, não lê os dados.",
        "- Se os filtros têm os parâmetros mínimos e se a busca traz resultados relevantes.",
        "- Se PDFs são pesquisáveis e se os links de documentos abrem.",
        "- Conteúdo que só aparece depois de clicar ou de executar JavaScript.",
        "",
        "## Páginas consultadas",
        "",
    ]
    for url, estado in avaliacao.paginas.items():
        linhas.append(f"- {url}" + ("" if estado == "ok" else f" (não abriu: {estado})"))
    linhas += [
        "",
        f"Fontes: [Cartilha PETP 2026]({matriz.fonte}) e "
        f"[documentação do Serigy]({matriz.documentacao}). Gerado por {NOME_PRODUTO}.",
        "",
    ]
    return "\n".join(linhas)


def para_json_petp(
    avaliacao: AvaliacaoPETP, pendencias: dict[str, Pendencia] | None = None
) -> str:
    pendencias = pendencias or {}
    dados = {
        "nome": avaliacao.nome,
        "sitio": avaliacao.sitio,
        "portal": avaliacao.portal,
        "avaliado_em": avaliacao.avaliado_em,
        "matriz": avaliacao.matriz_nome,
        "matriz_numero": avaliacao.matriz_numero,
        "invoker": avaliacao.invoker,
        "invoker_em_script": avaliacao.invoker_em_script,
        "erro": avaliacao.erro or None,
        "resumo": resumo(avaliacao),
        "criterios": [
            {
                "numero": r.criterio.numero,
                "rotulo": r.criterio.rotulo,
                "classificacao": r.criterio.classificacao,
                "situacao": r.situacao,
                "problemas": r.problemas,
                "alertas": r.alertas,
                "faltando": [
                    {
                        "item": a.marcacao.item,
                        "descricao": a.marcacao.descricao,
                        "url": a.url,
                        "grupo": a.marcacao.grupo,
                    }
                    for a in r.faltando
                ],
                "secoes": sorted(set(r.secoes.values())),
                "pendencia": (
                    pendencias[r.criterio.numero].como_dict()
                    if r.criterio.numero in pendencias
                    else None
                ),
                "fundamentacao": r.criterio.fundamentacao,
                "pagina_cartilha": r.criterio.pagina,
            }
            for r in avaliacao.resultados
        ],
        "paginas": avaliacao.paginas,
        "aviso": AVISO_PETP,
    }
    return json.dumps(dados, ensure_ascii=False, indent=2)
