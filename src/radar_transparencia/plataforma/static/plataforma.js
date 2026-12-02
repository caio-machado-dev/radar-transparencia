// Comportamentos da plataforma. Todas as páginas funcionam sem JavaScript; aqui só melhora.
"use strict";

document.documentElement.classList.add("js");
const todos = (seletor, raiz = document) => Array.from(raiz.querySelectorAll(seletor));
const simples = (texto) =>
  (texto || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();

// --- alto contraste (lembrado neste navegador) ---------------------------------------
const botaoContraste = document.querySelector("[data-contraste]");
const lerPreferencia = () => {
  try { return localStorage.getItem("radar-contraste") === "1"; } catch { return false; }
};
const aplicarContraste = (ligado) => {
  document.documentElement.classList.toggle("contraste", ligado);
  if (botaoContraste) botaoContraste.setAttribute("aria-pressed", String(ligado));
};
aplicarContraste(lerPreferencia());
if (botaoContraste) {
  botaoContraste.addEventListener("click", () => {
    const ligado = !document.documentElement.classList.contains("contraste");
    aplicarContraste(ligado);
    try { localStorage.setItem("radar-contraste", ligado ? "1" : "0"); } catch { /* sem armazenamento */ }
  });
}

// --- menu lateral no celular ---------------------------------------------------------
const botaoMenu = document.querySelector("[data-menu]");
const menu = document.getElementById("menu");
if (botaoMenu && menu) {
  botaoMenu.addEventListener("click", () => {
    const aberto = menu.classList.toggle("aberta");
    botaoMenu.setAttribute("aria-expanded", String(aberto));
  });
}

// --- confirmação antes de ações destrutivas -------------------------------------------
for (const formulario of todos("form[data-confirmar]")) {
  formulario.addEventListener("submit", (evento) => {
    if (!window.confirm(formulario.dataset.confirmar)) evento.preventDefault();
  });
}

// --- lista + detalhe dos apontamentos -------------------------------------------------
const mestre = document.querySelector("[data-mestre-detalhe]");
if (mestre) {
  const links = todos("[data-item]", mestre);
  const detalhes = todos(".detalhe", mestre);
  const telaEstreita = () => window.matchMedia("(max-width: 70rem)").matches;
  const selecionar = (id, rolar) => {
    for (const link of links) {
      const ativo = link.dataset.item === id;
      link.classList.toggle("ativo", ativo);
      if (ativo) link.setAttribute("aria-current", "true");
      else link.removeAttribute("aria-current");
    }
    for (const detalhe of detalhes) detalhe.classList.toggle("ativo", detalhe.id === id);
    const alvo = document.getElementById(id);
    if (rolar && alvo && telaEstreita()) alvo.scrollIntoView({ block: "start" });
  };
  for (const link of links) {
    link.addEventListener("click", (evento) => {
      evento.preventDefault();
      selecionar(link.dataset.item, true);
      history.replaceState(null, "", link.href);
    });
  }
  const inicial = location.hash.slice(1);
  if (inicial && document.getElementById(inicial)) selecionar(inicial, false);

  const busca = document.querySelector("[data-busca-lista]");
  const semResultado = mestre.querySelector("[data-sem-resultado]");
  if (busca) {
    busca.addEventListener("input", () => {
      const termo = simples(busca.value);
      let visiveis = 0;
      for (const link of links) {
        const passa = simples(link.dataset.busca).includes(termo);
        link.hidden = !passa;
        if (passa) visiveis += 1;
      }
      for (const grupo of todos(".grupo-lista", mestre)) grupo.hidden = Boolean(termo);
      if (semResultado) semResultado.hidden = visiveis !== 0;
    });
  }
}

// --- copiar o exemplo de código -------------------------------------------------------
for (const botao of todos("[data-copiar]")) {
  botao.addEventListener("click", async () => {
    const codigo = botao.closest(".codigo").querySelector("code");
    try {
      await navigator.clipboard.writeText(codigo.textContent);
      botao.textContent = "Copiado";
    } catch {
      const faixa = document.createRange();
      faixa.selectNodeContents(codigo);
      const selecao = window.getSelection();
      selecao.removeAllRanges();
      selecao.addRange(faixa);
      botao.textContent = "Selecionado";
    }
    botao.classList.add("copiado");
    setTimeout(() => { botao.textContent = "Copiar"; botao.classList.remove("copiado"); }, 1800);
  });
}

// --- verificação em andamento: acompanha e recarrega ao terminar ---------------------
const aguardando = document.querySelector("[data-situacao-url]");
if (aguardando && aguardando.querySelector("[data-paginas]")) {
  const paginas = aguardando.querySelector("[data-paginas]");
  const titulo = aguardando.querySelector("[data-titulo-status]");
  let espera = 4000;
  const consultar = async () => {
    try {
      const resposta = await fetch(aguardando.dataset.situacaoUrl, {
        headers: { Accept: "application/json" },
      });
      if (resposta.redirected || !resposta.ok) { window.location.reload(); return; }
      const dados = await resposta.json();
      paginas.textContent = String(dados.paginas);
      if (titulo) titulo.textContent = dados.status === "fila" ? "Na fila" : "Verificando o portal";
      for (const etapa of todos("[data-etapa]", aguardando)) {
        const ordem = ["fila", "rodando"];
        const posicao = ordem.indexOf(etapa.dataset.etapa);
        const atual = ordem.indexOf(dados.status);
        etapa.classList.toggle("feita", posicao < atual);
        etapa.classList.toggle("atual", posicao === atual);
      }
      if (!dados.em_andamento) { window.location.reload(); return; }
      espera = 4000;
    } catch {
      espera = Math.min(espera * 2, 30000);
    }
    setTimeout(consultar, espera);
  };
  setTimeout(consultar, espera);
}

// --- avisos de sucesso somem sozinhos ------------------------------------------------
for (const aviso of todos(".avisos .alerta-ok")) setTimeout(() => aviso.remove(), 6000);
