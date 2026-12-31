"""Control Center: páginas Placa de vídeo, Processos, Firewall e conexões, Atualizações e Relatório do PC.

A janela principal herda ControleMixin; `g` é o módulo da janela (rotulo, classe, SCRIPT...), preenchido por ela.
"""
import json
import os
import shutil
import signal
import subprocess
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk   # noqa: E402

import controle as ct   # noqa: E402

g = None        # o módulo da janela principal

PROTEGIDOS = {"Xorg", "xfwm4", "xfce4-session", "xfce4-panel", "xfdesktop", "xfsettingsd", "lightdm", "systemd",
              "pipewire", "wireplumber", "pulseaudio", "dbus-daemon", "NetworkManager", "kworker", "Xwayland",
              "gnome-shell", "cinnamon", "polkitd", "udisksd", "upowerd", "systemd-logind", "init"}


def _mb(b):
    return f"{b / 2**30:.1f} GB".replace(".", ",") if b >= 2**30 else f"{b / 2**20:.0f} MB"


def _v(x, casas=1):
    return f"{x:.{casas}f}".replace(".", ",")


def _limpar(caixa):
    for w in caixa.get_children():
        caixa.remove(w)


def _root_python(args, pronto):
    """Roda o controle.py como root (pede a senha se precisar) e chama pronto(ok, saída)."""
    def trabalho():
        if g.SIMULAR:
            GLib.idle_add(pronto, True, "simulação")
            return
        if not g.liberar_sudo():
            GLib.idle_add(pronto, False, "senha não informada")
            return
        r = subprocess.run(["sudo", "-n", "python3", "-I", os.path.join(g.AQUI, "controle.py")] + args,
                           capture_output=True, text=True)
        GLib.idle_add(pronto, r.returncode == 0, (r.stdout + r.stderr).strip())
    threading.Thread(target=trabalho, daemon=True).start()


def _instalar_root(conteudo, destino, pronto):
    """Grava um arquivo do root (JSON das regras ou da placa de vídeo)."""
    def trabalho():
        if g.SIMULAR:
            GLib.idle_add(pronto, True, "")
            return
        if not g.liberar_sudo():
            GLib.idle_add(pronto, False, "senha não informada")
            return
        tmp = os.path.join(g.CASA, ".cache", "ccfh-" + os.path.basename(destino))
        os.makedirs(os.path.dirname(tmp), exist_ok=True)
        with open(tmp, "w") as f:
            f.write(conteudo)
        r = subprocess.run(["sudo", "-n", "install", "-D", "-m", "644", "-o", "root", "-g", "root", tmp, destino],
                           capture_output=True, text=True)
        os.remove(tmp)
        GLib.idle_add(pronto, r.returncode == 0, r.stderr.strip())
    threading.Thread(target=trabalho, daemon=True).start()


