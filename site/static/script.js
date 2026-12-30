{
  const um = (s, e = document) => e.querySelector(s);
  const todos = (s, e = document) => [...e.querySelectorAll(s)];
  const raiz = document.documentElement;
  const calmo = matchMedia("(prefers-reduced-motion: reduce)");

  /* ---------- topo e menu do celular ---------- */
  const topo = um(".topo"), menu = um(".menu"), nav = um("#nav");
  const abrirMenu = (sim) => { menu.setAttribute("aria-expanded", sim); nav.classList.toggle("aberto", sim); };
  menu.addEventListener("click", () => abrirMenu(menu.getAttribute("aria-expanded") !== "true"));
  nav.addEventListener("click", () => abrirMenu(false));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && nav.classList.contains("aberto")) { abrirMenu(false); menu.focus(); }
  });
  document.addEventListener("click", (e) => { if (!topo.contains(e.target)) abrirMenu(false); });
  const rolou = () => topo.classList.toggle("rolou", scrollY > 8);
  addEventListener("scroll", rolou, { passive: true });
  rolou();

  /* ---------- cor de destaque (lembrada na próxima visita) ---------- */
  const bolas = todos("[data-cor]");
  const pintar = (cor) => {
    raiz.style.setProperty("--cor", cor);
    bolas.forEach((b) => b.setAttribute("aria-pressed", b.dataset.cor === cor));
  };
  bolas.forEach((b) => b.addEventListener("click", () => {
    pintar(b.dataset.cor);
    try { localStorage.setItem("cor", b.dataset.cor); } catch { /* sem armazenamento: vale só agora */ }
  }));
  try {
    const salva = localStorage.getItem("cor");
    if (bolas.some((b) => b.dataset.cor === salva)) pintar(salva);
  } catch { /* idem */ }

  /* ---------- copiar o comando ---------- */
  const aviso = um(".aviso");
  let timer;
  const avisar = (texto) => {
    aviso.textContent = texto;
    aviso.classList.add("ver");
    clearTimeout(timer);
    timer = setTimeout(() => aviso.classList.remove("ver"), 2600);
  };
  const copiar = async (texto) => {
    try {
      await navigator.clipboard.writeText(texto);
      return true;
    } catch {
      const area = document.createElement("textarea");   // navegador antigo ou página sem HTTPS
      area.value = texto;
      document.body.append(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      return ok;
    }
  };
  todos(".comando").forEach((bloco) => um("button", bloco).addEventListener("click", async () => {
    avisar(await copiar(bloco.dataset.copiar) ? "Copiado. Cole no terminal com Ctrl+Shift+V"
      : "Não deu para copiar. Selecione o comando e copie à mão.");
  }));

  /* ---------- abas "Por dentro do app" ---------- */
  const abas = todos("[role=tab]");
  const mostrar = (aba, focar) => {
    abas.forEach((a) => {
      const sim = a === aba;
      a.setAttribute("aria-selected", sim);
      a.tabIndex = sim ? 0 : -1;
      um("#" + a.getAttribute("aria-controls")).classList.toggle("ativa", sim);
    });
    if (focar) aba.focus();
  };
  abas.forEach((a, i) => {
    a.addEventListener("click", () => mostrar(a));
    a.addEventListener("keydown", (e) => {
      const passo = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (passo) mostrar(abas[(i + passo + abas.length) % abas.length], true);
    });
  });
  mostrar(abas[0]);

  /* ---------- perfil de RAM ---------- */
  const tabela = um("table[data-col]"), rams = todos(".ram button");
  rams.forEach((b) => b.addEventListener("click", () => {
    tabela.dataset.col = b.dataset.col;
    rams.forEach((r) => r.setAttribute("aria-pressed", r === b));
  }));

  /* ---------- ventoinha: as curvas do processador de PERFIS, em ventoinhas.py ---------- */
  const CURVAS = {
    silencioso: [[30, 20], [50, 25], [65, 40], [75, 65], [85, 100]],
    equilibrado: [[30, 25], [45, 30], [60, 50], [72, 75], [82, 100]],
    desempenho: [[30, 35], [45, 45], [58, 65], [68, 85], [78, 100]],
    maximo: [[30, 100], [100, 100]],
  };
  const temp = um("#temp"), helice = um(".helice g"), ponto = um(".ponto");
  let perfil = "equilibrado", giro = 0;
  const naCurva = (t) => {
    if (t >= 90) return 100;      // a trava de emergência do app
    const c = CURVAS[perfil];
    for (let i = 1; i < c.length; i++) {
      const [t0, p0] = c[i - 1], [t1, p1] = c[i];
      if (t <= t1) return p0 + (p1 - p0) * (t - t0) / (t1 - t0);
    }
    return 100;
  };
  // sempre um ponto por grau, para o CSS conseguir animar de uma curva para outra
  const desenhar = () => {
    const linha = Array.from({ length: 71 }, (_, i) => `${i * 10} ${100 - naCurva(30 + i)}`).join("L");
    um(".linha").setAttribute("d", "M" + linha);
    um(".area").setAttribute("d", `M${linha}L700 100L0 100Z`);
  };
  const ler = () => {
    const t = +temp.value;
    giro = naCurva(t);
    um("#giro").textContent = `${Math.round(giro)}%`;
    um("#graus").textContent = `${t} °C`;
    ponto.style.left = `${(t - 30) / 0.7}%`;
    ponto.style.top = `${100 - giro}%`;
  };
  temp.addEventListener("input", ler);
  const perfis = todos("[data-perfil]");
  perfis.forEach((b) => b.addEventListener("click", () => {
    perfil = b.dataset.perfil;
    perfis.forEach((p) => p.setAttribute("aria-pressed", p === b));
    desenhar();
    ler();
  }));
  desenhar();
  ler();

  // a hélice acelera e freia aos poucos, e só gira enquanto aparece na tela
  let angulo = 0, vel = 0, antes = 0, quadro = 0;
  const girar = (agora) => {
    const dt = Math.min(agora - antes, 50) / 1000;
    antes = agora;
    vel += (giro * 7 - vel) * Math.min(dt * 3, 1);
    angulo = (angulo + vel * dt) % 360;
    helice.style.transform = `rotate(${angulo}deg)`;
    quadro = requestAnimationFrame(girar);
  };
  const vigiaHelice = new IntersectionObserver(([e]) => {
    cancelAnimationFrame(quadro);
    if (e.isIntersecting && !calmo.matches) { antes = performance.now(); quadro = requestAnimationFrame(girar); }
  });
  vigiaHelice.observe(um(".helice"));

  /* ---------- seções surgem ao rolar (só as que ainda estão abaixo da tela) ---------- */
  const vigia = new IntersectionObserver((lista) => lista.forEach((e) => {
    if (e.isIntersecting || e.boundingClientRect.top < 0) { e.target.classList.remove("espera"); vigia.unobserve(e.target); }
  }), { rootMargin: "0px 0px -8% 0px" });
  todos(".surge").forEach((el) => {
    if (el.getBoundingClientRect().top > innerHeight) { el.classList.add("espera"); vigia.observe(el); }
  });
}
