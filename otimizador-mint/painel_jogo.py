#!/usr/bin/env python3
"""Control Center: monitor de jogo.

Tela cheia no segundo monitor, sempre escura: uso e temperatura do processador e da placa de vídeo, memória, rede,
disco e ventoinhas ao vivo, com a curva de cada ventoinha editável na hora (vale assim que você solta o ponto).

    python3 painel_jogo.py                 abre no monitor que não é o principal (ou no único)
    python3 painel_jogo.py --monitor N     abre no monitor N (0, 1...)
    python3 painel_jogo.py --janela        abre numa janela normal, sem tela cheia
"""
import json
import math
import os
import subprocess
import sys
import threading
import time
from collections import deque

AQUI = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, AQUI)
SCRIPT = os.path.join(AQUI, "otimizador-mint.sh")

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import psutil  # noqa: E402

import controle as ct  # noqa: E402
import saude_componentes as sc  # noqa: E402
import tema  # noqa: E402
import ventoinhas as vt  # noqa: E402

HIST = 120                       # segundos nos gráficos
# velocidade de atualização: (segundos, nome no menu). "Tempo real" lê 5 vezes por segundo.
VELOCIDADES = [(0.2, "Tempo real"), (0.5, "0,5 s"), (1.0, "1 s"), (2.0, "2 s"), (5.0, "5 s")]
CONFIG = os.path.join(os.path.expanduser("~"), ".config", "otimizador-mint.json")


def ler_intervalo():
    try:
        with open(CONFIG) as f:
            v = float(json.load(f).get("painel_intervalo", 1.0))
        return v if any(abs(v - x) < 0.01 for x, _n in VELOCIDADES) else 1.0
    except (OSError, ValueError, TypeError):
        return 1.0


def gravar_intervalo(v):
    try:
        with open(CONFIG) as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    cfg["painel_intervalo"] = v
    with open(CONFIG, "w") as f:
        json.dump(cfg, f)
# o destaque (azul) e a segunda série dos gráficos (cinza claro)
DESTAQUE, SEGUNDA = tema.rgb(), (0.78, 0.80, 0.84)
LARANJA, VERDE, VERMELHO = (0.824, 0.6, 0.133), (0.247, 0.725, 0.314), (0.973, 0.318, 0.286)
FUNDO = (0.055, 0.059, 0.067)

CSS = b"""
window, .painel { background-color: #0e0f11; color: #e6e6e9; }
.cartao { background-color: #16171a; border: 1px solid #24262b; border-radius: 14px; padding: 16px 18px; }
.titulo { font-size: 10pt; font-weight: 600; color: #8b8f98; letter-spacing: 1.4px; }
.grande { font-size: 30pt; font-weight: 700; color: #f4f4f6; }
.medio { font-size: 15pt; font-weight: 600; color: #f4f4f6; }
.sub { font-size: 10.5pt; color: #8b8f98; }
.cabecalho { font-size: 16pt; font-weight: 700; color: #f4f4f6; }
.jogo { font-size: 12pt; font-weight: 600; color: DESTAQUE_CLARO; }
.relogio { font-size: 16pt; font-weight: 600; color: #c9ccd3; }
button { background-image: none; background-color: #1c1d21; color: #e6e6e9; border: 1px solid #2b2d33;
         border-radius: 8px; padding: 6px 14px; font-weight: 600; text-shadow: none; box-shadow: none; }
button:hover { background-color: #24262b; }
button:checked, .ativo { background-image: none; background-color: alpha(DESTAQUE_COR, 0.18);
         border-color: alpha(DESTAQUE_COR, 0.6); color: #ffffff; }
.aviso { background-color: rgba(210,153,34,0.10); border: 1px solid rgba(210,153,34,0.45); border-radius: 10px;
         padding: 10px 14px; color: #e3b341; }
"""


def _v(x, casas=0):
    return f"{x:.{casas}f}".replace(".", ",")


def cor_temp(t, lim=95):
    if t is None:
        return DESTAQUE
    return VERMELHO if t >= lim - 5 else LARANJA if t >= lim - 20 else DESTAQUE


