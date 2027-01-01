"""O medidor de FPS do XRay (fps_nativo.py) com uma janela de jogo falsa de ritmo conhecido, numa tela escondida.

uso: python3 testes/fps.py      Precisa do Xephyr. Uns 15 segundos.
"""
import ctypes as C
import os
import shutil
import subprocess
import sys
import tempfile
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
TELA = ":18"
JOGO = '''
import ctypes as C, sys, time
x = C.CDLL("libX11.so.6"); x.XOpenDisplay.restype = C.c_void_p
x.XDefaultRootWindow.restype = x.XCreateSimpleWindow.restype = x.XInternAtom.restype = C.c_ulong
x.XCreateGC.restype = C.c_void_p
d = C.c_void_p(x.XOpenDisplay(None)); raiz = C.c_ulong(x.XDefaultRootWindow(d))
def janela(l, a):
    w = C.c_ulong(x.XCreateSimpleWindow(d, raiz, 0, 0, l, a, 0, 0, 0)); x.XMapWindow(d, w); return w
w = janela(800, 600); gc = C.c_void_p(x.XCreateGC(d, w, 0, None))
# sem gerenciador de janelas na tela de teste, a lista de janelas é posta à mão
lista = (C.c_ulong * 1)(w.value)
x.XChangeProperty(d, raiz, C.c_ulong(x.XInternAtom(d, b"_NET_CLIENT_LIST", 0)), C.c_ulong(33), 32, 0, lista, 1)
x.XSync(d, 0); time.sleep(3)
prox = time.monotonic()
for i in range(500):                              # 5 s a 100 quadros por segundo, com três travadinhas de 80 ms
    prox += .08 if i in (150, 250, 350) else .01
    time.sleep(max(0, prox - time.monotonic()))
    x.XFillRectangle(d, w, gc, 0, 0, 800, 600)    # o quadro
    x.XFillRectangle(d, w, gc, 5, 5, 20, 20)      # um detalhe pequeno, que não é quadro
    x.XSync(d, 0)
por_cima = janela(1000, 800); x.XSync(d, 0)       # outra janela cobre o jogo inteiro
time.sleep(1.5)
'''
erros = 0


def confere(nome, ok, extra=""):
    global erros
    erros += not ok
    print("ok   " if ok else "FALHOU", nome, extra)


p = subprocess.Popen([sys.executable, os.path.join(AQUI, "tela.py"), TELA])
pasta = tempfile.mkdtemp()
try:
    for _ in range(50):
        if os.path.exists(f"/tmp/.X11-unix/X{TELA[1:]}"):
            break
        time.sleep(.1)
    time.sleep(1)
    os.environ["DISPLAY"] = TELA
    sys.path.insert(0, os.path.join(os.path.dirname(AQUI), "otimizador-mint"))
    import fps_nativo
    import sessao
    exe = os.path.join(pasta, "steamapps", "common", "Jogo Falso", "jogo")
    os.makedirs(os.path.dirname(exe))
    shutil.copy(os.path.realpath(sys.executable), exe)
    jogo = subprocess.Popen([exe, "-c", JOGO])
    time.sleep(.5)
    n = fps_nativo.Nativo()
    n.ligar(True)
    todos, estados, meio = [], set(), None
    while jogo.poll() is None:
        time.sleep(.1)
        estados.add(n.estado)
        todos += n.novos()
        meio = n.fps() or meio
    r = sessao.fps_resumo(n.medida) or {}
    confere("conta cada quadro uma vez, e só os inteiros", 497 <= len(todos) <= 500, f"{len(todos)} de 499")
    confere("média", abs(r.get("media", 0) - 95.9) < 1.5, f"{r.get('media', 0):.1f} de 95,9 FPS")
    confere("acha as três travadinhas", r.get("travadas") == 3, f"{sorted(round(x) for x in todos)[-4:]} ms")
    confere("FPS na hora", meio is not None and abs(meio - 100) < 5, f"{meio or 0:.1f}")
    confere("jogo coberto não vira travada", "p" in estados and max(todos) < 200, str(estados))
    n.zerar()
    confere("zerar recomeça a conta", n.medida == {})
    proc = n.proc
    n.ligar(False)
    proc.wait(3)
    confere("desliga com o jogo", n.proc is None and n.fps() is None)
finally:
    p.terminate()
    shutil.rmtree(pasta, ignore_errors=True)
print("tudo certo" if not erros else f"{erros} falha(s)")
sys.exit(bool(erros))
