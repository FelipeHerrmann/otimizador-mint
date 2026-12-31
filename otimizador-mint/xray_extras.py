"""Control Center: as partes do XRay que não são medidores: som por programa, ping, alertas, clipes e a imagem do resumo."""
import json
import os
import re
import signal
import subprocess
import threading
import time
from collections import deque

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import controle as ct  # noqa: E402
import sessao  # noqa: E402
import tema  # noqa: E402

CASA = os.path.expanduser("~")
NADA = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}


def _sh(*cmd, tempo=6):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=tempo, env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ================================================================ som
def programas_com_som():
    """[{nome, ids, volume (%), mudo}] de tudo que está tocando, um por programa."""
    try:
        lista = json.loads(_sh("pactl", "-f", "json", "list", "sink-inputs") or "[]")
    except ValueError:
        return []
    r = {}
    for x in lista:
        p = x.get("properties", {})
        exe = p.get("application.process.binary") or ""
        nome = p.get("application.name") or exe or p.get("media.name") or "Som"
        pid = int(p.get("application.process.id") or 0)
        if pid and ct.do_jogo(pid):
            nome = ct.jogo_aberto() or nome
        else:
            nome = sessao.NOMES_PROG.get(exe) or sessao.NOMES_PROG.get(nome) or \
                {"WEBRTC VoiceEngine": "Discord", "Chromium": sessao.NOMES_PROG.get(exe, "Chromium")}.get(nome, nome)
        vols = [int(str(v.get("value_percent", "0")).strip("% ") or 0) for v in x.get("volume", {}).values()]
        g = r.setdefault(nome, {"nome": nome, "ids": [], "volume": max(vols, default=100), "mudo": x.get("mute", False)})
        g["ids"].append(x["index"])
    return sorted(r.values(), key=lambda g: g["nome"].lower())


def microfone_mudo():
    """True/False, ou None se não há microfone."""
    if not _sh("pactl", "get-default-source").strip().replace("@DEFAULT_SOURCE@", ""):
        return None
    s = _sh("pactl", "get-source-mute", "@DEFAULT_SOURCE@")
    return None if "Mute:" not in s else "yes" in s