# ================================================================ leituras
class Leitor:
    """Lê tudo a cada segundo numa thread: a tela só desenha o que já está pronto."""

    def __init__(self):
        self.dados = {}
        self.intervalo = ler_intervalo()
        self.hist = {k: deque(maxlen=int(HIST / VELOCIDADES[0][0]) + 10) for k in ("cpu_t", "gpu_t", "cpu_u", "gpu_u")}
        self.custo = 0.0          # quanto cada leitura leva (s), para mostrar o peso do tempo real
        self.nv = None
        try:
            self.nv = vt.nvml()
            self.placas = self.nv.placas()
        except Exception:     # noqa: BLE001
            self.placas = []
        self.rede0 = psutil.net_io_counters()
        self.disco0 = psutil.disk_io_counters()
        self.t0 = time.time()
        self.jogo = ""
        self.jogo_t = 0
        psutil.cpu_percent(None, percpu=True)
        threading.Thread(target=self._laco, daemon=True).start()

    def _gpu(self):
        import ctypes as C
        if not self.placas:
            return None
        g = self.placas[0]
        h, l = g["h"], self.nv.l
        d = {"nome": g["nome"].replace("NVIDIA GeForce ", ""), "temp": self.nv.temp(h), "lim": self.nv.limite(h)}

        class Util(C.Structure):
            _fields_ = [("gpu", C.c_uint), ("memory", C.c_uint)]

        class Mem(C.Structure):
            _fields_ = [("total", C.c_ulonglong), ("free", C.c_ulonglong), ("used", C.c_ulonglong)]
        u = Util()
        d["uso"] = u.gpu if l.nvmlDeviceGetUtilizationRates(h, C.byref(u)) == 0 else None
        m = Mem()
        if l.nvmlDeviceGetMemoryInfo(h, C.byref(m)) == 0:
            d["vram"], d["vram_total"] = m.used, m.total
        w, lim, clk = C.c_uint(), C.c_uint(), C.c_uint()
        d["watts"] = w.value / 1000 if l.nvmlDeviceGetPowerUsage(h, C.byref(w)) == 0 else None
        d["watts_lim"] = lim.value / 1000 if l.nvmlDeviceGetEnforcedPowerLimit(h, C.byref(lim)) == 0 else None
        d["clock"] = clk.value if l.nvmlDeviceGetClockInfo(h, 0, C.byref(clk)) == 0 else None
        d["fan"] = self.nv.velocidade(h, 0) if g.get("fans") else None
        return d

    def _laco(self):
        while True:
            t0 = time.perf_counter()
            try:
                self._ler()
            except Exception:     # noqa: BLE001 - uma leitura falhou: tenta de novo na próxima
                pass
            self.custo = self.custo * 0.8 + (time.perf_counter() - t0) * 0.2
            time.sleep(max(0.05, self.intervalo - (time.perf_counter() - t0)))

    def _ler(self):
        agora = time.time()
        dt = max(agora - self.t0, 0.2)
        nucleos = psutil.cpu_percent(None, percpu=True)
        t, lim, _s = sc.temp_cpu()
        media, maior, maximo = sc.clocks_cpu()
        mem = psutil.virtual_memory()
        swap = psutil.swap_memory()
        rede = psutil.net_io_counters()
        disco = psutil.disk_io_counters()
        d = {"cpu_uso": sum(nucleos) / max(len(nucleos), 1), "nucleos": nucleos, "cpu_t": t, "cpu_lim": lim or 95,
             "cpu_clk": maior or media, "cpu_max": maximo,
             "mem": mem.used, "mem_total": mem.total, "mem_pct": mem.percent, "swap": swap.used,
             "rx": (rede.bytes_recv - self.rede0.bytes_recv) / dt, "tx": (rede.bytes_sent - self.rede0.bytes_sent) / dt,
             "lido": (disco.read_bytes - self.disco0.read_bytes) / dt if disco and self.disco0 else 0,
             "gravado": (disco.write_bytes - self.disco0.write_bytes) / dt if disco and self.disco0 else 0,
             "gpu": self._gpu()}
        # a rotação das ventoinhas muda devagar: no tempo real elas são lidas uma vez por segundo, o resto mais rápido
        if agora - getattr(self, "fans_t", 0) >= 0.95 or "fans" not in self.dados:
            self.fans, self.estado, self.fans_t = vt.ventoinhas(), self._estado_fans(), agora
        d["fans"], d["estado_fans"] = self.fans, self.estado
        self.rede0, self.disco0, self.t0 = rede, disco, agora
        if agora - self.jogo_t > 5:
            self.jogo, self.jogo_t = ct.jogo_aberto(), agora
        d["jogo"] = self.jogo
        self.hist["cpu_t"].append((agora, t))
        self.hist["cpu_u"].append((agora, d["cpu_uso"]))
        g = d["gpu"]
        self.hist["gpu_t"].append((agora, g["temp"] if g else None))
        self.hist["gpu_u"].append((agora, g["uso"] if g else None))
        self.dados = d

    def _estado_fans(self):
        try:
            with open(vt.ESTADO) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}


# ================================================================ desenhos
class Anel(Gtk.DrawingArea):
    """Medidor em arco: valor 0-100 com a cor que a gente manda."""

    def __init__(self, tamanho=150):
        super().__init__()
        self.valor, self.cor, self.texto = 0.0, DESTAQUE, ""
        self.set_size_request(tamanho, tamanho)
        self.connect("draw", self._desenhar)

    def definir(self, valor, cor, texto):
        self.valor, self.cor, self.texto = max(0.0, min(100.0, valor or 0)), cor, texto
        self.queue_draw()

    def _desenhar(self, _w, cr):
        a = self.get_allocation()
        r = min(a.width, a.height) / 2 - 10
        cx, cy = a.width / 2, a.height / 2
        ini, fim = math.pi * 0.75, math.pi * 2.25
        cr.set_line_width(13)
        cr.set_line_cap(1)
        cr.set_source_rgba(1, 1, 1, 0.07)
        cr.arc(cx, cy, r, ini, fim)
        cr.stroke()
        cr.set_source_rgb(*self.cor)
        cr.arc(cx, cy, r, ini, ini + (fim - ini) * self.valor / 100)
        cr.stroke()
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(r * 0.42)
        ext = cr.text_extents(self.texto)
        cr.set_source_rgb(1, 1, 1)
        cr.move_to(cx - ext.width / 2 - ext.x_bearing, cy + ext.height / 2 - 4)
        cr.show_text(self.texto)


