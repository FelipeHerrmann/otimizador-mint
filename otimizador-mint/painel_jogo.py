#!/usr/bin/env python3
"""Control Center: XRay, a tela do modo de jogo.

Tela cheia no segundo monitor, sempre escura: o jogo aberto, o FPS e o modo jogo; uso e temperatura do processador e da
placa de vídeo, memória, rede, disco e ventoinhas ao vivo, com a curva de cada ventoinha editável na hora (vale assim que
você solta o ponto). Grava a sessão enquanto você joga e, no fim, mostra o resumo com o que dá para melhorar. O navegador
abre numa telinha dentro dele.

Uma janela só: chamar de novo com o XRay aberto manda o pedido para ele.

    python3 painel_jogo.py                 abre no monitor que não é o principal (ou no único)
    python3 painel_jogo.py --navegador     mostra ou esconde a telinha do navegador (Ctrl+Alt+B)
    python3 painel_jogo.py --alternar      abre o XRay, ou fecha se já estiver aberto (Ctrl+Alt+X)
    python3 painel_jogo.py --relatorio     abre no relatório da última sessão
    python3 painel_jogo.py --sozinho       abre sem tirar o foco do jogo (a bandeja usa quando um jogo começa)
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
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

import psutil  # noqa: E402

import controle as ct  # noqa: E402
import navegador_mini as nm  # noqa: E402
import saude_componentes as sc  # noqa: E402
import sessao  # noqa: E402
import tema  # noqa: E402
import ventoinhas as vt  # noqa: E402
import xray_relatorio as xr  # noqa: E402

HIST = 120                       # segundos nos gráficos
# velocidade de atualização: (segundos, nome no menu). "Tempo real" lê 5 vezes por segundo.
VELOCIDADES = [(0.2, "Tempo real"), (0.5, "0,5 s"), (1.0, "1 s"), (2.0, "2 s"), (5.0, "5 s")]
CONFIG = os.path.join(os.path.expanduser("~"), ".config", "otimizador-mint.json")


def ler_cfg(chave, padrao=None):
    try:
        with open(CONFIG) as f:
            return json.load(f).get(chave, padrao)
    except (OSError, ValueError):
        return padrao


def gravar_cfg(chave, v):
    try:
        with open(CONFIG) as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    cfg[chave] = v
    with open(CONFIG, "w") as f:
        json.dump(cfg, f)


def ler_intervalo():
    v = ler_cfg("painel_intervalo", 1.0)
    return v if isinstance(v, (int, float)) and any(abs(v - x) < 0.01 for x, _n in VELOCIDADES) else 1.0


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
.grande-2 { font-size: 21pt; font-weight: 700; color: #f4f4f6; }
.medio-lista { font-size: 11.5pt; font-weight: 600; color: #f4f4f6; }
.numero { font-size: 10.5pt; font-weight: 600; color: #e6e6e9; }
dialog, dialog box, dialog decoration { background-color: #16171a; }
.nota { font-size: 9.5pt; color: #d29922; }
.fps { font-size: 32pt; font-weight: 700; color: DESTAQUE_CLARO; }
list, list row, viewport, scrolledwindow { background-color: transparent; }
undershoot, overshoot { background: none; box-shadow: none; }
list row { border-radius: 8px; }
list row:hover { background-color: #1c1d21; }
list row:selected { background-color: alpha(DESTAQUE_COR, 0.18); }
switch { background-image: none; background-color: #2b2d33; border: 1px solid #33363d; border-radius: 14px; }
switch:checked { background-color: DESTAQUE_COR; border-color: DESTAQUE_COR; }
switch slider { background-image: none; background-color: #f4f4f6; border: none; border-radius: 14px; }
switch image { color: transparent; }
.vaga { background-color: #0b0c0d; border-radius: 8px; }
button.perigo:hover { background-color: rgba(248,81,73,0.25); }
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
    """Lê tudo numa thread de prioridade baixa: a tela só desenha o que já está pronto, e o jogo passa na frente.

    `ritmo` é o que a tela pede: "vivo" segue o "Atualiza"; "relatorio" lê no máximo uma vez por segundo; "escondido"
    (minimizado ou coberto por outra janela) também, e a cada 5 s se não houver jogo para gravar."""

    def __init__(self, ao_terminar):
        self.dados = {}
        self.gravador = sessao.Gravador(ao_terminar)
        self.trava, self.parado, self.pid = threading.Lock(), False, 0
        self.intervalo = ler_intervalo()
        self.hist = {k: deque(maxlen=int(HIST / VELOCIDADES[0][0]) + 10) for k in ("cpu_t", "gpu_t", "cpu_u", "gpu_u")}
        self.ritmo = "vivo"
        self.custo = 0.0          # quanto cada leitura leva (s), para mostrar o peso do tempo real
        self.nv = None
        try:
            self.nv = vt.nvml()
            self.placas = self.nv.placas()
        except Exception:     # noqa: BLE001
            self.placas = []
        self.watts_max = self._watts_max()
        self.rede0 = psutil.net_io_counters()
        self.disco0 = psutil.disk_io_counters()
        self.t0 = time.time()
        self.jogo = ""
        self.jogo_t = 0
        psutil.cpu_percent(None, percpu=True)
        threading.Thread(target=self._laco, daemon=True).start()

    def _watts_max(self):
        import ctypes as C
        a, b = C.c_uint(), C.c_uint()
        try:
            if self.nv.l.nvmlDeviceGetPowerManagementLimitConstraints(self.placas[0]["h"], C.byref(a), C.byref(b)) == 0:
                return b.value / 1000
        except (AttributeError, IndexError):
            pass
        return None

    def encerrar(self):
        """O XRay vai fechar: guarda o que já foi gravado (se ele abrir de novo no mesmo jogo, a sessão continua)."""
        with self.trava:
            self.parado = True
            self.gravador.terminar(avisar=False)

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
        d["watts_max"] = self.watts_max
        d["watts_lim"] = lim.value / 1000 if l.nvmlDeviceGetEnforcedPowerLimit(h, C.byref(lim)) == 0 else None
        d["clock"] = clk.value if l.nvmlDeviceGetClockInfo(h, 0, C.byref(clk)) == 0 else None
        # a velocidade da ventoinha é a pergunta mais lenta do driver (3,6 ms): vem da leitura das ventoinhas
        d["fan"] = next((v["pct"] for v in getattr(self, "fans", []) if v["tipo"] == "nvidia" and v["gpu"] == g["indice"]), None)
        return d

    def pausa(self):
        if self.ritmo == "escondido" and not self.jogo:
            return max(5.0, self.intervalo)
        return self.intervalo if self.ritmo == "vivo" else max(1.0, self.intervalo)

    def _laco(self):
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)      # no Linux vale só para esta thread
        except OSError:
            pass
        while not self.parado:
            t0 = time.perf_counter()
            try:
                self._ler()
                with self.trava:
                    if not self.parado and len(self.hist["cpu_u"]) > 1:      # a 1ª leitura de uso sai sempre zerada
                        self.gravador.leitura(self.dados, self.jogo, self.pid, ct.modo_jogo_ativo())
            except Exception:     # noqa: BLE001 - uma leitura falhou: tenta de novo na próxima
                pass
            self.custo = self.custo * 0.8 + (time.perf_counter() - t0) * 0.2
            time.sleep(max(0.05, self.pausa() - (time.perf_counter() - t0)))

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
        # a rotação das ventoinhas muda devagar e é a leitura mais cara: de 2 em 2 segundos, e só com a tela à vista
        if (self.ritmo == "vivo" and agora - getattr(self, "fans_t", 0) >= 1.95) or "fans" not in self.dados:
            self.fans, self.estado, self.fans_t = vt.ventoinhas(), self._estado_fans(), agora
        d["fans"], d["estado_fans"] = self.fans, self.estado
        self.rede0, self.disco0, self.t0 = rede, disco, agora
        if agora - self.jogo_t > 5:
            (self.jogo, self.pid), self.jogo_t = ct.jogo_processo(), agora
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

    def __init__(self, maximo=100, unidade="%", altura=120):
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
        self.set_size_request(-1, 190)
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
    def __init__(self, app=None, monitor=None, janela=False, sozinho=False):
        super().__init__(title="XRay", application=app)
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS.replace(b"DESTAQUE_CLARO", tema.claro().encode())
                            .replace(b"DESTAQUE_COR", tema.destaque().encode()))
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.get_style_context().add_class("painel")
        self.set_icon_name("otimizador-mint")
        self.mexendo = False
        self.leitor = Leitor(lambda arq: GLib.idle_add(self._sessao_terminou, arq))
        self.cfg = vt.ler_config()
        self.fan_sel = None
        self.salvando = None
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin=22)
        raiz.pack_start(self._cabecalho(), False, False, 0)
        self.paginas = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        self.relatorio = xr.Relatorio(self._acao)
        tudo, raiz = raiz, Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        raiz.pack_start(self._cartao_jogo(), False, False, 0)
        linha1 = Gtk.Box(spacing=16, homogeneous=True)
        self.c_cpu = self._cartao_anel("PROCESSADOR")
        self.c_gpu = self._cartao_anel("PLACA DE VÍDEO")
        self.c_mem = self._cartao_anel("MEMÓRIA")
        self.c_es = self._cartao_es()
        for c in (self.c_cpu, self.c_gpu, self.c_mem):
            linha1.pack_start(c["caixa"], True, True, 0)
        linha1.pack_start(self.c_es["caixa"], True, True, 0)
        raiz.pack_start(linha1, False, False, 0)
        linha2 = self.linha2 = Gtk.Box(spacing=16, homogeneous=True)
        self.g_temp = Grafico(100, "°")
        self.g_temp.series = [("Processador", DESTAQUE, self.leitor.hist["cpu_t"]),
                              ("Placa de vídeo", SEGUNDA, self.leitor.hist["gpu_t"])]
        self.g_uso = Grafico(100, "%")
        self.g_uso.series = [("Processador", DESTAQUE, self.leitor.hist["cpu_u"]),
                             ("Placa de vídeo", SEGUNDA, self.leitor.hist["gpu_u"])]
        linha2.pack_start(self._cartao_grafico("TEMPERATURA", self.g_temp), True, True, 0)
        linha2.pack_start(self._cartao_grafico("USO", self.g_uso), True, True, 0)
        raiz.pack_start(linha2, False, False, 0)
        self.linha3 = Gtk.Box(spacing=16, homogeneous=True)
        self.c_vent = self._cartao_ventoinhas()
        self.linha3.pack_start(self.c_vent, True, True, 0)
        self.c_nav = self._cartao_navegador()
        self.linha3.pack_start(self.c_nav, True, True, 0)
        raiz.pack_start(self.linha3, True, True, 0)
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC)      # monitores menores que 1080p
        rol.add(raiz)
        self.paginas.add_named(rol, "vivo")
        self.paginas.add_named(self.relatorio, "relatorio")
        tudo.pack_start(self.paginas, True, True, 0)
        self.add(tudo)
        self.telinha = nm.Telinha(self, self.vaga, self._telinha_mudou)
        self.connect("key-press-event", self._tecla)
        self.connect("destroy", self._fechar)
        self.minimizado = self.coberto = False
        self.add_events(Gdk.EventMask.VISIBILITY_NOTIFY_MASK)
        self.connect("window-state-event", self._mudou_visao)
        self.connect("visibility-notify-event", self._mudou_visao)
        if sozinho:                       # aberto pela bandeja no começo de um jogo: o teclado continua no jogo
            self.set_focus_on_map(False)
        self.set_default_size(1600, 980)
        self._posicionar(monitor, janela)
        self.show_all()
        self.f_aviso.set_visible(False)
        self.c_nav.set_visible(False)
        self.j_msg.set_visible(False)
        self.id_tique = GLib.timeout_add(int(self.leitor.intervalo * 1000), self._tique)
        GLib.timeout_add(300, lambda: (self._tique(), False)[1])

    # ---------------------------------------------------------------- montagem
    def _rot(self, texto, classe, xalign=0):
        return xr.rot(texto, classe, xalign)

    def _cartao(self):
        c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        c.get_style_context().add_class("cartao")
        return c

    def _cabecalho(self):
        b = Gtk.Box(spacing=14)
        icone = Gtk.Image.new_from_icon_name("otimizador-mint", Gtk.IconSize.DND)
        icone.set_pixel_size(40)
        b.pack_start(icone, False, False, 0)
        b.pack_start(self._rot("XRay", "cabecalho"), False, False, 0)
        self.abas = {}
        abas = Gtk.Box()
        abas.get_style_context().add_class("linked")
        for chave, nome in (("vivo", "Ao vivo"), ("relatorio", "Relatórios")):
            t = Gtk.ToggleButton(label=nome, active=chave == "vivo")
            t.connect("toggled", lambda _b, k=chave: not self.mexendo and self.mostrar(k))
            abas.pack_start(t, False, False, 0)
            self.abas[chave] = t
        b.pack_start(abas, False, False, 10)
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

    # ---------------------------------------------------------------- o jogo
    def _cartao_jogo(self):
        c = self._cartao()
        l = Gtk.Box(spacing=26)
        tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        self.j_nome = self._rot("Nenhum jogo aberto", "cabecalho")
        self.j_nome.set_ellipsize(3)
        self.j_sub = self._rot("", "sub")
        self.j_sub.set_ellipsize(3)
        tx.pack_start(self.j_nome, False, False, 0)
        tx.pack_start(self.j_sub, False, False, 0)
        l.pack_start(tx, True, True, 0)
        self.j_nav = Gtk.ToggleButton(label="Navegador  (Ctrl+B)", valign=Gtk.Align.CENTER)
        self.j_nav.connect("toggled", lambda b: not self.mexendo and self.alternar_navegador())
        l.pack_end(self.j_nav, False, False, 0)
        modo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
        m1 = Gtk.Box(spacing=12)
        m1.pack_start(self._rot("Modo jogo", "medio-lista"), False, False, 0)
        self.j_modo = Gtk.Switch(valign=Gtk.Align.CENTER, active=ct.modo_jogo_ativo())
        self.j_modo.connect("notify::active", lambda sw, _p: not self.mexendo and self._modo_jogo(sw.get_active()))
        m1.pack_start(self.j_modo, False, False, 0)
        self.j_auto = Gtk.CheckButton(label="Ligar sozinho com o jogo", active=bool(ler_cfg("xray_modo_auto", False)))
        self.j_auto.set_tooltip_text("Quando um jogo abrir com o XRay aberto, o modo jogo liga; quando fechar, desliga.")
        self.j_auto.connect("toggled", lambda b: gravar_cfg("xray_modo_auto", b.get_active()))
        m1.pack_start(self.j_auto, False, False, 6)
        modo.pack_start(m1, False, False, 0)
        b_pers = Gtk.Button(label="Personalizar")
        b_pers.connect("clicked", lambda *_: self._personalizar_modo())
        m1.pack_end(b_pers, False, False, 0)
        self.j_resumo = self._rot(ct.modo_jogo_resumo(), "sub")
        self.j_resumo.set_ellipsize(3)
        self.j_resumo.set_max_width_chars(70)
        modo.pack_start(self.j_resumo, False, False, 0)
        l.pack_end(modo, False, False, 0)
        self.j_fps = self._rot("", "fps", 1)
        self.j_fps.set_tooltip_text("Quadros por segundo agora, lidos do MangoHud")
        l.pack_end(self.j_fps, False, False, 0)
        c.pack_start(l, False, False, 0)
        self.j_msg = self._rot("", "sub")
        c.pack_start(self.j_msg, False, False, 0)
        # fica gravado: se o XRay fechar no meio do jogo, quem liga sozinho ainda desliga quando ele voltar a abrir
        self.auto_ligou = bool(ler_cfg("xray_auto_ligou", False)) and ct.modo_jogo_ativo()
        self.jogo_antes = "?" if self.auto_ligou else ""
        return c

    def _avisar(self, texto, seg=8):
        self.j_msg.set_text(texto)
        self.j_msg.set_visible(bool(texto))
        self._aviso_n = getattr(self, "_aviso_n", 0) + 1
        if texto:
            GLib.timeout_add_seconds(seg, lambda n=self._aviso_n: (n == self._aviso_n and self.j_msg.set_visible(False),
                                                                  False)[1])

    def _personalizar_modo(self):
        import modo_jogo_gui
        modo_jogo_gui.personalizar(self, lambda msg: (self.j_resumo.set_text(ct.modo_jogo_resumo()), self._avisar(msg)),
                                   "--simular" in sys.argv, ("medio-lista", "sub", "nota"))

    def _modo_jogo(self, ligar):
        if "--simular" in sys.argv:
            self._avisar(f"Simulação: o modo jogo {'ligaria' if ligar else 'desligaria'} agora.")
            return
        self.j_modo.set_sensitive(False)
        self._avisar("Ligando o modo jogo…" if ligar else "Desligando o modo jogo…", 60)

        def trabalho():
            import bandeja
            bandeja.modo_jogo(ligar)
            GLib.idle_add(pronto)

        def pronto():
            self.j_modo.set_sensitive(True)
            self._mostrar_modo()
            certo = ct.modo_jogo_ativo() == ligar
            self._avisar(("Modo jogo ligado." if ligar else "Modo jogo desligado: tudo voltou como estava.") if certo else
                         "Não deu para mudar o modo jogo.")
            return False
        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_modo(self):
        if self.j_modo.get_sensitive():
            self.mexendo = True
            self.j_modo.set_active(ct.modo_jogo_ativo())
            self.mexendo = False

    def _jogo(self, d):
        jogo, grav = d.get("jogo") or "", self.leitor.gravador
        self.j_nome.set_text(jogo or "Nenhum jogo aberto")
        if jogo:
            seg = int(grav.segundos)
            self.j_sub.set_text(f"●  gravando a sessão · {seg // 3600}:{seg // 60 % 60:02d}:{seg % 60:02d}"
                                + (" · prioridade máxima" if (ct.estado_regras() or {}).get("threads") else "")
                                + ("" if grav.fps_agora or seg < 15 else " · sem o MangoHud, o relatório sai sem o FPS"))
        else:
            self.j_sub.set_text("Abra um jogo (Steam, Proton ou Wine): o XRay percebe, grava a sessão e mostra o resumo no fim.")
        self.j_fps.set_text(f"{grav.fps_agora:.0f} FPS" if jogo and grav.fps_agora else "")
        # modo jogo junto com o jogo (só se der para ligar sem pedir senha no meio da partida)
        if bool(jogo) != bool(self.jogo_antes):
            self.jogo_antes = jogo
            if jogo and self.j_auto.get_active() and not ct.modo_jogo_ativo():
                if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0:
                    self.auto_ligou = True
                    gravar_cfg("xray_auto_ligou", True)
                    self._modo_jogo(True)
                else:
                    self._avisar("O modo jogo não ligou sozinho porque precisa da senha: ligue por aqui.", 20)
            elif not jogo and self.auto_ligou:
                self.auto_ligou = False
                gravar_cfg("xray_auto_ligou", False)
                if ct.modo_jogo_ativo():
                    self._modo_jogo(False)
        self._mostrar_modo()

    def _sessao_terminou(self, arq):
        self.mostrar("relatorio", arq)
        return False

    def mostrar(self, pagina, arq=None):
        self.paginas.set_visible_child_name(pagina)
        self.mexendo = True
        for k, b in self.abas.items():
            b.set_active(k == pagina)
        self.mexendo = False
        self._acertar_ritmo()
        if pagina == "relatorio":
            self.relatorio.carregar(arq)
        if self.telinha.win:
            self.telinha.esconder(pagina != "vivo" or not self.quer_nav)

    def _acao(self, tipo, valor, botao):
        """O botão de uma melhoria do relatório."""
        if tipo == "copiar":
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(valor, -1)
            antes = botao.get_label()
            botao.set_label("Copiado")
            GLib.timeout_add_seconds(2, lambda: (botao.set_label(antes), False)[1])
        elif tipo == "modo_jogo":
            self._modo_jogo(True)
            self.mostrar("vivo")
        elif tipo == "ventoinhas":
            self.mostrar("vivo")
            if self._servico_ativo():
                self._perfil(valor)
            else:
                self._avisar("Ligue primeiro o controle das ventoinhas, no aviso amarelo abaixo.", 12)
        elif tipo == "pagina":
            subprocess.Popen([sys.executable, os.path.join(AQUI, "otimizador-mint-gui.py"), "--pagina", valor],
                             start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ---------------------------------------------------------------- navegador
    def _cartao_navegador(self):
        c = self._cartao()
        topo = Gtk.Box(spacing=8)
        self.n_nome = self._rot("NAVEGADOR", "titulo")
        topo.pack_start(self.n_nome, False, False, 0)
        self.navs = nm.navegadores()
        self.n_qual = Gtk.ComboBoxText()
        for n in self.navs:
            self.n_qual.append(n["id"], n["nome"])
        if self.navs and not self.n_qual.set_active_id(ler_cfg("xray_navegador", "")):
            self.n_qual.set_active(0)
        self.n_qual.connect("changed", self._trocou_navegador)
        self.n_qual.set_no_show_all(len(self.navs) < 2)
        topo.pack_start(self.n_qual, False, False, 0)
        for texto, dica, acao, classe in (
                ("Fechar", "Devolve a janela ao lugar dela (ou fecha, se foi o XRay que abriu)", self.fechar_navegador, "perigo"),
                ("Soltar", "Vira uma janela normal de novo e continua aberta", self.telinha_soltar, None)):
            b = Gtk.Button(label=texto)
            b.set_tooltip_text(dica)
            b.connect("clicked", lambda _b, a=acao: a())
            if classe:
                b.get_style_context().add_class(classe)
            topo.pack_end(b, False, False, 0)
        self.n_grande = Gtk.ToggleButton(label="Ampliar")
        self.n_grande.set_tooltip_text("Usa também o espaço dos gráficos e das ventoinhas")
        self.n_grande.connect("toggled", lambda _b: self._espaco_nav())
        topo.pack_end(self.n_grande, False, False, 0)
        c.pack_start(topo, False, False, 0)
        self.vaga = Gtk.EventBox()
        self.vaga.get_style_context().add_class("vaga")
        self.vaga.set_size_request(480, 320)
        self.n_msg = self._rot("", "sub", 0.5)
        self.vaga.add(self.n_msg)
        c.pack_start(self.vaga, True, True, 0)
        self.quer_nav = False
        return c

    def alternar_navegador(self, mostrar=None):
        """Mostra ou esconde a telinha. Escondida, a janela fica só minimizada e volta na hora."""
        if mostrar is None:
            mostrar = not self.quer_nav
        if mostrar and not (self.navs and self.telinha.disponivel()):
            self._avisar("Nenhum navegador encontrado neste PC." if not self.navs else
                         "A telinha precisa do X11 e da biblioteca libwnck (pacote gir1.2-wnck-3.0).")
            mostrar = False
        self.quer_nav = mostrar
        self._botao_nav()
        self._espaco_nav()
        if not mostrar:
            self.telinha.esconder(True)
            return
        self.mostrar("vivo")
        if not self.telinha.win:
            # depois que o espaço existe na tela, para a janela já nascer no lugar
            GLib.timeout_add(120, lambda: (self.quer_nav and self.telinha.abrir(self._nav()), False)[1])

    def _botao_nav(self):
        self.mexendo = True
        self.j_nav.set_active(self.quer_nav)
        self.mexendo = False

    def _nav(self):
        return next((n for n in self.navs if n["id"] == self.n_qual.get_active_id()), self.navs[0])

    def _trocou_navegador(self, combo):
        gravar_cfg("xray_navegador", combo.get_active_id())
        if self.quer_nav:
            self.telinha.fechar()
            self.quer_nav = False
            self.alternar_navegador(True)

    def _esconder_vaga(self):
        self.quer_nav = False
        self._botao_nav()
        self._espaco_nav()

    def _espaco_nav(self):
        """O navegador divide a linha com as ventoinhas; ampliado, fica com a dos gráficos também."""
        grande = self.quer_nav and self.n_grande.get_active()
        self.c_nav.set_visible(self.quer_nav)
        self.c_vent.set_visible(not grande)
        self.linha2.set_visible(not grande)

    def fechar_navegador(self):
        self.quer_nav = False
        self.telinha.fechar()
        self._esconder_vaga()

    def telinha_soltar(self):
        self.quer_nav = False
        self.telinha.soltar()
        self._esconder_vaga()

    def _telinha_mudou(self, msg):
        self.n_msg.set_text(msg)
        self.n_nome.set_text((self._nav()["nome"] if self.navs else "navegador").upper())
        if not self.telinha.win and not msg and self.quer_nav:      # a pessoa fechou o navegador por ele mesmo
            self._esconder_vaga()

    def _fechar(self, *_):
        GLib.source_remove(self.id_tique)
        self.telinha.soltar()
        self.leitor.encerrar()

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
        for chave, nome in (("auto", vt.nome_auto()), ("silencioso", "Silencioso"), ("equilibrado", "Equilibrado"),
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
        self.f_lista.set_size_request(390, -1)
        corpo.pack_start(self.f_lista, False, False, 0)
        lado = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.f_nome = self._rot("Escolha uma ventoinha à esquerda", "medio")
        self.f_nome.set_ellipsize(3)
        lado.pack_start(self.f_nome, False, False, 0)
        self.curva = Curva(self._curva_mudou)
        lado.pack_start(self.curva, True, True, 0)
        self.f_msg = self._rot("Arraste os pontos: vale assim que você solta. Clique duplo põe um ponto; botão direito "
                               "tira.", "sub")
        self.f_msg.set_ellipsize(3)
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
        gravar_cfg("painel_intervalo", seg)
        GLib.source_remove(self.id_tique)
        self.id_tique = GLib.timeout_add(int(seg * 1000) if self.leitor.ritmo == "vivo" else 1000, self._tique)

    def _mudou_visao(self, _w, ev):
        if ev.type == Gdk.EventType.WINDOW_STATE:
            self.minimizado = bool(ev.new_window_state & Gdk.WindowState.ICONIFIED)
        else:
            self.coberto = ev.state == Gdk.VisibilityState.FULLY_OBSCURED
        self._acertar_ritmo()
        return False

    def _acertar_ritmo(self):
        antes = self.leitor.ritmo
        self.leitor.ritmo = "escondido" if self.minimizado or self.coberto else \
            "vivo" if self.paginas.get_visible_child_name() == "vivo" else "relatorio"
        if self.leitor.ritmo != antes:
            GLib.source_remove(self.id_tique)
            self.id_tique = GLib.timeout_add(int(self.leitor.pausa() * 1000) if self.leitor.ritmo == "vivo" else 1000,
                                             self._tique)
            if self.leitor.ritmo == "vivo":
                self._tique()

    def _tecla(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.destroy()
        elif ev.keyval == Gdk.KEY_F11:
            self._alternar_tela()
        elif ev.state & Gdk.ModifierType.CONTROL_MASK and ev.keyval in (Gdk.KEY_b, Gdk.KEY_B):
            self.alternar_navegador()
        elif ev.state & Gdk.ModifierType.CONTROL_MASK and ev.keyval in (Gdk.KEY_r, Gdk.KEY_R):
            self.mostrar("vivo" if self.paginas.get_visible_child_name() == "relatorio" else "relatorio")

    # ---------------------------------------------------------------- atualização
    def _tique(self):
        d = self.leitor.dados
        if not d:
            return True
        if self.leitor.ritmo != "vivo":         # nada disso está à vista; só o modo jogo automático precisa saber do jogo
            self.h_hora.set_text(time.strftime("%H:%M"))
            self._jogo(d)
            return True
        self.h_hora.set_text(time.strftime("%H:%M"))
        uso = self.leitor.custo / max(self.leitor.intervalo, 0.05) * 100
        self.h_custo.set_text(f"o XRay usa ~{_v(uso, 1)} % de um núcleo")
        self._jogo(d)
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
        if self.leitor.fans_t != getattr(self, "fans_vistas", 0):
            self.fans_vistas = self.leitor.fans_t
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
        # a pasta do serviço no cgroup existe enquanto ele roda: não precisa abrir o systemctl a cada 5 s
        return os.path.isdir("/sys/fs/cgroup/system.slice/otimizador-mint-ventoinhas.service")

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
        self.f_nome.set_text(f"{v['nome'].split(' (')[0]} · segue: {fonte}")
        pts = r.get("curva") or vt.PERFIS["equilibrado"][1 if v["tipo"] == "nvidia" else 0]
        self.curva.definir(pts, v.get("min", 0))
        if r["modo"] != "curva":
            self.f_msg.set_text("Esta é a curva do BIOS: a placa-mãe está no comando. Mexa num ponto para o app assumir a "
                                "partir dela." if vt.curva_placa(v) else
                                "Esta ventoinha está no automático: mexa na curva para ela passar a seguir a curva.")

    def _perfil(self, chave):
        self.cfg = {"perfil": chave, "ventoinhas": {}}
        if self.fan_sel:
            self._escolher(self.fan_sel)
        self._salvar(f"Modo {vt.nome_auto()}: a placa voltou ao comando." if chave == "auto" else
                     f"Perfil {vt.NOME_PERFIL[chave]} aplicado.")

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
        self.f_msg.set_text(f"Não deu: {erro}" if erro else f"{ok_txt} Vale em até 2 segundos.")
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


class App(Gtk.Application):
    """Uma instância só: os atalhos e a bandeja chamam o programa de novo e o pedido chega aqui."""

    def __init__(self):
        super().__init__(application_id="br.felipeherrmann.XRay", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE
                         | (Gio.ApplicationFlags.NON_UNIQUE if "--simular" in sys.argv else 0))
        self.win = None

    def do_command_line(self, linha):
        a = linha.get_arguments()[1:]
        nova = self.win is None
        if not nova and "--alternar" in a:
            self.win.destroy()
            return 0
        if nova:
            monitor = int(a[a.index("--monitor") + 1]) if "--monitor" in a else None
            self.win = Painel(self, monitor, "--janela" in a, "--sozinho" in a)
            self.win.connect("destroy", lambda *_: setattr(self, "win", None))
        if "--navegador" in a:
            self.win.alternar_navegador(True if nova else None)
        elif "--relatorio" in a:
            self.win.mostrar("relatorio")
            if not nova:
                self.win.present()
        elif not nova and "--sozinho" not in a:
            self.win.present()
        return 0


if __name__ == "__main__":
    App().run(sys.argv)
