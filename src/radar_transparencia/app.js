// Só filtra, imprime, copia e guarda marcações. Todo o conteúdo já vem pronto no HTML.
"use strict";

document.documentElement.classList.add("js");

const todos = (seletor) => Array.from(document.querySelectorAll(seletor));
const um = (seletor) => document.querySelector(seletor);
const simples = (texto) =>
  texto.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();

function filtrarOrgaos() {
  const filtros = todos("[data-filtro]");
  if (!filtros.length) return;
  const linhas = todos(".matriz tbody tr");
  const aplicar = () => {
    let visiveis = 0;
    for (const linha of linhas) {
      linha.hidden = !filtros.every((campo) => {
        const chave = campo.dataset.filtro;
        if (!campo.value) return true;
        return chave === "nome"
          ? linha.dataset.nome.includes(simples(campo.value))
          : linha.dataset[chave] === campo.value;
      });
      if (!linha.hidden) visiveis += 1;
    }
    um(".contador").textContent = `${visiveis} ${visiveis === 1 ? "órgão" : "órgãos"}`;
    um(".rolagem").hidden = visiveis === 0;
    um(".vazio").hidden = visiveis !== 0;
  };
  for (const campo of filtros) campo.addEventListener("input", aplicar);
  aplicar();
}

function filtrarItens() {
  const botoes = todos("[data-ver]");
  if (!botoes.length || um(".cartoes")) return;
  const temas = todos("[data-tema]");
  const busca = um("[data-busca-item]");
  const itens = todos(".lista [data-estado]");
  let ver = "tudo";
  let tema = null;

  const aplicar = () => {
    const termo = simples(busca.value);
    let visiveis = 0;
    for (const item of itens) {
      const { estado, categoria } = item.dataset;
      const passaEstado = ver === "tudo" || ver === estado || (ver === "falta" && estado !== "link");
      item.hidden =
        !passaEstado ||
        (tema !== null && categoria !== tema) ||
        !item.dataset.busca.includes(termo);
      if (!item.hidden) visiveis += 1;
    }
    for (const secao of todos(".lista section")) {
      secao.hidden = !secao.querySelector("[data-estado]:not([hidden])");
    }
    um(".vazio").hidden = visiveis !== 0;
    for (const b of botoes) b.setAttribute("aria-pressed", String(b.dataset.ver === ver));
    for (const b of temas) b.setAttribute("aria-pressed", String(b.dataset.tema === tema));
  };

  for (const b of botoes) {
    b.addEventListener("click", () => {
      ver = b.dataset.ver;
      aplicar();
    });
  }
  for (const b of temas) {
    b.addEventListener("click", () => {
      tema = tema === b.dataset.tema ? null : b.dataset.tema;
      aplicar();
    });
  }
  busca.addEventListener("input", aplicar);
}

// --- plano do PETP -------------------------------------------------------------

// Guarda as caixas marcadas só neste navegador. Sem armazenamento, tudo segue funcionando.
function memoria(chave) {
  let salvo = {};
  try {
    salvo = JSON.parse(localStorage.getItem(chave) || "{}") || {};
  } catch {
    salvo = {};
  }
  return {
    ler: (id) => salvo[id] === true,
    gravar: (id, valor) => {
      if (valor) salvo[id] = true;
      else delete salvo[id];
      try {
        localStorage.setItem(chave, JSON.stringify(salvo));
      } catch {
        /* navegador sem armazenamento: as marcações valem só até fechar a página */
      }
    },
  };
}

function filtrarPlano() {
  const raiz = um("[data-plano]");
  const cartoes = todos(".cartao");
  if (!raiz || !cartoes.length) return;
  const botoes = todos("[data-ver]");
  const classe = um("[data-classe-filtro]");
  const busca = um("[data-busca-item]");
  const conhecidas = um("[data-esconder-conhecidas]");
  const progresso = um("[data-progresso]");
  let ver = "tudo";

  const aplicar = () => {
    const termo = simples(busca ? busca.value : "");
    let visiveis = 0;
    for (const cartao of cartoes) {
      const d = cartao.dataset;
      cartao.hidden =
        (ver !== "tudo" && d.situacao !== ver) ||
        (classe && classe.value && d.classe !== classe.value) ||
        (conhecidas && conhecidas.checked && d.conhecida === "sim") ||
        !simples(d.busca).includes(termo);
      if (!cartao.hidden) visiveis += 1;
    }
    for (const b of botoes) b.setAttribute("aria-pressed", String(b.dataset.ver === ver));
    um(".vazio").hidden = visiveis !== 0;
  };

  for (const b of botoes) {
    b.addEventListener("click", () => {
      ver = b.dataset.ver;
      aplicar();
    });
  }
  for (const campo of [classe, busca, conhecidas]) {
    if (campo) campo.addEventListener("input", aplicar);
  }

  const guardado = memoria(`radar-plano:${raiz.dataset.plano}`);
  const contar = () => {
    const feitos = cartoes.filter((c) => c.classList.contains("feito")).length;
    if (progresso) {
      progresso.textContent = feitos
        ? `${feitos} de ${cartoes.length} marcados como resolvidos neste navegador.`
        : `Marque "Resolvido" à medida que corrigir. Fica salvo só neste navegador.`;
    }
  };
  for (const caixa of todos("[data-marcar]")) {
    const id = caixa.dataset.marcar;
    caixa.checked = guardado.ler(id);
    const cartao = caixa.closest(".cartao");
    const ehResolvido = id.endsWith(":resolvido");
    if (ehResolvido && cartao) cartao.classList.toggle("feito", caixa.checked);
    caixa.addEventListener("change", () => {
      guardado.gravar(id, caixa.checked);
      if (ehResolvido && cartao) cartao.classList.toggle("feito", caixa.checked);
      contar();
    });
  }
  contar();
  aplicar();
}

function copiarCodigo() {
  for (const botao of todos("[data-copiar]")) {
    botao.addEventListener("click", async () => {
      const codigo = botao.closest(".codigo").querySelector("code");
      try {
        await navigator.clipboard.writeText(codigo.textContent);
        botao.textContent = "Copiado";
      } catch {
        // sem permissão de área de transferência: seleciona o texto para copiar à mão
        const faixa = document.createRange();
        faixa.selectNodeContents(codigo);
        const selecao = window.getSelection();
        selecao.removeAllRanges();
        selecao.addRange(faixa);
        botao.textContent = "Selecionado";
      }
      botao.classList.add("copiado");
      setTimeout(() => {
        botao.textContent = "Copiar";
        botao.classList.remove("copiado");
      }, 1800);
    });
  }
}

for (const botao of todos("[data-imprimir]")) {
  botao.addEventListener("click", () => window.print());
}

filtrarOrgaos();
filtrarItens();
filtrarPlano();
copiarCodigo();
