#!/usr/bin/env python3
"""Control Center: ícone na bandeja, perto do relógio.

Mostra a temperatura do processador no próprio ícone e, no menu, a da placa de vídeo. Troca com um clique o modo do
processador, o perfil das ventoinhas, o RGB e o brilho do monitor, e liga o modo jogo (também pelo Ctrl+Alt+J).

    python3 bandeja.py              o ícone (o login abre sozinho quando está ligado)
    python3 bandeja.py --modo-jogo  liga ou desliga o modo jogo e sai (o atalho Ctrl+Alt+J roda isto)
"""
import json
import os
import subprocess
import sys
import threading
import time

AQUI = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, AQUI)
SCRIPT = os.path.join(AQUI, "otimizador-mint.sh")
GUI = os.path.join(AQUI, "otimizador-mint-gui.py")
CACHE = os.path.join(os.path.expanduser("~"), ".cache", "ccfh-bandeja")
APP = "Control Center"

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import controle as ct  # noqa: E402
import ferramentas as fe  # noqa: E402


def notificar(titulo, texto, icone="otimizador-mint"):
    subprocess.run(["notify-send", "-a", APP, "-i", icone, titulo, texto], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def liberar_sudo():
    if subprocess.run(["sudo", "-n", "true"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        return True
    return subprocess.run([SCRIPT, "--autorizar"], stdin=subprocess.DEVNULL, capture_output=True).returncode == 0


def perfil_ram():
    m = next((int(l.split()[1]) for l in open("/proc/meminfo") if l.startswith("MemTotal")), 0)
    return "2gb" if m <= 3_000_000 else "4gb" if m <= 6_000_000 else "8gb" if m <= 12_000_000 else \
        "16gb" if m <= 24_000_000 else "32gb"


def script(itens):
    """Roda itens do script (com a senha, se precisar). True se deu certo."""
    if not liberar_sudo():
        return False
    r = subprocess.run([SCRIPT, "--perfil", perfil_ram(), "--executar", " ".join(itens)],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True)
    return r.returncode == 0 and "[falhou]" not in r.stdout


def gravar_ventoinhas(cfg):
    """Grava a configuração das ventoinhas (o serviço delas lê sozinho a mudança)."""
    try:
        import ventoinhas as v
    except ImportError:
        return False
    if not ct.servico_ventoinhas() or not liberar_sudo():
        return False
    os.makedirs(CACHE, exist_ok=True)
    tmp = os.path.join(CACHE, "ventoinhas.json")
    with open(tmp, "w") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    r = subprocess.run(["sudo", "-n", "install", "-D", "-m", "644", "-o", "root", "-g", "root", tmp, v.CONFIG],
                       capture_output=True)
    os.remove(tmp)
    return r.returncode == 0


def perfil_ventoinhas(perfil):
    """Um perfil pronto vale para todas: as curvas de cada ventoinha saem, senão elas passariam na frente dele."""
    return gravar_ventoinhas({"perfil": perfil, "ventoinhas": {}})


def gpu_watts(cfg):
    """{id: watts} aplicados agora (sem gravar para o boot)."""
    if not cfg or not liberar_sudo():
        return False
    ok = True
    for gid, w in cfg.items():
        r = subprocess.run(["sudo", "-n", "python3", "-I", os.path.join(AQUI, "controle.py"), "--gpu-testar", gid,
                            str(w), "-", "-"], capture_output=True)
        ok = ok and r.returncode == 0
    return ok


def _dnd(ligar=None):
    """O "Não perturbe" do XFCE: lê, ou liga e desliga."""
    base = ["xfconf-query", "-c", "xfce4-notifyd", "-p", "/do-not-disturb"]
    try:
        if ligar is None:
            return subprocess.run(base, capture_output=True, text=True).stdout.strip() == "true"
        subprocess.run(base + ["-n", "-t", "bool", "-s", "true" if ligar else "false"], capture_output=True)
    except OSError:
        pass
    return False


def _guardar(antes):
    os.makedirs(os.path.dirname(ct.MODO_JOGO), exist_ok=True)
    with open(ct.MODO_JOGO + ".tmp", "w") as f:
        json.dump(antes, f)
    os.replace(ct.MODO_JOGO + ".tmp", ct.MODO_JOGO)


def modo_jogo(ligar=None, quieto=False, encerrar=True):
    """Liga ou desliga o modo jogo, com as partes que a pessoa escolheu. Guarda o estado de antes de cada parte que
    mudou, e ao desligar devolve só essas. Um jogo com perfil próprio usa o dele. Desligar encerra também a sessão do
    XRay, que mostra o relatório (encerrar=False: quem chamou é o próprio XRay). Devolve o estado novo."""
    if ligar is None:
        ligar = not ct.modo_jogo_ativo()
    if not ligar:
        estava = ct.modo_jogo_ativo()
        _desligar_jogo(quieto)
        if estava and encerrar and ct.relatorio_auto():
            abrir_painel("--encerrar")
        return False
    if ct.modo_jogo_ativo():
        return True
    jogo, pid = ct.jogo_processo()
    c = ct.modo_jogo_config(jogo)
    if not any(c[k] for k, *_ in ct.MODO_PARTES):
        notificar("Modo jogo", "Nenhuma parte escolhida: clique em Personalizar, na página Jogos.", "dialog-warning")
        return False
    antes, falhou = {}, []
    muda_cpu = c["cpu"] and ct.modo_cpu() != "desempenho"
    muda_vent = c["ventoinhas"] and ct.servico_ventoinhas()
    watts = {g["id"]: g for g in (ct.gpus() if c["gpu"] else []) if g.get("max_w") and g["limite_w"] < g["max_w"] - 0.5}
    if (muda_cpu or muda_vent or watts or c["tarefas"]) and not liberar_sudo():
        notificar("Modo jogo", "Não deu para ligar: senha não informada.", "dialog-warning")
        return False
    # tudo anotado antes de mudar a primeira coisa: se algo cair no meio, dá para devolver
    if muda_cpu:
        antes["cpu"] = ct.modo_cpu()
    if muda_vent:
        import ventoinhas as v
        antes["vent_cfg"] = v.ler_config()
    if watts:
        antes["gpu"] = {i: g["limite_w"] for i, g in watts.items()}
    if c["notificacoes"]:
        antes["dnd"] = _dnd()
    if c["tarefas"]:
        antes["tarefas"] = True       # o serviço que segura as tarefas olha esta marca: sem ela, ele solta tudo sozinho
    if ct.tem_perfil(jogo):
        antes["perfil_de"] = jogo     # de quem é o perfil que está valendo
    if c["fps"]:
        antes["fps"] = True
    _guardar(antes)
    if muda_cpu and not script(ct.itens_modo_cpu("desempenho")):
        falhou.append("o processador")
    if muda_vent and not perfil_ventoinhas(c["perfil"]):
        falhou.append("as ventoinhas")
    if watts and not gpu_watts({i: g["max_w"] for i, g in watts.items()}):
        falhou.append("a placa de vídeo")
    if c["tarefas"] and not script(["tarefasjogo"]):
        falhou.append("as tarefas de fundo")
    sem_hud = False
    if c["fps"]:
        if not ct.limite_fps(c["fps_max"]):
            falhou.append("o limite de FPS (falta o MangoHud)")
        elif pid:
            import sessao
            sem_hud = not sessao.ferramentas_do_jogo(pid)[1]
    if not quieto:
        notificar("Modo jogo ligado" + (f": perfil de {jogo}" if "perfil_de" in antes else ""),
                  ct.modo_jogo_resumo(c) + ". Ctrl+Alt+J desliga."
                  + (" O jogo aberto não usa o MangoHud, então o limite de FPS não vale nele." if sem_hud else "")
                  + (f" Não deu para mudar: {', '.join(falhou)}." if falhou else ""), "applications-games")
    if c["notificacoes"]:
        time.sleep(0 if quieto else 0.4)          # o aviso acima ainda precisa aparecer
        _dnd(True)
    if c["xray"]:
        abrir_painel("--sozinho")
    elif ct.relatorio_auto() and encerrar:
        abrir_painel("--gravar")
    if c["brilho"]:
        _brilho_jogo(antes)
    return True


def _brilho_jogo(antes):
    p = fe.ler_presets().get("Jogo") or {}
    mudar = [(0x10, p.get("brilho")), (0x12, p.get("contraste"))]
    for m in fe.ddc_monitores():
        for cod, valor in mudar if m["ok"] else []:
            atual = fe.ddc_ler(m["bus"], cod) if valor is not None else None
            if atual and atual[0] != valor and ct.modo_jogo_ativo():      # pode ter sido desligado enquanto isso
                antes.setdefault("brilho", []).append([m["bus"], cod, atual[0]])
                _guardar(antes)
                fe.ddc_definir(m["bus"], cod, valor)


def _desligar_jogo(quieto=False):
    if not ct.modo_jogo_ativo():
        return
    a = ct.modo_jogo_antes()
    try:
        os.remove(ct.MODO_JOGO)
    except OSError:
        pass
    if a.get("cpu"):
        script(ct.itens_modo_cpu(a["cpu"]))
    if a.get("vent_cfg"):
        gravar_ventoinhas(a["vent_cfg"])
    elif isinstance(a.get("ventoinhas"), str):       # ligado por uma versão anterior à 1.59
        perfil_ventoinhas(a["ventoinhas"])
    gpu_watts({k: v for k, v in (a.get("gpu") or {}).items() if v})
    if a.get("fps"):
        ct.limite_fps(None)
    if "dnd" in a:
        _dnd(a["dnd"])
    if not quieto:
        notificar("Modo jogo desligado", "Tudo que ele mudou voltou ao que estava.", "applications-games")
    for bus, cod, valor in a.get("brilho") or []:
        fe.ddc_definir(bus, cod, valor)


def modo_jogo_refazer():
    """A escolha mudou com o modo jogo ligado: devolve tudo e liga de novo só com o que ficou."""
    if ct.modo_jogo_ativo():
        _desligar_jogo(quieto=True)
        if any(ct.modo_jogo_config(ct.jogo_aberto())[k] for k, *_ in ct.MODO_PARTES):
            modo_jogo(True, quieto=True, encerrar=False)


def modo_jogo_conferir(jogo):
    """Um jogo abriu com o modo jogo já ligado: se o perfil dele é outro, troca. Nunca pede a senha por cima do jogo."""
    if not ct.modo_jogo_ativo() or ct.modo_jogo_antes().get("perfil_de", "") == (jogo if ct.tem_perfil(jogo) else ""):
        return
    if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0:
        notificar("Perfil do jogo", f"O perfil de {jogo} precisa da senha: desligue e ligue o modo jogo (Ctrl+Alt+J).",
                  "dialog-warning")
        return
    modo_jogo_refazer()


def icone_png(temp, nivel):
    """PNG 64×64 com a temperatura do processador (o número aparece direto no painel)."""
    import cairo
    os.makedirs(CACHE, exist_ok=True)
    import tema
    nome = f"ccfh-{tema.destaque()[1:]}-{nivel}-{temp if temp is not None else 'x'}"
    arq = os.path.join(CACHE, nome + ".png")
    if not os.path.exists(arq):
        sf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 64, 64)
        cr = cairo.Context(sf)
        cor = {"ok": tema.rgb(), "quente": (0.824, 0.6, 0.133), "critico": (0.973, 0.318, 0.286)}[nivel]
        cr.set_source_rgba(0.086, 0.09, 0.102, 0.96)
        cr.arc(32, 32, 31, 0, 6.3)
        cr.fill()
        cr.set_source_rgb(*cor)
        cr.set_line_width(5)
        cr.arc(32, 32, 27, 0, 6.3)
        cr.stroke()
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        txt = "II" if temp == "pausa" else f"{temp}" if temp is not None else "FH"
        cr.set_font_size(30 if len(txt) <= 2 else 24)
        ext = cr.text_extents(txt)
        cr.set_source_rgb(1, 1, 1)
        cr.move_to(32 - ext.width / 2 - ext.x_bearing, 32 - ext.height / 2 - ext.y_bearing)
        cr.show_text(txt)
        sf.write_to_png(arq)
    return nome


class Bandeja:
    def __init__(self):
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as AI
        self.AI = AI
        os.makedirs(CACHE, exist_ok=True)
        self.ind = AI.Indicator.new("control-center-fh", icone_png(None, "ok"), AI.IndicatorCategory.HARDWARE)
        self.ind.set_icon_theme_path(CACHE)
        self.ind.set_status(AI.IndicatorStatus.ACTIVE)
        self.ind.set_title(APP)
        self.mexendo = False
        self.menu = Gtk.Menu()
        self.info = Gtk.MenuItem(label="Lendo as temperaturas…")
        self.info.set_sensitive(False)
        self.menu.append(self.info)
        self.info2 = Gtk.MenuItem(label="")
        self.info2.set_sensitive(False)
        self.menu.append(self.info2)
        self.menu.append(Gtk.SeparatorMenuItem())
        self.jogo = Gtk.CheckMenuItem(label="Modo jogo  (Ctrl+Alt+J)")
        self.jogo.connect("toggled", self._trocou_jogo)
        self.menu.append(self.jogo)
        self.menu.append(Gtk.SeparatorMenuItem())
        self.radios = {}
        self._submenu("Processador", "cpu", [("automatico", "Automático"), ("desempenho", "Desempenho máximo"),
                                             ("equilibrado", "Equilibrado"), ("economia", "Economia"),
                                             ("padrao", "Padrão do sistema")], self._cpu)
        try:
            import ventoinhas as v
            nome_vent = v.nome_auto()
        except Exception:      # noqa: BLE001
            nome_vent = "Automático"
        self._submenu("Ventoinhas", "vent", [("auto", nome_vent), ("silencioso", "Silencioso"),
                                             ("equilibrado", "Equilibrado"), ("desempenho", "Desempenho"),
                                             ("maximo", "Máximo")], self._vent)
        self._submenu("RGB", "rgb", [("salvo", "A sua escolha salva"), ("FF0000", "Vermelho"), ("0050FF", "Azul"),
                                     ("22D3EE", "Ciano"), ("A855F7", "Roxo"), ("FFFFFF", "Branco"),
                                     ("ciclo", "Ciclo de cores"), ("off", "Apagar")], self._rgb, radio=False)
        self._submenu("Brilho do monitor", "brilho", [(n, n) for n in fe.ler_presets()], self._brilho, radio=False)
        self.menu.append(Gtk.SeparatorMenuItem())
        painel = Gtk.MenuItem(label="XRay (no segundo monitor)")
        painel.connect("activate", lambda *_: abrir_painel())
        self.menu.append(painel)
        abrir = Gtk.MenuItem(label=f"Abrir o {APP}")
        abrir.connect("activate", lambda *_: subprocess.Popen([sys.executable, GUI], start_new_session=True))
        self.menu.append(abrir)
        sair = Gtk.MenuItem(label="Esconder o ícone (volta em Configurações)")
        sair.connect("activate", self._esconder)
        self.menu.append(sair)
        self.menu.show_all()
        self.ind.set_menu(self.menu)
        self._estado()
        self._ler()
        GLib.timeout_add_seconds(5, self._ler)
        GLib.timeout_add_seconds(20, self._estado)

    def _submenu(self, titulo, chave, opcoes, acao, radio=True):
        item = Gtk.MenuItem(label=titulo)
        sub = Gtk.Menu()
        grupo = None
        self.radios[chave] = {}
        for valor, rot in opcoes:
            if radio:
                it = Gtk.RadioMenuItem.new_with_label_from_widget(grupo, rot)
                grupo = grupo or it
                it.connect("toggled", lambda w, v=valor: w.get_active() and not self.mexendo and acao(v))
            else:
                it = Gtk.MenuItem(label=rot)
                it.connect("activate", lambda _w, v=valor: acao(v))
            self.radios[chave][valor] = it
            sub.append(it)
        item.set_submenu(sub)
        self.menu.append(item)
        self.radios[chave]["_item"] = item

    def _fundo(self, funcao, *args):
        threading.Thread(target=lambda: (funcao(*args), GLib.idle_add(self._estado)), daemon=True).start()

    def _ler(self):
        # durante um jogo a bandeja fica parada: só confere (a cada 15 s) se o jogo fechou
        jogo = fe.pausa_ativa()
        xray = painel_auto() or ct.relatorio_auto()
        pausar = fe.pausar_nos_jogos()
        if not jogo and (xray or pausar) and not (pausar and fe.gravando()):
            self.ciclo = getattr(self, "ciclo", 0) + 1
            if self.ciclo % 3 == 0 or getattr(self, "pausada", False) or getattr(self, "com_jogo", False):
                jogo = ct.jogo_aberto()       # sem o histórico ligado, a própria bandeja procura o jogo
        if jogo:
            if not getattr(self, "com_jogo", False):
                self.com_jogo = True
                if xray:
                    abrir_painel("--sozinho" if painel_auto() else "--gravar")
                elif ct.modo_jogo_ativo():
                    threading.Thread(target=modo_jogo_conferir, args=(jogo,), daemon=True).start()
        else:
            self.com_jogo = False
        if jogo and pausar:
            if not getattr(self, "pausada", False):
                self.pausada = True
                self.ind.set_icon_full(icone_png("pausa", "ok"), "Pausado durante o jogo")
                self.info.set_label(f"Pausado durante o jogo: {jogo}")
                self.info2.set_visible(False)
            return True
        self.pausada = False

        def trabalho():
            l = fe.leitura()
            gp = ct.gpus()
            GLib.idle_add(self._mostrar, l, gp)
        threading.Thread(target=trabalho, daemon=True).start()
        return True

    def _mostrar(self, l, gp):
        t = round(l["cpu"]) if l["cpu"] is not None else None
        quente = max([l["cpu"] or 0] + [v for _n, v, _lim in l["gpus"]])
        lim_gpu = min([lim - v for _n, v, lim in l["gpus"]] or [99])
        nivel = "critico" if (l["cpu"] or 0) >= 90 or lim_gpu <= 5 else "quente" if quente >= 80 else "ok"
        self.ind.set_icon_full(icone_png(t, nivel), f"Processador {t} °C")
        partes = [f"Processador {t} °C" if t is not None else "Processador —"]
        partes += [f"{n} {v:.0f} °C" for n, v, _lim in l["gpus"][:2]]
        self.info.set_label(" · ".join(partes))
        nv = next((g for g in gp if g["fab"] == "NVIDIA"), None)
        extra = []
        if nv:
            extra.append(f"{nv['nome']}: {nv['potencia_w']:.0f} W de {nv['limite_w']:.0f} W")
        jogo = ct.jogo_aberto()
        if jogo:
            extra.append(f"jogo aberto: {jogo}")
        self.info2.set_label(" · ".join(extra) or "")
        self.info2.set_visible(bool(extra))
        return False

    def _estado(self):
        self.mexendo = True
        self.jogo.set_active(ct.modo_jogo_ativo())
        cpu = ct.modo_cpu()
        if cpu in self.radios["cpu"]:
            self.radios["cpu"][cpu].set_active(True)
        try:
            import ventoinhas as v
            perfil = v.ler_config().get("perfil", "auto")
            tem_vent = os.path.exists("/etc/systemd/system/otimizador-mint-ventoinhas.service")
        except Exception:      # noqa: BLE001
            perfil, tem_vent = "auto", False
        if perfil in self.radios["vent"]:
            self.radios["vent"][perfil].set_active(True)
        self.radios["vent"]["_item"].set_visible(tem_vent)
        try:
            import rgb
            tem_rgb = bool(rgb.programa())
        except Exception:      # noqa: BLE001
            tem_rgb = False
        self.radios["rgb"]["_item"].set_visible(tem_rgb)
        self.radios["brilho"]["_item"].set_visible(bool(shutil_which("ddcutil")))
        self.mexendo = False
        return True

    def _trocou_jogo(self, w):
        if self.mexendo:
            return
        self._fundo(modo_jogo, w.get_active())

    def _cpu(self, modo):
        self._fundo(script, ct.itens_modo_cpu(modo))

    def _vent(self, perfil):
        self._fundo(perfil_ventoinhas, perfil)

    def _rgb(self, escolha):
        def trabalho():
            import rgb
            c = rgb.ler_config() or {}
            if escolha == "off":
                rgb.desligar(c.get("dispositivos"))
                c["desligado"] = True
            elif escolha == "salvo":
                c["desligado"] = False
                rgb.salvar_config(c)
                rgb.reaplicar()
                return
            else:
                modo = "Color Cycle" if escolha == "ciclo" else "Static"
                c.update(modo=modo, desligado=False, **({"cor": escolha} if escolha != "ciclo" else {}))
                rgb.aplicar(c.get("dispositivos"), modo, c.get("cor", "FFFFFF"), c.get("brilho"), c.get("leds_argb"),
                            c.get("velocidade"))
            rgb.salvar_config(c)
        self._fundo(trabalho)

    def _brilho(self, nome):
        def trabalho():
            p = fe.ler_presets().get(nome, {})
            for m in fe.ddc_monitores():
                if m["ok"]:
                    if "brilho" in p:
                        fe.ddc_definir(m["bus"], 0x10, p["brilho"])
                    if "contraste" in p:
                        fe.ddc_definir(m["bus"], 0x12, p["contraste"])
        self._fundo(trabalho)

    def _esconder(self, *_):
        subprocess.Popen([SCRIPT, "--perfil", perfil_ram(), "--executar", "bandejaoff"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        Gtk.main_quit()


def painel_auto():
    """A opção "abrir o XRay sozinho quando um jogo começar" (página Jogos)."""
    try:
        with open(os.path.join(os.path.expanduser("~"), ".config", "otimizador-mint.json")) as f:
            return json.load(f).get("painel_auto", False)
    except (OSError, ValueError):
        return False


def abrir_painel(*args):
    """Abre o XRay; se já estiver aberto, ele mesmo recebe o pedido (é uma janela só)."""
    subprocess.Popen([sys.executable, os.path.join(AQUI, "painel_jogo.py"), *args], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def shutil_which(p):
    import shutil
    return shutil.which(p)


if __name__ == "__main__":
    if "--modo-jogo" in sys.argv:
        modo_jogo()
        sys.exit(0)
    # um ícone só: se já houver outro aberto, sai
    eu = os.getpid()
    for d in os.listdir("/proc"):
        if d.isdigit() and int(d) != eu:
            try:
                cmd = open(f"/proc/{d}/cmdline", "rb").read().split(b"\0")
            except OSError:
                continue
            if cmd and b"python" in os.path.basename(cmd[0]) and any(c.endswith(b"bandeja.py") for c in cmd[1:3]) \
                    and b"--modo-jogo" not in cmd:
                sys.exit(0)
    Bandeja()
    time.sleep(0)
    Gtk.main()
