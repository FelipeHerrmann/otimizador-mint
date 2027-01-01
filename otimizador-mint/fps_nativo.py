#!/usr/bin/env python3
"""Control Center: o FPS e o frametime de um jogo, medidos de fora, sem MangoHud e sem opção de inicialização.

O servidor X avisa quem pedir toda vez que uma janela muda (extensão DAMAGE). Um jogo troca a janela inteira a cada
quadro, então cada aviso é um quadro que foi para a tela. Nada é carregado dentro do jogo. Vale para Vulkan, OpenGL e
Proton, em janela ou tela cheia, no X11 (programas nativos do Wayland, não).

    python3 fps_nativo.py [--pid N]     escreve uma linha a cada 0,2 s: "q" e os frametimes em ms, na ordem em que
                                        saíram ("q 5.56 5.55"). "-" = nenhuma janela de jogo; "p" = jogo escondido
Roda num processo só dele: dentro da janela do XRay, o desenho dos gráficos atrasaria a hora de cada quadro. O XRay
usa a classe Nativo, que liga esse processo e guarda o que ele conta.
"""
import ctypes as C
import ctypes.util
import os
import select
import subprocess
import sys
import threading
import time
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import controle as ct  # noqa: E402

LOTE = 0.2              # segundos entre as linhas
PROCURAR = 2.0          # de quanto em quanto tempo confere qual é a janela do jogo
UL, V, I = C.c_ulong, C.c_void_p, C.c_int
ESTRUTURA, VISIBILIDADE = 1 << 17, 1 << 16


class Atributos(C.Structure):
    _fields_ = [("x", I), ("y", I), ("larg", I), ("alt", I), ("borda", I), ("prof", I), ("visual", V), ("raiz", UL),
                ("classe", I), ("bg", I), ("wg", I), ("bs", I), ("bp", UL), ("bpx", UL), ("su", I), ("cmap", UL),
                ("cmi", I), ("mapa", I), ("aem", C.c_long), ("yem", C.c_long), ("dnpm", C.c_long), ("ovr", I), ("tela", V)]


class Retangulo(C.Structure):
    _fields_ = [("x", C.c_short), ("y", C.c_short), ("larg", C.c_ushort), ("alt", C.c_ushort)]


class AvisoDano(C.Structure):
    _fields_ = [("tipo", I), ("serie", UL), ("mandado", I), ("tela", V), ("janela", UL), ("dano", UL), ("nivel", I),
                ("mais", I), ("hora", UL), ("area", Retangulo), ("geometria", Retangulo)]


class PedidoDono(C.Structure):
    _fields_ = [("cliente", UL), ("mascara", C.c_uint)]


class AvisoVisao(C.Structure):
    _fields_ = [("tipo", I), ("serie", UL), ("mandado", I), ("tela", V), ("janela", UL), ("estado", I)]