class CartaoSom(Gtk.Box):
    """Volume de cada programa e o mudo do microfone. Só relê quando o servidor de som avisa que algo mudou."""

    def __init__(self, rot):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.rot, self.linhas, self.mexeu, self.proc, self.agendado = rot, {}, 0, None, False
        self.get_style_context().add_class("cartao")
        topo = Gtk.Box(spacing=10)
        topo.pack_start(rot("SOM", "titulo"), False, False, 0)
        self.b_mic = Gtk.ToggleButton(label="Microfone ligado")
        self.b_mic.connect("toggled", self._mic)
        topo.pack_end(self.b_mic, False, False, 0)
        self.pack_start(topo, False, False, 0)
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        rol.add(self.caixa)
        rol.set_min_content_height(110)
        self.pack_start(rol, True, True, 0)
        self.nada = rot("Nada tocando agora", "sub")
        self.caixa.pack_start(self.nada, False, False, 8)
        self.connect("map", lambda *_: self._ouvir(True))
        self.connect("unmap", lambda *_: self._ouvir(False))
        self.mexendo = False

    def _ouvir(self, ligar):
        if not ligar:
            if self.proc:
                self.proc.terminate()
                self.proc = None
            return
        self._reler()
        if self.proc:
            return
        try:
            self.proc = subprocess.Popen(["pactl", "subscribe"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                         env={**os.environ, "LC_ALL": "C"})
        except OSError:
            return

        def ler(p):
            for l in p.stdout:
                if "sink-input" in l or " source " in l:
                    GLib.idle_add(self._agendar)
            p.wait()
        threading.Thread(target=ler, args=(self.proc,), daemon=True).start()

    def _agendar(self):
        if not self.agendado:
            self.agendado = True
            GLib.timeout_add(250, self._reler)
        return False

    def _reler(self):
        self.agendado = False

        def ler():
            p, m = programas_com_som(), microfone_mudo()
            GLib.idle_add(self._mostrar, p, m)
        threading.Thread(target=ler, daemon=True).start()
        return False

    def _mostrar(self, progs, mic):
        self.mexendo = True
        self.b_mic.set_visible(mic is not None)
        self.b_mic.set_active(bool(mic))
        self.b_mic.set_label("Microfone mudo" if mic else "Microfone ligado")
        nomes = [p["nome"] for p in progs]
        if nomes != list(self.linhas):
            for w in self.caixa.get_children():
                if w is not self.nada:
                    self.caixa.remove(w)
            self.linhas = {}
            for p in progs:
                l = Gtk.Box(spacing=8)
                n = self.rot(p["nome"], "sub")
                n.set_ellipsize(3)
                n.set_width_chars(11)
                n.set_max_width_chars(11)
                l.pack_start(n, False, False, 0)
                e = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 2)
                e.set_draw_value(False)
                e.connect("value-changed", self._volume, p["nome"])
                l.pack_start(e, True, True, 0)
                v = self.rot("", "sub", 1)
                v.set_width_chars(5)
                l.pack_start(v, False, False, 0)
                b = Gtk.ToggleButton(label="Mudo")
                b.connect("toggled", self._mudo, p["nome"])
                l.pack_start(b, False, False, 0)
                self.caixa.pack_start(l, False, False, 0)
                l.show_all()
                self.linhas[p["nome"]] = [e, v, b, p]
        for p in progs:
            e, v, b, _ = self.linhas[p["nome"]]
            self.linhas[p["nome"]][3] = p
            if time.time() - self.mexeu > 1:              # não briga com quem está arrastando
                e.set_value(min(100, p["volume"]))
                v.set_text(f"{p['volume']} %")
            b.set_active(p["mudo"])
        self.nada.set_visible(not progs)
        self.mexendo = False
        return False

    def _volume(self, escala, nome):
        if self.mexendo:
            return
        self.mexeu = time.time()
        pct = round(escala.get_value())
        self.linhas[nome][1].set_text(f"{pct} %")
        fila = getattr(self, "fila", None) or {}
        self.fila = {**fila, nome: pct}
        if not getattr(self, "enviando", False):
            self.enviando = True
            GLib.timeout_add(60, self._enviar)            # arrastar manda dezenas de valores: vai só o último

    def _enviar(self):
        fila, self.fila, self.enviando = self.fila, {}, False
        for nome, pct in fila.items():
            for i in self.linhas.get(nome, [None] * 3 + [{"ids": []}])[3]["ids"]:
                subprocess.Popen(["pactl", "set-sink-input-volume", str(i), f"{pct}%"], **NADA)
        return False

    def _mudo(self, b, nome):
        if not self.mexendo:
            for i in self.linhas[nome][3]["ids"]:
                subprocess.Popen(["pactl", "set-sink-input-mute", str(i), "1" if b.get_active() else "0"], **NADA)

    def _mic(self, b):
        if not self.mexendo:
            subprocess.Popen(["pactl", "set-source-mute", "@DEFAULT_SOURCE@", "1" if b.get_active() else "0"], **NADA)
            b.set_label("Microfone mudo" if b.get_active() else "Microfone ligado")


# ================================================================ ping
class Ping:
    """Latência e perda até a internet (1.1.1.1), a cada 2 segundos. `agora` em ms (None = sem resposta), `perda` em %."""

    def __init__(self):
        self.proc, self.agora, self.perda, self.ultimas = None, None, None, deque(maxlen=30)

    def ligar(self, sim):
        if sim and not (self.proc and self.proc.poll() is None):
            try:
                self.proc = subprocess.Popen(["ping", "-n", "-O", "-i", "2", "-W", "2", "1.1.1.1"], stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, text=True, env={**os.environ, "LC_ALL": "C"})
            except OSError:
                return
            threading.Thread(target=self._ler, args=(self.proc,), daemon=True).start()
        elif not sim and self.proc:
            self.proc.terminate()
            self.proc, self.agora = None, None

    def _ler(self, p):
        for l in p.stdout:
            m = re.search(r"time=([\d.]+)", l)
            if m or "no answer" in l or "Unreachable" in l:
                self.agora = float(m.group(1)) if m else None
                self.ultimas.append(bool(m))
                self.perda = 100 * self.ultimas.count(False) / len(self.ultimas)
        p.wait()


