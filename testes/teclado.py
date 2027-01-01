"""O desenho do teclado e do mouse com teclas e cliques de verdade, numa tela escondida (nunca na sua).

uso: python3 testes/teclado.py [pasta para as imagens]      Precisa do Xephyr e do setxkbmap. Uns 20 segundos.
"""
import ctypes as C
import os
import subprocess
import sys
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
TELA = ":17"
if os.environ.get("DISPLAY") != TELA:           # abre a tela de teste e roda de novo dentro dela
    p = subprocess.Popen([sys.executable, os.path.join(AQUI, "tela.py"), TELA])
    try:
        for _ in range(50):
            if os.path.exists(f"/tmp/.X11-unix/X{TELA[1:]}"):
                break
            time.sleep(.1)
        time.sleep(1)
        amb = {**os.environ, "DISPLAY": TELA, "GDK_BACKEND": "x11", "GTK_THEME": "Mint-Y-Dark", "NO_AT_BRIDGE": "1"}
        sys.exit(subprocess.run([sys.executable, os.path.abspath(__file__), *sys.argv[1:]], env=amb, timeout=60).returncode)
    finally:
        p.terminate()

sys.path.insert(0, os.path.join(AQUI, "..", "otimizador-mint"))
subprocess.run(["setxkbmap", "-layout", "br"], check=True)
import cairo  # noqa: E402
import teclado_mouse as tm  # noqa: E402
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

X, T = C.CDLL("libX11.so.6"), C.CDLL("libXtst.so.6")
X.XOpenDisplay.restype = C.c_void_p
D = C.c_void_p(X.XOpenDisplay(TELA.encode()))
erros = []


def espera(s=.12):
    fim = time.time() + s
    while time.time() < fim:
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(.005)


def tecla(c, baixa):
    T.XTestFakeKeyEvent(D, c, baixa, C.c_ulong(0)); X.XSync(D, 0); espera()


def botao(b, baixo):
    T.XTestFakeButtonEvent(D, b, baixo, C.c_ulong(0)); X.XSync(D, 0); espera()


def confere(nome, ok, detalhe=""):
    print("ok   " if ok else "ERRO ", nome, "" if ok else detalhe)
    if not ok:
        erros.append(nome)


def imagem(nome):
    if len(sys.argv) > 1:
        a = j.get_allocation()
        s = cairo.ImageSurface(cairo.FORMAT_RGB24, a.width, a.height)
        j.draw(cairo.Context(s))
        s.write_to_png(os.path.join(sys.argv[1], nome + ".png"))


# ---- a geometria: nenhuma tecla por cima da outra, nenhuma repetida
for f in ("completo", "tkl", "notebook", "notebooknum"):
    for forma in ("abnt2", "iso", "ansi"):
        ts = tm.teclas(f, forma)
        ruim = []
        for i, (c, x, y, w, h) in enumerate(ts):
            for c2, x2, y2, w2, h2 in ts[i + 1:]:
                if x < x2 + w2 - .01 and x2 < x + w - .01 and y < y2 + h2 - .01 and y2 < y + h - .01 \
                        and {c, c2} not in ({36, 51}, {36, 48}):          # o recorte do Enter em L
                    ruim.append((c, c2))
        cods = [c for c, *_r in ts if c]
        confere(f"{f}/{forma}: {len(ts)} teclas", not ruim and len(cods) == len(set(cods)), ruim)

# ---- na janela
gravado, cliques = [], []
j = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
j.set_default_size(860, 420)
cx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=12)
campo = Gtk.Entry()
b = Gtk.Button(label="Outro botão")
b.connect("clicked", lambda *_: cliques.append(1))
q = tm.QuadroEntrada(j, [{"nome": "Teclado do notebook", "papeis": {"teclado"}}, {"nome": "Mouse X", "papeis": {"mouse"}}],
                     "auto", gravado.append)          # "auto": o que a 1.63 podia ter guardado
cx.add(campo); cx.add(b); cx.add(q)
j.add(cx)
j.show_all()
espera(.6)
X.XSetInputFocus(D, C.c_ulong(j.get_window().get_xid() if hasattr(j.get_window(), "get_xid") else 0), 1, 0) \
    if hasattr(j.get_window(), "get_xid") else j.present()
