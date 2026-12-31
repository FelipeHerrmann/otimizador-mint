"""Uma tela X de teste que não aparece no monitor: um Xephyr dentro de uma janela fora da área visível."""
import ctypes as C
import subprocess
import sys

X = C.CDLL("libX11.so.6")
X.XOpenDisplay.restype = C.c_void_p
X.XDefaultRootWindow.restype = X.XCreateSimpleWindow.restype = C.c_ulong
d = C.c_void_p(X.XOpenDisplay(None))


class Atributos(C.Structure):
    _fields_ = [("a", C.c_ulong * 4), ("b", C.c_int * 3), ("c", C.c_ulong * 2), ("d", C.c_int), ("e", C.c_long * 2),
                ("override", C.c_int), ("f", C.c_ulong * 2)]


j = X.XCreateSimpleWindow(d, C.c_ulong(X.XDefaultRootWindow(d)), 9000, 9000, 1920, 1080, 0, 0, 0)
a = Atributos()
a.override = 1                                  # o gerenciador de janelas não a puxa para a tela
X.XChangeWindowAttributes(d, C.c_ulong(j), C.c_ulong(1 << 9), C.byref(a))
X.XMapWindow(d, C.c_ulong(j))
X.XSync(d, 0)
p = subprocess.Popen(["Xephyr", sys.argv[1], "-parent", str(j), "-screen", "1920x1080", "-ac", "-noreset", "-nolisten", "tcp"],
                     stderr=subprocess.DEVNULL)
import signal  # noqa: E402
signal.signal(signal.SIGTERM, lambda *_: (p.terminate(), sys.exit(0)))
p.wait()