# ================================================================ alertas
class Alertas:
    """Avisa quando algo fica no limite por 10 segundos. Cada aviso só se repete depois de 5 minutos."""

    def __init__(self):
        self.desde, self.avisado = {}, {}

    def ver(self, d):
        """[(chave, título, o que fazer)] do que está no limite agora."""
        g, r, agora = d.get("gpu") or {}, [], time.time()
        casos = (
            ("cpu_t", d.get("cpu_t") and d["cpu_t"] >= d.get("cpu_lim", 95) - 5,
             f"Processador a {d.get('cpu_t') or 0:.0f} °C", "perto do ponto em que ele freia: suba a ventoinha 1"),
            ("gpu_t", g.get("temp") and g.get("lim") and g["temp"] >= g["lim"] - 4,
             f"Placa de vídeo a {g.get('temp') or 0:.0f} °C", "perto do limite: suba a ventoinha dela ou baixe a energia"),
            ("vram", g.get("vram_total") and g["vram"] >= g["vram_total"] * 0.96,
             "Memória de vídeo cheia", "o jogo pode engasgar: baixe a qualidade das texturas"),
            ("ram", d.get("mem_pct", 0) >= 93, "RAM quase cheia", "feche o que não estiver usando, começando pelo navegador"),
            ("rede", (d.get("perda") or 0) >= 10, f"Internet perdendo {d.get('perda') or 0:.0f} % dos pacotes",
             "em jogo online isso vira atraso"))
        for chave, ruim, titulo, texto in casos:
            if not ruim:
                self.desde.pop(chave, None)
            elif agora - self.desde.setdefault(chave, agora) >= 10:
                r.append((chave, titulo, texto))
        return r

    def notificar(self, lista):
        for chave, titulo, texto in lista:
            if time.time() - self.avisado.get(chave, 0) > 300:
                self.avisado[chave] = time.time()
                subprocess.Popen(["notify-send", "-a", "XRay", "-i", "dialog-warning", titulo, texto[0].upper() + texto[1:]], **NADA)


# ================================================================ clipes
GRAVADOR = "com.dec05eba.gpu_screen_recorder"
SEGUNDOS = 30


def clipe_instalado():
    return subprocess.run(["flatpak", "info", GRAVADOR], **NADA).returncode == 0 if _tem("flatpak") else False


def _tem(p):
    import shutil
    return shutil.which(p) is not None


class Clipes:
    """Guarda na memória os últimos 30 segundos do monitor do jogo e grava num arquivo quando a pessoa pede."""

    def __init__(self):
        self.proc, self.pasta = None, os.path.join(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS) or
                                                   os.path.join(CASA, "Videos"), "XRay")

    def ativo(self):
        return self.proc is not None and self.proc.poll() is None

    def ligar(self, monitor):
        if self.ativo():
            return True
        os.makedirs(self.pasta, exist_ok=True)
        try:
            self.proc = subprocess.Popen(["flatpak", "run", "--command=gpu-screen-recorder", GRAVADOR, "-w", monitor, "-f", "60",
                                          "-r", str(SEGUNDOS), "-c", "mp4", "-a", "default_output", "-o", self.pasta],
                                         start_new_session=True, **NADA)
        except OSError:
            self.proc = None
        return self.proc is not None

    def _gravador(self):
        """O pid do gravador de verdade, que roda dentro do flatpak."""
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    arg = open(f"/proc/{d}/cmdline", "rb").read().split(b"\0")
                except OSError:
                    continue
                if os.path.basename(arg[0]) == b"gpu-screen-recorder" and self.pasta.encode() in arg:
                    return int(d)
        return 0

    def salvar(self):
        """Manda gravar os últimos segundos. Devolve o arquivo novo, ou None. Demora: chamar numa thread."""
        pid = self._gravador()
        if not pid:
            return None
        antes = set(os.listdir(self.pasta))
        os.kill(pid, signal.SIGUSR1)
        for _ in range(40):
            time.sleep(0.25)
            novos = [a for a in set(os.listdir(self.pasta)) - antes if a.endswith(".mp4")]
            if novos and os.path.getsize(os.path.join(self.pasta, novos[0])) > 0:
                return os.path.join(self.pasta, novos[0])
        return None

    def parar(self):
        pid = self._gravador() if self.ativo() else 0
        if pid:
            os.kill(pid, signal.SIGTERM)
        self.proc = None