j.move(0, 0)
espera(.4)
d = q.des
confere("começa no 100%, mesmo no notebook", d.formato == "completo" and q.combo.get_active_id() == "completo" and not gravado)
confere("layout br vira ABNT2", any(c == 97 for c, *_r in d.teclas) and d.rotulos[47][0] == "Ç", d.rotulos[47])
confere("acentos nas teclas mortas", d.rotulos[34] == ("´", "`") and d.rotulos[48] == ("~", "^"),
        (d.rotulos[34], d.rotulos[48]))

campo.grab_focus()
tecla(38, 1); tecla(38, 0)
confere("num campo de texto o desenho não olha", campo.get_text() == "a" and not d.vistas, (campo.get_text(), d.vistas))

b.grab_focus()
tecla(37, 1); tecla(54, 1)
confere("duas juntas acendem", set(d.apertadas) == {37, 54} and q.r_agora.get_text() == "Ctrl esq. + C",
        q.r_agora.get_text())
imagem("teclas")
tecla(54, 0); tecla(37, 0)
confere("soltar apaga e deixa a marca", not d.apertadas and {37, 54} <= d.vistas)
tecla(38, 1); espera(.9); tecla(38, 0)
confere("segurar conta uma vez", q.ultimas.count("A") == 1, q.ultimas)

tecla(65, 1); tecla(65, 0)
confere("fora do teste o Espaço vale para a página", len(cliques) == 1, cliques)
q.b_testar.set_active(True)
espera()
for c in (65, 36, 23, 116):
    tecla(c, 1); tecla(c, 0)
confere("no teste nada mexe na página", len(cliques) == 1 and q.b_testar.get_active() and j.get_focus() is d
        and {65, 36, 23, 116} <= d.vistas, (cliques, q.b_testar.get_active(), d.vistas))
b.grab_focus(); espera()
confere("ir para outra parte encerra o teste", not q.b_testar.get_active())

ox, oy = d.translate_coordinates(j, 0, 0)
_r, jx, jy = j.get_window().get_origin()
a = d.get_allocation()
T.XTestFakeMotionEvent(D, -1, int(jx + ox + a.width / 2), int(jy + oy + a.height / 2), C.c_ulong(0)); X.XSync(D, 0); espera()
for bt in (1, 2, 3, 8, 9):
    botao(bt, 1)
    certo = d.botoes == {bt}
    if bt == 1:
        imagem("mouse")
    botao(bt, 0)
    confere(tm.BOTOES[bt], certo and not d.botoes and bt in d.botoes_vistos, d.botoes)
for bt, lado in ((4, "cima"), (5, "baixo")):
    botao(bt, 1); botao(bt, 0)
    confere(f"rolar para {lado}", d.rolando == lado, d.rolando)
imagem("rolagem")
espera(.5)
confere("a seta da rolagem some", d.rolando is None)

tecla(38, 1)
j.emit("focus-out-event", Gdk.Event.new(Gdk.EventType.FOCUS_CHANGE))
confere("perder o foco apaga tudo", not d.apertadas)
tecla(38, 0)
q.limpar()
confere("limpar", not d.vistas and not d.botoes_vistos and q.r_ultimas.get_text() == "Últimas: nenhuma")

for f, _n in tm.FORMATOS:
    q.combo.set_active_id(f); espera()
    confere(f"formato {f} cabe no cartão", d._unidade(a.width) * (d.larg + tm.LARGURA_MOUSE) <= a.width and d.formato == f)
    d.touchpad = f.startswith("notebook"); d.queue_draw(); espera()
    imagem(f)
confere("a escolha do formato é guardada", gravado[-1] == "notebooknum", gravado)

for lay, forma, prova in (("us", "ansi", (47, ";")), ("pt", "iso", (47, "Ç")), ("de", "iso", (29, "Z"))):
    subprocess.run(["setxkbmap", "-layout", lay], check=True); espera(.4)
    confere(f"trocar para {lay} redesenha como {forma}", tm.forma_do_layout(d.mapa) == forma
            and d.rotulos[prova[0]][0] == prova[1] and any(c == 94 for c, *_r in d.teclas) == (forma == "iso"),
            (tm.forma_do_layout(d.mapa), d.rotulos[prova[0]]))

q.destroy()
tecla(38, 1); tecla(38, 0)
confere("fechado o cartão, não escuta mais", not d.vistas)
print("\n" + (f"{len(erros)} erro(s)" if erros else "tudo certo"))
sys.exit(bool(erros))
