#!/bin/bash
# Ctrl+Alt+K (fechar o jogo travado) com jogos de mentira, numa caixa sem acesso aos seus programas.
# uso: testes/fechar_jogo.sh      (uns 25 s)   Precisa do bwrap e do Xephyr.
set -u
AQUI=$(dirname "$(readlink -f "$0")"); T=$(mktemp -d); TELA=:19
trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$T"' EXIT
python3 "$AQUI/tela.py" $TELA & sleep 2.5
bwrap --ro-bind / / --dev /dev --proc /proc --unshare-pid --unshare-ipc --die-with-parent --tmpfs /run --tmpfs /tmp \
    --dir /run/user/1000 --ro-bind /tmp/.X11-unix /tmp/.X11-unix --bind "$T" "$T" --setenv HOME "$T" \
    --setenv XDG_RUNTIME_DIR /run/user/1000 --setenv DISPLAY $TELA --unsetenv DBUS_SESSION_BUS_ADDRESS python3 -u - "$AQUI" "$T" <<'PY'
import ctypes as C, os, shutil, signal, subprocess, sys, time
aqui, T = sys.argv[1:]
CT = os.path.join(os.path.dirname(aqui), "otimizador-mint", "controle.py")
comum = T + "/steamapps/common"; erros = 0
proton = comum + "/Proton - Experimental/files/bin"
for d in (proton, comum + "/Nativo", comum + "/Outro"):
    os.makedirs(d)
for destino in (proton + "/wine64-preloader", proton + "/wineserver", comum + "/Nativo/jogo", comum + "/Outro/jogo", T + "/editor"):
    shutil.copy("/bin/bash", destino)
TEIMOSO = "trap '' TERM; x=$(head -c %d /dev/zero | tr '\\0' x); while :; do read -t 1 < <(:) ; /bin/sleep .2; done"

def abre(exe, arg0, prefixo=None, mem=1000, teimoso=False):
    amb = {"PATH": "/usr/bin:/bin"}
    if prefixo:
        amb["STEAM_COMPAT_DATA_PATH"] = prefixo
        amb["STEAM_COMPAT_INSTALL_PATH"] = comum + "/Jogo Falso"
    cod = TEIMOSO % mem if teimoso else f"x=$(head -c {mem} /dev/zero | tr '\\0' x); while :; do /bin/sleep .2; done"
    return subprocess.Popen([arg0, "-c", cod], executable=exe, env=amb)

def vivo(p): return p.poll() is None
def aperta():
    return subprocess.run([sys.executable, CT, "--fechar-jogo"], capture_output=True, text=True).stdout.strip()
def confere(nome, ok):
    global erros
    erros += not ok; print("ok   " if ok else "FALHOU", nome)
def fecha(*ps):
    for p in ps:
        p.kill(); p.wait()

confere("sem jogo, não faz nada", aperta() == "sem jogo")
W = proton + "/wine64-preloader"
jogo = abre(W, "S:\\common\\Jogo Falso\\Jogo.exe", T + "/p1", 9_000_000, teimoso=True)
extras = [abre(W, "C:\\windows\\system32\\services.exe", T + "/p1"), abre(proton + "/wineserver", "wineserver", T + "/p1")]
outros = [abre(W, "C:\\Outro\\Programa.exe", T + "/p2"), abre(T + "/editor", "editor Jogo.exe"), abre(comum + "/Outro/jogo", "jogo")]
time.sleep(1.5)
confere("a primeira vez só avisa", aperta() == "primeira" and vivo(jogo))
time.sleep(3.3)
confere("depois de 3 s, começa de novo", aperta() == "primeira" and vivo(jogo))
t = time.time(); r = aperta(); t = time.time() - t
confere(f"a segunda fecha o jogo que ignora o pedido ({t:.1f} s)", r == "fechado" and not vivo(jogo))
confere("leva junto o que é do Proton dele", not any(map(vivo, extras)))
confere("não toca em outro jogo, outro Wine nem no editor", all(map(vivo, outros)))
fecha(*outros)

jogo = abre(comum + "/Nativo/jogo", "jogo"); time.sleep(.6)
os.kill(jogo.pid, signal.SIGSTOP)            # congelado: não responde a nada
aperta(); t = time.time(); r = aperta()
confere(f"jogo nativo congelado ({time.time() - t:.1f} s)", r == "fechado" and not vivo(jogo))

jogo = abre(comum + "/Nativo/jogo", "jogo"); time.sleep(.6)
x, xt = C.CDLL("libX11.so.6"), C.CDLL("libXtst.so.6")
x.XOpenDisplay.restype = C.c_void_p; d = C.c_void_p(x.XOpenDisplay(None))
assert d, "a tela de teste não abriu"
k = x.XKeysymToKeycode(d, C.c_ulong(0x6b)) & 0xff
def tecla(desce): xt.XTestFakeKeyEvent(d, k, desce, 0); x.XSync(d, 0)
tecla(1)                                     # segurada: o XFCE repete o atalho sem parar
ps = [(subprocess.Popen([sys.executable, CT, "--fechar-jogo"], stdout=subprocess.PIPE, text=True), time.sleep(.08))[0] for _ in range(12)]
tecla(0)
saidas = [p.communicate()[0].strip() for p in ps]
confere("segurar a tecla vale uma vez só", saidas.count("primeira") == 1 and "fechado" not in saidas and vivo(jogo))
tecla(1); p = subprocess.Popen([sys.executable, CT, "--fechar-jogo"], stdout=subprocess.PIPE, text=True); time.sleep(.1); tecla(0)
confere("e a próxima fecha", p.communicate()[0].strip() == "fechado" and not vivo(jogo))
print("tudo certo" if not erros else f"{erros} falha(s)"); sys.exit(bool(erros))
PY