class Medidor:
    def __init__(self):
        x = self.x = C.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        dn = self.dn = C.CDLL(ctypes.util.find_library("Xdamage") or "libXdamage.so.1")
        x.XOpenDisplay.restype, x.XOpenDisplay.argtypes = V, [C.c_char_p]
        x.XDefaultRootWindow.restype, x.XDefaultRootWindow.argtypes = UL, [V]
        x.XInternAtom.restype, x.XInternAtom.argtypes = UL, [V, C.c_char_p, I]
        x.XGetWindowProperty.argtypes = [V, UL, UL, C.c_long, C.c_long, I, UL, C.POINTER(UL), C.POINTER(I), C.POINTER(UL),
                                         C.POINTER(UL), C.POINTER(V)]
        x.XGetWindowAttributes.argtypes = [V, UL, C.POINTER(Atributos)]
        x.XSelectInput.argtypes = [V, UL, C.c_long]
        x.XNextEvent.argtypes = [V, V]
        x.XSync.argtypes = [V, I]
        for f in (x.XPending, x.XConnectionNumber, x.XFree):
            f.argtypes = [V]
        dn.XDamageQueryExtension.argtypes = [V, C.POINTER(I), C.POINTER(I)]
        dn.XDamageCreate.restype, dn.XDamageCreate.argtypes = UL, [V, UL, I]
        dn.XDamageDestroy.argtypes = [V, UL]
        try:
            self.xr = C.CDLL(ctypes.util.find_library("XRes") or "libXRes.so.1")
            self.xr.XResQueryClientIds.argtypes = [V, C.c_long, C.POINTER(PedidoDono), C.POINTER(C.c_long), C.POINTER(V)]
            self.xr.XResGetClientPid.argtypes = [V]
            self.xr.XResClientIdsDestroy.argtypes = [C.c_long, V]
        except OSError:
            self.xr = None
        self._erro = C.CFUNCTYPE(I, V, V)(lambda _t, _e: 0)     # a janela pode fechar entre uma chamada e outra
        x.XSetErrorHandler(self._erro)
        self.t = x.XOpenDisplay(None)
        if not self.t:
            raise OSError("sem X11")
        base, erro = I(), I()
        if not dn.XDamageQueryExtension(self.t, base, erro):
            raise OSError("o X não tem a extensão DAMAGE")
        self.dano_ev = base.value
        self.raiz = x.XDefaultRootWindow(self.t)
        self.janela = self.dano = 0
        self.ultimo = None                                      # hora do último quadro
        self.escondida = False
        self.desenhando = False                                 # já vieram dois quadros seguidos?
        self.area = 0                                           # soma dos pedaços do quadro que está chegando

    def _propriedade(self, janela, nome, letra):
        tipo, fmt, n, resta, p = UL(), I(), UL(), UL(), V()
        if self.x.XGetWindowProperty(self.t, janela, self.x.XInternAtom(self.t, nome, 0), 0, 4096, 0, 0, tipo, fmt, n, resta,
                                     p) or not p.value:
            return [] if letra == "L" else b""
        r = list(C.cast(p, C.POINTER(UL))[:n.value]) if letra == "L" else C.string_at(p, n.value)
        self.x.XFree(p)
        return r

    def _dono(self, janela):
        """O processo da janela: o X sabe quem abriu; o _NET_WM_PID é o que o programa diz, e nem todos dizem."""
        if self.xr:
            n, ids = C.c_long(), V()
            if self.xr.XResQueryClientIds(self.t, 1, PedidoDono(janela, 2), n, ids) == 0 and ids.value:
                dono = self.xr.XResGetClientPid(ids) if n.value else 0
                self.xr.XResClientIdsDestroy(n, ids)
                if dono > 0:
                    return dono
        return (self._propriedade(janela, b"_NET_WM_PID", "L") or [0])[0]

    def _achar(self, pid):
        """A maior janela do jogo. Pelo Proton, a classe dela é steam_app_NÚMERO."""
        melhor = (0, 0)
        for w in self._propriedade(self.raiz, b"_NET_CLIENT_LIST", "L"):
            dono = self._dono(w)
            if pid and dono != pid or not pid and not (
                    dono and ct.do_jogo(dono) or self._propriedade(w, b"WM_CLASS", "s").startswith(b"steam_app_")):
                continue
            a = Atributos()
            if self.x.XGetWindowAttributes(self.t, w, a) and a.larg * a.alt > max(melhor[0], 60_000):
                melhor = (a.larg * a.alt, w)
        return melhor[1]

    def _seguir(self, w):
        if w == self.janela:
            return
        if self.dano:
            self.dn.XDamageDestroy(self.t, self.dano)
            self.x.XSelectInput(self.t, self.janela, 0)
        self.janela, self.ultimo, self.escondida, self.desenhando, self.area = w, None, False, False, 0
        self.dano = self.dn.XDamageCreate(self.t, w, 0) if w else 0             # 0 = avisa cada mudança, sem juntar
        if w:
            self.x.XSelectInput(self.t, w, ESTRUTURA | VISIBILIDADE)
        self.x.XSync(self.t, 0)

    def rodar(self, pid=0, saida=sys.stdout):
        ev = (C.c_long * 24)()
        fd, quadros = self.x.XConnectionNumber(self.t), []
        procurar = escrever = 0.0
        while True:
            agora = time.monotonic()
            if agora >= procurar:
                self._seguir(self._achar(pid))
                procurar = agora + PROCURAR
            if agora >= escrever:
                escrever = agora + LOTE
                saida.write(" ".join(["q"] + [f"{q:.3f}" for q in quadros]) if quadros else
                            "-" if not self.janela else "p" if self.escondida else "q")
                saida.write("\n")
                saida.flush()
                quadros.clear()
            if not self.x.XPending(self.t):
                select.select([fd], [], [], max(0.0, min(escrever, procurar) - time.monotonic()))
            hora, chegaram = time.monotonic(), 0
            while self.x.XPending(self.t):
                self.x.XNextEvent(self.t, ev)
                tipo = ev[0] & 0xffffffff
                if tipo == self.dano_ev:
                    d = C.cast(ev, C.POINTER(AvisoDano))[0]
                    if d.dano != self.dano:
                        continue
                    self.area += d.area.larg * d.area.alt
                    if d.mais:
                        continue
                    inteiro = self.area * 20 >= d.geometria.larg * d.geometria.alt     # menos de 5% não é um quadro
                    self.area = 0
                    chegaram += inteiro
                elif tipo == 15:                # VisibilityNotify: toda coberta, o X deixa de avisar
                    self.escondida = C.cast(ev, C.POINTER(AvisoVisao))[0].estado == 2
                    self.ultimo = None if self.escondida else self.ultimo
                elif tipo == 18:                # UnmapNotify: minimizada
                    self.escondida, self.ultimo = True, None
                elif tipo == 19:
                    self.escondida = False
                elif tipo == 17:                # DestroyNotify
                    self.janela = self.dano = 0
                    self.ultimo, procurar = None, 0.0
            if chegaram and self.janela:
                # a janela abre vazia bem antes do primeiro quadro: essa espera não é uma travada
                self.desenhando = self.desenhando or self.ultimo is not None and hora - self.ultimo < .5
                if self.ultimo is not None and self.desenhando:
                    # se este processo demorou a acordar, os quadros que se juntaram dividem o tempo
                    quadros += [(hora - self.ultimo) * 1000 / chegaram] * chegaram
                self.ultimo = hora