class ControleMixin:
    # ================================================================ placa de vídeo
    def _pagina_placavideo(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=22, margin_top=14)
        conteudo.pack_start(g.rotulo(
            "Baixar o limite de energia deixa a placa mais fria e silenciosa e perde pouco FPS: tirar 15 % do consumo "
            "costuma custar uns 3 a 5 %. É o que os fóruns chamam de undervolt. O overclock leve faz o contrário: um "
            "pouco mais de FPS, com teste de estabilidade antes. Tudo volta ao padrão ao reiniciar, até você mandar "
            "manter.", "intro", wrap=True, chars=90), False, False, 0)
        self.pv_caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.pv_caixa.pack_start(g.rotulo("Lendo a placa de vídeo…", "intro"), False, False, 0)
        conteudo.pack_start(self.pv_caixa, False, False, 0)
        self._secao_video_aparencia(conteudo)
        self.pv_w = {}
        threading.Thread(target=lambda: GLib.idle_add(self._pv_montar, ct.gpus()), daemon=True).start()
        GLib.timeout_add_seconds(2, self._pv_tique)
        return g.pagina_rolavel(conteudo)

    def _pv_salvo(self):
        try:
            return json.load(open(ct.GPU_CONF))
        except (OSError, ValueError):
            return {}

    def _pv_montar(self, placas):
        _limpar(self.pv_caixa)
        self.pv_w = {}
        if not placas:
            self.pv_caixa.pack_start(g.rotulo(
                "Nenhuma placa de vídeo com limite de energia ajustável. Funciona com as NVIDIA (driver da NVIDIA) e "
                "as AMD dedicadas; as integradas e as da Intel não deixam.", "intro", wrap=True), False, False, 0)
            self.pv_caixa.show_all()
            return False
        salvo = self._pv_salvo()
        for p in placas:
            w = {"p": p}
            card = g.classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12), "cartao")
            topo = Gtk.Box(spacing=14)
            topo.pack_start(g.classe(Gtk.Image.new_from_icon_name("video-display-symbolic", Gtk.IconSize.DIALOG),
                                     "cor-ok"), False, False, 0)
            tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            tx.pack_start(g.rotulo(p["nome"], "linha-titulo-grande"), False, False, 0)
            fixo = p["id"] in salvo
            w["sub"] = g.rotulo("", "cartao-sub", wrap=True)
            tx.pack_start(w["sub"], False, False, 0)
            topo.pack_start(tx, True, True, 0)
            if fixo:
                topo.pack_end(g.classe(g.rotulo("mantido em todo boot", xalign=0.5), "tag", "tag-pode"),
                              False, False, 0)
            card.pack_start(topo, False, False, 0)
            w["grade"] = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
            card.pack_start(w["grade"], False, False, 0)
            # ---- energia
            mn, mx = p.get("min_w"), p.get("max_w")
            if mn and mx and mx > mn:
                card.pack_start(g.rotulo("Limite de energia", "secao"), False, False, 0)
                lin = Gtk.Box(spacing=12)
                w["watts"] = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, mn, mx, 1)
                w["watts"].set_value((salvo.get(p["id"], {}).get("watts") or p["limite_w"] or mx))
                w["watts"].set_hexpand(True)
                w["watts"].add_mark(p.get("padrao_w") or mx, Gtk.PositionType.BOTTOM, "padrão")
                lin.pack_start(w["watts"], True, True, 0)
                card.pack_start(lin, False, False, 0)
                w["watts_txt"] = g.rotulo("", "linha-sub", wrap=True)
                card.pack_start(w["watts_txt"], False, False, 0)
                w["watts"].connect("value-changed", lambda _s, w=w: self._pv_texto(w))
                if mx - mn < 30:
                    card.pack_start(g.rotulo(f"Esta placa só deixa baixar até {mn:.0f} W: o fabricante limita a "
                                             "faixa.", "status", wrap=True), False, False, 0)
            # ---- overclock (NVIDIA)
            if p.get("oc_clock") is not None:
                card.pack_start(g.rotulo("Overclock leve", "secao"), False, False, 0)
                for chave, nome, maximo, passo in (("clock", "Clock da GPU", ct.OC_CLOCK_MAX, 15),
                                                   ("mem", "Memória de vídeo", ct.OC_MEM_MAX, 50)):
                    lin = Gtk.Box(spacing=12)
                    lin.pack_start(g.rotulo(nome, "linha-sub"), False, False, 0)
                    s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, maximo, passo)
                    s.set_value(salvo.get(p["id"], {}).get(chave) or p.get("oc_" + chave) or 0)
                    s.set_hexpand(True)
                    s.connect("format-value", lambda _s, v: f"+{int(v)} MHz")
                    s.connect("value-changed", lambda _s, w=w: self._pv_texto(w))
                    lin.pack_start(s, True, True, 0)
                    card.pack_start(lin, False, False, 0)
                    w[chave] = s
                card.pack_start(g.rotulo(
                    "Até +150 MHz no clock e +1000 MHz na memória: a faixa que quase toda placa aguenta. Se o teste "
                    "travar o jogo ou o driver reclamar, o app volta tudo ao padrão sozinho. Overclock não queima a "
                    "placa (o driver limita a voltagem), mas pode travar um jogo.", "status", wrap=True, chars=90),
                    False, False, 0)
            # ---- botões
            bt = Gtk.Box(spacing=8)
            for rot, acao, estilo in (("Aplicar agora", self._pv_aplicar, "suggested-action"),
                                      ("Testar estabilidade", self._pv_testar, ""),
                                      ("Manter em todo boot", self._pv_manter, ""),
                                      ("Voltar ao padrão", self._pv_padrao, "")):
                b = Gtk.Button(label=rot)
                if estilo:
                    b.get_style_context().add_class(estilo)
                b.connect("clicked", lambda _b, w=w, a=acao: a(w))
                bt.pack_start(b, False, False, 0)
            w["botoes"] = bt
            card.pack_start(bt, False, False, 0)
            w["estado"] = g.rotulo("", "intro", wrap=True, chars=90)
            card.pack_start(w["estado"], False, False, 0)
            w["barra"] = Gtk.ProgressBar()
            w["barra"].set_no_show_all(True)
            card.pack_start(w["barra"], False, False, 0)
            self.pv_caixa.pack_start(card, False, False, 0)
            self.pv_w[p["id"]] = w
            self._pv_texto(w)
            self._pv_vivo(w, p)
        self.pv_caixa.show_all()
        return False

    def _pv_valores(self, w):
        p = w["p"]
        watts = w["watts"].get_value() if "watts" in w else None
        clock = int(w["clock"].get_value()) if "clock" in w else None
        mem = int(w["mem"].get_value()) if "mem" in w else None
        return {"watts": watts, "clock": clock, "mem": mem, "padrao": p.get("padrao_w") or p.get("max_w")}

    def _pv_texto(self, w):
        v = self._pv_valores(w)
        if v["watts"] and v["padrao"]:
            corte = (1 - v["watts"] / v["padrao"]) * 100
            w["watts_txt"].set_text(
                f"{v['watts']:.0f} W: o padrão de fábrica." if corte < 0.5 else
                f"{v['watts']:.0f} W: {corte:.0f} % a menos de consumo e calor. Costuma custar uns "
                f"{max(1, corte / 3.5):.0f} a {max(2, corte / 2.5):.0f} % de FPS nos jogos que usam a placa toda.")

    def _pv_vivo(self, w, p):
        for x in w["grade"].get_children():
            w["grade"].remove(x)
        m = [("Consumo agora", f"{p['potencia_w']:.0f} W", f"limite {p['limite_w']:.0f} W" if p.get("limite_w") else "")]
        if p.get("clock") is not None:
            m.append(("Clock", f"{p['clock']} MHz", f"máximo {p.get('clock_max') or '?'} MHz"))
        if p.get("temp") is not None:
            m.append(("Temperatura", f"{p['temp']} °C", ""))
        if p.get("oc_clock") is not None:
            m.append(("Overclock", f"+{p['oc_clock']} / +{p.get('oc_mem') or 0}", "clock / memória (MHz)"))
        for i, (t, val, sub) in enumerate(m):
            w["grade"].attach(self._metrica(t, val, sub), i, 0, 1, 1)
        w["grade"].show_all()
        w["sub"].set_text(f"{p['fab']} · padrão {p.get('padrao_w') or '?':.0f} W · faixa {p.get('min_w') or 0:.0f} a "
                          f"{p.get('max_w') or 0:.0f} W" if p.get("max_w") else p["fab"])

    def _pv_tique(self):
        if not self.pv_w or not self._ao_vivo("placavideo"):
            return True
        def trabalho():
            ps = {p["id"]: p for p in ct.gpus()}
            GLib.idle_add(lambda: [self._pv_vivo(w, ps[i]) for i, w in self.pv_w.items() if i in ps] and False)
        threading.Thread(target=trabalho, daemon=True).start()
        return True

    def _pv_ocupado(self, w, sim, texto=""):
        for b in w["botoes"].get_children():
            b.set_sensitive(not sim)
        if texto:
            w["estado"].set_text(texto)

    def _pv_args(self, w):
        v = self._pv_valores(w)
        return ["--gpu-testar", w["p"]["id"], f"{v['watts']:.0f}" if v["watts"] else "-",
                str(v["clock"]) if v["clock"] is not None else "-", str(v["mem"]) if v["mem"] is not None else "-"]

    def _pv_aplicar(self, w):
        self._pv_ocupado(w, True, "Aplicando…")
        _root_python(self._pv_args(w), lambda ok, s: self._pv_ocupado(
            w, False, "Aplicado: vale até reiniciar. Use “Manter em todo boot” para ficar." if ok else f"Não deu: {s}"))

    def _pv_testar(self, w):
        import ferramentas as fe
        if not fe.vkmark_instalado():
            w["estado"].set_text("O teste usa o vkmark: instale pelo Benchmark rápido (Saúde dos componentes).")
            return
        self._pv_ocupado(w, True, "Aplicando e testando por uns 45 segundos… (abre uma janela do vkmark)")
        w["barra"].show()
        w["barra"].set_fraction(0)
        inicio = time.time()

        def pulsar():
            if w["barra"].get_visible():
                w["barra"].set_fraction(min(1, (time.time() - inicio) / 50))
                return True
            return False
        GLib.timeout_add(500, pulsar)

        def aplicado(ok, s):
            if not ok:
                w["barra"].hide()
                self._pv_ocupado(w, False, f"Não deu para aplicar: {s}")
                return

            def trabalho():
                pts, nome = fe.bench_gpu()
                xid = ct.xid_desde(inicio)
                GLib.idle_add(fim, pts, nome, xid)
            threading.Thread(target=trabalho, daemon=True).start()

        def fim(pts, nome, xid):
            w["barra"].hide()
            if pts and not xid:
                self._pv_ocupado(w, False, f"Estável: o teste terminou ({pts:,} pontos no vkmark, sem erro do "
                                 "driver). Pode usar “Manter em todo boot”.".replace(",", "."))
            else:
                motivo = f"o driver registrou um erro ({xid[-1][-80:]})" if xid else f"o teste falhou ({nome})"
                self._pv_ocupado(w, True, f"Instável: {motivo}. Voltando ao padrão…")
                _root_python(["--gpu-padrao"], lambda ok, s: self._pv_ocupado(
                    w, False, f"Instável: {motivo}. Voltei a placa ao padrão; tente valores menores."))
            return False
        _root_python(self._pv_args(w), aplicado)

    def _pv_manter(self, w):
        cfg = self._pv_salvo()
        v = self._pv_valores(w)
        cfg[w["p"]["id"]] = {k: v[k] for k in ("watts", "clock", "mem") if v[k] is not None}
        self._pv_ocupado(w, True, "Gravando…")

        def gravado(ok, s):
            if not ok:
                self._pv_ocupado(w, False, f"Não deu: {s}")
                return
            ferramentas_rodar(["gpu"], lambda ok2, s2: (self._pv_ocupado(
                w, False, "Mantido: vale agora e em todo boot." if ok2 else f"Não deu: {s2}"),
                threading.Thread(target=lambda: GLib.idle_add(self._pv_montar, ct.gpus()), daemon=True).start()),
                self.perfil)
        _instalar_root(json.dumps(cfg, indent=1), ct.GPU_CONF, gravado)

    def _pv_padrao(self, w):
        self._pv_ocupado(w, True, "Voltando ao padrão de fábrica…")
        if os.path.exists(ct.GPU_CONF) or os.path.exists("/etc/systemd/system/otimizador-mint-gpu.service"):
            ferramentas_rodar(["gpuoff"], lambda ok, s: (self._pv_ocupado(
                w, False, "De volta ao padrão de fábrica." if ok else f"Não deu: {s}"),
                threading.Thread(target=lambda: GLib.idle_add(self._pv_montar, ct.gpus()), daemon=True).start()),
                self.perfil)
        else:
            _root_python(["--gpu-padrao"], lambda ok, s: (self._pv_ocupado(
                w, False, "De volta ao padrão de fábrica." if ok else f"Não deu: {s}"),
                threading.Thread(target=lambda: GLib.idle_add(self._pv_montar, ct.gpus()), daemon=True).start()))

    # ================================================================ processos
    def _pagina_processos(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        topo = Gtk.Box(spacing=10)
        topo.pack_start(g.rotulo("O que está pesando agora, somado por programa (um navegador com 20 abas aparece "
                                 "como um só). Atualiza a cada 3 segundos.", "intro", wrap=True, chars=70),
                        True, True, 0)
        self.pr_resumo = g.rotulo("", "status")
        topo.pack_end(self.pr_resumo, False, False, 0)
        conteudo.pack_start(topo, False, False, 0)
        self.pr_lista = g.nova_lista()
        conteudo.pack_start(self.pr_lista, False, False, 0)
        self.pr_msg = g.rotulo("", "status", wrap=True)
        conteudo.pack_start(self.pr_msg, False, False, 0)
        conteudo.pack_start(g.rotulo("Regras durante os jogos", "secao"), False, False, 0)
        conteudo.pack_start(g.rotulo(
            "Com um jogo aberto (Steam, Proton ou Wine), os programas daqui ficam com prioridade baixa no processador "
            "e no disco: continuam funcionando, só não disputam com o jogo. Quando o jogo fecha, voltam ao normal. "
            "Bom para Discord, navegador, OBS e atualizadores.", "intro", wrap=True, chars=90), False, False, 0)
        self.pr_regras = g.nova_lista()
        conteudo.pack_start(self.pr_regras, False, False, 0)
        add = Gtk.Box(spacing=8)
        self.pr_entrada = Gtk.ComboBoxText.new_with_entry()
        self.pr_entrada.get_child().set_placeholder_text("nome do programa (ex.: discord)")
        add.pack_start(self.pr_entrada, False, False, 0)
        b = Gtk.Button(label="Adicionar regra")
        b.connect("clicked", self._pr_add_regra)
        add.pack_start(b, False, False, 0)
        self.pr_regras_msg = g.rotulo("", "status", wrap=True)
        add.pack_start(self.pr_regras_msg, True, True, 0)
        conteudo.pack_start(add, False, False, 0)
        self.pr_lendo = False
        self._pr_mostrar_regras()
        GLib.timeout_add_seconds(3, self._pr_tique)
        GLib.idle_add(self._pr_tique, True)
        return g.pagina_rolavel(conteudo)

    def _pr_tique(self, forcar=False):
        if self.pr_lendo or (not forcar and not self._ao_vivo("processos", self.pr_lista)):
            return True
        self.pr_lendo = True

        def trabalho():
            import psutil
            lista = ct.processos(1.0)
            GLib.idle_add(self._pr_mostrar, lista, psutil.cpu_percent(None), psutil.virtual_memory())
        threading.Thread(target=trabalho, daemon=True).start()
        return True if not forcar else False

    def _pr_mostrar(self, lista, cpu, mem):
        self.pr_lendo = False
        self.pr_resumo.set_text(f"processador {cpu:.0f} % · memória {_mb(mem.used)} de {_mb(mem.total)}")
        _limpar(self.pr_lista)
        eu = os.environ.get("USER", "")
        nomes = []
        for p in lista[:14]:
            if not p["jogo"]:
                nomes.append(p["nome"])
            caixa = Gtk.Box(spacing=6)
            val = g.rotulo(f"{_v(p['cpu'])} %  ·  {_mb(p['mem'])}", "linha-titulo")
            val.set_width_chars(16)
            val.set_xalign(1)
            caixa.pack_start(val, False, False, 0)
            baixa = (p["nice"] or 0) > 0
            bp = Gtk.Button(label="Normal" if baixa else "Prioridade baixa")
            bp.set_tooltip_text("Volta à prioridade normal" if baixa else
                                "O programa continua, mas cede o processador para os outros")
            bp.connect("clicked", lambda _b, p=p, baixa=baixa: self._pr_prioridade(p, 0 if baixa else 10))
            caixa.pack_start(bp, False, False, 0)
            bf = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.BUTTON)
            bf.set_tooltip_text("Fechar o programa")
            # só os programas do seu usuário: os do sistema param o PC se fecharem
            bf.set_sensitive(p["nome"] not in PROTEGIDOS and p["usuario"] == eu)
            if p["usuario"] != eu:
                bf.set_tooltip_text("É do sistema: fechar pode travar o PC")
            bf.connect("clicked", lambda _b, p=p: self._pr_fechar(p))
            caixa.pack_start(bf, False, False, 0)
            sub = p["explicacao"] or "Sem descrição conhecida."
            if len(p["pids"]) > 1:
                sub += f" · {len(p['pids'])} processos"
            if p["usuario"] and p["usuario"] != eu:
                sub += f" · do usuário {p['usuario']}"
            tags = ("prioridade baixa",) if baixa else ()
            if p["jogo"]:
                bp.set_sensitive(baixa)
                bp.set_tooltip_text("É o jogo: baixar a prioridade dele deixaria o jogo mais lento")
            self.pr_lista.add(g.linha_lista("applications-games-symbolic" if p["jogo"] else
                                            "application-x-executable-symbolic", p["jogo"] or p["nome"], sub, caixa,
                                            tags=tags)[0])
        self.pr_lista.show_all()
        modelo = self.pr_entrada.get_model()
        if modelo is not None and len(modelo) == 0:
            for n in nomes:
                if n not in PROTEGIDOS:
                    self.pr_entrada.append_text(n)
        est = ct.estado_regras()
        if est and est.get("jogo"):
            self.pr_regras_msg.set_text(f"Jogo aberto agora: {est['jogo']}. Com prioridade baixa: "
                                        f"{', '.join(est['baixados']) or 'nenhum programa das regras aberto'}.")
        return False

    def _pr_prioridade(self, p, nice):
        def trabalho():
            erros = 0
            for pid in p["pids"]:
                try:
                    os.setpriority(os.PRIO_PROCESS, pid, nice)
                except OSError:
                    erros += 1
            if erros and g.liberar_sudo():
                subprocess.run(["sudo", "-n", "renice", "-n", str(nice), "-p"] + [str(x) for x in p["pids"]],
                               capture_output=True)
                erros = 0
            GLib.idle_add(self.pr_msg.set_text, f"{p['nome']}: prioridade {'baixa' if nice else 'normal'}." if not erros
                          else f"{p['nome']}: sem permissão para mudar a prioridade.")
            GLib.idle_add(self._pr_tique, True)
        threading.Thread(target=trabalho, daemon=True).start()

    def _pr_fechar(self, p):
        if not self._confirmar(f"Fechar o {p['nome']}?", "O que não foi salvo nele se perde. Se ele não fechar em "
                               "5 segundos, é forçado a fechar."):
            return

        def trabalho():
            def mandar(sinal):
                for pid in p["pids"]:
                    try:
                        os.kill(pid, sinal)
                    except ProcessLookupError:
                        pass
                    except PermissionError:
                        if g.liberar_sudo():
                            subprocess.run(["sudo", "-n", "kill", f"-{int(sinal)}", str(pid)], capture_output=True)
            mandar(signal.SIGTERM)
            for _ in range(10):
                time.sleep(0.5)
                if not any(os.path.exists(f"/proc/{pid}") for pid in p["pids"]):
                    break
            else:
                mandar(signal.SIGKILL)
            GLib.idle_add(self.pr_msg.set_text, f"{p['nome']} fechado.")
            GLib.idle_add(self._pr_tique, True)
        threading.Thread(target=trabalho, daemon=True).start()

    def _pr_mostrar_regras(self):
        _limpar(self.pr_regras)
        regras = ct.ler_regras()
        for i, r in enumerate(regras):
            caixa = Gtk.Box(spacing=8)
            sw = Gtk.Switch(active=r.get("ativa", True))
            sw.set_valign(Gtk.Align.CENTER)
            sw.connect("notify::active", lambda s, _p, i=i: self._pr_salvar_regras(
                [dict(x, ativa=s.get_active()) if j == i else x for j, x in enumerate(ct.ler_regras())]))
            caixa.pack_start(sw, False, False, 0)
            b = Gtk.Button.new_from_icon_name("user-trash-symbolic", Gtk.IconSize.BUTTON)
            b.connect("clicked", lambda _b, i=i: self._pr_salvar_regras(
                [x for j, x in enumerate(ct.ler_regras()) if j != i]))
            caixa.pack_start(b, False, False, 0)
            self.pr_regras.add(g.linha_lista("preferences-system-time-symbolic", r["programa"],
                                             "Prioridade baixa no processador e no disco enquanto um jogo está aberto",
                                             caixa)[0])
        if not regras:
            self.pr_regras.add(g.linha_lista("dialog-information-symbolic", "Nenhuma regra ainda",
                                             "Adicione um programa abaixo (por exemplo discord ou obs).")[0])
        self.pr_regras.show_all()

    def _pr_add_regra(self, *_):
        nome = self.pr_entrada.get_active_text() or ""
        nome = nome.strip().lower()
        if not nome:
            return
        if nome in {x.lower() for x in PROTEGIDOS}:
            self.pr_regras_msg.set_text("Esse é do próprio sistema: baixar a prioridade dele deixaria tudo lento.")
            return
        regras = ct.ler_regras()
        if any(r["programa"] == nome for r in regras):
            return
        self._pr_salvar_regras(regras + [{"programa": nome, "ativa": True}])
        self.pr_entrada.get_child().set_text("")

    def _pr_salvar_regras(self, regras):
        self.pr_regras_msg.set_text("Gravando…")

        def gravado(ok, s):
            if not ok:
                self.pr_regras_msg.set_text(f"Não deu: {s}")
                return
            # sem regras o serviço para, a não ser que ele também cuide da prioridade do jogo
            if not os.path.exists("/etc/systemd/system/otimizador-mint-regras.service") \
                    or not (regras or os.path.exists(ct.PRIO_LIGADA)):
                ferramentas_rodar(["regras" if regras else "regrasoff"], lambda ok2, s2: (
                    self.pr_regras_msg.set_text("Regras ligadas." if ok2 and regras else "" if ok2 else f"Não deu: {s2}"),
                    self._pr_mostrar_regras()), self.perfil)
            else:
                self.pr_regras_msg.set_text("Regras salvas: valem na hora.")
                self._pr_mostrar_regras()
        _instalar_root(json.dumps(regras, indent=1, ensure_ascii=False), ct.REGRAS_CONF, gravado)

    # ================================================================ serviços em segundo plano
    def _secao_servicos_fundo(self, conteudo):
        """Em Configurações: o que o app deixa rodando, quanto gasta, e os botões para desligar."""
        topo = Gtk.Box(spacing=10)
        topo.pack_start(g.rotulo("Serviços do app em segundo plano", "secao"), False, False, 0)
        self.sf_total = g.rotulo("", "status")
        topo.pack_end(self.sf_total, False, False, 0)
        conteudo.pack_start(topo, False, False, 0)
        conteudo.pack_start(g.rotulo(
            "O que o Control Center deixa rodando com o app fechado. Desligar um serviço não desfaz os ajustes "
            "(memória, disco, rede continuam valendo): só para aquele trabalho de fundo. Num PC modesto, desligue "
            "o que você não usa.", "intro", wrap=True, chars=90), False, False, 0)
        lista = g.nova_lista()
        self.sf_pausa = Gtk.Switch(active=g.ler_config().get("pausar_jogos", True))
        self.sf_pausa.set_valign(Gtk.Align.CENTER)
        self.sf_pausa.connect("notify::active", lambda sw, _p: g.gravar_config(pausar_jogos=sw.get_active()))
        lista.add(g.linha_lista("applications-games-symbolic", "Pausar durante os jogos",
                                "Com um jogo aberto (Steam, Proton ou Wine), o histórico de temperaturas, o ícone da "
                                "bandeja e o guardião param sozinhos e voltam quando o jogo fecha. As ventoinhas "
                                "continuam: elas esfriam o PC.", self.sf_pausa)[0])
        conteudo.pack_start(lista, False, False, 0)
        self.sf_lista = g.nova_lista()
        conteudo.pack_start(self.sf_lista, False, False, 0)
        linha = Gtk.Box(spacing=10)
        self.sf_b_todos = Gtk.Button(label="Desligar todos os serviços de fundo")
        self.sf_b_todos.get_style_context().add_class("destructive-action")
        self.sf_b_todos.connect("clicked", self._sf_desligar_todos)
        linha.pack_start(self.sf_b_todos, False, False, 0)
        self.sf_msg = g.rotulo("", "status", wrap=True)
        linha.pack_start(self.sf_msg, True, True, 0)
        conteudo.pack_start(linha, False, False, 0)
        GLib.idle_add(self._sf_ler)

    def _sf_ler(self):
        def trabalho():
            GLib.idle_add(self._sf_mostrar, ct.servicos_fundo())
        threading.Thread(target=trabalho, daemon=True).start()
        return False

    def _sf_mostrar(self, servs):
        _limpar(self.sf_lista)
        self.sf_servs = servs
        ligados = [x for x in servs if x["ligado"]]
        ram = sum(x["ram"] for x in ligados)
        cpu = sum(x["cpu_pct"] for x in ligados)
        self.sf_total.set_text(f"{len(ligados)} ligados · {_mb(ram)} de RAM · {_v(cpu, 2)} % de um núcleo"
                               if ligados else "nenhum ligado")
        import ferramentas as fe
        jogo = fe.pausa_ativa()
        for x in servs:
            caixa = Gtk.Box(spacing=8)
            if x["ligado"]:
                uso = g.rotulo(f"{_mb(x['ram'])} · {_v(x['cpu_pct'], 2)} %" if x["ram"] else "", "status")
                caixa.pack_start(uso, False, False, 0)
                b = Gtk.Button(label="Desligar")
                b.connect("clicked", lambda _b, x=x: self._sf_desligar([x]))
                caixa.pack_start(b, False, False, 0)
            tags = []
            if x["ligado"] and x["pausa"] and jogo:
                tags.append("pausado no jogo")
            elif x["ligado"] and x["pausa"]:
                tags.append("pausa nos jogos")
            texto = x["texto"] + ("" if x["ligado"] else " Desligado: religue pela página do ajuste.")
            self.sf_lista.add(g.linha_lista("system-run-symbolic", x["nome"], texto, caixa, tags=tuple(tags))[0])
        if not servs:
            self.sf_lista.add(g.linha_lista("emblem-ok-symbolic", "Nenhum serviço do app rodando", "")[0])
        self.sf_b_todos.set_sensitive(bool(ligados))
        self.sf_lista.show_all()
        return False

    def _sf_desligar(self, servs):
        itens = [x["desligar"] for x in servs]
        self.sf_msg.set_text("Desligando…")

        def pronto(ok, s):
            self.sf_msg.set_text("Desligado." if ok else f"Não deu: {s}")
            self._sf_ler()
        ferramentas_rodar(itens, pronto, self.perfil)

    def _sf_desligar_todos(self, *_):
        ligados = [x for x in getattr(self, "sf_servs", []) if x["ligado"]]
        if not ligados or not self._confirmar(
                "Desligar todos os serviços de fundo?",
                "Para: " + ", ".join(x["nome"] for x in ligados) + ".\n\nOs ajustes do app continuam valendo. "
                "As ventoinhas voltam ao controle do BIOS e da placa de vídeo, e o perfil dos navegadores volta para o "
                "disco. Dá para religar cada um pela página dele."):
            return
        self._sf_desligar(ligados)

    # ================================================================ firewall e conexões
    def _pagina_firewall(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        lista = g.nova_lista()
        self.fw_sw = Gtk.Switch()
        self.fw_sw.set_valign(Gtk.Align.CENTER)
        self.fw_mexendo = False
        self.fw_sw.connect("notify::active", self._fw_trocou)
        row, self.fw_desc = g.linha_lista("security-high-symbolic", "Firewall (ufw)", "Lendo…", self.fw_sw)
        lista.add(row)
        conteudo.pack_start(lista, False, False, 0)
        conteudo.pack_start(g.rotulo(
            "Ligado, ele bloqueia as conexões que chegam de fora sem você pedir e deixa sair tudo o que você usa "
            "(navegador, jogos, Steam). Atrás de um roteador de casa o risco já é baixo; o firewall protege em redes "
            "públicas (Wi-Fi de café, faculdade) e de programas que abrem portas sem avisar.", "intro", wrap=True,
            chars=90), False, False, 0)
        conteudo.pack_start(g.rotulo("Programas recebendo conexões", "secao"), False, False, 0)
        self.fw_escuta = g.nova_lista()
        conteudo.pack_start(self.fw_escuta, False, False, 0)
        topo = Gtk.Box(spacing=10)
        topo.pack_start(g.rotulo("Uso de rede agora", "secao"), False, False, 0)
        self.fw_b_medir = Gtk.Button(label="Medir por 5 segundos")
        self.fw_b_medir.connect("clicked", self._fw_medir)
        topo.pack_end(self.fw_b_medir, False, False, 0)
        conteudo.pack_start(topo, False, False, 0)
        self.fw_uso = g.nova_lista()
        conteudo.pack_start(self.fw_uso, False, False, 0)
        self.fw_uso_msg = g.rotulo("Quanto cada programa está enviando e recebendo, pelo nethogs (pede a senha).",
                                   "status", wrap=True)
        conteudo.pack_start(self.fw_uso_msg, False, False, 0)
        GLib.idle_add(self._fw_ler)
        return g.pagina_rolavel(conteudo)

    def _fw_ler(self):
        def trabalho():
            GLib.idle_add(self._fw_mostrar, ct.firewall(), ct.escutando())
        threading.Thread(target=trabalho, daemon=True).start()
        return False

    def _fw_mostrar(self, fw, esc):
        self.fw_mexendo = True
        self.fw_sw.set_active(bool(fw["ativo"]))
        self.fw_mexendo = False
        if not fw["instalado"]:
            self.fw_desc.set_text("O ufw não está instalado: ligar instala (uns 300 KB).")
        elif fw["ativo"] is None:
            self.fw_desc.set_text("Não deu para ler o estado sem a senha.")
        elif fw["ativo"]:
            self.fw_desc.set_text("Ligado: bloqueando o que chega de fora" +
                                  (f" · {len(fw['regras'])} exceções" if fw["regras"] else "") + ".")
        else:
            self.fw_desc.set_text("Desligado: qualquer programa pode receber conexões de quem estiver na rede.")
        _limpar(self.fw_escuta)
        fora = [e for e in esc if not e["local"]]
        for e in fora:
            onde = "só a rede local" if e["rede_local"] else "qualquer rede"
            bloq = " · o firewall bloqueia de fora" if fw["ativo"] else ""
            nome = e["programa"] if e["programa"] != "?" else "programa do sistema (precisa da senha para ver o nome)"
            self.fw_escuta.add(g.linha_lista("network-server-symbolic", nome,
                                             f"porta {e['porta']} ({e['proto'].upper()}) · {onde}{bloq} · "
                                             f"{ct.explicar(e['programa']) or 'aceita conexões de outros aparelhos'}")[0])
        if not fora:
            self.fw_escuta.add(g.linha_lista("emblem-ok-symbolic", "Nenhum programa aceitando conexões de fora",
                                             f"{len(esc)} só conversam com o próprio PC, o que é normal.")[0])
        self.fw_escuta.show_all()
        return False

    def _fw_trocou(self, sw, _p):
        if self.fw_mexendo:
            return
        self.fw_sw.set_sensitive(False)
        self.fw_desc.set_text("Aplicando…")
        ferramentas_rodar(["firewall" if sw.get_active() else "firewalloff"],
                          lambda ok, s: (self.fw_sw.set_sensitive(True), self._fw_ler(),
                                         None if ok else self.fw_desc.set_text(f"Não deu: {s}")), self.perfil)

    def _fw_medir(self, *_):
        if not shutil.which("nethogs"):
            self.fw_b_medir.set_sensitive(False)
            self.fw_uso_msg.set_text("Instalando o nethogs (uns 100 KB)…")
            ferramentas_rodar(["nethogs"], lambda ok, s: (self.fw_b_medir.set_sensitive(True),
                                                         self._fw_medir() if ok and shutil.which("nethogs") else
                                                         self.fw_uso_msg.set_text(f"Não deu: {s}")), self.perfil)
            return
        self.fw_b_medir.set_sensitive(False)
        self.fw_uso_msg.set_text("Medindo…")

        def trabalho():
            if not g.liberar_sudo():
                GLib.idle_add(self._fw_uso_mostrar, None, "senha não informada")
                return
            GLib.idle_add(self._fw_uso_mostrar, ct.uso_rede(5), "")
        threading.Thread(target=trabalho, daemon=True).start()

    def _fw_uso_mostrar(self, uso, erro):
        self.fw_b_medir.set_sensitive(True)
        _limpar(self.fw_uso)
        if uso is None:
            self.fw_uso_msg.set_text(f"Não deu para medir: {erro or 'o nethogs não respondeu'}.")
            return False
        for prog, env, rec in uso[:12]:
            self.fw_uso.add(g.linha_lista("network-transmit-receive-symbolic", prog,
                                          f"recebendo {_v(rec)} KB/s · enviando {_v(env)} KB/s")[0])
        self.fw_uso_msg.set_text("Média dos últimos segundos." if uso else
                                 "Nenhum programa usando a rede agora.")
        self.fw_uso.show_all()
        return False

    # ================================================================ atualizações
    def _pagina_atualizacoes(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        topo = Gtk.Box(spacing=10)
        topo.pack_start(g.rotulo("Sistema, Flatpaks, driver de vídeo e firmware numa tela só. Antes das "
                                 "atualizações grandes (kernel, driver ou muitos pacotes), o app pode criar um ponto "
                                 "de restauração do Timeshift: se algo quebrar, o sistema volta ao estado de antes.",
                                 "intro", wrap=True, chars=80), True, True, 0)
        self.at_b_procurar = Gtk.Button(label="Procurar de novo")
        self.at_b_procurar.set_valign(Gtk.Align.CENTER)
        self.at_b_procurar.connect("clicked", lambda *_: self._at_ler(baixar_lista=True))
        topo.pack_end(self.at_b_procurar, False, False, 0)
        conteudo.pack_start(topo, False, False, 0)
        self.at_lista = g.nova_lista()
        conteudo.pack_start(self.at_lista, False, False, 0)
        linha = Gtk.Box(spacing=10)
        self.at_ponto = Gtk.CheckButton(label="Criar um ponto de restauração antes (Timeshift)")
        linha.pack_start(self.at_ponto, False, False, 0)
        self.at_b_tudo = Gtk.Button(label="Atualizar tudo")
        self.at_b_tudo.get_style_context().add_class("suggested-action")
        self.at_b_tudo.connect("clicked", self._at_atualizar)
        linha.pack_end(self.at_b_tudo, False, False, 0)
        conteudo.pack_start(linha, False, False, 0)
        self.at_msg = g.rotulo("Procurando…", "status", wrap=True)
        conteudo.pack_start(self.at_msg, False, False, 0)
        conteudo.pack_start(g.rotulo("Histórico", "secao"), False, False, 0)
        self.at_hist = g.nova_lista()
        conteudo.pack_start(self.at_hist, False, False, 0)
        self._secao_ajustes(conteudo, "Downloads das atualizações", ["aptrapido"])
        self.at_dados = {}
        GLib.idle_add(self._at_ler)
        return g.pagina_rolavel(conteudo)

    def _at_ler(self, baixar_lista=False):
        self.at_b_procurar.set_sensitive(False)
        self.at_b_tudo.set_sensitive(False)
        self.at_msg.set_text("Baixando a lista de atualizações…" if baixar_lista else "Procurando…")

        def trabalho():
            if baixar_lista and not g.SIMULAR and g.liberar_sudo():
                subprocess.run(["sudo", "-n", "apt-get", "update", "-q"], capture_output=True, timeout=300)
                if shutil.which("fwupdmgr"):
                    subprocess.run(["sudo", "-n", "fwupdmgr", "refresh", "--force"], capture_output=True, timeout=120)
            d = {"apt": ct.apt_pendentes(), "flatpak": ct.flatpak_pendentes(), "fw": ct.firmware_pendentes(),
                 "nvidia": ct.driver_nvidia(), "ts": ct.timeshift(),
                 "hist": sorted(ct.historico_apt(30) + ct.historico_flatpak(10), key=lambda x: x["quando"],
                                reverse=True)[:30]}
            GLib.idle_add(self._at_mostrar, d)
        threading.Thread(target=trabalho, daemon=True).start()
        return False

    def _at_mostrar(self, d):
        self.at_dados = d
        self.at_b_procurar.set_sensitive(True)
        _limpar(self.at_lista)
        apt = d["apt"]
        kern = [p for p in apt if p["tipo"] == "kernel"]
        drv = [p for p in apt if p["tipo"] == "driver de vídeo"]
        sub = (f"{len(apt)} pacotes" + (" · inclui o kernel" if kern else "") + (" · inclui o driver de vídeo" if drv
                                                                                    else "")) if apt else "Em dia."
        exp = Gtk.Expander(label="ver a lista")
        exp.add(g.rotulo(", ".join(f"{p['pacote']} {p['para']}" for p in apt[:120]), "status", wrap=True, chars=90))
        self.at_lista.add(g.linha_lista("system-software-update-symbolic", "Sistema (apt)", sub,
                                        exp if apt else None, tags=("importante",) if kern or drv else ())[0])
        fp = d["flatpak"]
        self.at_lista.add(g.linha_lista("package-x-generic-symbolic", "Flatpaks",
                                        ", ".join(f"{x['nome']} {x['versao']}".strip() for x in fp[:8])
                                        + ("…" if len(fp) > 8 else "") if fp else "Em dia.")[0])
        fw = d["fw"]
        self.at_lista.add(g.linha_lista("drive-harddisk-solidstate-symbolic", "Firmware (fwupd)",
                                        "O fwupd não está instalado (sudo apt install fwupd)." if fw is None else
                                        "; ".join(f"{x['aparelho']}: {x['de']} → {x['para']}" for x in fw) if fw else
                                        "Em dia (SSD, placa-mãe e periféricos que o fabricante publica no LVFS).")[0])
        nv = d["nvidia"]
        if nv:
            novo = nv["candidata"] and not nv["candidata"].startswith(nv["versao"])
            texto = f"{nv['pacote']}, versão {nv['versao']}" + (
                f" · a {nv['candidata'].split('-')[0]} vem junto com a atualização do sistema" if novo else " · em dia")
            if nv["series_novas"]:
                texto += (f". Há séries mais novas ({', '.join(map(str, nv['series_novas'][-2:]))}): troque pelo "
                          "Gerenciador de drivers do Mint se precisar de um jogo novo.")
            self.at_lista.add(g.linha_lista("video-display-symbolic", "Driver da NVIDIA", texto)[0])
        ts = d["ts"]
        if ts["instalado"]:
            b = Gtk.Button(label="Abrir o Timeshift")
            b.connect("clicked", lambda *_: subprocess.Popen(["timeshift-launcher"], start_new_session=True))
            ult = ts["ultimo"]
            self.at_lista.add(g.linha_lista("document-revert-symbolic", "Pontos de restauração (Timeshift)",
                                            ((f"Último: {ult[8:10]}/{ult[5:7]}/{ult[:4]} às {ult[11:13]}:{ult[14:16]}"
                                              if ult else "Nenhum ponto ainda.") if ts["configurado"] else
                                             "O Timeshift não está configurado: o app não cria pontos sem você "
                                             "escolher o disco dele. Se quiser, configure pelo botão."), b)[0])
        self.at_lista.show_all()
        grande = bool(kern or drv or len(apt) >= 25)
        # só com o Timeshift já configurado por você: o app nunca escolhe o disco dos pontos sozinho
        self.at_ponto.set_visible(ts["configurado"])
        self.at_ponto.set_active(ts["configurado"] and grande)
        pend = bool(apt or fp or fw)
        self.at_b_tudo.set_sensitive(pend)
        self.at_msg.set_text("Há atualizações." + (" Esta é grande: o ponto de restauração vem marcado."
                                                   if grande and ts["configurado"] else "") if pend else "Tudo em dia.")
        _limpar(self.at_hist)
        for h in d["hist"]:
            q = h["quando"]
            quando = f"{q[8:10]}/{q[5:7]} {q[11:16]}" if q[:4].isdigit() else q
            pacs = h["pacotes"]
            titulo = f"{h['acao'].capitalize()} {pacs[0]}" + (f" e mais {len(pacs) - 1}" if len(pacs) > 1 else "")
            exp = None
            if len(pacs) > 1:
                exp = Gtk.Expander(label="ver")
                exp.add(g.rotulo(", ".join(f"{p} {v}" for p, v in h["versoes"][:200]), "status", wrap=True, chars=90))
            self.at_hist.add(g.linha_lista("document-open-recent-symbolic", titulo, quando, exp)[0])
        if not d["hist"]:
            self.at_hist.add(g.linha_lista("dialog-information-symbolic", "Nada no histórico ainda", "")[0])
        self.at_hist.show_all()
        return False

    def _at_atualizar(self, *_):
        d = self.at_dados
        itens = []
        if self.at_ponto.get_visible() and self.at_ponto.get_active():
            itens.append("pontorestauracao")
        if d.get("apt"):
            itens.append("atualizarapt")
        if d.get("flatpak"):
            itens.append("atualizarflatpak")
        if d.get("fw"):
            itens.append("atualizarfirmware")
        if not itens:
            return
        self.iniciar(itens)

    # ================================================================ relatório
    def _pagina_relatorio(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        conteudo.pack_start(g.rotulo(
            "Um arquivo com todas as peças, a saúde de cada uma, os discos, as temperaturas das últimas 48 horas e os "
            "benchmarks. Para mandar a um técnico, pedir ajuda num fórum ou anunciar o PC para venda.", "intro",
            wrap=True, chars=90), False, False, 0)
        lista = g.nova_lista()
        self.rl_serie = Gtk.Switch(active=True)
        self.rl_serie.set_valign(Gtk.Align.CENTER)
        lista.add(g.linha_lista("security-high-symbolic", "Esconder os números de série",
                                "Recomendado para postar em fórum ou anúncio. Desligue só para mandar a um técnico "
                                "ou à garantia.", self.rl_serie)[0])
        conteudo.pack_start(lista, False, False, 0)
        linha = Gtk.Box(spacing=8)
        b_pdf = Gtk.Button(label="Gerar PDF")
        b_pdf.get_style_context().add_class("suggested-action")
        b_pdf.connect("clicked", lambda *_: self._rl_gerar(True))
        linha.pack_start(b_pdf, False, False, 0)
        b_html = Gtk.Button(label="Gerar página (HTML)")
        b_html.connect("clicked", lambda *_: self._rl_gerar(False))
        linha.pack_start(b_html, False, False, 0)
        self.rl_botoes = [b_pdf, b_html]
        conteudo.pack_start(linha, False, False, 0)
        self.rl_msg = g.rotulo("", "intro", wrap=True)
        conteudo.pack_start(self.rl_msg, False, False, 0)
        self.rl_abrir = Gtk.Box(spacing=8)
        conteudo.pack_start(self.rl_abrir, False, False, 0)
        return g.pagina_rolavel(conteudo)

    def _rl_pasta(self):
        try:
            d = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True).stdout.strip()
        except OSError:
            d = ""
        return d if d and os.path.isdir(d) and d != g.CASA else os.path.join(g.CASA, "Documentos")

    def _rl_gerar(self, pdf):
        for b in self.rl_botoes:
            b.set_sensitive(False)
        _limpar(self.rl_abrir)
        self.rl_msg.set_text("Lendo o PC… (uns 10 segundos)")
        pasta = self._rl_pasta()
        base = os.path.join(pasta, f"relatorio-do-pc-{time.strftime('%Y-%m-%d')}")
        esconder = self.rl_serie.get_active()

        def trabalho():
            try:
                arq = ct.relatorio(base + ".html", esconder,
                                   avisar=lambda e: GLib.idle_add(self.rl_msg.set_text, e + "…"))
                GLib.idle_add(self._rl_html_pronto, arq, pdf)
            except Exception as e:     # noqa: BLE001 - mostra na página
                GLib.idle_add(self._rl_fim, None, str(e))
        threading.Thread(target=trabalho, daemon=True).start()

    def _rl_html_pronto(self, arq, pdf):
        if not pdf:
            self._rl_fim(arq, "")
            return False
        try:
            gi.require_version("WebKit2", "4.1")
            from gi.repository import WebKit2
        except (ValueError, ImportError):
            self._rl_fim(arq, "sem o WebKit para gerar o PDF: abra a página e use Ctrl+P > Salvar como PDF")
            return False
        self.rl_msg.set_text("Gerando o PDF…")
        web = WebKit2.WebView()
        self.rl_web = Gtk.OffscreenWindow()
        self.rl_web.add(web)
        self.rl_web.set_default_size(1000, 1400)
        self.rl_web.show_all()
        destino = arq[:-5] + ".pdf"

        def carregou(_w, ev):
            if ev != WebKit2.LoadEvent.FINISHED:
                return
            ps = Gtk.PrintSettings()
            ps.set_printer(GLib.dgettext("gtk30", "Print to File"))      # o nome é traduzido ("Imprimir em arquivo")
            ps.set(Gtk.PRINT_SETTINGS_OUTPUT_FILE_FORMAT, "pdf")
            ps.set(Gtk.PRINT_SETTINGS_OUTPUT_URI, "file://" + destino)
            setup = Gtk.PageSetup()
            setup.set_paper_size(Gtk.PaperSize.new(Gtk.PAPER_NAME_A4))
            op = WebKit2.PrintOperation.new(web)
            op.set_print_settings(ps)
            op.set_page_setup(setup)
            def terminou(*_):
                def conferir(n=[0]):
                    n[0] += 1
                    if os.path.exists(destino) and os.path.getsize(destino) > 0:
                        self._rl_fim(destino, "")
                    elif n[0] < 20:
                        return True
                    else:
                        self._rl_fim(arq, "o PDF não foi gravado; ficou a página HTML (abra e use Ctrl+P)")
                    self.rl_web.destroy()
                    return False
                GLib.timeout_add(300, conferir)
            op.connect("finished", terminou)
            op.connect("failed", lambda _o, e: self._rl_fim(arq, f"o PDF falhou ({e.message}); ficou a página HTML"))
            op.print_()
        web.connect("load-changed", carregou)
        web.load_uri("file://" + arq)
        return False

    def _rl_fim(self, arq, erro):
        for b in self.rl_botoes:
            b.set_sensitive(True)
        _limpar(self.rl_abrir)
        if not arq:
            self.rl_msg.set_text(f"Não deu para gerar: {erro}")
            return False
        self.rl_msg.set_text(f"Pronto: {arq}" + (f"\n({erro})" if erro else ""))
        for rot, alvo in (("Abrir o relatório", arq), ("Abrir a pasta", os.path.dirname(arq))):
            b = Gtk.Button(label=rot)
            b.connect("clicked", lambda _b, a=alvo: subprocess.Popen(["xdg-open", a], start_new_session=True))
            self.rl_abrir.pack_start(b, False, False, 0)
        self.rl_abrir.show_all()
        return False


def ferramentas_rodar(itens, pronto, perfil):
    """Itens do script em segundo plano (o mesmo das ferramentas da Saúde)."""
    import ferramentas_gui
    ferramentas_gui._rodar_script(itens, lambda ok, s: (pronto(ok, s), False)[1], perfil=perfil)