class Grafico(Gtk.DrawingArea):
    """Linhas dos últimos 2 minutos. series: [(nome, cor, deque)]."""

    def __init__(self, maximo=100, unidade="%", altura=170):
        super().__init__()
        self.series, self.maximo, self.unidade = [], maximo, unidade
        self.set_size_request(-1, altura)
        self.connect("draw", self._desenhar)

    def _desenhar(self, _w, cr):
        a = self.get_allocation()
        x0, y0, w, h = 40, 8, a.width - 48, a.height - 26
        cr.select_font_face("Sans")
        cr.set_font_size(10)
        topo = self.maximo
        for _n, _c, d in self.series:
            vs = [v for _t, v in list(d) if v is not None]
            if vs:
                topo = max(topo, math.ceil(max(vs) / 10) * 10)
        for i in range(5):
            v = topo * i / 4
            y = y0 + h - h * i / 4
            cr.set_source_rgba(1, 1, 1, 0.06)
            cr.move_to(x0, y)
            cr.line_to(x0 + w, y)
            cr.stroke()
            cr.set_source_rgba(0.6, 0.66, 0.85, 0.8)
            cr.move_to(2, y + 4)
            cr.show_text(f"{v:.0f}{self.unidade}")
        cr.set_source_rgba(0.6, 0.66, 0.85, 0.7)
        cr.move_to(x0, a.height - 4)
        cr.show_text("2 min atrás")
        cr.move_to(x0 + w - 30, a.height - 4)
        cr.show_text("agora")
        agora = time.time()
        for _nome, cor, d in self.series:
            pts = [(t, v) for t, v in list(d) if agora - t <= HIST]
            if len(pts) < 2:
                continue
            primeiro = True
            for t, v in pts:
                if v is None:
                    continue
                x = x0 + w * (1 - (agora - t) / HIST)
                y = y0 + h - h * min(v, topo) / topo
                if primeiro:
                    cr.move_to(x, y)
                    primeiro = False
                else:
                    cr.line_to(x, y)
            cr.set_source_rgb(*cor)
            cr.set_line_width(2.4)
            cr.stroke()


