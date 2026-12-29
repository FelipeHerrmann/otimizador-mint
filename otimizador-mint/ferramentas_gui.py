"""Control Center FH: janelas das ferramentas da Saúde dos componentes.

Microfone, webcam, controle de jogo, histórico de temperaturas, brilho do monitor, benchmark e autonomia da
bateria. A janela principal herda FerramentasMixin; `g` é o módulo da janela (rotulo, classe, SCRIPT...),
preenchido por ela ao importar.
"""
import math
import os
import shutil
import subprocess
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk   # noqa: E402

import ferramentas as fe   # noqa: E402

g = None        # o módulo da janela principal

CORES = [(0.13, 0.83, 0.93), (0.66, 0.33, 0.97), (0.98, 0.62, 0.2), (0.3, 0.85, 0.45), (0.95, 0.35, 0.45)]
CIANO = CORES[0]


def _gst():
    """O GStreamer, ou None se faltar no sistema."""
    try:
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        return Gst
    except (ValueError, ImportError):
        return None


def _rodar_script(itens, pronto, root=True, perfil="8gb"):
    """Roda o script em segundo plano (com a senha de administrador, se preciso) e chama pronto(ok, texto)."""
    def trabalho():
        if g.SIMULAR:
            GLib.idle_add(pronto, True, "Simulação: nada foi mudado")
            return
        if root and subprocess.run(["sudo", "-n", "true"], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL).returncode != 0:
            if subprocess.run([g.SCRIPT, "--autorizar"], stdin=subprocess.DEVNULL,
                              capture_output=True).returncode != 0:
                GLib.idle_add(pronto, False, "senha não informada")
                return
        r = subprocess.run([g.SCRIPT, "--perfil", perfil, "--executar", " ".join(itens)],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        texto = g.ANSI.sub("", r.stdout + r.stderr)
        falha = [l for l in texto.splitlines() if "[falhou]" in l]
        GLib.idle_add(pronto, r.returncode == 0 and not falha,
                      (falha[-1].split("[falhou]", 1)[1].strip() if falha else ""))
    threading.Thread(target=trabalho, daemon=True).start()


class Grafico(Gtk.DrawingArea):
    """Linhas de temperatura no tempo. series: [(nome, cor, [(t, valor)])]; limites: [(valor, cor, texto)]."""

    def __init__(self, altura=260):
        super().__init__()
        self.series, self.limites, self.janela_h = [], [], 6
        self.set_size_request(-1, altura)
        self.connect("draw", self._desenhar)

    def definir(self, series, limites, horas):
        self.series, self.limites, self.janela_h = series, limites, horas
        self.queue_draw()

    def _desenhar(self, _w, cr):
        a = self.get_allocation()
        x, y, w, h = 44, 10, a.width - 56, a.height - 34
        cor = self.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        fg = (cor.red, cor.green, cor.blue)
        cr.select_font_face("Sans")
        cr.set_font_size(10)
        fim = time.time()
        ini = fim - self.janela_h * 3600
        vals = [v for _n, _c, pts in self.series for _t, v in pts] + [l[0] for l in self.limites]
        t0 = 20
        t1 = max(100, int(math.ceil((max(vals) if vals else 90) / 10.0)) * 10)
        def px(t):
            return x + (t - ini) / (fim - ini) * w
        def py(v):
            return y + h - (v - t0) / (t1 - t0) * h
        cr.set_line_width(1)
        for v in range(t0, t1 + 1, 10):
            cr.set_source_rgba(*fg, 0.08)
            cr.move_to(x, py(v)); cr.line_to(x + w, py(v)); cr.stroke()
            cr.set_source_rgba(*fg, 0.55)
            cr.move_to(4, py(v) + 4); cr.show_text(f"{v}°")
        passo = {1: 900, 6: 3600, 24: 4 * 3600, 48: 8 * 3600}.get(self.janela_h, 3600)
        t = (int(ini) // passo + 1) * passo
        while t < fim:
            cr.set_source_rgba(*fg, 0.06)
            cr.move_to(px(t), y); cr.line_to(px(t), y + h); cr.stroke()
            cr.set_source_rgba(*fg, 0.55)
            cr.move_to(px(t) - 14, y + h + 16); cr.show_text(time.strftime("%H:%M", time.localtime(t)))
            t += passo
        for i, (v, c, txt) in enumerate(self.limites):
            cr.set_source_rgba(*c, 0.7)
            cr.set_dash([4, 4])
            cr.move_to(x, py(v)); cr.line_to(x + w, py(v)); cr.stroke()
            cr.set_dash([])
            ext = cr.text_extents(txt)
            # o primeiro texto à esquerda, o segundo à direita: limites próximos (90 e 91 °C) não se sobrepõem
            cr.move_to(x + 6 if i % 2 == 0 else x + w - ext.width - 6, py(v) - 4 - (i // 2) * 12)
            cr.show_text(txt)
        cr.set_line_width(2)
        for _nome, c, pts in self.series:
            cr.set_source_rgba(*c, 1)
            ant = None
            for t, v in pts:
                if t < ini:
                    continue
                if ant is None or t - ant > fe.INTERVALO * 4:       # buraco (PC desligado): não liga os pontos
                    cr.move_to(px(t), py(v))
                else:
                    cr.line_to(px(t), py(v))
                ant = t
            cr.stroke()
        if not any(p for _n, _c, p in self.series):
            cr.set_source_rgba(*fg, 0.6)
            cr.set_font_size(13)
            cr.move_to(x + w / 2 - 120, y + h / 2)
            cr.show_text("Sem leituras neste período ainda")


class DesenhoControle(Gtk.DrawingArea):
    """Os dois analógicos (círculo com o ponto e a zona morta) e os gatilhos."""

    def __init__(self):
        super().__init__()
        self.c = None
        self.zona = 0
        self.set_size_request(-1, 200)
        self.connect("draw", self._desenhar)

    def _analogico(self, cr, cx, cy, r, vx, vy, fg, titulo):
        cr.set_source_rgba(*fg, 0.08)
        cr.arc(cx, cy, r, 0, 2 * math.pi); cr.fill()
        cr.set_source_rgba(*fg, 0.25)
        cr.set_line_width(1)
        cr.arc(cx, cy, r, 0, 2 * math.pi); cr.stroke()
        if self.zona:
            cr.set_source_rgba(0.98, 0.62, 0.2, 0.25)
            cr.arc(cx, cy, r * self.zona / 100, 0, 2 * math.pi); cr.fill()
        cr.move_to(cx - r, cy); cr.line_to(cx + r, cy)
        cr.move_to(cx, cy - r); cr.line_to(cx, cy + r)
        cr.set_source_rgba(*fg, 0.12); cr.stroke()
        cr.set_source_rgba(*CIANO, 1)
        cr.arc(cx + vx * r, cy + vy * r, 7, 0, 2 * math.pi); cr.fill()
        cr.set_source_rgba(*fg, 0.7)
        cr.set_font_size(11)
        cr.move_to(cx - r, cy + r + 16)
        cr.show_text(f"{titulo}  x {vx:+.2f}  y {vy:+.2f}")

    def _desenhar(self, _w, cr):
        a = self.get_allocation()
        cor = self.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        fg = (cor.red, cor.green, cor.blue)
        cr.select_font_face("Sans")
        c = self.c
        if not c:
            return
        r = min(70, (a.height - 40) / 2)
        e = c.eixos
        if 0 in e or 1 in e:
            self._analogico(cr, 30 + r, 10 + r, r, c.eixo(0), c.eixo(1), fg, "Esquerdo")
        if 3 in e or 4 in e:
            self._analogico(cr, 30 + r * 3 + 60, 10 + r, r, c.eixo(3), c.eixo(4), fg, "Direito")
        gat = [(cod, nome) for cod, nome in ((2, "LT"), (5, "RT"), (0x0a, "Freio"), (0x09, "Gás")) if c.e_gatilho(cod)]
        bx = 30 + r * 4 + 120
        for i, (cod, nome) in enumerate(gat):
            v = c.eixo(cod)
            xx = bx + i * 46
            cr.set_source_rgba(*fg, 0.1)
            cr.rectangle(xx, 10, 24, r * 2); cr.fill()
            cr.set_source_rgba(*CORES[1], 1)
            cr.rectangle(xx, 10 + r * 2 * (1 - v), 24, r * 2 * v); cr.fill()
            cr.set_source_rgba(*fg, 0.7)
            cr.set_font_size(11)
            cr.move_to(xx, r * 2 + 26); cr.show_text(f"{nome} {v * 100:.0f}%")


class FerramentasMixin:
    # ================================================================ microfone
    def _ferr_microfone(self, *_):
        Gst = _gst()
        if not Gst or not Gst.ElementFactory.find("pulsesrc"):
            self._avisar("Teste de microfone", "Falta o GStreamer com o plugin de som (gstreamer1.0-pulseaudio).")
            return
        j = self._janela_teste("Teste de microfone", 620, 330)
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=20)
        caixa.pack_start(g.rotulo(
            "Fale normalmente: a barra mostra o volume que chega do microfone em uso. Depois grave 5 segundos e "
            "ouça como você sai para os outros (em chamadas e jogos).", "intro", wrap=True, chars=70), False, False, 0)
        barra = Gtk.LevelBar(min_value=0, max_value=1)
        barra.set_size_request(-1, 18)
        barra.add_offset_value("low", 0.15)
        barra.add_offset_value("high", 0.85)
        barra.add_offset_value("full", 1.0)
        caixa.pack_start(barra, False, False, 0)
        nivel = g.rotulo("", "linha-sub")
        caixa.pack_start(nivel, False, False, 0)
        veredito = g.rotulo("", "intro", wrap=True, chars=70)
        caixa.pack_start(veredito, False, False, 0)
        linha = Gtk.Box(spacing=8)
        b_gravar = classe_bt(Gtk.Button(label="Gravar 5 segundos e ouvir"))
        linha.pack_start(b_gravar, False, False, 0)
        estado = g.rotulo("", "status")
        linha.pack_start(estado, False, False, 0)
        caixa.pack_start(linha, False, False, 0)
        fechar = Gtk.Button(label="Fechar")
        fechar.connect("clicked", lambda *_: j.destroy())
        caixa.pack_end(fechar, False, False, 0)
        j.add(caixa)
        arq = os.path.join(g.CASA, ".cache", "ccfh-microfone.wav")
        st = {"pico": -90.0, "max_grav": -90.0, "gravando": False, "pipe": None}

        def nova_pipe(gravar):
            if st["pipe"]:
                st["pipe"].set_state(Gst.State.NULL)
            desc = "pulsesrc ! audioconvert ! level interval=60000000 post-messages=true ! "
            desc += f'audioconvert ! wavenc ! filesink location="{arq}"' if gravar else "fakesink sync=false"
            p = Gst.parse_launch(desc)
            bus = p.get_bus()
            bus.add_signal_watch()
            bus.connect("message", mensagem)
            p.set_state(Gst.State.PLAYING)
            st["pipe"] = p

        def mensagem(_bus, msg):
            if msg.type == Gst.MessageType.ELEMENT and msg.get_structure().get_name() == "level":
                picos = msg.get_structure().get_value("peak")
                db = max(-90.0, max(picos)) if picos else -90.0
                st["pico"] = db
                if st["gravando"]:
                    st["max_grav"] = max(st["max_grav"], db)
                barra.set_value(max(0.0, min(1.0, (db + 60) / 60)))
                nivel.set_text("silêncio total (microfone mudo ou desligado?)" if db <= -89 else
                               f"pico agora: {db:.0f} dB")
            elif msg.type == Gst.MessageType.EOS:
                st["pipe"].set_state(Gst.State.NULL)
                st["pipe"] = None
                st["gravando"] = False
                avaliar(st["max_grav"])
                tocador = next((t for t in ("paplay", "pw-play", "aplay") if shutil.which(t)), None)
                if tocador and os.path.exists(arq):
                    estado.set_text("Tocando a gravação…")
                    p = subprocess.Popen([tocador, arq], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    def esperar():
                        if p.poll() is None:
                            return True
                        estado.set_text("")
                        b_gravar.set_sensitive(True)
                        if j.get_visible():
                            nova_pipe(False)
                        return False
                    GLib.timeout_add(200, esperar)
                else:
                    b_gravar.set_sensitive(True)
                    nova_pipe(False)
            elif msg.type == Gst.MessageType.ERROR:
                erro, _dbg = msg.parse_error()
                veredito.set_text(f"Não deu para abrir o microfone: {erro.message}")

        def avaliar(db):
            if db <= -50:
                veredito.set_text("Quase nada chegou: o microfone está mudo, desligado ou é outro o escolhido. Veja "
                                  "em Configurações de som > Entrada.")
            elif db < -30:
                veredito.set_text(f"Baixo (pico de {db:.0f} dB): os outros vão te ouvir longe. Aumente o volume de "
                                  "entrada ou chegue mais perto.")
            elif db >= -1:
                veredito.set_text(f"Estourando (pico de {db:.0f} dB): a voz sai distorcida. Baixe o volume de "
                                  "entrada um pouco.")
            else:
                veredito.set_text(f"Bom (pico de {db:.0f} dB): volume na medida.")

        def gravar(*_):
            b_gravar.set_sensitive(False)
            st["max_grav"] = -90.0
            st["gravando"] = True
            estado.set_text("Gravando… fale agora")
            nova_pipe(True)
            def parar():
                if st["pipe"]:
                    st["pipe"].send_event(Gst.Event.new_eos())
                return False
            GLib.timeout_add(5000, parar)
        b_gravar.connect("clicked", gravar)

        def fechou(*_):
            if st["pipe"]:
                st["pipe"].set_state(Gst.State.NULL)
                st["pipe"] = None
        j.connect("destroy", fechou)
        j.show_all()
        nova_pipe(False)

    # ================================================================ webcam
    def _ferr_webcam(self, *_):
        Gst = _gst()
        cams = fe.cameras()
        teste = os.environ.get("CCFH_TESTE_CAM") == "1"
        if not Gst or not Gst.ElementFactory.find("gtksink"):
            self._avisar("Teste de webcam", "Falta o GStreamer com o gtksink (gstreamer1.0-gtk3).")
            return
        if not cams and not teste:
            self._avisar("Teste de webcam", "Nenhuma câmera ligada. Ligue a webcam e abra o teste de novo.")
            return
        j = self._janela_teste("Teste de webcam", 760, 600)
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=16)
        topo = Gtk.Box(spacing=10)
        escolha = Gtk.ComboBoxText()
        for c in cams:
            escolha.append(c["dev"], f"{c['nome']} ({c['dev']})")
        if teste and not cams:
            escolha.append("teste", "Imagem de teste")
        escolha.set_active(0)
        topo.pack_start(escolha, False, False, 0)
        info = g.rotulo("Abrindo a câmera…", "linha-sub")
        topo.pack_start(info, True, True, 0)
        caixa.pack_start(topo, False, False, 0)
        area = Gtk.Box()
        area.set_size_request(-1, 420)
        caixa.pack_start(area, True, True, 0)
        dica = g.rotulo("Imagem travando ou abaixo de 24 FPS: pouca luz faz a câmera baixar o FPS. Acenda a luz ou "
                        "ligue a câmera numa porta USB do PC (não num hub).", "status", wrap=True, chars=80)
        caixa.pack_start(dica, False, False, 0)
        fechar = Gtk.Button(label="Fechar")
        fechar.connect("clicked", lambda *_: j.destroy())
        caixa.pack_end(fechar, False, False, 0)
        j.add(caixa)
        st = {"pipe": None, "quadros": 0, "t0": 0.0, "caps": ""}

        def abrir(*_):
            if st["pipe"]:
                st["pipe"].set_state(Gst.State.NULL)
            for w in area.get_children():
                area.remove(w)
            dev = escolha.get_active_id()
            fonte = "videotestsrc is-live=true" if dev == "teste" else f'v4l2src device="{dev}"'
            p = Gst.parse_launch(f"{fonte} ! identity name=conta ! videoconvert ! gtksink name=tela sync=false")
            tela = p.get_by_name("tela")
            area.pack_start(tela.props.widget, True, True, 0)
            area.show_all()
            st.update(quadros=0, t0=time.time(), caps="")
            pad = p.get_by_name("conta").get_static_pad("src")

            def contar(pad_, _info):
                st["quadros"] += 1
                if not st["caps"]:
                    c = pad_.get_current_caps()
                    if c:
                        s = c.get_structure(0)
                        fr = s.get_fraction("framerate")
                        st["caps"] = f"{s.get_value('width')}×{s.get_value('height')}" + \
                            (f", pede {fr.value_numerator / max(fr.value_denominator, 1):.0f} FPS" if fr[0] and
                             fr.value_numerator else "") + f" · {s.get_name().split('/')[-1]}"
                return Gst.PadProbeReturn.OK
            pad.add_probe(Gst.PadProbeType.BUFFER, contar)
            bus = p.get_bus()
            bus.add_signal_watch()

            def msg(_b, m):
                if m.type == Gst.MessageType.ERROR:
                    erro, _dbg = m.parse_error()
                    info.set_text(f"Não deu para abrir: {erro.message}. Outro programa (Zoom, Meet, OBS) pode "
                                  "estar usando a câmera.")
            bus.connect("message", msg)
            p.set_state(Gst.State.PLAYING)
            st["pipe"] = p

        def medir():
            if not j.get_visible() and st["pipe"] is None:
                return False
            dt = time.time() - st["t0"]
            if st["pipe"] and dt >= 2:
                fps = st["quadros"] / dt
                info.set_text(f"{st['caps']} · {fps:.0f} FPS reais")
                st.update(quadros=0, t0=time.time())
            return True
        escolha.connect("changed", abrir)

        def fechou(*_):
            if st["pipe"]:
                st["pipe"].set_state(Gst.State.NULL)
                st["pipe"] = None
        j.connect("destroy", fechou)
        j.show_all()
        abrir()
        GLib.timeout_add(500, medir)

    # ================================================================ controle de jogo
    def _ferr_controle(self, *_):
        j = self._janela_teste("Teste de controle de jogo", 820, 560)
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=18)
        topo = Gtk.Box(spacing=10)
        escolha = Gtk.ComboBoxText()
        topo.pack_start(escolha, False, False, 0)
        info = g.rotulo("", "linha-sub", wrap=True)
        topo.pack_start(info, True, True, 0)
        caixa.pack_start(topo, False, False, 0)
        desenho = DesenhoControle()
        caixa.pack_start(desenho, False, False, 0)
        botoes = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=12, homogeneous=True,
                             min_children_per_line=6, column_spacing=6, row_spacing=6)
        caixa.pack_start(botoes, False, False, 0)
        linha = Gtk.Box(spacing=10)
        b_drift = Gtk.Button(label="Medir o drift dos analógicos")
        b_drift.set_tooltip_text("Solte os analógicos e não encoste no controle por 3 segundos")
        linha.pack_start(b_drift, False, False, 0)
        res = g.rotulo("", "intro", wrap=True, chars=60)
        linha.pack_start(res, True, True, 0)
        caixa.pack_start(linha, False, False, 0)
        vazio = g.rotulo("Nenhum controle ligado. Ligue o controle pelo cabo USB ou pelo Bluetooth: ele aparece "
                         "aqui sozinho.", "intro", wrap=True)
        caixa.pack_start(vazio, False, False, 0)
        caixa.pack_start(g.rotulo(
            "Aperte cada botão: ele acende enquanto está apertado e fica marcado depois. Botão que não acende está "
            "com defeito (ou o controle usa outro modo: em controles com chave X/D, use o X). Drift é o analógico "
            "mexer sozinho; a zona morta ignora esse pedaço.", "status", wrap=True, chars=90), False, False, 0)
        fechar = Gtk.Button(label="Fechar")
        fechar.connect("clicked", lambda *_: j.destroy())
        caixa.pack_end(fechar, False, False, 0)
        j.add(caixa)
        st = {"c": None, "lista": [], "w_botoes": {}, "drift": None, "aberto": True}

        def montar_botoes():
            for w in botoes.get_children():
                botoes.remove(w)
            st["w_botoes"] = {}
            c = st["c"]
            if not c:
                return
            for cod in c.botoes:
                if cod < 0x120 or cod > 0x2ff:
                    continue
                r = g.rotulo(fe.BOTOES.get(cod, hex(cod)), "linha-titulo", xalign=0.5)
                caixa_b = g.classe(Gtk.Box(), "metrica")
                caixa_b.pack_start(r, True, True, 0)
                botoes.add(caixa_b)
                st["w_botoes"][cod] = caixa_b
            for cod in (0x10, 0x11):        # direcional que vem como eixo (HAT)
                if cod in c.eixos:
                    for nome, sinal in ((("←", -1), ("→", 1)) if cod == 0x10 else (("↑", -1), ("↓", 1))):
                        r = g.rotulo(nome, "linha-titulo", xalign=0.5)
                        caixa_b = g.classe(Gtk.Box(), "metrica")
                        caixa_b.pack_start(r, True, True, 0)
                        botoes.add(caixa_b)
                        st["w_botoes"][(cod, sinal)] = caixa_b
            botoes.show_all()

        def abrir(*_):
            if st["c"]:
                st["c"].fechar()
                st["c"] = None
            ev = escolha.get_active_id()
            if not ev:
                return
            try:
                st["c"] = fe.Controle(ev)
            except OSError as e:
                info.set_text(f"Sem acesso ao controle ({e.strerror}). Desligue e ligue o controle de novo.")
                return
            c = st["c"]
            item = next((x for x in st["lista"] if x["evento"] == ev), {})
            info.set_text(" · ".join(x for x in (item.get("conexao", ""), f"{len(c.botoes)} botões",
                                                 f"{len(c.eixos)} eixos") if x))
            desenho.c = c
            desenho.zona = 0
            montar_botoes()

        def procurar():
            if not st["aberto"]:
                return False
            lista = fe.controles()
            if [x["evento"] for x in lista] != [x["evento"] for x in st["lista"]]:
                st["lista"] = lista
                atual = escolha.get_active_id()
                escolha.remove_all()
                for x in lista:
                    escolha.append(x["evento"], x["nome"])
                ids = [x["evento"] for x in lista]
                if atual in ids:
                    escolha.set_active_id(atual)
                elif lista:
                    escolha.set_active(0)
                else:
                    if st["c"]:
                        st["c"].fechar()
                    st["c"] = None
                    desenho.c = None
                    montar_botoes()
                vazio.set_visible(not lista)
                for w in (escolha, desenho, botoes, b_drift, res):
                    w.set_visible(bool(lista))
            return True

        def tique():
            if not st["aberto"]:
                return False
            c = st["c"]
            if not c:
                return True
            if not c.ler():
                c.fechar()
                st["c"] = None
                desenho.c = None
                st["lista"] = []
                return True
            for cod, w in st["w_botoes"].items():
                ctx = w.get_style_context()
                if isinstance(cod, tuple):
                    on = round(c.eixo(cod[0])) == cod[1]
                    if on:
                        c.ja.add(cod)
                else:
                    on = cod in c.apertados
                ja = cod in c.ja
                for nome, valor in (("botao-apertado", on), ("botao-ja", ja and not on)):
                    (ctx.add_class if valor else ctx.remove_class)(nome)
            if st["drift"] is not None:
                st["drift"].append(((c.eixo(0), c.eixo(1)), (c.eixo(3), c.eixo(4))))
            desenho.queue_draw()
            return True

        def medir_drift(*_):
            if not st["c"]:
                return
            st["drift"] = []
            b_drift.set_sensitive(False)
            res.set_text("Não encoste no controle…")

            def fim():
                am = st["drift"] or []
                st["drift"] = None
                b_drift.set_sensitive(True)
                if not am:
                    return False
                e, ze = fe.drift([a for a, _b in am])
                d, zd = fe.drift([b for _a, b in am])
                pior = max(ze, zd)
                desenho.zona = pior
                txt = f"Esquerdo: {e:.1f} % fora do centro · direito: {d:.1f} %. "
                txt += ("Sem drift." if max(e, d) < 5 else
                        f"Drift leve: zona morta de {pior} % resolve (nas opções do jogo ou da Steam)."
                        if max(e, d) < 15 else
                        f"Drift forte ({max(e, d):.0f} %): zona morta de {pior} %, ou limpe ou troque o analógico.")
                res.set_text(txt)
                return False
            GLib.timeout_add(3000, fim)
        b_drift.connect("clicked", medir_drift)
        escolha.connect("changed", abrir)

        def fechou(*_):
            st["aberto"] = False
            if st["c"]:
                st["c"].fechar()
        j.connect("destroy", fechou)
        j.show_all()
        procurar()
        GLib.timeout_add(1000, procurar)
        GLib.timeout_add(16, tique)

    # ================================================================ histórico de temperaturas
    def _ferr_temps(self, *_):
        j = self._janela_teste("Histórico de temperaturas", 900, 520)
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=18)
        topo = Gtk.Box(spacing=10)
        periodo = Gtk.Box(spacing=0)
        periodo.get_style_context().add_class("linked")
        bts = {}
        primeiro = None
        for h, rot in ((1, "1 hora"), (6, "6 horas"), (24, "24 horas"), (48, "48 horas")):
            b = Gtk.RadioButton.new_with_label_from_widget(primeiro, rot)
            b.set_mode(False)
            primeiro = primeiro or b
            bts[h] = b
            periodo.pack_start(b, False, False, 0)
        bts[6].set_active(True)
        topo.pack_start(periodo, False, False, 0)
        legenda = Gtk.Box(spacing=14)
        topo.pack_start(legenda, True, True, 0)
        caixa.pack_start(topo, False, False, 0)
        graf = Grafico()
        caixa.pack_start(graf, True, True, 0)
        resumo = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        caixa.pack_start(resumo, False, False, 0)
        linha = Gtk.Box(spacing=10)
        sw = Gtk.Switch()
        sw.set_valign(Gtk.Align.CENTER)
        linha.pack_start(sw, False, False, 0)
        txt_sw = g.rotulo("", "intro", wrap=True, chars=80)
        linha.pack_start(txt_sw, True, True, 0)
        caixa.pack_start(linha, False, False, 0)
        fechar = Gtk.Button(label="Fechar")
        fechar.connect("clicked", lambda *_: j.destroy())
        caixa.pack_end(fechar, False, False, 0)
        j.add(caixa)
        st = {"aberto": True, "mexendo": False}

        def texto_sw():
            liga = fe.gravando()
            st["mexendo"] = True
            sw.set_active(liga)
            st["mexendo"] = False
            txt_sw.set_text(
                "Gravando a cada 30 segundos, mesmo com o app fechado. Guarda 48 horas e avisa com uma notificação "
                "se o processador passar de 90 °C ou a placa de vídeo chegar perto do limite dela (jogando, por "
                "exemplo)." if liga else
                "Desligado: o gráfico só mostra o que já foi gravado. Ligue para gravar sempre (com o app fechado "
                "também) e receber o aviso de calor.")

        def atualizar(*_):
            if not st["aberto"]:
                return False
            horas = next(h for h, b in bts.items() if b.get_active())
            dados = fe.historico(horas)
            cpu = [(t, v) for t, v, _gp, _b in dados if v is not None]
            nomes = []
            for _t, _v, gp, _b in dados:
                for n in gp:
                    if n not in nomes:
                        nomes.append(n)
            series = [("Processador", CORES[0], cpu)]
            for i, n in enumerate(nomes):
                series.append((n, CORES[1 + i % 4], [(t, gp[n]) for t, _v, gp, _b in dados if n in gp]))
            l = fe.leitura()
            lims = [(90.0, (0.95, 0.35, 0.45), "processador: 90 °C (freia perto daqui)")]
            for n, _t, lim in l["gpus"][:1]:
                lims.append((lim, (0.98, 0.62, 0.2), f"{n}: limite {lim:.0f} °C"))
            graf.definir(series, lims, horas)
            for w in legenda.get_children():
                legenda.remove(w)
            for nome, cor, _p in series:
                ponto = Gtk.DrawingArea()
                ponto.set_size_request(12, 12)
                ponto.set_valign(Gtk.Align.CENTER)
                ponto.connect("draw", lambda _w, cr, c=cor: (cr.set_source_rgb(*c), cr.arc(6, 6, 5, 0, 6.3), cr.fill()))
                legenda.pack_start(ponto, False, False, 0)
                legenda.pack_start(g.rotulo(nome, "linha-sub"), False, False, 0)
            legenda.show_all()
            for w in resumo.get_children():
                resumo.remove(w)
            col = 0
            for nome, _c, pts in series[:4]:
                vs = [v for _t, v in pts]
                agora = l["cpu"] if nome == "Processador" else next((t for n, t, _li in l["gpus"] if n == nome), None)
                if vs:
                    resumo.attach(self._metrica(nome, f"{max(vs):.0f} °C", f"máxima · média {sum(vs) / len(vs):.0f} °C"
                                                + (f" · agora {agora:.0f} °C" if agora is not None else ""),
                                                None, "ok" if max(vs) < 85 else "atencao"), col, 0, 1, 1)
                    col += 1
            if not col:
                resumo.attach(g.rotulo(f"Agora: processador {l['cpu']:.0f} °C" if l["cpu"] is not None else "",
                                       "intro"), 0, 0, 1, 1)
            resumo.show_all()
            return True

        def trocou_sw(_s, _p):
            if st["mexendo"]:
                return
            sw.set_sensitive(False)
            def pronto(ok, txt):
                sw.set_sensitive(True)
                texto_sw()
                if not ok and txt:
                    txt_sw.set_text("Não deu: " + txt)
            _rodar_script(["temphist" if sw.get_active() else "temphistoff"], pronto, root=False, perfil=self.perfil)
        sw.connect("notify::active", trocou_sw)
        for b in bts.values():
            b.connect("toggled", lambda b: b.get_active() and atualizar())

        def fechou(*_):
            st["aberto"] = False
        j.connect("destroy", fechou)
        texto_sw()
        j.show_all()
        atualizar()
        GLib.timeout_add_seconds(30, atualizar)

    # ================================================================ brilho do monitor
    def _ferr_brilho(self, *_):
        j = self._janela_teste("Brilho e contraste do monitor", 720, 460)
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=20)
        caixa.pack_start(g.rotulo(
            "Muda o brilho e o contraste do próprio monitor pelo cabo (DDC/CI), sem os botões dele. É o mesmo que o "
            "menu do monitor: a mudança fica gravada nele. Os modos Dia, Noite e Jogo valem para todos os monitores.",
            "intro", wrap=True, chars=80), False, False, 0)
        presets = Gtk.Box(spacing=8)
        caixa.pack_start(presets, False, False, 0)
        lista = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        lista.pack_start(g.rotulo("Procurando os monitores… (leva alguns segundos)", "intro"), False, False, 0)
        caixa.pack_start(lista, True, True, 0)
        estado = g.rotulo("", "status", wrap=True)
        caixa.pack_start(estado, False, False, 0)
        fechar = Gtk.Button(label="Fechar")
        fechar.connect("clicked", lambda *_: j.destroy())
        caixa.pack_end(fechar, False, False, 0)
        j.add(caixa)
        st = {"mons": [], "sliders": {}, "pendente": {}, "trava": threading.Lock()}

        def enviar(bus, cod, valor):
            """Junta os movimentos do controle deslizante: só manda o último valor (o DDC é lento)."""
            st["pendente"][(bus, cod)] = valor

            def trabalho():
                with st["trava"]:
                    v = st["pendente"].pop((bus, cod), None)
                    if v is not None and not fe.ddc_definir(bus, cod, v):
                        GLib.idle_add(estado.set_text, "O monitor não aceitou a mudança")
            threading.Thread(target=trabalho, daemon=True).start()

        def aplicar_preset(nome):
            p = fe.ler_presets().get(nome, {})
            for m in st["mons"]:
                if not m["ok"]:
                    continue
                for cod, chave in ((0x10, "brilho"), (0x12, "contraste")):
                    s = st["sliders"].get((m["bus"], cod))
                    if s and chave in p:
                        s.set_value(p[chave])
            estado.set_text(f"Modo {nome}: brilho {p.get('brilho')} %, contraste {p.get('contraste')} %")

        def salvar_preset(nome):
            ok = [m for m in st["mons"] if m["ok"]]
            if not ok:
                return
            p = fe.ler_presets()
            p[nome] = {"brilho": int(st["sliders"][(ok[0]["bus"], 0x10)].get_value()),
                       "contraste": int(st["sliders"][(ok[0]["bus"], 0x12)].get_value())}
            fe.salvar_presets(p)
            estado.set_text(f"Modo {nome} salvo com os valores de agora")

        def montar_presets():
            for w in presets.get_children():
                presets.remove(w)
            for nome in fe.ler_presets():
                b = Gtk.Button(label=nome)
                b.connect("clicked", lambda _b, n=nome: aplicar_preset(n))
                presets.pack_start(b, False, False, 0)
            menu = Gtk.Menu()
            for nome in fe.ler_presets():
                it = Gtk.MenuItem(label=f"Salvar o que está agora como “{nome}”")
                it.connect("activate", lambda _i, n=nome: salvar_preset(n))
                menu.append(it)
            menu.show_all()
            mb = Gtk.MenuButton(label="Salvar modo")
            mb.set_popup(menu)
            presets.pack_end(mb, False, False, 0)
            presets.show_all()

        def mostrar(mons, valores):
            st["mons"] = mons
            for w in lista.get_children():
                lista.remove(w)
            if not shutil.which("ddcutil"):
                b = Gtk.Button(label="Instalar o ddcutil")
                lista.pack_start(g.rotulo("Falta o ddcutil, o programa que fala com o monitor pelo cabo.", "intro",
                                          wrap=True), False, False, 0)
                lista.pack_start(b, False, False, 0)

                def inst(*_):
                    b.set_sensitive(False)
                    estado.set_text("Instalando…")
                    _rodar_script(["ddc"], lambda ok, t: (estado.set_text("" if ok else "Não deu: " + t),
                                                          procurar()) and False, perfil=self.perfil)
                b.connect("clicked", inst)
            elif not mons:
                lista.pack_start(g.rotulo("Nenhum monitor respondeu. Notebook: a tela embutida não tem DDC/CI (use "
                                          "as teclas de brilho).", "intro", wrap=True), False, False, 0)
            for m in mons:
                card = g.classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), "cartao")
                card.pack_start(g.rotulo(m["nome"], "linha-titulo"), False, False, 0)
                card.pack_start(g.rotulo(f"saída {m['conector']}" + (f" · placa {m['driver']}" if m["driver"] else ""),
                                         "linha-sub"), False, False, 0)
                if m["ok"]:
                    for cod, nome in ((0x10, "Brilho"), (0x12, "Contraste")):
                        v = valores.get((m["bus"], cod))
                        if not v:
                            continue
                        lin = Gtk.Box(spacing=10)
                        lin.pack_start(g.rotulo(nome, "linha-sub"), False, False, 0)
                        s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, v[1], 1)
                        s.set_value(v[0])
                        s.set_hexpand(True)
                        s.connect("value-changed", lambda s, b=m["bus"], c=cod: enviar(b, c, s.get_value()))
                        st["sliders"][(m["bus"], cod)] = s
                        lin.pack_start(s, True, True, 0)
                        card.pack_start(lin, False, False, 0)
                else:
                    card.pack_start(g.rotulo("Não responde: " + m["erro"] + ".", "intro", wrap=True), False, False, 0)
                    if m["driver"] == "nvidia":
                        if fe.nvidia_ddc_ligado():
                            card.pack_start(g.rotulo("A opção do driver já está gravada: reinicie o PC para valer.",
                                                     "status", wrap=True), False, False, 0)
                        else:
                            b = Gtk.Button(label="Liberar o DDC/CI na placa NVIDIA")
                            b.set_tooltip_text("Grava a opção do driver que o ddcutil recomenda (I2C por "
                                               "software). Pede a senha e vale depois de reiniciar.")
                            def liberar(btn):
                                btn.set_sensitive(False)
                                estado.set_text("Gravando a opção do driver…")
                                def pronto(ok, t):
                                    estado.set_text("Pronto: reinicie o PC e abra esta janela de novo." if ok else
                                                    "Não deu: " + t)
                                _rodar_script(["ddcnvidia"], pronto, perfil=self.perfil)
                            b.connect("clicked", liberar)
                            card.pack_start(b, False, False, 0)
                    else:
                        card.pack_start(g.rotulo("No menu do monitor, procure “DDC/CI” e ligue.", "status",
                                                 wrap=True), False, False, 0)
                lista.pack_start(card, False, False, 0)
            lista.show_all()
            presets.set_visible(any(m["ok"] for m in mons))
            return False

        def procurar():
            def trabalho():
                mons = fe.ddc_monitores()
                valores = {}
                for m in mons:
                    if m["ok"]:
                        for cod in (0x10, 0x12):
                            valores[(m["bus"], cod)] = fe.ddc_ler(m["bus"], cod)
                GLib.idle_add(mostrar, mons, valores)
            threading.Thread(target=trabalho, daemon=True).start()
        montar_presets()
        j.show_all()
        presets.hide()
        procurar()

    # ================================================================ benchmark
    def _ferr_bench(self, *_):
        j = self._janela_teste("Benchmark rápido", 760, 560)
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=20)
        caixa.pack_start(g.rotulo(
            "Mede o processador (1 núcleo e todos juntos), a memória e a placa de vídeo, e compara com as vezes "
            "anteriores: rode antes e depois de uma otimização para ver o que mudou. Feche os outros programas "
            "antes; variação de até 3 % entre uma vez e outra é normal.", "intro", wrap=True, chars=85),
            False, False, 0)
        ck_gpu = Gtk.CheckButton(label="Incluir a placa de vídeo (vkmark, abre uma janela por uns 45 segundos)")
        ck_gpu.set_active(fe.vkmark_instalado())
        caixa.pack_start(ck_gpu, False, False, 0)
        linha = Gtk.Box(spacing=10)
        b_rodar = Gtk.Button(label="Rodar o benchmark")
        b_rodar.get_style_context().add_class("suggested-action")
        linha.pack_start(b_rodar, False, False, 0)
        b_parar = Gtk.Button(label="Parar")
        linha.pack_start(b_parar, False, False, 0)
        estado = g.rotulo("", "status", wrap=True)
        linha.pack_start(estado, True, True, 0)
        caixa.pack_start(linha, False, False, 0)
        barra = Gtk.ProgressBar()
        caixa.pack_start(barra, False, False, 0)
        grade = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        caixa.pack_start(grade, False, False, 0)
        caixa.pack_start(g.rotulo("Vezes anteriores", "secao"), False, False, 0)
        hist = g.nova_lista()
        caixa.pack_start(hist, False, False, 0)
        fechar = Gtk.Button(label="Fechar")
        fechar.connect("clicked", lambda *_: j.destroy())
        caixa.pack_end(fechar, False, False, 0)
        rol = Gtk.ScrolledWindow()
        rol.add(caixa)
        j.add(rol)
        st = {"parar": False, "rodando": False}
        NOMES = {"um": ("1 núcleo", "MB/s"), "todos": ("Todos os núcleos", "MB/s"), "ram": ("Memória", "GB/s"),
                 "gpu": ("Placa de vídeo", "pontos")}

        def fmt(k, v):
            return _v(v) if k == "ram" else f"{int(round(v)):,}".replace(",", ".")

        def mostrar_hist():
            for w in hist.get_children():
                hist.remove(w)
            h = fe.bench_historico()
            for r in reversed(h[-8:]):
                partes = [f"{NOMES[k][0]} {fmt(k, r[k])}" for k in ("um", "todos", "ram", "gpu") if r.get(k)]
                sub = f"modo do processador: {r.get('cpu') or '?'} · {len(r.get('ajustes', []))} ajustes do app ligados"
                hist.add(g.linha_lista("utilities-system-monitor-symbolic",
                                       time.strftime("%d/%m %H:%M", time.localtime(r["t"])) + " · " + " · ".join(partes),
                                       sub)[0])
            if not h:
                hist.add(g.linha_lista("dialog-information-symbolic", "Nenhuma vez ainda",
                                       "O primeiro resultado vira a base de comparação.")[0])
            hist.show_all()

        def mostrar(res, h):
            for w in grade.get_children():
                grade.remove(w)
            ant = h[-2] if len(h) >= 2 else None
            base = h[0] if len(h) >= 3 else None
            col = 0
            for k in ("um", "todos", "ram", "gpu"):
                if not res.get(k):
                    continue
                sub = NOMES[k][1]
                nivel = "ok"
                if ant and ant.get(k):
                    d = (res[k] / ant[k] - 1) * 100
                    sub += f" · {d:+.1f} % que a última vez"
                    nivel = "ok" if d > -3 else "atencao"
                if base and base.get(k):
                    sub += f" · {(res[k] / base[k] - 1) * 100:+.1f} % que a primeira"
                grade.attach(self._metrica(NOMES[k][0], fmt(k, res[k]), sub, None, nivel), col, 0, 1, 1)
                col += 1
            if res.get("gpu_nome"):
                grade.attach(g.rotulo(f"Placa de vídeo usada: {res['gpu_nome']}", "status"), 0, 1, 4, 1)
            grade.show_all()
            mostrar_hist()

        def rodar(*_):
            if st["rodando"]:
                return
            if ck_gpu.get_active() and not fe.vkmark_instalado():
                b_rodar.set_sensitive(False)
                estado.set_text("Instalando o vkmark…")
                def pronto(ok, t):
                    b_rodar.set_sensitive(True)
                    if ok and fe.vkmark_instalado():
                        rodar()
                    else:
                        estado.set_text("Não deu para instalar o vkmark: " + (t or "erro"))
                _rodar_script(["benchgpu"], pronto, perfil=self.perfil)
                return
            st.update(parar=False, rodando=True)
            b_rodar.set_sensitive(False)
            ck_gpu.set_sensitive(False)
            total = 3 + (1 if ck_gpu.get_active() else 0)
            feito = [0]

            def avisar(etapa):
                feito[0] += 1
                GLib.idle_add(lambda: (estado.set_text(etapa + "…"), barra.set_fraction((feito[0] - 1) / total))
                              and False)

            def trabalho():
                res = {}
                parar = lambda: st["parar"]           # noqa: E731
                c = fe.bench_cpu(8, parar, avisar)
                res.update(c)
                if not st["parar"]:
                    res["ram"] = fe.bench_ram(parar, avisar)
                if not st["parar"] and ck_gpu.get_active():
                    pts, nome = fe.bench_gpu(parar, avisar)
                    if pts:
                        res["gpu"], res["gpu_nome"] = pts, nome
                    else:
                        res["gpu_erro"] = nome
                GLib.idle_add(acabou, res)
            threading.Thread(target=trabalho, daemon=True).start()

        def acabou(res):
            st["rodando"] = False
            b_rodar.set_sensitive(True)
            ck_gpu.set_sensitive(True)
            barra.set_fraction(1 if not st["parar"] else 0)
            if st["parar"]:
                estado.set_text("Parado: o resultado não foi guardado")
                return False
            erro = res.pop("gpu_erro", None)
            h = fe.bench_salvar(res)
            estado.set_text("Pronto" + (f" (placa de vídeo: {erro})" if erro else ""))
            mostrar(res, h)
            return False
        b_rodar.connect("clicked", rodar)
        b_parar.connect("clicked", lambda *_: st.update(parar=True))
        j.connect("destroy", lambda *_: st.update(parar=True))
        j.show_all()
        h = fe.bench_historico()
        if h:
            mostrar(h[-1], h)
        else:
            mostrar_hist()

    # ================================================================ autonomia da bateria
    def _ferr_bateria(self, *_):
        j = self._janela_teste("Autonomia da bateria", 640, 400)
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=20)
        caixa.pack_start(g.rotulo(
            "Mede quanto o notebook gasta da bateria com o uso de agora e estima quanto ela dura. Tire da tomada e "
            "use normalmente (navegando, num jogo, assistindo): a medida de 2 minutos é mais certa que o número do "
            "sistema, que muda a cada segundo.", "intro", wrap=True, chars=75), False, False, 0)
        grade = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        caixa.pack_start(grade, False, False, 0)
        linha = Gtk.Box(spacing=10)
        b = Gtk.Button(label="Medir por 2 minutos")
        linha.pack_start(b, False, False, 0)
        estado = g.rotulo("", "status", wrap=True)
        linha.pack_start(estado, True, True, 0)
        caixa.pack_start(linha, False, False, 0)
        barra = Gtk.ProgressBar()
        caixa.pack_start(barra, False, False, 0)
        res = g.rotulo("", "intro", wrap=True, chars=75)
        caixa.pack_start(res, False, False, 0)
        fechar = Gtk.Button(label="Fechar")
        fechar.connect("clicked", lambda *_: j.destroy())
        caixa.pack_end(fechar, False, False, 0)
        j.add(caixa)
        st = {"aberto": True, "medindo": None}
        DURA = 120

        def atualizar():
            if not st["aberto"]:
                return False
            bi = fe.bateria_info()
            for w in grade.get_children():
                grade.remove(w)
            if not bi:
                grade.attach(g.rotulo("Este PC não tem bateria.", "intro"), 0, 0, 1, 1)
                grade.show_all()
                b.set_sensitive(False)
                return True
            w = fe.bateria_w(bi["caminho"])
            na_bat = bi["status"] == "Discharging"
            grade.attach(self._metrica("Carga", f"{bi['carga']} %" if bi["carga"] is not None else "—",
                                       f"{_v(bi['agora_wh'])} de {_v(bi['cheia_wh'])} Wh",
                                       (bi["carga"] or 0) / 100), 0, 0, 1, 1)
            grade.attach(self._metrica("Consumo agora", f"{_v(w)} W" if w and na_bat else "—",
                                       "na bateria" if na_bat else "na tomada: tire para medir"), 1, 0, 1, 1)
            resta = bi["agora_wh"] / w if w and na_bat else None
            grade.attach(self._metrica("Dura mais", fe.horas_texto(resta), "neste ritmo"), 2, 0, 1, 1)
            grade.show_all()
            if st["medindo"] is not None and na_bat and w:
                st["medindo"].append(w)
            elif st["medindo"] is not None and not na_bat:
                st["medindo"] = None
                b.set_sensitive(True)
                estado.set_text("Parou: o notebook voltou para a tomada")
            return True

        def medir(*_):
            bi = fe.bateria_info()
            if not bi or bi["status"] != "Discharging":
                estado.set_text("Tire o notebook da tomada primeiro")
                return
            st["medindo"] = []
            b.set_sensitive(False)
            t0 = time.time()

            def passo():
                if not st["aberto"] or st["medindo"] is None:
                    return False
                f = (time.time() - t0) / DURA
                barra.set_fraction(min(1, f))
                estado.set_text(f"Medindo… {max(0, int(DURA - (time.time() - t0)))} s")
                if f < 1:
                    return True
                am = st["medindo"]
                st["medindo"] = None
                b.set_sensitive(True)
                estado.set_text("")
                bi2 = fe.bateria_info()
                if not am or not bi2:
                    return False
                media = sum(am) / len(am)
                res.set_text(
                    f"Média de {_v(media)} W em 2 minutos. Com a carga de agora ({bi2['carga']} %), dura mais "
                    f"{fe.horas_texto(bi2['agora_wh'] / media)}; com a bateria cheia, "
                    f"{fe.horas_texto(bi2['cheia_wh'] / media)}. Brilho da tela e o processador são o que mais "
                    "gasta: baixe o brilho e use o modo Equilibrado ou Economia para durar mais.")
                return False
            GLib.timeout_add(1000, passo)
        b.connect("clicked", medir)

        def fechou(*_):
            st["aberto"] = False
        j.connect("destroy", fechou)
        j.show_all()
        atualizar()
        GLib.timeout_add(2000, atualizar)


def _v(x):
    return f"{x:.1f}".replace(".", ",")


def classe_bt(b):
    b.get_style_context().add_class("suggested-action")
    return b
