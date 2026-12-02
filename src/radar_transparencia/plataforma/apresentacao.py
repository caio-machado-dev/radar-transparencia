"""Monta, a partir do JSON de uma verificação, os dados que as telas exibem.

Os textos saem crus: o escape é feito pelo Jinja nos templates.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from radar_transparencia.pendencias import Pendencia
from radar_transparencia.petp import ATENDE, CONFERIR, FORA_DA_MATRIZ, PENDENTE, SEM_SECAO, Matriz
from radar_transparencia.plano_web import aplicar_pendencias, guia_criterio
from radar_transparencia.relatorio_petp import CLASSIFICACOES, ORDEM_CLASSE, ORDEM_SITUACAO

# situação: (classe CSS, nome curto, explicação)
SITUACOES = {
    SEM_SECAO: ("critico", "Seção não abriu",
                "A página da seção não existe no caminho esperado ou abre com erro."),
    PENDENTE: ("pendente", "Pendente",
               "Falta marcação, a data está fora do prazo ou o histórico está incompleto."),
    CONFERIR: ("conferir", "Conferir",
               "A marcação pode estar no detalhamento que abre com clique. Confira à mão."),
    ATENDE: ("ok", "Atende", "Todas as marcações esperadas foram encontradas."),
    FORA_DA_MATRIZ: ("fora", "Não se aplica", "Não é cobrado na matriz desta unidade."),
}
PROBLEMAS = (SEM_SECAO, PENDENTE, CONFERIR)
ORDEM_EXIBICAO = (SEM_SECAO, PENDENTE, CONFERIR, ATENDE, FORA_DA_MATRIZ)


def _chave(numero: str) -> tuple[int, ...]:
    try:
        return tuple(int(p) for p in numero.split("."))
    except ValueError:
        return (999,)


def ident(numero: str) -> str:
    return "c-" + numero.replace(".", "-")


@dataclass
class Item:
    numero: str
    rotulo: str
    classificacao: str
    situacao: str
    problemas: list[str]
    alertas: list[str]
    pendencia: dict | None
    guia: dict

    @property
    def id(self) -> str:
        return ident(self.numero)

    @property
    def classe(self) -> str:
        return SITUACOES[self.situacao][0]

    @property
    def nome_situacao(self) -> str:
        return SITUACOES[self.situacao][1]

    @property
    def explicacao(self) -> str:
        return SITUACOES[self.situacao][2]

    @property
    def nome_classificacao(self) -> str:
        return CLASSIFICACOES.get(self.classificacao, self.classificacao)

    @property
    def tem_apontamento(self) -> bool:
        return self.situacao in PROBLEMAS

    @property
    def resumo(self) -> str:
        return self.problemas[0] if self.problemas else self.explicacao


@dataclass
class Dimensao:
    numero: int
    nome: str
    itens: list[Item] = field(default_factory=list)

    @property
    def aplicaveis(self) -> int:
        return sum(1 for i in self.itens if i.situacao != FORA_DA_MATRIZ)

    @property
    def atendidos(self) -> int:
        return sum(1 for i in self.itens if i.situacao == ATENDE)

    @property
    def apontamentos(self) -> int:
        return sum(1 for i in self.itens if i.tem_apontamento)

    @property
    def percentual(self) -> int:
        """Parcela de critérios sem apontamento na dimensão (não é o índice oficial)."""
        return round(100 * self.atendidos / self.aplicaveis) if self.aplicaveis else 100


@dataclass
class Sinal:
    tom: str  # ok | atencao | critico
    titulo: str
    texto: str


@dataclass
class Visao:
    itens: list[Item]
    apontamentos: list[Item]
    dimensoes: list[Dimensao]
    contagem: dict[str, int]
    essenciais: list[Item]
    sinais: list[Sinal]
    paginas: dict[str, str]
    erro: str = ""

    @property
    def total_apontamentos(self) -> int:
        return len(self.apontamentos)

    @property
    def essenciais_com_apontamento(self) -> list[Item]:
        return [i for i in self.essenciais if i.tem_apontamento]

    @property
    def novos(self) -> list[Item]:
        return [i for i in self.apontamentos if not i.pendencia]

    @property
    def conhecidos(self) -> list[Item]:
        return [i for i in self.apontamentos if i.pendencia]

    def item(self, numero: str) -> Item | None:
        return next((i for i in self.itens if i.numero == numero), None)


def _sinais(dados: dict, essenciais: list[Item]) -> list[Sinal]:
    ruins = [i for i in essenciais if i.tem_apontamento]
    if ruins:
        numeros = ", ".join(i.numero for i in ruins)
        essencial = Sinal(
            "critico",
            f"{len(ruins)} de {len(essenciais)} essenciais com apontamento",
            f"Critérios {numeros}. Um essencial não atendido tira o selo, mesmo com índice "
            "acima de 75% (cartilha, p. 18).",
        )
    else:
        essencial = Sinal(
            "ok",
            f"Os {len(essenciais)} essenciais sem apontamento",
            "Todas as marcações dos critérios essenciais foram encontradas.",
        )
    if dados.get("invoker"):
        invoker = Sinal("ok", "HASH do Invoker publicado",
                        "O código de verificação do TCE-SE está na página principal.")
    elif dados.get("invoker_em_script"):
        invoker = Sinal(
            "atencao",
            "HASH do Invoker inserido por JavaScript",
            "O hash não está no HTML entregue pelo servidor. Confirme na homologação do "
            "Invoker que o Serigy consegue lê-lo.",
        )
    else:
        invoker = Sinal(
            "critico",
            "HASH do Invoker não encontrado",
            "Sem ele o Serigy não avalia a unidade (cartilha, p. 16). Gere o código em "
            'Serigy > Invoker e publique <meta serigyItem="invoker" serigyValue="..."> '
            "na página principal do portal.",
        )
    return [essencial, invoker]


def montar_visao(
    dados: dict, matriz: Matriz | None, pendencias: dict[str, Pendencia] | None = None
) -> Visao:
    dados = aplicar_pendencias(dados, pendencias)
    por_numero = {c.numero: c for c in matriz.criterios} if matriz else {}
    fonte = matriz.fonte if matriz else ""
    itens = []
    for c in dados.get("criterios") or []:
        if c.get("situacao") not in SITUACOES:
            continue
        itens.append(
            Item(
                numero=c["numero"],
                rotulo=c.get("rotulo") or "",
                classificacao=c.get("classificacao") or "",
                situacao=c["situacao"],
                problemas=list(c.get("problemas") or []),
                alertas=list(c.get("alertas") or []),
                pendencia=c.get("pendencia"),
                guia=guia_criterio(c, por_numero.get(c["numero"]), matriz, fonte),
            )
        )
    itens.sort(key=lambda i: _chave(i.numero))
    apontamentos = sorted(
        (i for i in itens if i.tem_apontamento),
        key=lambda i: (ORDEM_CLASSE.get(i.classificacao, 9), ORDEM_SITUACAO[i.situacao],
                       _chave(i.numero)),
    )
    dimensoes: dict[int, Dimensao] = {}
    for item in itens:
        numero = item.guia["dimensao"]
        if numero not in dimensoes:
            nome = item.guia["dimensao_nome"] or f"Dimensão {numero}"
            dimensoes[numero] = Dimensao(numero, nome)
        dimensoes[numero].itens.append(item)
    essenciais = [i for i in itens if i.classificacao == "essencial"]
    return Visao(
        itens=itens,
        apontamentos=apontamentos,
        dimensoes=[dimensoes[n] for n in sorted(dimensoes)],
        contagem={s: sum(1 for i in itens if i.situacao == s) for s in SITUACOES},
        essenciais=essenciais,
        sinais=_sinais(dados, essenciais) if itens else [],
        paginas=dict(dados.get("paginas") or {}),
        erro=dados.get("erro") or "",
    )