class Curva(Gtk.DrawingArea):
    """Curva temperatura -> % arrastável. Clique duplo põe ponto, botão direito tira; vale ao soltar."""
    T0, T1 = 20, 100

    def __init__(self, ao_soltar):
        super().__init__()
        self.pontos, self.minimo, self.agora, self.alvo = [[30, 30], [60, 50], [80, 100]], 0, None, None
        self.ao_soltar, self.arrastando = ao_soltar, None
        self.set_size_request(-1, 260)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.POINTER_MOTION_MASK)
        self.connect("draw", self._desenhar)
        self.connect("button-press-event", self._apertou)
        self.connect("button-release-event", self._soltou)
        self.connect("motion-notify-event", self._moveu)

    def definir(self, pontos, minimo=0):
        self.pontos = [list(p) for p in sorted(pontos)] or [[30, 30], [80, 100]]
        self.minimo = minimo
        self.queue_draw()

    def _area(self):
        a = self.get_allocation()
        return 46, 10, a.width - 58, a.height - 38

    def _xy(self, t, p):
        x, y, w, h = self._area()
        return x + (t - self.T0) / (self.T1 - self.T0) * w, y + h - p / 100 * h

    def _tp(self, px, py):
        x, y, w, h = self._area()
        t = self.T0 + (px - x) / max(w, 1) * (self.T1 - self.T0)
        p = (y + h - py) / max(h, 1) * 100
        return max(self.T0, min(self.T1, round(t))), max(self.minimo, min(100, round(p)))

    def _desenhar(self, _w, cr):
        x, y, w, h = self._area()
        cr.select_font_face("Sans")
        cr.set_font_size(11)
        for t in range(self.T0, self.T1 + 1, 10):
            px, _ = self._xy(t, 0)
            cr.set_source_rgba(1, 1, 1, 0.06)
            cr.move_to(px, y)
            cr.line_to(px, y + h)
            cr.stroke()
            cr.set_source_rgba(0.6, 0.66, 0.85, 0.85)
            cr.move_to(px - 10, y + h + 18)
            cr.show_text(f"{t}°")
        for p in range(0, 101, 25):
            _, py = self._xy(0, p)
            cr.set_source_rgba(1, 1, 1, 0.06)
            cr.move_to(x, py)
            cr.line_to(x + w, py)
            cr.stroke()
            cr.set_source_rgba(0.6, 0.66, 0.85, 0.85)
            cr.move_to(4, py + 4)
            cr.show_text(f"{p}%")
        pts = sorted(self.pontos)
        xy = [self._xy(*self.pontos_borda(pts)[0])] + [self._xy(t, p) for t, p in pts] + \
             [self._xy(*self.pontos_borda(pts)[1])]
        cr.move_to(xy[0][0], y + h)
        for px, py in xy:
            cr.line_to(px, py)
        cr.line_to(xy[-1][0], y + h)
        cr.close_path()
        cr.set_source_rgba(*DESTAQUE, 0.14)
        cr.fill()
        cr.set_line_width(3)
        cr.move_to(*xy[0])
        for px, py in xy[1:]:
            cr.line_to(px, py)
        cr.set_source_rgb(*DESTAQUE)
        cr.stroke()
        for t, p in pts:
            px, py = self._xy(t, p)
            cr.arc(px, py, 8, 0, 6.3)
            cr.set_source_rgb(*SEGUNDA)
            cr.fill_preserve()
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(2)
            cr.stroke()
        if self.agora is not None:
            px, _ = self._xy(max(self.T0, min(self.T1, self.agora)), 0)
            cr.set_source_rgba(*LARANJA, 0.95)
            cr.set_dash([6, 5])
            cr.set_line_width(2)
            cr.move_to(px, y)
            cr.line_to(px, y + h)
            cr.stroke()
            cr.set_dash([])
            alvo = vt.na_curva(pts, self.agora)
            _, py = self._xy(0, alvo)
            cr.arc(px, py, 6, 0, 6.3)
            cr.fill()
            cr.move_to(px + 10, y + 16)
            cr.set_font_size(13)
            cr.show_text(f"agora {self.agora:.0f}°  ·  {alvo:.0f}%")

    @staticmethod
    def pontos_borda(pts):
        return (Curva.T0, pts[0][1]), (Curva.T1, pts[-1][1])

    def _perto(self, ex, ey):
        for i, (t, p) in enumerate(self.pontos):
            px, py = self._xy(t, p)
            if abs(px - ex) < 14 and abs(py - ey) < 14:
                return i
        return None

    def _apertou(self, _w, ev):
        i = self._perto(ev.x, ev.y)
        if ev.button == 3 and i is not None and len(self.pontos) > 2:
            del self.pontos[i]
            self.queue_draw()
            self.ao_soltar(self.pontos)
        elif ev.type == Gdk.EventType._2BUTTON_PRESS and i is None:
            self.pontos.append(list(self._tp(ev.x, ev.y)))
            self.pontos.sort()
            self.queue_draw()
            self.ao_soltar(self.pontos)
        elif ev.button == 1:
            self.arrastando = i

    def _soltou(self, *_):
        if self.arrastando is not None:
            self.arrastando = None
            self.pontos.sort()
            self.ao_soltar(self.pontos)

    def _moveu(self, _w, ev):
        if self.arrastando is None:
            return
        self.pontos[self.arrastando] = list(self._tp(ev.x, ev.y))
        self.queue_draw()


