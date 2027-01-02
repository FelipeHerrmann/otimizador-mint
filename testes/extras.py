"""Perfil por jogo, limite de FPS, velocidade, ajustes em arquivo e duplicados: a conta de cada um, numa pasta pessoal falsa."""
import json
import os
import shutil
import sys
import tempfile

T = tempfile.mkdtemp()
os.environ["HOME"] = T
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "otimizador-mint"))
os.makedirs(T + "/.config")
import ajustes_arquivo as aa  # noqa: E402
import bandeja as b  # noqa: E402
import controle as ct  # noqa: E402
import duplicados as dup  # noqa: E402
import internet as net  # noqa: E402

erros = 0


def confere(nome, ok, det=""):
    global erros
    erros += not ok
    print("ok   " if ok else "ERRO ", nome, "" if ok else det)


def grava(c, texto):
    os.makedirs(os.path.dirname(c), exist_ok=True)
    with open(c, "wb" if isinstance(texto, bytes) else "w") as f:
        f.write(texto)


def le(c):
    return open(c).read() if os.path.exists(c) else None


# ---- limite de FPS: devolve o arquivo exatamente como era
acha = shutil.which
ct.shutil.which = lambda p, *a: "/x" if p == "mangohud" else acha(p, *a)
for nome, conf in (("sem configuração", None), ("com a da pessoa", "\nfps\nfps_limit=144\n\n"), ("sem quebra no fim", "fps\nfps_limit=30"),):
    if conf is not None:
        grava(ct.MANGOHUD_CONF, conf)
    ct.limite_fps(60); ct.limite_fps(45)
    meio = le(ct.MANGOHUD_CONF)
    confere(f"limite {nome}", meio.rstrip().endswith("fps_limit=45") and "=60" not in meio and ("no_display" in meio) == (conf is None), meio)
    with open(ct.MANGOHUD_CONF, "a") as f:
        f.write("alpha=1\n")
    ct.limite_fps(None)
    fim = le(ct.MANGOHUD_CONF)
    confere("  tira só o que é dele", fim.rstrip("\n") == ((conf or "").rstrip("\n") + ("\n" * (len(conf) - len(conf.rstrip("\n"))) if conf and conf.endswith("\n\n") else "\n" if conf else "") + "alpha=1").rstrip("\n"), repr(fim))
    os.remove(ct.MANGOHUD_CONF)
ct.limite_fps(60); ct.limite_fps(None)
confere("o que ele criou, ele apaga", le(ct.MANGOHUD_CONF) is None)

# ---- perfil por jogo
feito = []
b.liberar_sudo = lambda: True
b.script = lambda i: feito.append(i) or True
b.notificar = lambda *a: feito.append(a[0])
b.abrir_painel = lambda *a: feito.append(a)
b._dnd = lambda l=None: False
aberto = [""]
ct.jogo_processo = lambda: (aberto[0], 0)
nada = {k: False for k, *_ in ct.MODO_PARTES}
ct.modo_jogo_salvar({**nada, "notificacoes": True, "perfil": "desempenho", "fps_max": 60},
                    {"Leve": {**nada, "fps": True, "fps_max": 40, "perfil": "silencioso"}})
confere("jogo sem perfil usa o geral", ct.modo_jogo_config("Outro")["notificacoes"] and not ct.modo_jogo_config("Outro")["fps"])
confere("jogo com perfil usa o dele", ct.modo_jogo_config("Leve")["fps_max"] == 40 and not ct.modo_jogo_config("Leve")["notificacoes"])
b.modo_jogo(True)
confere("ligar começa a gravar", ("--gravar",) in feito and "dnd" in ct.modo_jogo_antes(), feito)
b.subprocess.run, run = (lambda a, *x, **k: type("R", (), {"returncode": 0, "stdout": ""})()), b.subprocess.run
aberto[0] = "Leve"
b.modo_jogo_conferir("Leve")
confere("o jogo abriu: entra o perfil dele", ct.modo_jogo_antes() == {"perfil_de": "Leve", "fps": True} and "fps_limit=40" in (le(ct.MANGOHUD_CONF) or ""),
        (ct.modo_jogo_antes(), le(ct.MANGOHUD_CONF)))
n = len(feito)
b.modo_jogo_conferir("Leve")
confere("conferir de novo não refaz", len(feito) == n)
aberto[0] = "Outro"
b.modo_jogo_conferir("Outro")
confere("outro jogo volta ao geral", ct.modo_jogo_antes() == {"dnd": False} and le(ct.MANGOHUD_CONF) is None, ct.modo_jogo_antes())
feito.clear()
b.modo_jogo(False)
confere("desligar encerra a sessão", ("--encerrar",) in feito and not ct.modo_jogo_ativo(), feito)
feito.clear()
b.modo_jogo(False)
confere("desligado, não encerra de novo", not feito, feito)
grava(ct.CONFIG_APP, '{"modo_jogo": [1], "modo_jogo_jogos": {"X": 3, "Y": {"fps_max": "a"}}}')
confere("configuração estragada não derruba", ct.modo_jogo_config("Y")["fps_max"] == 60 and not ct.tem_perfil("X"))
b.subprocess.run = run

# ---- velocidade
base = {"t": 1, "down": 280, "up": 100, "ping": 10, "perda": 0, "ping_cheio": 30, "rot": 2, "rot_var": 1, "rot_perda": 0,
        "wifi": True, "link": 866, "sinal": -50, "freq": 5200}


def diz(plano=0, antes=(), **k):
    return " ".join(f"{n}:{t}" for n, t in net.veredito({**base, **k}, plano, antes))


