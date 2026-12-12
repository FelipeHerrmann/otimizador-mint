// botão "copiar" do comando de instalação
document.querySelectorAll("pre.cmd").forEach((bloco) => {
  const botao = bloco.querySelector("button");
  botao.addEventListener("click", async () => {
    const texto = bloco.dataset.copiar;
    try {
      await navigator.clipboard.writeText(texto);
    } catch {
      const area = document.createElement("textarea");
      area.value = texto;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    botao.textContent = "copiado ✓";
    botao.classList.add("ok");
    setTimeout(() => {
      botao.textContent = "copiar";
      botao.classList.remove("ok");
    }, 1500);
  });
});