# ================================================================ a janela
class Painel(Gtk.Window):
    def __init__(self, monitor=None, janela=False):
        super().__init__(title="Control Center: monitor de jogo")
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS.replace(b"DESTAQUE_CLARO", tema.claro().encode())
                            .replace(b"DESTAQUE_COR", tema.destaque().encode()))
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.get_style_context().add_class("painel")
        self.set_icon_name("otimizador-mint")
        self.leitor = Leitor()
        self.cfg = vt.ler_config()
        self.fan_sel = None
        self.salvando = None
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin=22)
        raiz.pack_start(self._cabecalho(), False, False, 0)
        linha1 = Gtk.Box(spacing=16, homogeneous=True)
        self.c_cpu = self._cartao_anel("PROCESSADOR")
        self.c_gpu = self._cartao_anel("PLACA DE VÍDEO")
        self.c_mem = self._cartao_anel("MEMÓRIA")
        self.c_es = self._cartao_es()
        for c in (self.c_cpu, self.c_gpu, self.c_mem):
            linha1.pack_start(c["caixa"], True, True, 0)
        linha1.pack_start(self.c_es["caixa"], True, True, 0)
        raiz.pack_start(linha1, False, False, 0)
        linha2 = Gtk.Box(spacing=16, homogeneous=True)
        self.g_temp = Grafico(100, "°")
        self.g_temp.series = [("Processador", DESTAQUE, self.leitor.hist["cpu_t"]),
                              ("Placa de vídeo", SEGUNDA, self.leitor.hist["gpu_t"])]
        self.g_uso = Grafico(100, "%")
        self.g_uso.series = [("Processador", DESTAQUE, self.leitor.hist["cpu_u"]),
                             ("Placa de vídeo", SEGUNDA, self.leitor.hist["gpu_u"])]
        linha2.pack_start(self._cartao_grafico("TEMPERATURA", self.g_temp), True, True, 0)
        linha2.pack_start(self._cartao_grafico("USO", self.g_uso), True, True, 0)
        raiz.pack_start(linha2, False, False, 0)
        raiz.pack_start(self._cartao_ventoinhas(), True, True, 0)
        self.add(raiz)
        self.connect("key-press-event", self._tecla)
        self.connect("destroy", Gtk.main_quit)
        self.set_default_size(1600, 980)
        self._posicionar(monitor, janela)
        self.show_all()
        self.f_aviso.set_visible(False)
        self.id_tique = GLib.timeout_add(int(self.leitor.intervalo * 1000), self._tique)
        GLib.timeout_add(300, lambda: (self._tique(), False)[1])

    # ---------------------------------------------------------------- montagem
    def _rot(self, texto, classe, xalign=0):
        r = Gtk.Label(label=texto, xalign=xalign)
        r.get_style_context().add_class(classe)
        return r

    def _cartao(self):
        c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        c.get_style_context().add_class("cartao")
        return c

    def _cabecalho(self):
        b = Gtk.Box(spacing=14)
        icone = Gtk.Image.new_from_icon_name("otimizador-mint", Gtk.IconSize.DND)
        icone.set_pixel_size(40)
        b.pack_start(icone, False, False, 0)
        b.pack_start(self._rot("Monitor de jogo", "cabecalho"), False, False, 0)
        self.h_jogo = self._rot("", "jogo")
        b.pack_start(self.h_jogo, False, False, 12)
        sair = Gtk.Button(label="Sair  (Esc)")
        sair.connect("clicked", lambda *_: self.destroy())
        b.pack_end(sair, False, False, 0)
        self.b_tela = Gtk.Button(label="Janela  (F11)")
        self.b_tela.connect("clicked", lambda *_: self._alternar_tela())
        b.pack_end(self.b_tela, False, False, 0)
        self.vel = Gtk.ComboBoxText()
        for seg, nome in VELOCIDADES:
            self.vel.append(str(seg), f"Atualiza: {nome}")
        self.vel.set_active_id(str(self.leitor.intervalo))
        self.vel.set_tooltip_text("O quão rápido os números e os gráficos mudam. Tempo real lê 5 vezes por segundo "
                                  "e usa um pouco mais de processador.")
        self.vel.connect("changed", self._trocou_velocidade)
        b.pack_end(self.vel, False, False, 0)
        self.h_custo = self._rot("", "sub")
        b.pack_end(self.h_custo, False, False, 4)
        trocar = Gtk.Button(label="Outro monitor")
        trocar.connect("clicked", lambda *_: self._outro_monitor())
        b.pack_end(trocar, False, False, 0)
        self.h_hora = self._rot("", "relogio")
        b.pack_end(self.h_hora, False, False, 14)
        return b

    def _cartao_anel(self, titulo):
        c = self._cartao()
        c.pack_start(self._rot(titulo, "titulo"), False, False, 0)
        linha = Gtk.Box(spacing=14)
        anel = Anel(150)
        linha.pack_start(anel, False, False, 0)
        tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tx.set_valign(Gtk.Align.CENTER)
        grande = self._rot("—", "grande")
        tx.pack_start(grande, False, False, 0)
        linhas = [self._rot("", "sub") for _ in range(3)]
        for l in linhas:
            tx.pack_start(l, False, False, 0)
        linha.pack_start(tx, True, True, 0)
        c.pack_start(linha, False, False, 0)
        nucleos = Gtk.DrawingArea()
        nucleos.set_size_request(-1, 26)
        c.pack_start(nucleos, False, False, 0)
        return {"caixa": c, "anel": anel, "grande": grande, "linhas": linhas, "nucleos": nucleos}

    def _cartao_es(self):
        c = self._cartao()
        c.pack_start(self._rot("REDE E DISCO", "titulo"), False, False, 0)
        w = {"caixa": c}
        for chave, nome in (("rx", "Baixando"), ("tx", "Enviando"), ("lido", "Disco lendo"), ("gravado", "Disco gravando")):
            l = Gtk.Box(spacing=8)
            l.pack_start(self._rot(nome, "sub"), False, False, 0)
            v = self._rot("—", "medio", 1)
            l.pack_end(v, False, False, 0)
            c.pack_start(l, False, False, 6)
            w[chave] = v
        return w

    def _cartao_grafico(self, titulo, graf):
        c = self._cartao()
        topo = Gtk.Box(spacing=16)
        topo.pack_start(self._rot(titulo, "titulo"), False, False, 0)
        for nome, cor, _d in graf.series:
            ponto = Gtk.DrawingArea()
            ponto.set_size_request(12, 12)
            ponto.set_valign(Gtk.Align.CENTER)
            ponto.connect("draw", lambda _w, cr, cor=cor: (cr.set_source_rgb(*cor), cr.arc(6, 6, 5, 0, 6.3), cr.fill()))
            topo.pack_start(ponto, False, False, 0)
            topo.pack_start(self._rot(nome, "sub"), False, False, 0)
        c.pack_start(topo, False, False, 0)
        c.pack_start(graf, True, True, 0)
        return c

    def _cartao_ventoinhas(self):
        c = self._cartao()
        topo = Gtk.Box(spacing=10)
        topo.pack_start(self._rot("VENTOINHAS", "titulo"), False, False, 0)
        self.f_perfis = {}
        for chave, nome in (("auto", "Automático"), ("silencioso", "Silencioso"), ("equilibrado", "Equilibrado"),
                            ("desempenho", "Desempenho"), ("maximo", "Máximo")):
            b = Gtk.ToggleButton(label=nome)
            b.connect("toggled", lambda b, k=chave: b.get_active() and not self.mexendo and self._perfil(k))
            self.f_perfis[chave] = b
            topo.pack_end(b, False, False, 0)
        self.mexendo = False
        for chave in ("maximo", "desempenho", "equilibrado", "silencioso", "auto"):
            topo.reorder_child(self.f_perfis[chave], -1)
        c.pack_start(topo, False, False, 0)
        self.f_aviso = Gtk.Box(spacing=10)
        self.f_aviso.get_style_context().add_class("aviso")
        self.f_aviso_txt = self._rot("", "sub")
        self.f_aviso_txt.set_line_wrap(True)
        self.f_aviso.pack_start(self.f_aviso_txt, True, True, 0)
        self.f_ligar = Gtk.Button(label="Ligar o controle das ventoinhas")
        self.f_ligar.connect("clicked", lambda *_: self._ligar_servico())
        self.f_aviso.pack_end(self.f_ligar, False, False, 0)
        c.pack_start(self.f_aviso, False, False, 0)
        corpo = Gtk.Box(spacing=18)
        self.f_lista = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.f_lista.set_size_request(430, -1)
        corpo.pack_start(self.f_lista, False, False, 0)
        lado = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.f_nome = self._rot("Escolha uma ventoinha à esquerda", "medio")
        lado.pack_start(self.f_nome, False, False, 0)
        self.curva = Curva(self._curva_mudou)
        lado.pack_start(self.curva, True, True, 0)
        self.f_msg = self._rot("Arraste os pontos: vale assim que você solta. Clique duplo põe um ponto; botão direito "
                               "tira.", "sub")
        lado.pack_start(self.f_msg, False, False, 0)
        corpo.pack_start(lado, True, True, 0)
        c.pack_start(corpo, True, True, 0)
        self.f_botoes = {}
        return c

    # ---------------------------------------------------------------- tela cheia e monitores
    def _posicionar(self, monitor, janela):
        d = Gdk.Display.get_default()
        n = d.get_n_monitors()
        if monitor is None:
            monitor = next((i for i in range(n) if not d.get_monitor(i).is_primary()), 0)
        self.monitor = max(0, min(monitor, n - 1))
        g = d.get_monitor(self.monitor).get_geometry()
        self.move(g.x + 40, g.y + 40)
        self.cheia = not janela
        if self.cheia:
            self.fullscreen_on_monitor(self.get_screen(), self.monitor)

    def _outro_monitor(self):
        n = Gdk.Display.get_default().get_n_monitors()
        self.unfullscreen()
        self._posicionar((self.monitor + 1) % n, not self.cheia)

    def _alternar_tela(self):
        if self.cheia:
            self.unfullscreen()
            self.cheia = False
            self.b_tela.set_label("Tela cheia  (F11)")
        else:
            self.fullscreen_on_monitor(self.get_screen(), self.monitor)
            self.cheia = True
            self.b_tela.set_label("Janela  (F11)")

    def _trocou_velocidade(self, combo):
        seg = float(combo.get_active_id())
        self.leitor.intervalo = seg
        gravar_intervalo(seg)
        GLib.source_remove(self.id_tique)
        self.id_tique = GLib.timeout_add(int(seg * 1000), self._tique)

    def _tecla(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.destroy()
        elif ev.keyval == Gdk.KEY_F11:
            self._alternar_tela()

    # ---------------------------------------------------------------- atualização
    def _tique(self):
        d = self.leitor.dados
        if not d:
            return True
        self.h_hora.set_text(time.strftime("%H:%M"))
        uso = self.leitor.custo / max(self.leitor.intervalo, 0.05) * 100
        self.h_custo.set_text(f"o monitor usa ~{_v(uso, 1)} % de um núcleo")
        self.h_jogo.set_text(f"●  {d['jogo']}" if d.get("jogo") else "nenhum jogo aberto")
        # processador
        c = self.c_cpu
        t = d["cpu_t"]
        c["anel"].definir(d["cpu_uso"], cor_temp(t, d["cpu_lim"]), f"{d['cpu_uso']:.0f}%")
        c["grande"].set_text(f"{t:.0f} °C" if t is not None else "—")
        c["linhas"][0].set_text(f"{_v((d['cpu_clk'] or 0) / 1000, 2)} GHz" + (f" de {_v(d['cpu_max'] / 1000, 2)}"
                                                                               if d.get("cpu_max") else ""))
        c["linhas"][1].set_text(f"{len(d['nucleos'])} threads · mais ocupado {max(d['nucleos']):.0f}%")
        c["linhas"][2].set_text(f"freia perto de {d['cpu_lim']:.0f} °C")
        self._desenhar_nucleos(c["nucleos"], d["nucleos"])
        # placa de vídeo
        g = d.get("gpu")
        c = self.c_gpu
        if g:
            c["anel"].definir(g["uso"] or 0, cor_temp(g["temp"], g["lim"] or 90), f"{g['uso'] or 0}%")
            c["grande"].set_text(f"{g['temp']} °C" if g["temp"] is not None else "—")
            c["linhas"][0].set_text(f"{g['nome']} · {g['clock'] or 0} MHz")
            c["linhas"][1].set_text(f"{_v(g['watts'] or 0)} W de {_v(g['watts_lim'] or 0)} W"
                                    + (f" · ventoinha {g['fan']}%" if g.get("fan") is not None else ""))
            if g.get("vram_total"):
                c["linhas"][2].set_text(f"memória de vídeo {_v(g['vram'] / 2**30, 1)} de {_v(g['vram_total'] / 2**30, 1)} GB")
        else:
            c["grande"].set_text("—")
            c["linhas"][0].set_text("sem placa de vídeo NVIDIA")
        # memória
        c = self.c_mem
        c["anel"].definir(d["mem_pct"], LARANJA if d["mem_pct"] > 85 else SEGUNDA, f"{d['mem_pct']:.0f}%")
        c["grande"].set_text(f"{_v(d['mem'] / 2**30, 1)} GB")
        c["linhas"][0].set_text(f"de {_v(d['mem_total'] / 2**30, 1)} GB")
        c["linhas"][1].set_text("livre: " + f"{_v((d['mem_total'] - d['mem']) / 2**30, 1)} GB")
        c["linhas"][2].set_text(f"comprimida (zram/swap): {_v(d['swap'] / 2**30, 1)} GB" if d.get("swap") else
                                "nada na memória comprimida")
        # rede e disco
        for k in ("rx", "tx", "lido", "gravado"):
            b = d[k]
            self.c_es[k].set_text(f"{_v(b / 2**20, 1)} MB/s" if b >= 2**20 else f"{b / 1024:.0f} KB/s")
        self.g_temp.queue_draw()
        self.g_uso.queue_draw()
        self._ventoinhas(d)
        return True

    def _desenhar_nucleos(self, area, nucleos):
        area._nucleos = nucleos
        if not getattr(area, "_ligado", False):
            area.connect("draw", self._nucleos_draw)
            area._ligado = True
        area.queue_draw()

    @staticmethod
    def _nucleos_draw(area, cr):
        nucleos = getattr(area, "_nucleos", [])
        a = area.get_allocation()
        n = len(nucleos) or 1
        larg = (a.width - (n - 1) * 3) / n
        for i, v in enumerate(nucleos):
            x = i * (larg + 3)
            cr.set_source_rgba(1, 1, 1, 0.07)
            cr.rectangle(x, 0, larg, a.height)
            cr.fill()
            cr.set_source_rgb(*(LARANJA if v > 85 else DESTAQUE))
            cr.rectangle(x, a.height * (1 - v / 100), larg, a.height * v / 100)
            cr.fill()

    # ---------------------------------------------------------------- ventoinhas
    def _servico_ativo(self):
        return subprocess.run(["systemctl", "is-active", "otimizador-mint-ventoinhas.service"], capture_output=True,
                              text=True).stdout.strip() == "active"

    def _ventoinhas(self, d):
        fans = d["fans"]
        est = d.get("estado_fans", {}).get("ventoinhas", {})
        if not hasattr(self, "_conf_t") or time.time() - self._conf_t > 5:
            self._conf_t = time.time()
            self.ativo = self._servico_ativo()
            if not self.salvando:
                self.cfg = vt.ler_config()
        if not self.ativo:
            self.f_aviso_txt.set_text("O controle das ventoinhas do app está desligado: elas seguem o BIOS e a placa de "
                                      "vídeo. Ligue para mudar a curva daqui.")
            self.f_aviso.set_visible(True)
        else:
            self.f_aviso.set_visible(False)
        self.mexendo = True
        atual = "personalizado" if self.cfg.get("ventoinhas") else self.cfg.get("perfil", "auto")
        for k, b in self.f_perfis.items():
            b.set_active(k == atual)
            b.set_sensitive(self.ativo)
        self.mexendo = False
        ids = [v["id"] for v in fans]
        if list(self.f_botoes) != ids:
            for w in self.f_lista.get_children():
                self.f_lista.remove(w)
            self.f_botoes = {}
            for v in fans:
                b = Gtk.ToggleButton()
                caixa = Gtk.Box(spacing=10)
                nome = self._rot(v["nome"].replace(" (normalmente o cooler do processador)", " · cooler"), "sub")
                nome.set_ellipsize(3)
                nome.set_max_width_chars(30)
                caixa.pack_start(nome, True, True, 0)
                val = self._rot("", "medio", 1)
                caixa.pack_end(val, False, False, 0)
                b.add(caixa)
                b.connect("toggled", lambda b, v=v: b.get_active() and not self.mexendo and self._escolher(v))
                self.f_lista.pack_start(b, False, False, 0)
                self.f_botoes[v["id"]] = (b, val, v)
            self.f_lista.show_all()
            if fans and self.fan_sel is None:
                self._escolher(fans[0])
        for v in fans:
            b, val, _ = self.f_botoes[v["id"]]
            self.f_botoes[v["id"]] = (b, val, v)
            val.set_text(f"{v['rpm']} rpm · {v['pct']}%" if v.get("rpm") else f"{v['pct']}%")
        if not fans:
            self.f_nome.set_text("Nenhuma ventoinha que o Linux deixe controlar")
        if self.fan_sel:
            e = est.get(self.fan_sel["id"], {})
            t = e.get("temp")
            if t is None:
                fonte = vt.regra(self.cfg, self.fan_sel).get("fonte") or self.fan_sel["fonte_padrao"]
                t = vt.temperatura(fonte)[0]
            self.curva.agora = t
            self.curva.queue_draw()

    def _escolher(self, v):
        self.fan_sel = v
        self.mexendo = True
        for i, (b, _val, _v) in self.f_botoes.items():
            b.set_active(i == v["id"])
        self.mexendo = False
        r = vt.regra(self.cfg, v)
        fonte = dict(vt.fontes()).get(r.get("fonte") or v["fonte_padrao"], "processador")
        self.f_nome.set_text(f"{v['nome']} · segue a temperatura: {fonte}")
        pts = r.get("curva") or vt.PERFIS["equilibrado"][1 if v["tipo"] == "nvidia" else 0]
        self.curva.definir(pts, v.get("min", 0))
        if r["modo"] != "curva":
            self.f_msg.set_text("Esta ventoinha está no automático: mexa na curva para ela passar a seguir a curva.")

    def _perfil(self, chave):
        self.cfg = {"perfil": chave, "ventoinhas": {}}
        if self.fan_sel:
            self._escolher(self.fan_sel)
        self._salvar(f"Perfil {chave} aplicado.")

    def _curva_mudou(self, pontos):
        if not self.fan_sel or not self.ativo:
            self.f_msg.set_text("Ligue o controle das ventoinhas para a curva valer.")
            return
        if not self.cfg.get("ventoinhas"):
            # saiu de um perfil pronto: as outras ventoinhas continuam como estavam
            self.cfg["ventoinhas"] = {v["id"]: vt.regra(self.cfg, v) for _b, _val, v in self.f_botoes.values()}
        self.cfg["perfil"] = "personalizado"
        r = dict(self.cfg["ventoinhas"].get(self.fan_sel["id"]) or vt.regra(self.cfg, self.fan_sel))
        r.update(modo="curva", curva=[list(p) for p in sorted(pontos)])
        r.setdefault("fonte", self.fan_sel["fonte_padrao"])
        self.cfg["ventoinhas"][self.fan_sel["id"]] = r
        self._salvar("Curva aplicada.")

    def _salvar(self, ok_txt):
        self.salvando = time.time()
        self.f_msg.set_text("Aplicando…")
        cfg = json.loads(json.dumps(self.cfg))

        def trabalho():
            erro = ""
            if "--simular" in sys.argv:
                erro = "simulação: nada foi gravado"
            elif not self._sudo():
                erro = "senha não informada"
            else:
                tmp = os.path.join(os.path.expanduser("~"), ".cache", "ccfh-painel-ventoinhas.json")
                os.makedirs(os.path.dirname(tmp), exist_ok=True)
                with open(tmp, "w") as f:
                    json.dump(cfg, f, ensure_ascii=False, indent=1)
                r = subprocess.run(["sudo", "-n", "install", "-D", "-m", "644", "-o", "root", "-g", "root", tmp,
                                    vt.CONFIG], capture_output=True, text=True)
                os.remove(tmp)
                if r.returncode:
                    erro = (r.stderr.strip().splitlines() or ["erro"])[-1]
            GLib.idle_add(self._salvo, erro, ok_txt)
        threading.Thread(target=trabalho, daemon=True).start()

    def _salvo(self, erro, ok_txt):
        self.salvando = None
        self.f_msg.set_text(f"Não deu: {erro}" if erro else f"{ok_txt} O serviço das ventoinhas segue a curva nova em "
                            "até 2 segundos.")
        return False

    def _sudo(self):
        if subprocess.run(["sudo", "-n", "true"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            return True
        return subprocess.run([SCRIPT, "--autorizar"], stdin=subprocess.DEVNULL, capture_output=True).returncode == 0

    def _ligar_servico(self):
        self.f_ligar.set_sensitive(False)
        self.f_aviso_txt.set_text("Ligando o controle das ventoinhas…")

        def trabalho():
            ok = self._sudo() and subprocess.run([SCRIPT, "--executar", "ventoinhas"], stdin=subprocess.DEVNULL,
                                                 capture_output=True).returncode == 0
            GLib.idle_add(lambda: (self.f_ligar.set_sensitive(True), setattr(self, "_conf_t", 0),
                                   self.f_aviso_txt.set_text("" if ok else "Não deu para ligar."), False)[-1])
        threading.Thread(target=trabalho, daemon=True).start()


def main():
    a = sys.argv[1:]
    monitor = int(a[a.index("--monitor") + 1]) if "--monitor" in a else None
    Painel(monitor, "--janela" in a)
    Gtk.main()


if __name__ == "__main__":
    main()
