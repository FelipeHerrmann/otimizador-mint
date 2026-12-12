// Botões "Copiar" do comando de instalação
const aviso = document.querySelector(".aviso");
let timer;

function mostrarAviso(texto) {
  aviso.textContent = texto;
  aviso.classList.add("ver");
  clearTimeout(timer);
  timer = setTimeout(() => aviso.classList.remove("ver"), 1800);
}

async function copiar(texto) {
  try {
    await navigator.clipboard.writeText(texto);
  } catch {
    // navegadores antigos ou página sem HTTPS
    const area = document.createElement("textarea");
    area.value = texto;
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
}

document.querySelectorAll(".comando").forEach((bloco) => {
  bloco.querySelector("button").addEventListener("click", async () => {
    await copiar(bloco.dataset.copiar);
    mostrarAviso("Comando copiado! Cole no terminal com Ctrl+Shift+V");
  });
});