confere("tudo certo", diz(300).startswith("ok:") and "atencao" not in diz(300), diz(300))
confere("sinal fraco", "sinal está fraco" in diz(300, sinal=-78, down=40))
confere("Wi-Fi no limite", "máximo que este Wi-Fi" in diz(300, link=72, down=40, freq=2437) and "5 GHz" in diz(300, link=72, down=40, freq=2437))
confere("Wi-Fi bom e lento", "Teste no cabo" in diz(300, down=90))
confere("cabo de 100", "cabo está ligado a 100" in diz(300, wifi=False, link=100, down=94))
confere("operadora", "operadora" in diz(300, wifi=False, link=1000, down=90))
confere("ping com a internet cheia", "sobe de 10 para 300" in diz(300, ping_cheio=300))
confere("roteador que não responde a ping não é culpado", "atencao" not in diz(300, rot=None, rot_perda=100), diz(300, rot=None, rot_perda=100))
confere("abaixo do normal", "Bem abaixo" in diz(0, [base] * 5, down=100))
confere("sem nenhum dado extra", diz(**{k: None for k in ("up", "ping", "perda", "ping_cheio", "rot", "rot_var", "rot_perda", "link", "sinal", "freq")}).startswith("ok:"))
for i in range(105):
    net.guardar({**base, "t": i})
confere("histórico guarda os últimos 100", [len(net.historico()), net.historico()[-1]["t"]] == [100, 104])
grava(net.ARQ, "{estragado")
confere("histórico estragado", net.historico() == [])

# ---- ajustes em arquivo
grava(aa.CONFIG, json.dumps({"destaque": "#9b7be8", "painel_auto": True, "ultima_busca": 5, "uso": {"a": 1}, "modo_jogo_jogos": {"Z": {"fps": True}}}))
conhecidos = {"zram", "wifi", "cpufixo", "mangohud", "tlp"}
arq = T + "/e.json"
aa.exportar(arq, "1.67", {"cpufixo": (1, "desempenho"), "mangohud": (1, "x;rm")}, ["zram", "cpufixo", "mangohud", "eth:enp1"], conhecidos)
d = aa.ler(arq, conhecidos)
confere("vai e volta", d == {"preferencias": {"destaque": "#9b7be8", "painel_auto": True, "modo_jogo_jogos": {"Z": {"fps": True}}},
                            "ajustes": ["cpufixo=desempenho", "zram"], "ignorados": 0}, d)
grava(arq, json.dumps({"control_center": 1, "ajustes": ["zram", "zram", "zram tlpoff", "cpufixo=$(x)", "cpufixo", "desinstalar", 3, "wifi="],
                       "preferencias": {"painel_auto": "sim", "plano_internet": True, "destaque": "red", "atalhos": [1], "xray_tela": {"0": [1]}, "sudo": 1}}))
d = aa.ler(arq, conhecidos)
confere("arquivo malicioso: só passa o que é conhecido", d == {"preferencias": {}, "ajustes": ["zram"], "ignorados": 6}, d)
for nome, t in (("não é JSON", "x"), ("outro JSON", "[1]"), ("versão futura", '{"control_center": 99, "ajustes": []}')):
    grava(arq, t)
    try:
        aa.ler(arq, conhecidos)
        confere(nome, False)
    except ValueError as e:
        confere(nome, "Control Center" in str(e))
aa.aplicar_preferencias({"painel_auto": False})
c = json.load(open(aa.CONFIG))
confere("importar junta com o que já havia, e guarda cópia", c["ultima_busca"] == 5 and c["painel_auto"] is False
        and json.load(open(aa.CONFIG + ".antes-de-importar"))["painel_auto"] is True)

# ---- duplicados
R, M = T + "/casa", 1 << 20
x, y = os.urandom(2 * M), os.urandom(M)
for c, t in (("a/orig.bin", x), ("b/copia.bin", x), ("c d/copia 2.bin", x), ("y1", y), ("y2", y), (".oculta/x", x), ("steamapps/common/J/x", x),
             ("proj/.git/h", b"1"), ("proj/x", x), ("quase", x[:-1] + bytes([x[-1] ^ 1])), ("pequeno1", b"1"), ("pequeno2", b"1")):
    grava(f"{R}/{c}", t)
os.utime(R + "/a/orig.bin", (1e9, 1e9))
os.link(R + "/y1", R + "/y1-mesmo")
os.symlink(R + "/y1", R + "/atalho")
gs = dup.procurar(R)
confere("acha só as cópias de verdade", [(g["tam"], len(g["arquivos"])) for g in gs] == [(2 * M, 3), (M, 2)], gs)
confere("o mais antigo vem primeiro", gs[0]["arquivos"][0][0].endswith("orig.bin"))
todos = {a[0] for a in gs[0]["arquivos"]}
copias = {a[0] for a in gs[0]["arquivos"][1:]}
confere("nunca tira todos", dup.podem_sair(gs[0], todos) == [] and set(dup.podem_sair(gs[0], copias)) == copias)
os.remove(R + "/a/orig.bin")
confere("se o que ia ficar sumiu, não tira nada", dup.podem_sair(gs[0], copias) == [])
grava(gs[1]["arquivos"][1][0], os.urandom(M))
confere("se a cópia mudou, não tira", dup.podem_sair(gs[1], {gs[1]["arquivos"][1][0]}) == [])
confere("parar no meio", dup.procurar(R, parar=lambda: True) is None)
shutil.rmtree(T)
print("\n" + (f"{erros} erro(s)" if erros else "tudo certo"))
sys.exit(bool(erros))