# ================================================================ a imagem do resumo
def imagem(r, arquivo):
    """Desenha o resumo da sessão num PNG de 1200 x 675, bom para mandar no Discord."""
    import cairo
    import xray_relatorio as xr
    L, A = 1200, 675
    sf = cairo.ImageSurface(cairo.FORMAT_RGB24, L, A)
    cr = cairo.Context(sf)
    dest = tema.rgb()
    cr.set_source_rgb(0.055, 0.059, 0.067)
    cr.paint()

    def texto(x, y, t, tam, cor=(1, 1, 1), forte=True, larg=None, direita=False):
        cr.select_font_face("Noto Sans", 0, 1 if forte else 0)
        cr.set_font_size(tam)
        while larg and cr.text_extents(t).width > larg and len(t) > 4:
            t = t[:-2].rstrip("…") + "…"
        cr.set_source_rgb(*cor)
        cr.move_to(x - (cr.text_extents(t).x_advance if direita else 0), y)
        cr.show_text(t)

    def caixa(x, y, w, h):
        cr.new_path()
        for cx, cy, a in ((x + w - 14, y + 14, -90), (x + w - 14, y + h - 14, 0), (x + 14, y + h - 14, 90), (x + 14, y + 14, 180)):
            cr.arc(cx, cy, 14, a * 3.14159 / 180, (a + 90) * 3.14159 / 180)
        cr.close_path()
        cr.set_source_rgb(0.09, 0.094, 0.106)
        cr.fill()
    cinza = (0.56, 0.58, 0.62)
    cr.set_source_rgb(*dest)
    cr.rectangle(0, 0, 10, A)
    cr.fill()
    texto(56, 92, r["jogo"], 50, larg=860)
    texto(56, 132, f"{time.strftime('%d/%m/%Y', time.localtime(r['inicio']))} · {xr.tempo(r['segundos'])} de jogo", 22, cinza, False)
    texto(L - 56, 86, "XRay", 34, dest, direita=True)
    texto(L - 56, 116, "Control Center", 17, cinza, False, direita=True)
    t, f, blocos = r["tabela"], r["fps"], []
    if f:
        blocos += [("FPS MÉDIO", f"{f['media']:.0f}"), ("PIORES 1 %", f"{f['low1']:.0f}")]
    if "gpu_t" in t:
        blocos.append(("PLACA DE VÍDEO", f"{t['gpu_t']['media']:.0f} °C"))
    if "cpu_t" in t:
        blocos.append(("PROCESSADOR", f"{t['cpu_t']['media']:.0f} °C"))
    if "ram" in t and len(blocos) < 4:
        blocos.append(("PICO DE RAM", f"{t['ram']['max'] / 2**30:.1f} GB".replace(".", ",")))
    w = (L - 112 - 20 * (len(blocos) - 1)) / max(len(blocos), 1)
    for i, (nome, valor) in enumerate(blocos):
        x = 56 + i * (w + 20)
        caixa(x, 170, w, 150)
        texto(x + 26, 212, nome, 17, cinza)
        texto(x + 26, 286, valor, 54, dest if i == 0 and f else (1, 1, 1))
    # a linha do FPS (ou da placa de vídeo) da sessão inteira
    s = sessao.carregar(r["arq"])
    chave, nome = ("fps", "FPS") if f else ("gpu", "Uso da placa de vídeo")
    caixa(56, 344, L - 112, 230)
    texto(82, 382, f"{nome} durante a sessão", 17, cinza)
    pts = [(a, b) for a, b in zip(s["col"]["t"], s["col"][chave]) if b is not None]
    if len(pts) > 2:
        fim, n = max(pts[-1][0], 1), 260
        soma = {}
        for a, b in pts:
            soma.setdefault(int(a / fim * (n - 1)), []).append(b)
        topo = max(sum(v) / len(v) for v in soma.values()) * 1.1 or 1
        for i, k in enumerate(sorted(soma)):
            x, y = 82 + (L - 164) * k / (n - 1), 552 - 145 * (sum(soma[k]) / len(soma[k])) / topo
            cr.line_to(x, y) if i else cr.move_to(x, y)
        cr.set_source_rgb(*dest)
        cr.set_line_width(3)
        cr.stroke()
    m = r["meta"]
    # o sistema reserva um pouco: 15 GB visíveis são um PC de 16
    ram = next((x for x in (4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128) if x * 2**30 >= m["mem_total"]), None) if m.get("mem_total") else None
    texto(56, 628, " · ".join(x for x in (m.get("gpu"), f"{ram} GB de RAM" if ram else None,
                                          m.get("driver"), "Linux") if x), 19, cinza, False)
    os.makedirs(os.path.dirname(arquivo), exist_ok=True)
    sf.write_to_png(arquivo)
    return arquivo


def copiar_imagem(arquivo):
    from gi.repository import GdkPixbuf
    Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_image(GdkPixbuf.Pixbuf.new_from_file(arquivo))
