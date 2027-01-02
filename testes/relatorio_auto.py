"""O relatório do XRay aparece sozinho? O XRay de verdade, numa tela escondida, com jogos falsos que abrem e fecham.

uso: python3 testes/relatorio_auto.py      Precisa do Xephyr, do xfwm4 e do dbus-run-session. Uns 40 segundos.
"""
import os
import subprocess
import sys
import tempfile
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
TELA = ":21"
CENARIOS = {"escondido": "gravando escondido, o jogo fecha e o relatório aparece",
            "fechado": "XRay fechado no meio do jogo volta com o relatório",
            "minimizado": "minimizado, volta com o relatório",
            "encerrar": "encerrar com o jogo aberto mostra o relatório, e no fim sai um só, completo",
            "curto": "sessão curta demais: o XRay escondido sai sem mostrar nada",
            "desligado": "com a opção desligada, fechar é fechar",
            "sobra": "o processo do jogo fecha, o launcher dele fica aberto, e o relatório vem em poucos segundos",
            "segundo": "outro jogo começa: sai do relatório que abriu sozinho"}

if len(sys.argv) < 2:
    with tempfile.TemporaryDirectory() as t:
        tela = subprocess.Popen([sys.executable, os.path.join(AQUI, "tela.py"), TELA])
        time.sleep(2)
        amb = {**os.environ, "DISPLAY": TELA, "GDK_BACKEND": "x11", "NO_AT_BRIDGE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
            amb.pop(k, None)
        os.makedirs(t + "/wm")
        wm = subprocess.Popen(["dbus-run-session", "xfwm4", "--compositor=off"], env={**amb, "HOME": t + "/wm"},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.5)
        # um D-Bus sem serviço nenhum para ligar: os portais e o chaveiro do sistema atrasam tudo e não são do teste
        with open(t + "/bus.conf", "w") as f:
            f.write('<busconfig><type>session</type><listen>unix:tmpdir=/tmp</listen><policy context="default">'
                    '<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>')
        ps = {}
        for c in CENARIOS:
            os.makedirs(f"{t}/{c}/.config")
            ps[c] = subprocess.Popen(["dbus-run-session", f"--config-file={t}/bus.conf", "--", sys.executable, os.path.abspath(__file__), c],
                                     env={**amb, "HOME": f"{t}/{c}"}, stdout=open(f"{t}/{c}.txt", "w"), stderr=subprocess.STDOUT)
            time.sleep(1)
        erros, fim = 0, time.time() + 75
        for c, p in ps.items():
            try:
                p.wait(max(1, fim - time.time()))
            except subprocess.TimeoutExpired:
                p.terminate()
            with open(f"{t}/{c}.txt") as f:
                saida = f.read() or "não terminou"
            ok = "CERTO" in saida
            erros += not ok
            print("ok   " if ok else "ERRO ", CENARIOS[c], saida.split("\n")[0] if ok and c == "sobra" else "" if ok else "\n" + saida[-1200:])
        wm.terminate()
        tela.terminate()
    sys.exit(bool(erros))

# ================================================================ um cenário
import json  # noqa: E402
import threading  # noqa: E402
c = sys.argv[1]
sys.path.insert(0, os.path.join(AQUI, "..", "otimizador-mint"))
with open(os.path.expanduser("~/.config/otimizador-mint.json"), "w") as f:
    json.dump({"relatorio_auto": c != "desligado"}, f)
import painel_jogo as pj  # noqa: E402
from gi.repository import GLib  # noqa: E402

pj.sessao.MINIMO = 60 if c == "curto" else 3
jogo = {"p": None, "nome": ""}
if c != "sobra":                            # este usa a detecção de verdade, com executáveis numa pasta de jogo falsa
    pj.ct.jogo_processo = lambda procurar=False: (jogo["nome"], jogo["p"].pid) if jogo["p"] and jogo["p"].poll() is None else ("", 0)
    pj.ct.memoria_processo = lambda pid: 100 if jogo["p"] and jogo["p"].pid == pid and jogo["p"].poll() is None else 0
launcher = []


def processo_falso(nome, mb):
    import shutil
    exe = os.path.expanduser(f"~/steamapps/common/Jogo de teste/{nome}")
    os.makedirs(os.path.dirname(exe), exist_ok=True)
    shutil.copy(os.path.realpath(sys.executable), exe)
    return subprocess.Popen([exe, "-c", f"import time; x = bytearray(b'1') * ({mb} << 20); time.sleep(300)"])


def abre(nome="Jogo de teste"):
    if c == "sobra":                        # o launcher abre antes e continua aberto depois
        launcher.append(processo_falso("launcher", 30))
        time.sleep(6)
        jogo.update(nome=nome, p=processo_falso("jogo", 300))
        time.sleep(11)
        return
    jogo.update(nome=nome, p=subprocess.Popen(["sleep", "300"]))


def na_tela(f):
    """Roda f na thread da janela e devolve o resultado."""
    r, pronto = [], threading.Event()
    GLib.idle_add(lambda: (r.append(f()), pronto.set(), False)[-1])
    return r[0] if pronto.wait(10) else None


def espera(f, s):
    fim = time.time() + s
    while time.time() < fim:
        if na_tela(f):
            return True
        time.sleep(.3)
    return False


def visivel():
    w = app.win
    return bool(w and w.get_visible() and not w.minimizado)


def no_relatorio():
    return visivel() and app.win.paginas.get_visible_child_name() == "relatorio"


def gravando():
    return app.win and app.win.leitor.gravador.arq and app.win.leitor.gravador.segundos > 4


def sessoes():
    return [s["jogo"] for s in pj.sessao.listar()]


def passos():
    assert espera(lambda: app.win and app.win.leitor.dados, 15), "não abriu"
    escondido = c in ("escondido", "curto")
    assert na_tela(visivel) != escondido, "visível errado no começo"
    abre()
    assert espera(gravando, 20), "não gravou"
    if c in ("fechado", "desligado"):
        na_tela(app.win.fechar)
        if c == "desligado":
            assert na_tela(lambda: app.win is None), "devia ter fechado"
            return
        assert na_tela(lambda: app.win is not None and not app.win.get_visible()), "devia ter se escondido"
        time.sleep(2)
    if c == "minimizado":
        na_tela(app.win.iconify)
        assert espera(lambda: app.win.minimizado, 5), "não minimizou"
    if c == "encerrar":
        na_tela(app.win.fechar)
        subprocess.run([sys.executable, os.path.join(AQUI, "..", "otimizador-mint", "painel_jogo.py"), "--encerrar"], timeout=15)
        assert espera(no_relatorio, 5), "encerrar não mostrou o relatório"
        assert espera(lambda: app.win.leitor.gravador.arq, 5), "parou de gravar com o jogo aberto"
        na_tela(app.win.fechar)
    jogo["p"].kill()
    if c == "sobra":
        t = time.time()
        assert espera(no_relatorio, 9), "com o launcher aberto, o relatório não apareceu"
        print(f"relatório em {time.time() - t:.1f} s")
        time.sleep(4)
        assert na_tela(lambda: no_relatorio() and not app.win.leitor.gravador.arq), "voltou a gravar o launcher"
        assert sessoes() == ["Jogo de teste"], sessoes()
        return
    if c == "curto":
        assert espera(lambda: app.win is None, 25), "devia ter saído"
        assert not sessoes(), "guardou a sessão curta"
        return
    assert espera(no_relatorio, 25), "o relatório não apareceu"
    assert sessoes() == ["Jogo de teste"], sessoes()
    assert espera(lambda: app.win.relatorio.atual, 5), "relatório vazio"
    if c == "segundo":
        abre("Outro jogo")
        assert espera(lambda: app.win.paginas.get_visible_child_name() == "vivo", 12), "ficou no relatório"


def roteiro():
    try:
        passos()
    except AssertionError as e:
        print("FALHOU:", e, flush=True)
        os._exit(1)
    finally:
        if jogo["p"]:
            jogo["p"].kill()
        for p in launcher:
            p.kill()
    print("CERTO", flush=True)
    os._exit(0)


app = pj.App()
app.hold()
threading.Thread(target=roteiro, daemon=True).start()
app.run(["x"] + (["--gravar"] if c in ("escondido", "curto") else ["--janela"]))