def chave(ms):
    """O tempo de um quadro arredondado, para contar quantos foram iguais."""
    return f"{min(ms, 2000):.{2 if ms < 10 else 1}f}"


class Nativo:
    """O medidor visto pelo XRay: ligar(True) com um jogo aberto, ligar(False) quando ele fecha."""

    def __init__(self):
        self.proc, self.tentar = None, 0.0
        self.trava = threading.Lock()
        self.estado, self.ultimo = None, 0.0        # None = não mede; "-", "p" ou "q", como o processo escreve
        self.fila, self.recentes, self.medida = [], deque(maxlen=20000), {}

    def ligar(self, quer):
        if quer and (self.proc is None or self.proc.poll() is not None) and time.monotonic() >= self.tentar:
            self.tentar = time.monotonic() + 30     # se ele cair, não fica reabrindo sem parar
            self.zerar()
            try:
                self.proc = subprocess.Popen([sys.executable, os.path.abspath(__file__)], stdin=subprocess.DEVNULL,
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            except OSError:
                self.proc = None
                return
            threading.Thread(target=self._ouvir, args=(self.proc,), daemon=True).start()
        elif not quer and self.proc:
            self.proc.terminate()
            self.proc, self.tentar, self.estado = None, 0.0, None
            with self.trava:
                self.fila.clear()
                self.recentes.clear()

    def _ouvir(self, proc):
        for linha in proc.stdout:
            partes = linha.split()
            if proc is not self.proc or not partes:
                continue
            ms = [float(x) for x in partes[1:]]
            with self.trava:
                self.estado = partes[0]
                if ms:
                    self.ultimo = time.monotonic()
                    self.fila += ms
                    self.recentes.extend(ms)
                    for x in ms:
                        k = chave(x)
                        self.medida[k] = self.medida.get(k, 0) + 1
                del self.fila[:-20000]
        proc.wait()
        if proc is self.proc:
            self.estado = None

    def zerar(self):
        with self.trava:
            self.medida = {}

    def novos(self):
        """Os frametimes (ms) que chegaram desde a última chamada."""
        with self.trava:
            r, self.fila = self.fila, []
        return r

    def medindo(self):
        """Ele está dando conta? Escondido ou parado há pouco também vale: o jogo só não está desenhando."""
        return self.estado == "p" or self.estado == "q" and time.monotonic() - self.ultimo < 15

    def janela(self, segundos):
        """Os últimos frametimes que somam esse tempo, do mais antigo para o mais novo."""
        r, soma = [], 0.0
        with self.trava:
            for ms in reversed(self.recentes):
                r.append(ms)
                soma += ms
                if soma >= segundos * 1000:
                    break
        return r[::-1]

    def fps(self):
        """O FPS do último meio segundo, ou None."""
        if self.estado != "q" or time.monotonic() - self.ultimo > 2:
            return None
        ms = self.janela(.5)
        return len(ms) * 1000 / sum(ms) if ms and sum(ms) else None


if __name__ == "__main__":
    a = sys.argv[1:]
    try:
        Medidor().rodar(int(a[a.index("--pid") + 1]) if "--pid" in a else 0)
    except (KeyboardInterrupt, BrokenPipeError):
        pass
    except OSError as e:
        sys.exit(str(e))
