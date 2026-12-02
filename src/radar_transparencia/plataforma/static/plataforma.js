// Comportamentos da plataforma. As páginas funcionam sem JavaScript; aqui só melhora.
"use strict";

// Confirmação antes de ações destrutivas (formulários com data-confirmar).
for (const formulario of document.querySelectorAll("form[data-confirmar]")) {
  formulario.addEventListener("submit", (evento) => {
    if (!window.confirm(formulario.dataset.confirmar)) evento.preventDefault();
  });
}

// Página de verificação em andamento: consulta a situação e recarrega quando terminar.
const aguardando = document.querySelector("[data-situacao-url]");
if (aguardando && aguardando.querySelector("[data-paginas]")) {
  const url = aguardando.dataset.situacaoUrl;
  const paginas = aguardando.querySelector("[data-paginas]");
  const titulo = aguardando.querySelector("[data-titulo-status]");
  let espera = 4000;
  const consultar = async () => {
    try {
      const resposta = await fetch(url, { headers: { Accept: "application/json" } });
      if (resposta.redirected || !resposta.ok) {
        window.location.reload();
        return;
      }
      const dados = await resposta.json();
      paginas.textContent = String(dados.paginas);
      if (titulo) titulo.textContent = dados.status === "fila" ? "Na fila" : "Verificando o portal";
      if (!dados.em_andamento) {
        window.location.reload();
        return;
      }
      espera = 4000;
    } catch {
      espera = Math.min(espera * 2, 30000); // sem rede: tenta de novo com calma
    }
    setTimeout(consultar, espera);
  };
  setTimeout(consultar, espera);
}

// Avisos de sucesso somem sozinhos depois de alguns segundos.
for (const aviso of document.querySelectorAll(".avisos .aviso-ok")) {
  setTimeout(() => aviso.remove(), 6000);
}
