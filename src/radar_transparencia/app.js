// Só filtra, imprime e destaca. Todo o conteúdo já vem pronto no HTML.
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
  if (!botoes.length) return;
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

for (const botao of todos("[data-imprimir]")) {
  botao.addEventListener("click", () => window.print());
}

filtrarOrgaos();
filtrarItens();
