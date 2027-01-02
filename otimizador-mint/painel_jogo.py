#!/usr/bin/env python3
"""Control Center: XRay, a tela do modo de jogo.

Tela cheia no segundo monitor, sempre escura: o jogo aberto, o FPS e o modo jogo; uso e temperatura do processador e da
placa de vídeo, memória, rede, disco e ventoinhas ao vivo, com a curva de cada ventoinha editável na hora (vale assim que
você solta o ponto). Grava a sessão enquanto você joga e, no fim, mostra o resumo com o que dá para melhorar. O navegador
abre numa telinha dentro dele.

Uma janela só: chamar de novo com o XRay aberto manda o pedido para ele.

    python3 painel_jogo.py                 abre no monitor que não é o principal (ou no único)
    python3 painel_jogo.py --navegador     mostra ou esconde a telinha do navegador (Ctrl+Alt+B)
    python3 painel_jogo.py --mouse         leva o mouse do jogo para o XRay, e de volta (Ctrl+Alt+M)
    python3 painel_jogo.py --marcar        marca "travou aqui" na sessão (Ctrl+Alt+N)
    python3 painel_jogo.py --clipe         salva os últimos 30 segundos em vídeo (Ctrl+Alt+G)
    python3 painel_jogo.py --alternar      abre o XRay, ou fecha se já estiver aberto (Ctrl+Alt+X)
    python3 painel_jogo.py --gravar        só grava, escondido, e aparece com o relatório quando o jogo fechar
    python3 painel_jogo.py --encerrar      encerra a sessão de agora e mostra o relatório dela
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
import xray_extras as xe  # noqa: E402
import xray_relatorio as xr  # noqa: E402

HIST = 120                       # segundos nos gráficos
LINHAS = (("cpu", "gpu", "mem", "es"), ("fps", "temp", "uso", "som"), ("vent",))
NOMES_CARTAO = {"cpu": "Processador", "gpu": "Placa de vídeo", "mem": "Memória", "es": "Rede, ping e disco", "fps": "FPS e frametime",
                "temp": "Gráfico de temperatura", "uso": "Gráfico de uso", "som": "Som por programa", "vent": "Ventoinhas"}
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
.bom { font-size: 10.5pt; font-weight: 600; color: #3fb950; }
.ruim { font-size: 10.5pt; font-weight: 600; color: #f85149; }
.alerta { background-color: rgba(248,81,73,0.12); border: 1px solid rgba(248,81,73,0.5); border-radius: 10px;
          padding: 9px 14px; color: #ff9a94; font-weight: 600; }
scale trough { background-image: none; background-color: #2b2d33; border: none; min-height: 5px; border-radius: 3px; }
scale highlight { background-image: none; background-color: DESTAQUE_COR; border: none; border-radius: 3px; }
scale slider { background-image: none; background-color: #f4f4f6; border: none; box-shadow: none; min-width: 14px;
               min-height: 14px; border-radius: 50%; }
.apertado button { padding: 3px 10px; font-size: 9.5pt; }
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

    def __init__(self, ao_terminar, ao_descartar=None):
        self.dados = {}
        self.gravador = sessao.Gravador(ao_terminar, ao_descartar)
        self.trava, self.parado, self.pid = threading.Lock(), False, 0
        self.intervalo = ler_intervalo()
        self.hist = {k: deque(maxlen=int(HIST / VELOCIDADES[0][0]) + 10) for k in ("cpu_t", "gpu_t", "cpu_u", "gpu_u", "fps")}
        self.ping = xe.Ping()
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
        self.vigia = ct.VigiaJogo()
        self.fps = None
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
            self.ping.ligar(False)
            self.gravador.nativo.ligar(False)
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
        if self.ritmo == "escondido" and not self.jogo and not self.gravador.arq:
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
        # com um jogo aberto, confere o processo dele a cada leitura (é barato): fechou, o relatório vem logo
        if self.jogo or agora - self.jogo_t > (1 if self.gravador.arq else 5):
            (self.jogo, self.pid), self.jogo_t = self.vigia.ver(), agora
            self.gravador.nativo.ligar(bool(self.jogo))
        # o medidor próprio dá o FPS do último meio segundo; sem ele, vale o que o MangoHud grava
        nativo = self.gravador.nativo
        self.fps = None if not self.jogo else nativo.fps() if nativo.medindo() else self.gravador.fps_agora
        d["jogo"] = self.jogo
        self.ping.ligar(self.ritmo == "vivo" or bool(self.jogo))
        d["ping"], d["perda"] = self.ping.agora, self.ping.perda
        self.hist["fps"].append((agora, self.fps))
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

    def __init__(self, maximo=100, unidade="%", altura=104):
        super().__init__()
        self.series, self.maximo, self.unidade, self.vazio = [], maximo, unidade, ""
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
        if self.vazio and not any(v is not None for _n, _c, d in self.series for _t, v in d):
            ext = cr.text_extents(self.vazio)
            cr.move_to(x0 + (w - ext.width) / 2, y0 + h / 2 - 6)
            cr.show_text(self.vazio)
            return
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


class GraficoQuadros(Gtk.DrawingArea):
    """O tempo de cada quadro nos últimos 10 segundos. Linha reta = jogo liso; cada pico é uma travadinha."""
    SEGUNDOS = 10

    def __init__(self, nativo, altura=104):
        super().__init__()
        self.nativo, self.vazio = nativo, ""
        self.set_size_request(-1, altura)
        self.connect("draw", self._desenhar)

    def _desenhar(self, _w, cr):
        a = self.get_allocation()
        x0, y0, w, h = 40, 8, a.width - 48, a.height - 26
        ms = self.nativo.janela(self.SEGUNDOS)
        cr.select_font_face("Sans")
        cr.set_font_size(10)
        meio = sorted(ms)[len(ms) // 2] if ms else 10
        # a escala segue o ritmo do jogo: um pico enorme encosta no topo em vez de achatar o resto
        topo = next((t for t in (10, 20, 40, 60, 100, 200, 400) if t >= meio * 2.5), 800)
        for i in range(5):
            y = y0 + h - h * i / 4
            cr.set_source_rgba(1, 1, 1, 0.06)
            cr.move_to(x0, y)
            cr.line_to(x0 + w, y)
            cr.stroke()
            cr.set_source_rgba(0.6, 0.66, 0.85, 0.8)
            cr.move_to(2, y + 4)
            cr.show_text(f"{topo * i / 4:g}".replace(".", ",") + (" ms" if i == 4 else ""))
        cr.set_source_rgba(0.6, 0.66, 0.85, 0.7)
        if not ms:
            ext = cr.text_extents(self.vazio)
            cr.move_to(x0 + (w - ext.width) / 2, y0 + h / 2 - 6)
            cr.show_text(self.vazio)
            return
        cr.move_to(x0, a.height - 4)
        cr.show_text(f"{self.SEGUNDOS} s atrás")
        cr.move_to(x0 + w - 30, a.height - 4)
        cr.show_text("agora")
        # vários quadros caem no mesmo ponto da tela: fica o pior e o melhor de cada um, senão a travadinha sumiria
        colunas, t = {}, 0.0
        for q in reversed(ms):
            x = int(w * (1 - t / (self.SEGUNDOS * 1000)))
            c = colunas.setdefault(x, [q, q])
            c[0], c[1] = min(c[0], q), max(c[1], q)
            t += q
        primeiro = True
        for x in sorted(c for c in colunas if c >= 0):
            for q in colunas[x]:
                y = y0 + h - h * min(q, topo) / topo
                cr.move_to(x0 + x, y) if primeiro else cr.line_to(x0 + x, y)
                primeiro = False
        cr.set_source_rgb(*DESTAQUE)
        cr.set_line_width(1.6)
        cr.stroke()
        for x, (_q, q) in colunas.items():
            if q > max(3 * meio, 25) and x >= 0:             # a mesma conta de travadinha do relatório
                cr.set_source_rgb(*LARANJA)
                cr.arc(x0 + x, y0 + h - h * min(q, topo) / topo, 3, 0, 6.3)
                cr.fill()


class Curva(Gtk.DrawingArea):
    """Curva temperatura -> % arrastável. Clique duplo põe ponto, botão direito tira; vale ao soltar."""
    T0, T1 = 20, 100

    def __init__(self, ao_soltar):
        super().__init__()
        self.pontos, self.minimo, self.agora, self.alvo = [[30, 30], [60, 50], [80, 100]], 0, None, None
        self.ao_soltar, self.arrastando = ao_soltar, None
        self.set_size_request(-1, 165)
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
    def __init__(self, app=None, monitor=None, janela=False, sozinho=False, escondido=False):
        super().__init__(title="XRay", application=app)
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS.replace(b"DESTAQUE_CLARO", tema.claro().encode())
                            .replace(b"DESTAQUE_COR", tema.destaque().encode()))
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.get_style_context().add_class("painel")
        self.set_icon_name("otimizador-mint")
        self.mexendo = False
        self.leitor = Leitor(lambda arq: GLib.idle_add(self._sessao_terminou, arq),
                             lambda: GLib.idle_add(self._sessao_curta))
        self.nasceu, self.mostrou_sozinho = time.time(), False
        self.cfg = vt.ler_config()
        self.fan_sel = None
        self.salvando = None
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin=22)
        raiz.pack_start(self._cabecalho(), False, False, 0)
        self.paginas = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        self.relatorio = xr.Relatorio(self._acao)
        tudo, raiz = raiz, Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        raiz.pack_start(self._cartao_jogo(), False, False, 0)
        self.linha1 = Gtk.Box(spacing=16, homogeneous=True)
        self.c_cpu = self._cartao_anel("PROCESSADOR")
        self.c_gpu = self._cartao_anel("PLACA DE VÍDEO")
        self.c_mem = self._cartao_anel("MEMÓRIA")
        self.c_es = self._cartao_es()
        raiz.pack_start(self.linha1, False, False, 0)
        self.linha2 = Gtk.Box(spacing=16, homogeneous=True)
        h = self.leitor.hist
        self.g_fps = Grafico(60, "")
        self.g_fps.series = [("FPS", DESTAQUE, h["fps"])]
        self.g_fps.vazio = "Abra um jogo para ver o FPS"
        self.g_quadros = GraficoQuadros(self.leitor.gravador.nativo)
        self.g_quadros.vazio = self.g_fps.vazio
        self.g_temp = Grafico(100, "°")
        self.g_temp.series = [("Processador", DESTAQUE, h["cpu_t"]), ("Placa de vídeo", SEGUNDA, h["gpu_t"])]
        self.g_uso = Grafico(100, "%")
        self.g_uso.series = [("Processador", DESTAQUE, h["cpu_u"]), ("Placa de vídeo", SEGUNDA, h["gpu_u"])]
        raiz.pack_start(self.linha2, False, False, 0)
        # os cartões que a pessoa pode tirar, pôr e ordenar
        self.cartoes = {"cpu": self.c_cpu["caixa"], "gpu": self.c_gpu["caixa"], "mem": self.c_mem["caixa"],
                        "es": self.c_es["caixa"], "fps": self._cartao_fps(),
                        "temp": self._cartao_grafico("TEMPERATURA", self.g_temp), "uso": self._cartao_grafico("USO", self.g_uso),
                        "som": xe.CartaoSom(self._rot)}
        self.linha3 = Gtk.Box(spacing=16, homogeneous=True)
        self.c_vent = self._cartao_ventoinhas()
        self.cartoes["vent"] = self.c_vent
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
        self.connect("delete-event", lambda *_: (self.fechar(), True)[1])
        self.minimizado = self.coberto = False
        self.add_events(Gdk.EventMask.VISIBILITY_NOTIFY_MASK)
        self.connect("window-state-event", self._mudou_visao)
        self.connect("visibility-notify-event", self._mudou_visao)
        if sozinho:                       # aberto pela bandeja no começo de um jogo: o teclado continua no jogo
            self.set_focus_on_map(False)
        self.set_default_size(1600, 980)
        self._posicionar(monitor, janela)
        tudo.show_all()
        self.realize()
        if not escondido:
            self.show()
        self.f_aviso.set_visible(False)
        self.j_msg.set_visible(False)
        self.j_alerta.set_visible(False)
        self._montar_tela()
        self.id_tique = GLib.timeout_add(int(self.leitor.intervalo * 1000), self._tique)
        self._acertar_ritmo()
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
        sair.connect("clicked", lambda *_: self.fechar())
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
        g = Gtk.Grid(column_spacing=8, row_spacing=6, column_homogeneous=True, valign=Gtk.Align.CENTER)
        g.get_style_context().add_class("apertado")
        self.clipes = xe.Clipes()
        self.j_nav = Gtk.ToggleButton(label="Navegador")
        self.j_nav.set_tooltip_text("Ctrl+B, ou Ctrl+Alt+B de dentro do jogo")
        self.j_nav.connect("toggled", lambda b: not self.mexendo and self.alternar_navegador())
        self.j_clipe = Gtk.ToggleButton(label="Clipes", active=bool(ler_cfg("xray_clipes", False)))
        self.j_clipe.set_tooltip_text("Ligado, guarda os últimos 30 segundos do jogo: Ctrl+Alt+G salva em vídeo")
        self.j_clipe.connect("toggled", self._alternar_clipes)
        b_marca = Gtk.Button(label="Travou aqui")
        b_marca.set_tooltip_text("Marca este momento para o relatório (Ctrl+Alt+N de dentro do jogo)")
        b_marca.connect("clicked", lambda *_: self.marcar())
        b_tela = Gtk.Button(label="Montar a tela")
        b_tela.connect("clicked", self._escolher_tela)
        self.j_ver_fps = Gtk.ToggleButton(label="FPS", active=dict(self._tela()[1])["fps"])
        self.j_ver_fps.set_tooltip_text("Mostra ou esconde o FPS e o frametime. O relatório mede do mesmo jeito.")
        self.j_ver_fps.connect("toggled", self._mostrar_fps)
        for i, b in enumerate((self.j_nav, self.j_ver_fps, self.j_clipe)):
            g.attach(b, i * 2, 0, 2, 1)
        for i, b in enumerate((b_marca, b_tela)):
            g.attach(b, i * 3, 1, 3, 1)
        l.pack_end(g, False, False, 0)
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
        self.j_fps.set_tooltip_text("Quadros por segundo agora, medidos pelo próprio XRay")
        l.pack_end(self.j_fps, False, False, 0)
        c.pack_start(l, False, False, 0)
        self.j_alerta = self._rot("", "alerta")
        c.pack_start(self.j_alerta, False, False, 0)
        self.alertas = xe.Alertas()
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

    def _modo_jogo(self, ligar, sozinho=False):
        if "--simular" in sys.argv:
            self._avisar(f"Simulação: o modo jogo {'ligaria' if ligar else 'desligaria'} agora.")
            return
        self.j_modo.set_sensitive(False)
        self._avisar("Ligando o modo jogo…" if ligar else "Desligando o modo jogo…", 60)

        def trabalho():
            import bandeja
            bandeja.modo_jogo(ligar, encerrar=False)
            GLib.idle_add(pronto)

        def pronto():
            self.j_modo.set_sensitive(True)
            self._mostrar_modo()
            certo = ct.modo_jogo_ativo() == ligar
            self._avisar(("Modo jogo ligado." if ligar else "Modo jogo desligado: tudo voltou como estava.") if certo else
                         "Não deu para mudar o modo jogo.")
            if certo and not ligar and not sozinho:        # desligar o modo jogo é encerrar a jogatina
                self.encerrar_sessao()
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
                                + (" · jogo escondido, sem FPS para medir" if grav.nativo.estado == "p" else ""))
        else:
            self.j_sub.set_text("Abra um jogo (Steam, Proton ou Wine): o XRay percebe, grava a sessão e mostra o resumo no fim.")
        self.j_fps.set_text(f"{self.leitor.fps:.0f} FPS" if self.leitor.fps and self.j_ver_fps.get_active() else "")
        # modo jogo junto com o jogo (só se der para ligar sem pedir senha no meio da partida)
        if bool(jogo) != bool(self.jogo_antes):
            self.jogo_antes = jogo
            if jogo and self.mostrou_sozinho:              # outro jogo começou: sai do relatório que abriu sozinho
                self.mostrar("vivo")
            if jogo and ct.modo_jogo_ativo() and "--simular" not in sys.argv:
                threading.Thread(target=self._conferir_perfil, args=(jogo,), daemon=True).start()
            if jogo and self.j_auto.get_active() and not ct.modo_jogo_ativo():
                if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0:
                    self.auto_ligou = True
                    gravar_cfg("xray_auto_ligou", True)
                    self._modo_jogo(True, sozinho=True)
                else:
                    self._avisar("O modo jogo não ligou sozinho porque precisa da senha: ligue por aqui.", 20)
            elif not jogo and self.auto_ligou:
                self.auto_ligou = False
                gravar_cfg("xray_auto_ligou", False)
                if ct.modo_jogo_ativo():
                    self._modo_jogo(False, sozinho=True)
        if not self.get_visible() and not jogo and not grav.arq and not ct.modo_jogo_ativo() \
                and time.time() - self.nasceu > 60:        # escondido e sem nada para gravar: não há por que ficar
            GLib.idle_add(self.destroy)
            return
        self._mostrar_modo()
        self._cuidar_clipes(jogo)
        lista = self.alertas.ver(d)
        self.j_alerta.set_visible(bool(lista))
        self.j_alerta.set_text("   ·   ".join(f"{t}: {x}" for _k, t, x in lista[:2]))
        if jogo and lista and ler_cfg("xray_notificar", True):
            self.alertas.notificar(lista)

    @staticmethod
    def _conferir_perfil(jogo):
        import bandeja
        bandeja.modo_jogo_conferir(jogo)

    def _sessao_terminou(self, arq):
        """O jogo fechou (ou a pessoa encerrou): o relatório aparece sozinho, mesmo com o XRay escondido."""
        self.mostrar("relatorio", arq)
        self.mostrou_sozinho = True
        if ct.relatorio_auto():
            self.aparecer()
        elif not self.get_visible():
            self.destroy()
        return False

    def _sessao_curta(self):
        if not self.get_visible():
            if not self.leitor.jogo:
                self.destroy()
        else:
            self._avisar("A sessão durou menos de 1 minuto: curta demais para um relatório.", 12)
        return False

    def encerrar_sessao(self):
        """Fecha a sessão agora e mostra o relatório. Com o jogo ainda aberto, a gravação continua na mesma sessão."""
        with self.leitor.trava:
            self.leitor.gravador.terminar()

    # ---------------------------------------------------------------- esconder e aparecer
    def aparecer(self, foco=True):
        """Mostra a janela, venha ela de escondida, minimizada ou de trás das outras."""
        self.set_focus_on_map(foco)
        if not self.get_visible():
            self._posicionar(self.monitor, not self.cheia)
            self.show()
        if self.minimizado:
            self.deiconify()
        if foco:
            g = self.get_window()
            self.present_with_time(nm.GdkX11.x11_get_server_time(g) if isinstance(g, nm.GdkX11.X11Window)
                                   else Gdk.CURRENT_TIME)
        self._acertar_ritmo()

    def fechar(self):
        """Fecha o XRay. Com um jogo aberto ele só se esconde: continua gravando, para o relatório sair no fim."""
        if ct.relatorio_auto() and self.leitor.jogo and self.leitor.gravador.arq:
            self.telinha_soltar()
            self.hide()
            self._acertar_ritmo()
        else:
            self.destroy()

    def mostrar(self, pagina, arq=None):
        self.mostrou_sozinho = False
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
        elif tipo == "imagem":
            pasta = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or os.path.expanduser("~")
            nome = "".join(x if x.isalnum() else "-" for x in valor["jogo"]).strip("-")
            arq = os.path.join(pasta, "XRay", f"{nome}-{time.strftime('%Y%m%d-%H%M', time.localtime(valor['inicio']))}.png")
            try:
                xe.copiar_imagem(xe.imagem(valor, arq))
                botao.set_label("Copiada: cole no Discord")
            except (OSError, GLib.Error) as e:
                botao.set_label(f"Não deu: {e}")
            GLib.timeout_add_seconds(3, lambda: (botao.set_label("Copiar como imagem"), False)[1])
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
        t = self._tela()
        self.c_vent.set_visible(not grande and t[2][0][1])
        self.linha2.set_visible(not grande and any(v for _k, v in t[1]))
        self.linha1.set_visible(any(v for _k, v in t[0]))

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
        self.clipes.parar()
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
        for chave, nome in (("ping", "Ping"), ("rx", "Baixando"), ("tx", "Enviando"), ("lido", "Disco lendo"), ("gravado", "Disco gravando")):
            l = Gtk.Box(spacing=8)
            l.pack_start(self._rot(nome, "sub"), False, False, 0)
            v = self._rot("—", "medio", 1)
            l.pack_end(v, False, False, 0)
            c.pack_start(l, False, False, 0)
            w[chave] = v
        return w

    def _cartao_grafico(self, titulo, graf):
        c = self._cartao()
        topo = Gtk.Box(spacing=16)
        topo.pack_start(self._rot(titulo, "titulo"), False, False, 0)
        for nome, cor, _d in graf.series if len(graf.series) > 1 else []:
            ponto = Gtk.DrawingArea()
            ponto.set_size_request(12, 12)
            ponto.set_valign(Gtk.Align.CENTER)
            ponto.connect("draw", lambda _w, cr, cor=cor: (cr.set_source_rgb(*cor), cr.arc(6, 6, 5, 0, 6.3), cr.fill()))
            topo.pack_start(ponto, False, False, 0)
            topo.pack_start(self._rot(nome, "sub"), False, False, 0)
        c.pack_start(topo, False, False, 0)
        c.pack_start(graf, True, True, 0)
        return c

    def _cartao_fps(self):
        c = self._cartao()
        topo = Gtk.Box(spacing=6)
        topo.get_style_context().add_class("apertado")
        topo.pack_start(self._rot("FPS", "titulo"), True, True, 0)
        pilha = Gtk.Stack()
        pilha.add_named(self.g_quadros, "ms")
        pilha.add_named(self.g_fps, "fps")
        grupo, salvo = None, ler_cfg("xray_fps_grafico", "ms")
        for chave, nome, dica in (("ms", "Frametime", "O tempo de cada quadro, nos últimos 10 segundos"),
                                  ("fps", "2 min", "O FPS dos últimos 2 minutos")):
            b = Gtk.RadioButton.new_with_label_from_widget(grupo, nome)
            grupo = grupo or b
            b.set_mode(False)
            b.set_tooltip_text(dica)
            b.connect("toggled", lambda b, k=chave: b.get_active() and (pilha.set_visible_child_name(k),
                                                                        gravar_cfg("xray_fps_grafico", k)))
            topo.pack_start(b, False, False, 0)
            if chave == salvo:
                GLib.idle_add(b.set_active, True)
        zerar = Gtk.Button(label="Zerar")
        zerar.set_tooltip_text("Recomeça a média e os piores momentos a partir de agora: bom para medir um trecho")
        zerar.connect("clicked", self._zerar_fps)
        topo.pack_start(zerar, False, False, 0)
        c.pack_start(topo, False, False, 0)
        g = Gtk.Grid(column_homogeneous=True, column_spacing=8)
        self.f_num = {}
        for i, (k, nome, dica) in enumerate((
                ("media", "média", "FPS médio desde que o jogo abriu, ou desde o Zerar"),
                ("low1", "1% low", "Em 99% do tempo o FPS ficou acima disto. Perto da média = jogo liso"),
                ("low01", "0,1% low", "As piores travadinhas. Aparece depois de 3.000 quadros"),
                ("ms", "frametime", "Quanto cada quadro levou no último segundo"))):
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            self.f_num[k] = self._rot("—", "medio")
            col.pack_start(self.f_num[k], False, False, 0)
            col.pack_start(self._rot(nome, "sub"), False, False, 0)
            col.set_tooltip_text(dica)
            g.attach(col, i, 0, 1, 1)
        c.pack_start(g, False, False, 0)
        c.pack_start(pilha, True, True, 0)
        return c

    def _zerar_fps(self, *_):
        self.leitor.gravador.nativo.zerar()
        self.fps_t = 0
        self._numeros_fps()

    def _numeros_fps(self):
        """Média e piores momentos, no máximo uma vez por segundo."""
        if time.monotonic() - getattr(self, "fps_t", 0) < .95:
            return
        self.fps_t = time.monotonic()
        grav = self.leitor.gravador
        nativo = grav.nativo
        with nativo.trava:
            conta = dict(nativo.medida)
        r = sessao.fps_resumo(conta if conta or nativo.medindo() else getattr(grav, "hist", {})) if self.leitor.jogo else None
        for k in ("media", "low1", "low01"):
            self.f_num[k].set_text(f"{r[k]:.0f}" if r and r[k] else "—")
        ms = nativo.janela(1) if self.leitor.fps else []
        self.f_num["ms"].set_text(_v(sum(ms) / len(ms), 1) + " ms" if ms else
                                  _v(1000 / self.leitor.fps, 1) + " ms" if self.leitor.fps else "—")

    def _mostrar_fps(self, b):
        """O botão FPS do topo: tira e põe o cartão e o número grande. O relatório continua medindo."""
        if self.mexendo:
            return
        tela = self._tela()
        tela[1] = [(k, b.get_active() if k == "fps" else v) for k, v in tela[1]]
        gravar_cfg("xray_tela", {str(i): [list(x) for x in l] for i, l in enumerate(tela)})
        self._montar_tela()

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

    # ---------------------------------------------------------------- a tela que a pessoa monta
    def _tela(self):
        """[[(cartão, visível)]] das três linhas, com o que ela escolheu; cartão novo entra no fim da linha dele."""
        salva, r = ler_cfg("xray_tela") or {}, []
        for i, padrao in enumerate(LINHAS):
            l = [(k, bool(v)) for k, v in salva.get(str(i), []) if k in padrao]
            r.append(l + [(k, True) for k in padrao if k not in dict(l)])
        return r

    def _montar_tela(self):
        for caixa, linha in zip((self.linha1, self.linha2), self._tela()):
            for w in caixa.get_children():
                caixa.remove(w)
            for k, ver in linha:
                if ver:
                    caixa.pack_start(self.cartoes[k], True, True, 0)
            caixa.show_all()
        for k in ("cpu", "gpu", "mem"):                 # as barrinhas dos núcleos são só do processador
            getattr(self, "c_" + k)["nucleos"].set_visible(True)
        self.mexendo = True
        self.j_ver_fps.set_active(dict(self._tela()[1])["fps"])
        self.mexendo = False
        self._espaco_nav()

    def _escolher_tela(self, *_):
        d = Gtk.Dialog(title="Montar a tela", transient_for=self, modal=True)
        d.set_resizable(False)
        area = d.get_content_area()
        area.set_spacing(6)
        area.set_border_width(20)
        linhas = [list(l) for l in self._tela()]
        corpo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        area.pack_start(self._rot("Ligue os cartões que quiser ver. As setas mudam a ordem na linha.", "sub"), False, False, 4)
        area.pack_start(corpo, False, False, 0)
        avisos = Gtk.CheckButton(label="Mostrar também uma notificação quando algo chegar no limite",
                                 active=ler_cfg("xray_notificar", True))
        area.pack_start(avisos, False, False, 8)

        def montar():
            for w in corpo.get_children():
                corpo.remove(w)
            for i, (titulo, linha) in enumerate(zip(("Medidores", "Gráficos e som", "Embaixo"), linhas)):
                corpo.pack_start(self._rot(titulo.upper(), "titulo"), False, False, 6)
                for j, (k, ver) in enumerate(linha):
                    l = Gtk.Box(spacing=8)
                    l.pack_start(self._rot(NOMES_CARTAO[k], "medio-lista"), True, True, 0)
                    for seta, para in (("go-previous-symbolic", j - 1), ("go-next-symbolic", j + 1)):
                        b = Gtk.Button.new_from_icon_name(seta, Gtk.IconSize.BUTTON)
                        b.set_sensitive(0 <= para < len(linha))
                        b.connect("clicked", lambda _b, l=linha, a=j, p=para: (l.insert(p, l.pop(a)), montar()))
                        l.pack_start(b, False, False, 0)
                    sw = Gtk.Switch(active=ver, valign=Gtk.Align.CENTER)
                    sw.connect("notify::active", lambda sw, _p, l=linha, a=j, k=k: l.__setitem__(a, (k, sw.get_active())))
                    l.pack_start(sw, False, False, 4)
                    corpo.pack_start(l, False, False, 0)
            corpo.show_all()
        montar()
        d.add_button("Voltar ao padrão", Gtk.ResponseType.REJECT)
        d.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        d.add_button("Salvar", Gtk.ResponseType.OK)
        d.show_all()
        r = d.run()
        quer = avisos.get_active()
        d.destroy()
        if r == Gtk.ResponseType.REJECT:
            gravar_cfg("xray_tela", None)
        elif r == Gtk.ResponseType.OK:
            gravar_cfg("xray_tela", {str(i): [list(x) for x in l] for i, l in enumerate(linhas)})
            gravar_cfg("xray_notificar", quer)
        else:
            return
        self._montar_tela()

    # ---------------------------------------------------------------- o mouse vai e volta
    def ir_ou_voltar(self):
        """Do jogo para o XRay, com o mouse no meio dele; do XRay (ou da telinha), de volta para o jogo."""
        t = self.telinha
        if not t.disponivel():
            self.present()
            return
        t.tela.force_update()
        ativa, eu = t.tela.get_active_window(), t._xid_dono()
        aqui = ativa is not None and (ativa.get_xid() == eu or (t.win and ativa.get_xid() == t.win.get_xid()))
        if aqui:
            alvo = self._janela_do_jogo()
            if not alvo:
                self._avisar("Não achei a janela do jogo para voltar.")
                return
            self._ativar(alvo)
            x, y, larg, alt = alvo.get_geometry()
            GLib.timeout_add(120, lambda: (self._mouse(x + larg // 2, y + alt // 2), False)[1])
            return
        self.volta = ativa.get_xid() if ativa else 0
        minha = next((w for w in t.tela.get_windows() if w.get_xid() == eu), None)
        if minha:
            self._ativar(minha)
        g = self.get_window().get_frame_extents()

        def chegar():
            # tirar o foco do jogo é o que solta o mouse que ele prende; só então dá para mover
            self._mouse(g.x + g.width // 2, g.y + g.height // 2)
            self._avisar("O mouse está aqui. Ctrl+Alt+M volta para o jogo.", 6)
            return False
        GLib.timeout_add(150, chegar)
        GLib.timeout_add(450, lambda: (self._mouse_fora(g) and chegar(), False)[1])

    def _janela_do_jogo(self):
        janelas = [w for w in self.telinha.tela.get_windows() if w.get_window_type() == nm.Wnck.WindowType.NORMAL
                   and w.get_xid() != self.telinha._xid_dono() and w != self.telinha.win]
        if self.leitor.jogo:
            # pelo Proton a janela é do processo do jogo, e a classe é steam_app_NÚMERO
            do_jogo = [w for w in janelas if ct.do_jogo(w.get_pid()) or (w.get_class_group_name() or "").startswith("steam_app_")]
            if do_jogo:
                return max(do_jogo, key=lambda w: w.get_geometry()[2] * w.get_geometry()[3])
        return next((w for w in janelas if w.get_xid() == getattr(self, "volta", 0)), None)

    def _ativar(self, w):
        agora = nm.GdkX11.x11_get_server_time(self.get_window())
        if w.is_minimized():
            w.unminimize(agora)
        w.activate(agora)

    @staticmethod
    def _mouse(x, y):
        tela = Gdk.Display.get_default()
        tela.get_default_seat().get_pointer().warp(tela.get_default_screen(), int(x), int(y))
        tela.flush()

    @staticmethod
    def _mouse_fora(g):
        _s, x, y = Gdk.Display.get_default().get_default_seat().get_pointer().get_position()
        return not (g.x <= x < g.x + g.width and g.y <= y < g.y + g.height)

    # ---------------------------------------------------------------- marcar e clipe
    def marcar(self):
        with self.leitor.trava:
            ok = self.leitor.gravador.marcar()
        self._avisar("Marcado: o relatório vai olhar este momento." if ok else "Só dá para marcar com um jogo aberto.")
        if ok:
            self._som_curto()

    @staticmethod
    def _som_curto():
        for f in ("/usr/share/sounds/freedesktop/stereo/message.oga",):
            if os.path.exists(f):
                subprocess.Popen(["paplay", "--volume=32000", f], **xe.NADA)

    def _alternar_clipes(self, b):
        if self.mexendo:
            return
        if not b.get_active():
            gravar_cfg("xray_clipes", False)
            self.clipes.parar()
            self._avisar("Clipes desligados.")
            return
        if xe.clipe_instalado():
            gravar_cfg("xray_clipes", True)
            self._avisar("Clipes ligados: com um jogo aberto, Ctrl+Alt+G salva os últimos 30 segundos.")
            return
        self.mexendo = True
        b.set_active(False)
        self.mexendo = False
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.YES_NO, text="Instalar o gravador de clipes?")
        d.format_secondary_text("O XRay usa o GPU Screen Recorder (software livre, do Flathub), que grava pela placa de vídeo e "
                                "quase não pesa. Se for o primeiro Flatpak deste PC, ele e a base ocupam uns 2,5 GB.")
        r = d.run()
        d.destroy()
        if r != Gtk.ResponseType.YES or "--simular" in sys.argv:
            return
        self._avisar("Instalando o gravador de clipes… pode levar alguns minutos.", 900)

        def instalar():
            subprocess.run([SCRIPT, "--executar", "clipes"], **xe.NADA)
            ok = xe.clipe_instalado()
            GLib.idle_add(lambda: (self._avisar("Pronto: clipes ligados." if ok else "Não deu para instalar o gravador.", 10),
                                   ok and b.set_active(True), False)[-1])
        threading.Thread(target=instalar, daemon=True).start()

    def salvar_clipe(self):
        if not self.clipes.ativo():
            self._avisar("Os clipes estão desligados: ligue no botão Clipes." if not ler_cfg("xray_clipes", False) else
                         "Os clipes gravam só com um jogo aberto.")
            return
        self._avisar("Salvando os últimos 30 segundos…", 20)

        def salvar():
            a = self.clipes.salvar()
            GLib.idle_add(lambda: (self._avisar(f"Clipe salvo em {a.replace(os.path.expanduser('~'), '~')}" if a else
                                                "Não deu para salvar o clipe.", 10), a and self._som_curto(), False)[-1])
        threading.Thread(target=salvar, daemon=True).start()

    def _cuidar_clipes(self, jogo):
        quer = bool(jogo) and ler_cfg("xray_clipes", False) and "--simular" not in sys.argv
        if quer and not self.clipes.ativo():
            if time.time() - getattr(self, "clipe_t", 0) > 30:          # se ele cair, não fica tentando sem parar
                self.clipe_t = time.time()
                self.clipes.ligar(self._saida_do_jogo())
        elif not quer and self.clipes.ativo():
            self.clipes.parar()

    def _saida_do_jogo(self):
        """O nome da saída de vídeo em que o jogo está (HDMI-0...), ou a do monitor principal."""
        d = Gdk.Display.get_default()
        w = self._janela_do_jogo() if self.telinha.disponivel() else None
        x, y, larg, alt = w.get_geometry() if w else (0, 0, 0, 0)
        m = d.get_monitor_at_point(x + larg // 2, y + alt // 2) if w else (d.get_primary_monitor() or d.get_monitor(0))
        g = m.get_geometry()
        for l in subprocess.run(["xrandr", "--query"], capture_output=True, text=True).stdout.splitlines():
            if " connected" in l and f"+{g.x}+{g.y} " in l + " ":
                return l.split()[0]
        return "screen"

    def _mudou_visao(self, _w, ev):
        if ev.type == Gdk.EventType.WINDOW_STATE:
            self.minimizado = bool(ev.new_window_state & Gdk.WindowState.ICONIFIED)
        else:
            self.coberto = ev.state == Gdk.VisibilityState.FULLY_OBSCURED
        self._acertar_ritmo()
        return False

    def _acertar_ritmo(self):
        antes = self.leitor.ritmo
        self.leitor.ritmo = "escondido" if self.minimizado or self.coberto or not self.get_visible() else \
            "vivo" if self.paginas.get_visible_child_name() == "vivo" else "relatorio"
        if self.leitor.ritmo != antes:
            GLib.source_remove(self.id_tique)
            self.id_tique = GLib.timeout_add(int(self.leitor.pausa() * 1000) if self.leitor.ritmo == "vivo" else 1000,
                                             self._tique)
            if self.leitor.ritmo == "vivo":
                self._tique()

    def _tecla(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.fechar()
        elif ev.keyval == Gdk.KEY_F11:
            self._alternar_tela()
        elif ev.state & Gdk.ModifierType.CONTROL_MASK and not ev.state & Gdk.ModifierType.MOD1_MASK \
                and ev.keyval in (Gdk.KEY_b, Gdk.KEY_B):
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
        self.c_es["ping"].set_text("sem resposta" if d.get("ping") is None else f"{d['ping']:.0f} ms"
                                   + (f" · perde {d['perda']:.0f} %" if (d.get("perda") or 0) >= 1 else ""))
        for k in ("rx", "tx", "lido", "gravado"):
            b = d[k]
            self.c_es[k].set_text(f"{_v(b / 2**20, 1)} MB/s" if b >= 2**20 else f"{b / 1024:.0f} KB/s")
        if self.j_ver_fps.get_active():
            self._numeros_fps()
            self.g_quadros.queue_draw()
            self.g_fps.queue_draw()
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
        if "--encerrar" in a:
            if not nova:
                self.win.encerrar_sessao()
            return 0
        if not nova and "--gravar" in a:
            return 0
        if not nova and "--alternar" in a:
            if self.win.get_visible():
                self.win.fechar()
            else:
                self.win.aparecer()
            return 0
        if nova:
            monitor = int(a[a.index("--monitor") + 1]) if "--monitor" in a else None
            self.win = Painel(self, monitor, "--janela" in a, "--sozinho" in a, "--gravar" in a)
            self.win.connect("destroy", lambda *_: setattr(self, "win", None))
        elif not self.win.get_visible() and "--marcar" not in a and "--clipe" not in a:
            self.win.aparecer(foco="--sozinho" not in a)
        if "--navegador" in a:
            self.win.alternar_navegador(True if nova else None)
        elif "--mouse" in a:
            if nova:
                GLib.timeout_add(700, lambda: (self.win and self.win.ir_ou_voltar(), False)[1])
            else:
                self.win.ir_ou_voltar()
        elif "--marcar" in a:
            self.win.marcar()
        elif "--clipe" in a:
            self.win.salvar_clipe()
        elif "--relatorio" in a:
            self.win.mostrar("relatorio")
            if not nova:
                self.win.present()
        elif not nova and "--sozinho" not in a:
            self.win.present()
        return 0


if __name__ == "__main__":
    App().run(sys.argv)
