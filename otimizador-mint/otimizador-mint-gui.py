#!/usr/bin/env python3
"""Otimizador Mint - interface gráfica (GTK 3) para o otimizador-mint.sh."""
import os
import re
import glob
import json
import shutil
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gio, Gtk  # noqa: E402

AQUI = os.path.dirname(os.path.realpath(__file__))
SCRIPT = os.path.join(AQUI, "otimizador-mint.sh")
if not os.path.exists(SCRIPT):
    SCRIPT = shutil.which("otimizador-mint") or SCRIPT

SIMULAR = "--simular" in sys.argv
CAPTURA = sys.argv[sys.argv.index("--captura") + 1] if "--captura" in sys.argv else None
ANSI = re.compile(r"\x1b\[[0-9;]*m")
CASA = os.path.expanduser("~")


# ================================================================ utilidades
def sh(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=60).stdout
    except Exception:
        return ""


def ler_meminfo():
    info = {}
    with open("/proc/meminfo") as f:
        for linha in f:
            k, v = linha.split(":")
            info[k] = int(v.split()[0])
    return info


def gb(kb):
    return f"{kb / 1048576:.1f}".replace(".", ",")


def humano(b):
    for un in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or un == "TB":
            return (f"{b:.0f} {un}" if un in ("B", "KB") else f"{b:.1f} {un}").replace(".", ",")
        b /= 1024
    return ""


def detectar():
    mem = ler_meminfo()
    st = os.statvfs("/")
    try:
        fonte = sh("findmnt", "-no", "SOURCE", "/").strip()
        disco = sh("lsblk", "-no", "PKNAME", fonte).split()[0]
        hd = open(f"/sys/block/{disco}/queue/rotational").read().strip() == "1"
    except Exception:
        hd = False
    distro = "Linux Mint"
    try:
        for linha in open("/etc/os-release"):
            if linha.startswith("PRETTY_NAME="):
                distro = linha.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    try:
        zram = any("zram" in l for l in open("/proc/swaps"))
    except OSError:
        zram = False
    ps = "/sys/class/power_supply"
    bateria = os.path.isdir(ps) and any(n.startswith("BAT") for n in os.listdir(ps))
    return {
        "mem_total": mem["MemTotal"], "mem_usada": mem["MemTotal"] - mem["MemAvailable"],
        "disco_total": st.f_blocks * st.f_frsize, "disco_livre": st.f_bavail * st.f_frsize,
        "hd": hd, "distro": distro, "zram": zram, "bateria": bateria,
        "wifi": any(os.path.isdir(f"/sys/class/net/{n}/wireless") for n in os.listdir("/sys/class/net")),
        "timeshift": os.path.exists("/etc/timeshift/timeshift.json"),
    }


def tamanho_dir(caminho):
    total = 0
    for raiz, _d, arquivos in os.walk(caminho, onerror=lambda e: None):
        for a in arquivos:
            try:
                total += os.lstat(os.path.join(raiz, a)).st_size
            except OSError:
                pass
    return total


def estimar_lixo():
    partes = ["/var/cache/apt/archives", os.path.join(CASA, ".cache"), os.path.join(CASA, ".local/share/Trash")]
    return sum(tamanho_dir(p) for p in partes if os.path.isdir(p))


def segundos(txt):
    """'1min 2.5s' / '34.288s' / '812ms' -> segundos"""
    total = 0.0
    for num, un in re.findall(r"([\d.]+)\s*(min|ms|s|h)", txt):
        total += float(num) * {"h": 3600, "min": 60, "s": 1, "ms": 0.001}[un]
    return total


def fmt_seg(s):
    return f"{int(s // 60)}min {int(s % 60)}s" if s >= 60 else f"{s:.1f}s".replace(".", ",")


def analisar_boot():
    resumo = sh("systemd-analyze").split("\n", 1)[0]      # só a linha "Startup finished ... = total"
    total = segundos(resumo.split("=")[-1]) if "=" in resumo else 0
    blame = []
    for linha in sh("systemd-analyze", "blame", "--no-pager").splitlines():
        partes = linha.strip().rsplit(" ", 1)
        if len(partes) == 2:
            blame.append((segundos(partes[0]), partes[1]))
    return total, blame


def abrir(caminho):
    subprocess.Popen(["xdg-open", caminho], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def lancar(cmd):
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


# ================================================================ monitor (leitura de /proc e /sys)
TICKS = os.sysconf("SC_CLK_TCK")
PAGINA = os.sysconf("SC_PAGE_SIZE")
NCPU = os.cpu_count() or 1


def ler_cpu():
    v = [int(x) for x in open("/proc/stat").readline().split()[1:]]
    return sum(v), v[3] + v[4], v[4]          # total, ocioso (idle+iowait), iowait


def ler_processos():
    """{pid: (nome, uid, ticks de cpu, bytes de RAM)}"""
    meu = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            dados = open(f"/proc/{pid}/stat").read()
            nome = dados[dados.index("(") + 1:dados.rindex(")")]
            campos = dados[dados.rindex(")") + 2:].split()
            meu[int(pid)] = (nome, os.stat(f"/proc/{pid}").st_uid,
                             int(campos[11]) + int(campos[12]), int(campos[21]) * PAGINA)
        except (OSError, ValueError, IndexError):
            pass
    return meu


def ler_zram():
    try:
        v = [int(x) for x in open("/sys/block/zram0/mm_stat").read().split()[:3]]
        return v[0], v[2]                        # dados guardados, RAM gasta para guardar
    except (OSError, ValueError):
        return None


def ler_temperatura():
    melhor = None
    for h in sorted(glob_hwmon()):
        try:
            nome = open(os.path.join(h, "name")).read().strip()
            t = int(open(os.path.join(h, "temp1_input")).read()) / 1000
        except (OSError, ValueError):
            continue
        if nome in ("coretemp", "k10temp", "zenpower"):
            return t
        if nome.startswith("acpitz") and melhor is None:
            melhor = t
    return melhor


def glob_hwmon():
    base = "/sys/class/hwmon"
    return [os.path.join(base, d) for d in os.listdir(base)] if os.path.isdir(base) else []


def saude_disco():
    """SMART pelo UDisks2 (funciona sem senha)."""
    arvore = sh("busctl", "--system", "tree", "org.freedesktop.UDisks2")
    drives = sorted(set(re.findall(r"/org/freedesktop/UDisks2/drives/\S+", arvore)))
    res = []
    for d in drives:
        def prop(nome, iface="org.freedesktop.UDisks2.Drive.Ata"):
            out = sh("busctl", "--system", "get-property", "org.freedesktop.UDisks2", d, iface, nome).strip()
            return out.split(" ", 1)[1].strip('"') if " " in out else None
        if prop("SmartSupported") != "true":
            continue
        modelo = prop("Model", "org.freedesktop.UDisks2.Drive") or d.rsplit("/", 1)[-1]
        temp = prop("SmartTemperature")
        res.append({
            "modelo": modelo.strip(),
            "falhando": prop("SmartFailing") == "true",
            "temp": float(temp) - 273.15 if temp and float(temp) > 0 else None,
            "horas": int(prop("SmartPowerOnSeconds") or 0) // 3600,
            "ruins": int(prop("SmartNumBadSectors") or 0),
            "atributos": int(prop("SmartNumAttributesFailing") or 0),
        })
    return res


# processos que derrubam a sessão (ou o próprio app) se forem fechados
ESSENCIAIS = {"xfce4-session", "xfwm4", "xfce4-panel", "xfdesktop", "xfsettingsd", "xfconfd", "Xorg",
              "lightdm", "systemd", "dbus-daemon", "dbus-broker", "pipewire", "pipewire-pulse",
              "wireplumber", "pulseaudio", "gnome-keyring-d", "at-spi-bus-laun", "at-spi2-registr",
              "polkit-gnome-au", "xdg-desktop-por", "xdg-document-po", "xdg-permission-",
              "gvfsd", "gvfsd-fuse", "nm-applet", "xfce4-notifyd", "xfce4-power-man", "Thunar"}
TIMER_DIR = os.path.join(CASA, ".config/systemd/user")
TIMER = "otimizador-mint-limpeza.timer"
LOG_DIR = os.path.join(CASA, ".local/share/otimizador-mint")


def historico():
    itens = []
    for arq in sorted(glob_logs(), reverse=True):
        try:
            texto = open(arq, errors="replace").read()
        except OSError:
            continue
        primeira = texto.split("\n", 1)[0]
        if "simulação=0" not in primeira:
            continue
        passos = len(re.findall(r"^@@PROGRESSO|==> ", texto, re.M))
        falhas = texto.count("[falhou]")
        lib = re.search(r"Espaço liberado no disco: (-?\d+) MB", texto)
        quando = os.path.basename(arq)[11:24]      # AAAAMMDD-HHMM
        try:
            quando = f"{quando[6:8]}/{quando[4:6]} às {quando[9:11]}:{quando[11:13]}"
        except IndexError:
            pass
        titulos = [ANSI.sub("", t) for t in re.findall(r"^(?:\x1b\[[0-9;]*m)?==> (.*)", texto, re.M)]
        resumo = ", ".join(t.split(" (")[0] for t in titulos if not t.startswith(("Concluído", "Atenção")))[:110]
        itens.append((arq, quando, falhas, lib.group(1) if lib else None, resumo or "—"))
        if len(itens) >= 8:
            break
    return itens


def glob_logs():
    return [os.path.join(LOG_DIR, f) for f in os.listdir(LOG_DIR) if f.endswith(".log")] \
        if os.path.isdir(LOG_DIR) else []


# ================================================================ navegadores
FF_BASES = [os.path.join(CASA, d) for d in (".mozilla/firefox", ".config/mozilla/firefox",
                                             "snap/firefox/common/.mozilla/firefox")]
# (id, nome, ícone, comando, pasta do perfil, pasta de cache, pedaço do executável, desempenho, extensões, psd)
NAVEGADORES = [
    ("chrome", "Google Chrome", "google-chrome", "google-chrome", ".config/google-chrome",
     ".cache/google-chrome", "/opt/google/chrome/", "chrome://settings/performance", "chrome://extensions", True),
    ("chromium", "Chromium", "chromium", "chromium", ".config/chromium", ".cache/chromium",
     "chromium", "chrome://settings/performance", "chrome://extensions", True),
    ("brave", "Brave", "brave-browser", "brave-browser", ".config/BraveSoftware/Brave-Browser",
     ".cache/BraveSoftware", "/opt/brave.com/", "brave://settings/system", "brave://extensions", False),
    ("firefox", "Firefox", "firefox", "firefox", None, ".cache/mozilla", "firefox",
     "about:preferences#general", "about:addons", True),
]


def firefox_perfis():
    perfis = []
    for base in FF_BASES:
        ini = os.path.join(base, "profiles.ini")
        if not os.path.isfile(ini):
            continue
        for linha in open(ini, errors="replace"):
            if linha.startswith("Path="):
                cam = linha[5:].strip()
                cam = cam if cam.startswith("/") else os.path.join(base, cam)
                if os.path.isdir(cam):
                    perfis.append(cam)
    return perfis


def firefox_ajustado():
    perfis = firefox_perfis()
    def tem(p):
        try:
            return "browser.sessionstore.interval\", 60000" in open(os.path.join(p, "user.js")).read()
        except OSError:
            return False
    return bool(perfis) and all(tem(p) for p in perfis)


def ram_por_exe():
    """{caminho do executável: bytes de RAM} dos processos do usuário"""
    tot = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            exe = os.readlink(f"/proc/{pid}/exe")
            rss = int(open(f"/proc/{pid}/statm").read().split()[1]) * PAGINA
        except (OSError, ValueError, IndexError):
            continue
        tot[exe] = tot.get(exe, 0) + rss
    return tot


def nome_extensao(pasta, manifesto):
    nome = manifesto.get("name", "?")
    if nome.startswith("__MSG_"):
        chave = nome[6:-2].lower()
        for loc in (manifesto.get("default_locale"), "pt_BR", "en"):
            try:
                msgs = json.load(open(os.path.join(pasta, "_locales", loc or "", "messages.json")))
            except (OSError, ValueError):
                continue
            for k, v in msgs.items():
                if k.lower() == chave:
                    return v.get("message", nome)
    return nome


def extensoes_chromium(raiz):
    res = {}
    for perfil in sorted(glob.glob(os.path.join(raiz, "Default")) + glob.glob(os.path.join(raiz, "Profile *"))):
        for ext in glob.glob(os.path.join(perfil, "Extensions", "*")):
            versoes = sorted(glob.glob(os.path.join(ext, "*", "manifest.json")))
            if not versoes:
                continue
            try:
                man = json.load(open(versoes[-1], encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if man.get("app") or man.get("theme"):
                continue                       # apps antigos e temas: não são extensões
            eid = os.path.basename(ext)
            nome = nome_extensao(os.path.dirname(versoes[-1]), man)
            r = res.setdefault(eid, {"nome": nome, "perfis": 0, "tam": tamanho_dir(ext)})
            r["perfis"] += 1
    return sorted(res.values(), key=lambda e: e["nome"].lower())


def extensoes_firefox():
    res = {}
    for p in firefox_perfis():
        try:
            dados = json.load(open(os.path.join(p, "extensions.json")))
        except (OSError, ValueError):
            continue
        for a in dados.get("addons", []):
            if a.get("type") != "extension" or a.get("location") != "app-profile":
                continue
            nome = (a.get("defaultLocale") or {}).get("name") or a.get("id")
            r = res.setdefault(a.get("id"), {"nome": nome, "perfis": 0, "tam": 0, "ativa": a.get("active")})
            r["perfis"] += 1
    return sorted(res.values(), key=lambda e: e["nome"].lower())


def detectar_navegadores():
    ram = ram_por_exe()
    lista = []
    for nid, nome, icone, cmd, perfil, cache, exe, desemp, exts, psd in NAVEGADORES:
        if nid == "firefox":
            perfis = firefox_perfis()
            if not perfis:
                continue
            tam = sum(tamanho_dir(p) for p in perfis)
            extensoes = extensoes_firefox()
            psd_ok = os.path.isfile(os.path.join(CASA, ".mozilla/firefox/profiles.ini"))
        else:
            raiz = os.path.join(CASA, perfil)
            if not os.path.isdir(raiz):
                continue
            tam = tamanho_dir(raiz)
            extensoes = extensoes_chromium(raiz)
            psd_ok = psd
        uso = sum(v for k, v in ram.items() if exe in k and "crashpad" not in k)
        lista.append({"id": nid, "nome": nome, "icone": icone, "cmd": cmd, "perfil": tam,
                      "cache": tamanho_dir(os.path.join(CASA, cache)), "ram": uso,
                      "desempenho": desemp, "ext_url": exts, "extensoes": extensoes, "psd": psd_ok,
                      "instalado": bool(shutil.which(cmd))})
    return lista


def psd_ligado():
    return sh("systemctl", "--user", "is-enabled", "psd.service").strip() in ("enabled", "enabled-runtime")


def navegador_aberto():
    return any(sh("pgrep", "-x", n).strip() for n in ("chrome", "chromium", "firefox", "brave"))


# ================================================================ chaveiro (senhas salvas)
CHAVEIROS = os.path.join(CASA, ".local/share/keyrings")


def login_automatico():
    for arq in glob.glob("/etc/lightdm/lightdm.conf") + glob.glob("/etc/lightdm/lightdm.conf.d/*.conf"):
        try:
            for linha in open(arq, errors="replace"):
                linha = linha.strip()
                if linha.startswith("autologin-user=") and linha.split("=", 1)[1].strip():
                    return True
        except OSError:
            pass
    return False


def chaveiro_padrao():
    """(nome que aparece no Senhas e chaves, tem senha?) do chaveiro padrão, ou None"""
    try:
        nome = open(os.path.join(CHAVEIROS, "default")).read().strip() or "login"
    except OSError:
        nome = "login"
    arq = os.path.join(CHAVEIROS, nome + ".keyring")
    try:
        dados = open(arq, "rb").read(512)
    except OSError:
        return None
    if dados.startswith(b"GnomeKeyring\n\r\0\n"):          # formato criptografado = tem senha
        try:
            n = int.from_bytes(dados[20:24], "big")
            exibido = dados[24:24 + n].decode("utf-8", "replace") or nome
        except Exception:
            exibido = nome
        return exibido, True
    m = re.search(rb"display-name=(.*)", dados)          # texto puro = sem senha
    return (m.group(1).decode("utf-8", "replace") if m else nome), False


# ================================================================ dados
SEMPRE = lambda s: True  # noqa: E731
# (id, grupo, ícone, título, descrição, padrão(perfil, sis), visível(sis))
ITENS = [
    ("timeshift", "desempenho", "document-save-symbolic", "Ponto de restauração antes",
     None, lambda p, s: False, SEMPRE),
    ("apt", "limpeza", "package-x-generic-symbolic", "Pacotes e cache do APT",
     "Remove downloads antigos, pacotes órfãos e configs que sobraram", lambda p, s: True, SEMPRE),
    ("cache", "limpeza", "web-browser-symbolic", "Cache velho de apps e navegadores",
     "Só o que está sem uso há 30+ dias. Cache em uso, shaders e fontes ficam", lambda p, s: True, SEMPRE),
    ("journal", "limpeza", "text-x-generic-symbolic", "Logs do sistema",
     "Apaga logs velhos e limita o tamanho deles daqui pra frente", lambda p, s: True, SEMPRE),
    ("flatpak", "limpeza", "application-x-addon-symbolic", "Restos do Flatpak",
     "Remove runtimes que nenhum app usa mais", lambda p, s: True, SEMPRE),
    ("temp", "limpeza", "edit-clear-all-symbolic", "Temporários e relatórios de erro",
     "Temporários com mais de 7 dias e relatórios de crash", lambda p, s: True, SEMPRE),
    ("kernels", "limpeza", "application-x-firmware-symbolic", "Kernels antigos",
     "Mantém o kernel atual e o anterior como reserva; remove o resto", lambda p, s: False, SEMPRE),
    ("navegadores", "limpeza", "web-browser-symbolic", "Compactar bancos dos navegadores",
     "Histórico e favoritos ficam menores e mais rápidos (só com o navegador fechado)", lambda p, s: True, SEMPRE),
    ("lixeira", "limpeza", "user-trash-symbolic", "Esvaziar a lixeira",
     "Apaga de vez o que está na lixeira (não dá para desfazer)", lambda p, s: False, SEMPRE),
    ("zram", "desempenho", "media-flash-symbolic", "zram — memória comprimida",
     None, lambda p, s: True, SEMPRE),
    ("memoria", "desempenho", "preferences-system-symbolic", "Ajuste de memória virtual",
     None, lambda p, s: True, SEMPRE),
    ("earlyoom", "desempenho", "dialog-warning-symbolic", "Anti-travamento (earlyoom)",
     "Fecha o app mais pesado antes de a RAM acabar e o PC congelar", lambda p, s: True, SEMPRE),
    ("preload", "desempenho", "system-run-symbolic", "Abrir apps mais rápido (preload)",
     "Aprende quais apps você usa e deixa eles pré-carregados", lambda p, s: p == "8gb", SEMPRE),
    ("disco", "desempenho", "drive-harddisk-symbolic", "Otimizar o disco",
     None, lambda p, s: True, SEMPRE),
    ("lazytime", "desempenho", "document-save-symbolic", "Menos gravações no disco (lazytime)",
     "As datas de acesso dos arquivos ficam na RAM e vão ao disco em lote. Faz cópia e confere o fstab antes",
     lambda p, s: s["hd"], SEMPRE),
    ("compositor", "desempenho", "video-display-symbolic", "Desligar efeitos visuais",
     "Tira sombras e transparências do XFCE: menos RAM e GPU", lambda p, s: p == "4gb", SEMPRE),
    ("grub", "desempenho", "system-reboot-symbolic", "Boot mais rápido",
     "Menu de inicialização espera só 2 segundos", lambda p, s: True, SEMPRE),
    ("rede", "desempenho", "network-wireless-symbolic", "Internet mais estável (BBR)",
     "Controle de tráfego moderno: melhor no Wi-Fi e em conexões ruins", lambda p, s: True, SEMPRE),
    ("wifi", "desempenho", "network-wireless-signal-excellent-symbolic", "Wi-Fi sem economia de energia",
     "Acaba com os picos de latência do adaptador (gasta um pouco mais de bateria)",
     lambda p, s: True, lambda s: s["wifi"]),
    ("dns", "desempenho", "network-server-symbolic", "DNS rápido",
     "Cloudflare 1.1.1.1 e Quad9 na rede atual: sites começam a carregar mais rápido", lambda p, s: True, SEMPRE),
    ("aptrapido", "desempenho", "folder-download-symbolic", "apt update mais rápido",
     "Não baixa traduções das descrições dos pacotes (elas ficam em inglês)", lambda p, s: False, SEMPRE),
    ("tlp", "desempenho", "battery-good-symbolic", "Economia de bateria (TLP)",
     "Bateria dura mais e o notebook esquenta menos", lambda p, s: True, lambda s: s["bateria"]),
    ("cpu", "desempenho", "system-run-symbolic", "Processador em modo desempenho",
     None, lambda p, s: True, SEMPRE),
    ("cpubat", "desempenho", "battery-full-charging-symbolic", "Desempenho máximo também na bateria",
     "Processador, HD e som sem economia na bateria. A bateria dura menos e o notebook esquenta mais",
     lambda p, s: False, lambda s: s["bateria"]),
    ("apps", "desempenho", "utilities-system-monitor-symbolic", "Ferramentas extras",
     "Instala o btop (monitor) e o BleachBit (limpeza)", lambda p, s: False, SEMPRE),
]
NOMES = {i[0]: i[3] for i in ITENS}
NOMES.update({"reverter": "Desfazendo as otimizações", "desinstalar": "Desinstalando o Otimizador Mint", 
              "fraganalise": "Analisando a fragmentação do HD", "desfrag": "Desfragmentando o HD",
              "desfragsemanal": "Desfragmentação automática toda semana",
              "desfragmensal": "Desfragmentação automática todo mês",
              "desfragautooff": "Desligando a desfragmentação automática", "trim": "TRIM no SSD",
              "trimauto": "Ligando o TRIM automático", "trimautooff": "Desligando o TRIM automático", "servicos": "Aplicando mudanças nos serviços",
              "psd": "Levando o perfil do navegador para a RAM", "psdoff": "Devolvendo o perfil para o disco",
              "firefox": "Firefox: menos gravações no disco", "firefoxoff": "Firefox: voltando ao padrão",
              "wifioff": "Wi-Fi: economia de energia de volta", "dnsoff": "DNS de volta ao do roteador",
              "cpuoff": "Processador: modo padrão", "cpubatoff": "Bateria: economia de energia de volta",
              "cache": "Cache velho", "navegadores": "Compactar bancos dos navegadores"})
# o que só vale depois de reiniciar (todo o resto já vale na hora)
REINICIO = {"grub": "vale no próximo boot"}
SEM_SENHA = {"cache", "lixeira", "navegadores", "compositor", "psdoff", "firefox", "firefoxoff"}


def descricao(iid, perfil, sis):
    if iid == "cpu":
        return ("Na tomada, o processador sobe a frequência mais rápido (esquenta um pouco mais). "
                "Na bateria continua econômico") if sis["bateria"] else \
            "O processador responde mais rápido: ideal para PC de mesa"
    if iid == "zram":
        return f"Cria {'100' if perfil == '4gb' else '50'}% da RAM de memória extra comprimida (zstd)"
    if iid == "memoria":
        return f"swappiness {'180' if perfil == '4gb' else '100'}, ideal junto com o zram"
    if iid == "disco":
        return "HD detectado: agendador BFQ, mais fluido com o disco ocupado" if sis["hd"] \
            else "SSD detectado: TRIM automático toda semana"
    if iid == "timeshift":
        return "Cria um backup do sistema no Timeshift antes de mexer" if sis["timeshift"] \
            else "Timeshift não configurado: abra ele na aba Sistema primeiro"
    return next(i[4] for i in ITENS if i[0] == iid)


# serviços: chave -> (nome, explicação, unidades, unidades que contam no tempo de boot)
SERVICOS = [
    ("espera-rede", "Esperar a internet no boot",
     "Segura o boot até a rede conectar. Quase ninguém precisa: recomendado desligar.",
     ["NetworkManager-wait-online.service"], ["NetworkManager-wait-online.service"]),
    ("bluetooth", "Bluetooth",
     "Desligue se não usa fone, mouse ou caixa de som Bluetooth.",
     ["bluetooth.service", "blueman-mechanism.service"], ["bluetooth.service", "blueman-mechanism.service"]),
    ("impressao", "Impressoras",
     "Desligue se não usa impressora (para de procurar impressoras na rede).",
     ["cups.service", "cups.socket", "cups.path", "cups-browsed.service"], ["cups.service", "cups-browsed.service"]),
    ("modem", "Modem 3G/4G",
     "Só serve para modem USB ou chip de celular no PC.",
     ["ModemManager.service"], ["ModemManager.service"]),
    ("avahi", "Descoberta na rede local",
     "Acha impressoras e pastas compartilhadas na rede sozinho. Desligue se não usa.",
     ["avahi-daemon.service", "avahi-daemon.socket"], ["avahi-daemon.service"]),
    ("ananicy", "Ananicy (prioridade automática de processos)",
     "Ajusta a prioridade dos programas sozinho. Com zram e earlyoom o ganho é pequeno e ele atrasa o boot.",
     ["ananicy.service"], ["ananicy.service"]),
    ("kerneloops", "Relatórios de erro do kernel",
     "Envia relatórios de falhas do kernel. Pode desligar sem problema.",
     ["kerneloops.service"], ["kerneloops.service"]),
    # servidores de programação: ficam rodando e gastando RAM mesmo quando você não está programando
    ("mongodb", "Banco de dados MongoDB",
     "Servidor de programação. Se só usa quando programa, desligue e ligue aqui quando precisar.",
     ["mongod.service"], ["mongod.service"]),
    ("apache", "Servidor web Apache",
     "Servidor de programação (sites PHP etc.). Se só usa quando programa, desligue e ligue aqui quando precisar.",
     ["apache2.service"], ["apache2.service"]),
    ("nginx", "Servidor web Nginx", "Servidor de programação. Desligue se não usa todo dia.",
     ["nginx.service"], ["nginx.service"]),
    ("mysql", "Banco de dados MySQL / MariaDB", "Servidor de programação. Desligue se não usa todo dia.",
     ["mysql.service", "mariadb.service"], ["mysql.service", "mariadb.service"]),
    ("postgresql", "Banco de dados PostgreSQL", "Servidor de programação. Desligue se não usa todo dia.",
     ["postgresql.service"], ["postgresql.service"]),
    ("redis", "Redis", "Servidor de programação. Desligue se não usa todo dia.",
     ["redis-server.service"], ["redis-server.service"]),
    ("docker", "Docker", "Contêineres de programação. Desligue se não usa todo dia (os contêineres param junto).",
     ["docker.service", "docker.socket", "containerd.service"], ["docker.service", "containerd.service"]),
]

# programas de inicialização: nome do arquivo -> (etiqueta, dica)
IMPORTANTE, PODE, OPCIONAL = "Importante", "Pode desligar", "Opcional"
AUTOSTART_DICAS = {
    "at-spi-dbus-bus": (IMPORTANTE, "Base de acessibilidade usada por vários apps"),
    "gnome-keyring-pkcs11": (IMPORTANTE, "Chaveiro de senhas"),
    "gnome-keyring-secrets": (IMPORTANTE, "Guarda senhas do Wi-Fi e dos apps"),
    "gnome-keyring-ssh": (OPCIONAL, "Chaves SSH (desligue se não usa SSH)"),
    "polkit-gnome-authentication-agent-1": (IMPORTANTE, "Mostra a janela de senha de administrador"),
    "xapp-sn-watcher": (IMPORTANTE, "Mostra os ícones na bandeja do painel"),
    "xfce4-notifyd": (IMPORTANTE, "Notificações"),
    "xfsettingsd": (IMPORTANTE, "Aplica tema, fontes e configurações do XFCE"),
    "nm-applet": (IMPORTANTE, "Ícone da internet/Wi-Fi no painel"),
    "xfce4-power-manager": (IMPORTANTE, "Energia, brilho e bateria"),
    "light-locker": (OPCIONAL, "Bloqueio de tela (use só um: este ou o xscreensaver)"),
    "xscreensaver": (OPCIONAL, "Proteção/bloqueio de tela"),
    "mintupdate": (OPCIONAL, "Avisa quando há atualizações"),
    "mintwelcome": (PODE, "Tela de boas-vindas do Mint"),
    "mintreport": (PODE, "Relatórios do sistema"),
    "print-applet": (PODE, "Fila de impressão no painel"),
    "sticky": (PODE, "Notas adesivas"),
    "warpinator-autostart": (PODE, "Enviar arquivos pela rede (Warpinator)"),
    "geoclue-demo-agent": (PODE, "Localização (só para apps de mapa/clima)"),
    "orca-autostart": (PODE, "Leitor de tela (só se precisar)"),
    "onboard-autostart": (PODE, "Teclado virtual na tela"),
    "org.gnome.Evolution-alarm-notify": (PODE, "Lembretes do Evolution"),
    "blueman": (OPCIONAL, "Ícone do Bluetooth (desligue se não usa Bluetooth)"),
    "nvidia-prime": (OPCIONAL, "Só para notebooks com placa NVIDIA"),
    "xiccd": (PODE, "Perfis de cor do monitor"),
    "user-dirs-update-gtk": (PODE, "Pergunta se quer renomear pastas ao trocar idioma"),
    "im-launch": (OPCIONAL, "Teclados de outros idiomas (chinês, japonês…)"),
    "org.gnome.SettingsDaemon.DiskUtilityNotify": (PODE, "Avisos do utilitário de discos"),
}
CACHE_PROTEGIDO = {"mesa_shader_cache", "mesa_shader_cache_db", "nvidia", "radv_builtin_shaders",
                   "fontconfig", "gstreamer-1.0", "gtk-3.0", "gtk-4.0", "xfce4", "sessions", "ibus",
                   "vscode-cpptools"}

FERRAMENTAS = [
    ("mintdrivers", "jockey", "Gerenciador de drivers", "Drivers de vídeo, Wi-Fi e microcódigo do processador"),
    ("mintsources", "software-properties", "Fontes de software", "Escolha o espelho mais rápido para baixar atualizações"),
    ("timeshift-launcher", "timeshift", "Timeshift", "Pontos de restauração do sistema"),
    ("mintupdate", "mintupdate", "Gerenciador de atualizações", "Atualizações do sistema e dos apps"),
    ("xfce4-taskmanager", "org.xfce.taskmanager", "Gerenciador de tarefas", "Veja o que está gastando CPU e RAM"),
    ("xfce4-session-settings", "org.xfce.session", "Sessão e inicialização", "Configurações de sessão do XFCE"),
    ("baobab", "baobab", "Analisador de disco", "Mapa visual do que ocupa espaço"),
]


CSS = b"""
.cartao { background-color: alpha(@theme_fg_color, 0.05); border: 1px solid alpha(@theme_fg_color, 0.08);
          border-radius: 14px; padding: 16px 18px; }
.cartao-titulo { font-size: 9pt; font-weight: bold; opacity: 0.65; letter-spacing: 1px; }
.cartao-valor  { font-size: 17pt; font-weight: 800; }
.cartao-sub    { font-size: 9pt; opacity: 0.7; }
.secao { font-size: 12pt; font-weight: 800; margin: 6px 4px 2px 4px; }
.intro { opacity: 0.75; }
.lista { background-color: alpha(@theme_fg_color, 0.04); border-radius: 14px;
         border: 1px solid alpha(@theme_fg_color, 0.08); }
.lista row { padding: 10px 14px; background: transparent; }
.lista row:not(:last-child) { border-bottom: 1px solid alpha(@theme_fg_color, 0.06); }
.linha-titulo { font-weight: bold; }
.linha-sub { font-size: 9pt; opacity: 0.68; }
.icone-redondo { background-color: alpha(#35a854, 0.18); color: #5fd17f; border-radius: 10px; padding: 8px; }
.botao-principal { background-image: linear-gradient(to bottom, #43c063, #2e9a4b); color: white;
                   font-weight: 800; font-size: 12pt; border-radius: 12px; padding: 10px 28px; border: none;
                   box-shadow: 0 2px 8px alpha(#2e9a4b, 0.45); }
.botao-principal:hover { background-image: linear-gradient(to bottom, #4fd06f, #34a854); }
.botao-principal:disabled { opacity: 0.45; }
.botao-principal label { color: white; }
.botao-secundario { border-radius: 12px; padding: 10px 18px; }
.ferramenta { border-radius: 14px; padding: 14px; }
switch { background-image: none; background-color: alpha(@theme_fg_color, 0.18); border: none;
         border-radius: 14px; min-width: 46px; min-height: 24px; padding: 2px; }
switch image { color: transparent; -gtk-icon-source: none; }
switch slider { background-image: none; background-color: white; border: none; border-radius: 50%;
                min-width: 22px; min-height: 22px; margin: 1px; box-shadow: 0 1px 3px alpha(black, 0.35); }
switch:checked { background-color: #35a854; }
levelbar trough { border-radius: 6px; min-height: 8px; }
levelbar block.filled { background-color: #43c063; border-radius: 6px; }
levelbar block.high { background-color: #e0a92e; border-radius: 6px; }
levelbar block.full { background-color: #e05a4f; border-radius: 6px; }
levelbar block { border: none; }
.barra-boot block.filled, .barra-boot block.low, .barra-boot block.high, .barra-boot block.full {
    background-color: #e0a92e; }
.barra-neutra block.filled, .barra-neutra block.low, .barra-neutra block.high, .barra-neutra block.full {
    background-color: #43c063; }
.grande { font-size: 22pt; font-weight: 800; }
.passo-atual { font-size: 11pt; opacity: 0.8; }
progressbar trough { min-height: 12px; border-radius: 6px; }
progressbar progress { min-height: 12px; border-radius: 6px; background-color: #43c063;
                       background-image: none; border: none; }
.terminal { font-family: monospace; font-size: 9pt; }
.terminal text { background-color: alpha(black, 0.35); color: #cfe8d5; }
.aviso-sim { background-color: alpha(#e0a92e, 0.2); border-radius: 8px; padding: 4px 10px;
             font-weight: bold; font-size: 9pt; }
.tag { border-radius: 8px; padding: 2px 9px; font-size: 8pt; font-weight: bold; }
.tag-pode { background-color: alpha(#35a854, 0.22); color: #6fdc8c; }
.tag-imp { background-color: alpha(#e0a92e, 0.22); color: #f0c060; }
.tag-opc { background-color: alpha(#4a90d9, 0.22); color: #8fbff0; }
.tag-lento { background-color: alpha(#e05a4f, 0.22); color: #f08a80; }
.status { opacity: 0.75; font-size: 9pt; }
stackswitcher button { padding: 4px 14px; }
"""


def classe(w, *nomes):
    for n in nomes:
        w.get_style_context().add_class(n)
    return w


def rotulo(texto="", *classes, xalign=0, wrap=False, chars=None):
    r = Gtk.Label(label=texto, xalign=xalign, wrap=wrap)
    if chars:
        r.set_max_width_chars(chars)
    return classe(r, *classes)


def tag(texto):
    cls = {"Pode desligar": "tag-pode", "Importante": "tag-imp", "Opcional": "tag-opc",
           "protegido": "tag-imp", "só o velho é limpo": "tag-pode", "em uso": "tag-imp",
           "reserva": "tag-opc", "antigo": "tag-pode", "aberto": "tag-opc", "maior ganho no HD": "tag-pode",
           "desativada": "tag-opc", "vale no próximo boot": "tag-opc", "HD": "tag-opc", "SSD": "tag-opc",
           "ótimo": "tag-pode", "um pouco fragmentado": "tag-imp", "fragmentado": "tag-lento",
           "recomendado": "tag-pode"}.get(texto, "tag-lento")
    t = rotulo(texto, "tag", cls)
    t.set_valign(Gtk.Align.CENTER)
    return t


def linha_lista(icone, titulo, sub, direita=None, tags=()):
    caixa = Gtk.Box(spacing=14)
    if icone:
        img = classe(Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.LARGE_TOOLBAR), "icone-redondo")
        img.set_valign(Gtk.Align.CENTER)
        caixa.pack_start(img, False, False, 0)
    textos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    topo = Gtk.Box(spacing=8)
    t = rotulo(titulo, "linha-titulo")
    t.set_ellipsize(3)
    topo.pack_start(t, False, False, 0)
    for tg in tags:
        if tg:
            topo.pack_start(tag(tg), False, False, 0)
    textos.pack_start(topo, False, False, 0)
    d = rotulo(sub or "", "linha-sub", wrap=True, chars=60)
    textos.pack_start(d, False, False, 0)
    caixa.pack_start(textos, True, True, 0)
    if direita is not None:
        direita.set_valign(Gtk.Align.CENTER)
        caixa.pack_end(direita, False, False, 0)
    row = Gtk.ListBoxRow(activatable=False)
    row.add(caixa)
    return row, d


def nova_lista():
    return classe(Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE), "lista")


def pagina_rolavel(conteudo):
    rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
    rol.add(conteudo)
    return rol


# ================================================================ disco (desfragmentação / TRIM)
FRAG_FILE = os.path.join(CASA, ".local/share/otimizador-mint/fragmentacao.txt")
DESFRAG_TIMER = "/etc/systemd/system/otimizador-mint-desfrag.timer"
DESFRAG_AUTO = "/var/lib/otimizador-mint/desfrag-auto.txt"
FS_OTIMIZAVEIS = ("ext4", "xfs", "btrfs")
FS_WINDOWS = ("ntfs", "ntfs3", "fuseblk", "exfat")


def listar_discos():
    """Sistemas de arquivos montados, com o disco físico de cada um (mesma regra do script)."""
    try:
        dados = json.loads(sh("findmnt", "-J", "-b", "-o", "TARGET,SOURCE,FSTYPE,SIZE,USE%",
                              "-t", ",".join(FS_OTIMIZAVEIS + FS_WINDOWS)) or "{}")
    except ValueError:
        return []
    vistos, lista = set(), []

    def andar(nos):
        for n in nos:
            yield n
            yield from andar(n.get("children", []))
    for m in andar(dados.get("filesystems", [])):
        origem = (m.get("source") or "").split("[")[0]
        alvo = m.get("target") or ""
        if not origem.startswith("/dev/") or origem in vistos or alvo in ("/boot", "/boot/efi", "/efi"):
            continue
        vistos.add(origem)
        disco = ""
        for linha in sh("lsblk", "-snro", "NAME,TYPE", origem).splitlines():
            partes = linha.split()
            if len(partes) == 2 and partes[1] == "disk":
                disco = partes[0]
        if not disco:
            continue

        def ler(arq, padrao="0"):
            try:
                with open(f"/sys/block/{disco}/{arq}") as f:
                    return f.read().strip()
            except OSError:
                return padrao
        try:
            info = json.loads(sh("lsblk", "-dJo", "MODEL,TRAN", f"/dev/{disco}"))["blockdevices"][0]
        except (ValueError, KeyError, IndexError):
            info = {}
        tran = (info.get("tran") or "").strip()
        modelo = (info.get("model") or "").strip()
        lista.append({
            "alvo": alvo, "tipo": m.get("fstype", ""), "origem": origem, "disco": disco,
            "modelo": modelo or f"disco {disco}", "tamanho": int(m.get("size") or 0),
            "uso": (m.get("use%") or "").rstrip("%"), "hd": ler("queue/rotational") == "1",
            "externo": tran == "usb" or ler("removable") == "1",
        })
    lista.sort(key=lambda d: (d["alvo"] != "/", d["alvo"]))
    return lista


def ler_fragmentacao():
    """{ponto: (tipo, pontuação, data)} da última análise feita pela janela."""
    res = {}
    try:
        with open(FRAG_FILE) as f:
            for linha in f:
                p = linha.strip().split("|")
                if len(p) == 4:
                    res[p[0]] = (p[1], int(p[2]), int(p[3]))
    except (OSError, ValueError):
        pass
    return res


def frag_nivel(tipo, pont):
    lim1, lim2 = (10, 30) if tipo == "xfs" else (30, 55)
    if pont <= lim1:
        return "ótimo", "não precisa desfragmentar"
    if pont <= lim2:
        return "um pouco fragmentado", "desfragmentar ajuda pouco"
    return "fragmentado", "vale desfragmentar"


def estado_timer(unidade):
    """(ligado, último, próximo) de um timer do systemd, com datas já formatadas."""
    ligado = sh("systemctl", "is-enabled", unidade).strip() == "enabled"
    props = dict(l.split("=", 1) for l in sh("systemctl", "show", unidade, "-p", "LastTriggerUSec",
                                                "-p", "NextElapseUSecRealtime").splitlines() if "=" in l)

    def data(v):
        v = (v or "").strip()
        if not v or v in ("n/a", "0"):
            return ""
        partes = v.split()
        # "Mon 2026-12-14 01:27:48 -03" -> "14/12 às 01:27"
        try:
            a, mes, dia = partes[1].split("-")
            return f"{dia}/{mes} às {partes[2][:5]}"
        except (IndexError, ValueError):
            return v
    return ligado, data(props.get("LastTriggerUSec")), data(props.get("NextElapseUSecRealtime"))


def desfrag_auto():
    """None (desligado) | 'weekly' | 'monthly', mais o último resultado do automático."""
    freq = None
    try:
        with open(DESFRAG_TIMER) as f:
            for linha in f:
                if linha.startswith("OnCalendar="):
                    freq = linha.split("=", 1)[1].strip()
    except OSError:
        pass
    ultimo = ""
    try:
        with open(DESFRAG_AUTO) as f:
            linhas = [l.strip().split("|") for l in f if l.count("|") >= 3]
        if linhas:
            quando = time.strftime("%d/%m", time.localtime(int(linhas[-1][0])))
            ultimo = f"Última verificação em {quando}: " + "; ".join(f"{l[1]} {l[3]}" for l in linhas)
    except (OSError, ValueError):
        pass
    return freq, ultimo


def na_tomada():
    for f in glob.glob("/sys/class/power_supply/*/online"):
        try:
            if open(f).read().strip() == "1":
                return True
        except OSError:
            pass
    return not glob.glob("/sys/class/power_supply/BAT*")   # desktop sem bateria: sempre na tomada


# ================================================================ janela
class Janela(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app)
        self.sis = detectar()
        self.perfil = "4gb" if self.sis["mem_total"] <= 6_000_000 else "8gb"
        self.switches, self.descs, self.passos = {}, {}, {}
        self.processo = None
        self.liberado = None
        self.voltar_aba = "otimizar"
        self.boot = None
        self.espaco_carregado = False
        self.disco_lido = False
        self.cpu_ant = ler_cpu()
        self.proc_ant = ler_processos()
        GLib.timeout_add_seconds(3, self._tick_monitor)

        area = Gdk.Display.get_default().get_monitor(0).get_workarea()
        self.set_default_size(min(1040, area.width - 40), min(740, area.height - 50))
        icone = os.path.join(AQUI, "otimizador-mint.svg")
        if os.path.exists(icone):
            self.set_icon_from_file(icone)
        else:
            self.set_icon_name("otimizador-mint")

        self.abas = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, transition_duration=200)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=250)
        self.stack.add_named(self._pagina_inicio(), "inicio")
        self.stack.add_named(self._pagina_progresso(), "progresso")
        self.abas.add_titled(self.stack, "otimizar", "Otimizar")
        self.abas.add_titled(self._pagina_monitor(), "monitor", "Monitor")
        self.abas.add_titled(self._pagina_navegador(), "navegador", "Navegador")
        self.abas.add_titled(self._pagina_inicializacao(), "inicializacao", "Inicialização")
        self.abas.add_titled(self._pagina_servicos(), "servicos", "Serviços")
        self.abas.add_titled(self._pagina_espaco(), "espaco", "Espaço")
        self.abas.add_titled(self._pagina_disco(), "disco", "Disco")
        self.abas.add_titled(self._pagina_sistema(), "sistema", "Sistema")
        self.abas.connect("notify::visible-child-name", self._trocou_aba)
        self.add(self.abas)
        self._montar_cabecalho()

        self._aplicar_perfil()
        self.atualizar_cartoes()
        threading.Thread(target=self._carregar_boot, daemon=True).start()

    # ------------------------------------------------ cabeçalho
    def _montar_cabecalho(self):
        hb = Gtk.HeaderBar(show_close_button=True)
        sw = Gtk.StackSwitcher(stack=self.abas)
        hb.set_custom_title(sw)
        self.set_titlebar(hb)
        if SIMULAR:
            hb.pack_start(classe(Gtk.Label(label="SIMULAÇÃO"), "aviso-sim"))

    def _trocou_aba(self, *_):
        aba = self.abas.get_visible_child_name()
        if aba == "espaco" and not self.espaco_carregado:
            self.analisar_espaco()
        if aba == "monitor":
            self._tick_monitor()
            if not self.disco_lido:
                self._ler_saude_disco()
        if aba == "sistema":
            self._mostrar_historico()
        if aba == "navegador":
            self._ler_navegadores()
        if aba == "disco":
            self._ler_discos()

    # ================================================ ABA OTIMIZAR
    def _cartao(self, titulo, icone, barra=True):
        c = classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6), "cartao")
        topo = Gtk.Box(spacing=8)
        img = Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.MENU)
        img.set_opacity(0.7)
        topo.pack_start(img, False, False, 0)
        topo.pack_start(rotulo(titulo.upper(), "cartao-titulo"), False, False, 0)
        valor = rotulo("", "cartao-valor")
        sub = rotulo("", "cartao-sub")
        c.pack_start(topo, False, False, 0)
        c.pack_start(valor, False, False, 0)
        b = None
        if barra:
            b = Gtk.LevelBar(min_value=0, max_value=1)
            b.add_offset_value("high", 0.75)
            b.add_offset_value("full", 0.9)
            c.pack_start(b, False, False, 2)
        c.pack_start(sub, False, False, 0)
        return c, valor, sub, b

    def _pagina_inicio(self):
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=22)
        grade = Gtk.Grid(column_spacing=14, column_homogeneous=True)
        c1, self.v_ram, self.s_ram, self.b_ram = self._cartao("Memória", "media-flash-symbolic")
        c2, self.v_disco, self.s_disco, self.b_disco = self._cartao("Disco", "drive-harddisk-symbolic")
        c3, self.v_lixo, self.s_lixo, _ = self._cartao("Lixo encontrado", "user-trash-symbolic", False)
        c4, self.v_boot, self.s_boot, _ = self._cartao("Tempo de boot", "system-reboot-symbolic", False)
        for i, c in enumerate((c1, c2, c3, c4)):
            grade.attach(c, i, 0, 1, 1)
        raiz.pack_start(grade, False, False, 0)

        perfil = Gtk.Box(spacing=10)
        perfil.pack_start(rotulo(f"{self.sis['distro']} · XFCE", "intro"), False, False, 0)
        caixa = classe(Gtk.Box(), "linked")
        self.bt4 = Gtk.RadioButton.new_with_label(None, "4 GB")
        self.bt8 = Gtk.RadioButton.new_with_label_from_widget(self.bt4, "8 GB")
        for b in (self.bt4, self.bt8):
            b.set_mode(False)
            b.connect("toggled", self._trocou_perfil)
            caixa.pack_start(b, False, False, 0)
        (self.bt4 if self.perfil == "4gb" else self.bt8).set_active(True)
        perfil.pack_end(caixa, False, False, 0)
        perfil.pack_end(rotulo("Perfil de RAM", "intro"), False, False, 0)
        raiz.pack_start(perfil, False, False, 0)

        colunas = Gtk.Box(spacing=18, homogeneous=True)
        colunas.pack_start(self._lista_itens("Limpeza", "limpeza"), True, True, 0)
        colunas.pack_start(self._lista_itens("Desempenho", "desempenho"), True, True, 0)
        raiz.pack_start(pagina_rolavel(colunas), True, True, 0)

        rodape = Gtk.Box(spacing=10)
        desfazer = classe(Gtk.Button(label="Desfazer otimizações"), "flat")
        desfazer.connect("clicked", self._desfazer)
        rapida = classe(Gtk.Button(label="Só limpeza rápida"), "botao-secundario")
        rapida.connect("clicked", lambda *_: self.iniciar(["apt", "cache", "journal", "flatpak", "temp"]))
        otimizar = classe(Gtk.Button(), "botao-principal")
        cb = Gtk.Box(spacing=8)
        cb.pack_start(Gtk.Image.new_from_icon_name("starred-symbolic", Gtk.IconSize.BUTTON), False, False, 0)
        cb.pack_start(Gtk.Label(label="Otimizar agora"), False, False, 0)
        otimizar.add(cb)
        otimizar.connect("clicked", lambda *_: self.iniciar([i for i, s in self.switches.items() if s.get_active()]))
        rodape.pack_start(desfazer, False, False, 0)
        rodape.pack_end(otimizar, False, False, 0)
        rodape.pack_end(rapida, False, False, 0)
        raiz.pack_end(rodape, False, False, 0)
        return raiz

    def _lista_itens(self, titulo, grupo):
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        caixa.pack_start(rotulo(titulo, "secao"), False, False, 0)
        lista = nova_lista()
        for iid, g, icone, nome, _d, _p, visivel in ITENS:
            if g != grupo or not visivel(self.sis):
                continue
            sw = Gtk.Switch()
            row, d = linha_lista(icone, nome, "", sw, (REINICIO.get(iid, ""),))
            row.set_activatable(True)
            lista.add(row)
            self.switches[iid] = sw
            self.descs[iid] = d
        lista.connect("row-activated", lambda _l, r: self._alternar(r))
        caixa.pack_start(lista, False, False, 0)
        return caixa

    def _alternar(self, row):
        for iid, sw in self.switches.items():
            if sw.get_ancestor(Gtk.ListBoxRow) is row:
                sw.set_active(not sw.get_active())

    def _trocou_perfil(self, botao):
        if botao.get_active():
            self.perfil = "4gb" if botao is self.bt4 else "8gb"
            self._aplicar_perfil()

    def _aplicar_perfil(self):
        for item in ITENS:
            iid = item[0]
            if iid in self.switches:
                self.switches[iid].set_active(item[5](self.perfil, self.sis))
                self.descs[iid].set_text(descricao(iid, self.perfil, self.sis))

    def atualizar_cartoes(self):
        s = detectar()
        self.sis.update(s)
        uso = s["mem_usada"] / s["mem_total"]
        self.v_ram.set_text(f"{gb(s['mem_usada'])} / {gb(s['mem_total'])} GB")
        self.s_ram.set_text(f"{uso:.0%} em uso" + (" · zram ativo" if s["zram"] else ""))
        self.b_ram.set_value(uso)
        self.v_disco.set_text(f"{humano(s['disco_livre'])} livres")
        self.s_disco.set_text(f"de {humano(s['disco_total'])} · {'HD' if s['hd'] else 'SSD'}")
        self.b_disco.set_value(1 - s["disco_livre"] / s["disco_total"])
        self.v_lixo.set_text("calculando…")
        self.s_lixo.set_text("caches, logs e lixeira\n(só o velho é apagado)")
        threading.Thread(target=lambda: GLib.idle_add(self.v_lixo.set_text, humano(estimar_lixo())),
                         daemon=True).start()

    # ================================================ progresso (comum a todas as abas)
    def _pagina_progresso(self):
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=28)
        topo = Gtk.Box(spacing=16)
        self.p_icone = Gtk.Spinner(active=True)
        self.p_icone.set_size_request(40, 40)
        self.p_img_ok = classe(Gtk.Image.new_from_icon_name("emblem-ok-symbolic", Gtk.IconSize.DIALOG), "icone-redondo")
        self.p_img_ok.set_no_show_all(True)
        textos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.p_titulo = rotulo("Otimizando…", "grande")
        self.p_atual = rotulo("", "passo-atual", wrap=True)
        textos.pack_start(self.p_titulo, False, False, 0)
        textos.pack_start(self.p_atual, False, False, 0)
        topo.pack_start(self.p_icone, False, False, 0)
        topo.pack_start(self.p_img_ok, False, False, 0)
        topo.pack_start(textos, True, True, 0)
        raiz.pack_start(topo, False, False, 0)
        self.p_barra = Gtk.ProgressBar()
        raiz.pack_start(self.p_barra, False, False, 4)
        self.p_passos = nova_lista()
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        rol.add(self.p_passos)
        raiz.pack_start(rol, True, True, 0)
        exp = Gtk.Expander(label="Ver detalhes")
        self.p_texto = classe(Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                                           wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=10, top_margin=8),
                              "terminal")
        rol2 = Gtk.ScrolledWindow(min_content_height=170)
        rol2.add(self.p_texto)
        exp.add(rol2)
        raiz.pack_start(exp, False, False, 0)
        rodape = Gtk.Box(spacing=10)
        self.p_reiniciar = classe(Gtk.Button(label="Reiniciar o PC"), "botao-secundario")
        self.p_reiniciar.connect("clicked", self._reiniciar)
        self.p_voltar = classe(Gtk.Button(label="Voltar"), "botao-principal")
        self.p_voltar.connect("clicked", self._voltar)
        rodape.pack_end(self.p_voltar, False, False, 0)
        rodape.pack_end(self.p_reiniciar, False, False, 0)
        raiz.pack_end(rodape, False, False, 0)
        return raiz

    def _linha_passo(self, iid):
        caixa = Gtk.Box(spacing=12)
        pilha = Gtk.Stack()
        espera = Gtk.Image.new_from_icon_name("content-loading-symbolic", Gtk.IconSize.BUTTON)
        espera.set_opacity(0.35)
        pilha.add_named(espera, "espera")
        pilha.add_named(Gtk.Spinner(active=True), "rodando")
        pilha.add_named(Gtk.Image.new_from_icon_name("emblem-ok-symbolic", Gtk.IconSize.BUTTON), "ok")
        caixa.pack_start(pilha, False, False, 0)
        caixa.pack_start(rotulo(NOMES.get(iid, iid)), True, True, 0)
        row = Gtk.ListBoxRow()
        row.add(caixa)
        self.p_passos.add(row)
        self.passos[iid] = pilha

    def iniciar(self, itens, modo="executar", extra=None, purgar=False, manter=False):
        """modo: executar (itens) | reverter | desinstalar | servicos (extra = 'desligar:x ligar:y')"""
        if modo == "executar" and not itens:
            return
        if modo == "executar":
            ordem = [i[0] for i in ITENS]
            itens = sorted(itens, key=lambda i: ordem.index(i) if i in ordem else len(ordem))
            if "lixeira" in itens and not SIMULAR and not self._confirmar(
                    "Esvaziar a lixeira?", "Os arquivos da lixeira serão apagados para sempre."):
                return
        self.voltar_aba = self.abas.get_visible_child_name()
        for row in self.p_passos.get_children():
            self.p_passos.remove(row)
        self.passos = {}
        unico = None if modo == "executar" else modo
        for iid in ([unico] if unico else itens):
            self._linha_passo(iid)
        self.p_passos.show_all()
        self.p_texto.get_buffer().set_text("")
        self.p_titulo.set_text({"executar": "Otimizando…", "reverter": "Desfazendo…",
                                "desinstalar": "Desinstalando…", "servicos": "Aplicando…"}[modo])
        sem_senha = (modo == "executar" and all(i in SEM_SENHA for i in itens)) or (modo == "desinstalar" and manter)
        self.manter_ajustes = manter
        self.p_atual.set_text("Simulando…" if SIMULAR else
                              "Trabalhando…" if sem_senha else "Aguardando a senha de administrador…")
        self.p_barra.set_fraction(0)
        self.p_icone.show()
        self.p_icone.start()
        self.p_img_ok.hide()
        self.p_voltar.set_sensitive(False)
        self.p_reiniciar.hide()
        self.liberado = None
        self.falhas = []
        self.modo = modo
        self.itens_rodando = list(itens)
        self.atual = unico
        if unico:
            self.passos[unico].set_visible_child_name("rodando")
        self.abas.set_visible_child_name("otimizar")
        self.stack.set_visible_child_name("progresso")

        argv = [SCRIPT, "--perfil", self.perfil]
        if modo == "reverter":
            argv += ["--reverter"] + (["--purgar"] if purgar else [])
        elif modo == "desinstalar":
            argv += ["--desinstalar"] + (["--purgar"] if purgar else []) + (["--manter-ajustes"] if manter else [])
        elif modo == "servicos":
            argv += ["--servicos", extra]
        else:
            argv += ["--executar", " ".join(itens)]
        if SIMULAR:
            argv.append("--simular")
        self.processo = Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_PIPE
                                           | Gio.SubprocessFlags.STDERR_MERGE | Gio.SubprocessFlags.STDIN_PIPE)
        self.processo.get_stdin_pipe().close()
        self.leitor = Gio.DataInputStream.new(self.processo.get_stdout_pipe())
        self.leitor.read_line_async(GLib.PRIORITY_DEFAULT, None, self._linha)

    def _linha(self, leitor, res):
        try:
            linha, _ = leitor.read_line_finish_utf8(res)
        except GLib.Error:
            linha = None
        if linha is None:
            self.processo.wait_async(None, self._terminou)
            return
        linha = ANSI.sub("", linha)
        if linha.startswith("@@PROGRESSO"):
            _, n, total, iid = linha.split(maxsplit=3)
            if self.atual in self.passos:
                self.passos[self.atual].set_visible_child_name("ok")
            self.atual = iid
            if iid in self.passos:
                self.passos[iid].set_visible_child_name("rodando")
            self.p_barra.set_fraction((int(n) - 1) / int(total))
            self.p_atual.set_text(f"Passo {n} de {total}: {NOMES.get(iid, iid)}")
        elif linha.startswith("@@LIBERADO"):
            self.liberado = int(linha.split()[1])
        elif linha.startswith("@@FALHA"):
            item, _, cmd = linha[8:].partition("|")
            self.falhas.append((item, cmd))
        elif linha.startswith("@@ERRO"):
            self.p_atual.set_text(linha[7:])
        elif not linha.startswith("@@"):
            buf = self.p_texto.get_buffer()
            buf.insert(buf.get_end_iter(), linha + "\n")
            self.p_texto.scroll_to_iter(buf.get_end_iter(), 0, False, 0, 0)
            if linha.startswith("==> ") and self.modo != "executar":
                self.p_atual.set_text(linha[4:])
        leitor.read_line_async(GLib.PRIORITY_DEFAULT, None, self._linha)

    def _terminou(self, proc, res):
        proc.wait_finish(res)
        codigo = proc.get_exit_status()
        ok = codigo == 0
        self.p_icone.stop()
        self.p_icone.hide()
        self.p_voltar.set_sensitive(True)
        if ok:
            if self.atual in self.passos:
                self.passos[self.atual].set_visible_child_name("ok")
            self.p_barra.set_fraction(1)
            self.p_img_ok.show()
            self.p_titulo.set_text("Pronto!" + (" (simulação)" if SIMULAR else ""))
            msg = "Tudo certo."
            if self.liberado is not None and self.liberado > 0:
                msg = f"{self.liberado} MB liberados no disco."
            self.p_atual.set_text(msg + " " + self._aviso_reinicio())
            self.p_reiniciar.set_visible(self._precisa_reiniciar())
        elif codigo == 2 and self.falhas:
            if self.atual in self.passos:
                self.passos[self.atual].set_visible_child_name("ok")
            for item, _cmd in self.falhas:
                if item in self.passos and not self.passos[item].get_child_by_name("falhou"):
                    img = Gtk.Image.new_from_icon_name("dialog-warning-symbolic", Gtk.IconSize.BUTTON)
                    img.show()
                    self.passos[item].add_named(img, "falhou")
                    self.passos[item].set_visible_child_name("falhou")
            self.p_barra.set_fraction(1)
            nomes = sorted({NOMES.get(i, i) for i, _c in self.falhas})
            self.p_titulo.set_text("Concluído com problemas")
            self.p_atual.set_text("Não funcionou: " + ", ".join(nomes) + ". Abra “Ver detalhes” para ver o erro.")
            self.p_reiniciar.set_visible(self._precisa_reiniciar())
        else:
            self.p_titulo.set_text("Não foi possível concluir")
            if not self.p_atual.get_text() or self.p_atual.get_text().startswith(("Aguard", "Passo", "Simul")):
                self.p_atual.set_text("Veja os detalhes abaixo.")
        if self.modo == "desinstalar" and codigo in (0, 2) and not SIMULAR:
            self.desinstalado = True
            self.p_titulo.set_text("Otimizador Mint desinstalado" + ("" if ok else " (com avisos)"))
            self.p_voltar.set_label("Fechar")
        if CAPTURA and getattr(self, "_cap_fim", None):
            GLib.timeout_add(600, self._cap_fim)

    def _precisa_reiniciar(self):
        if self.modo == "reverter" or (self.modo == "desinstalar" and not self.manter_ajustes):
            return True
        return self.modo == "executar" and any(i in REINICIO for i in self.itens_rodando)

    def _aviso_reinicio(self):
        if self.modo == "desinstalar":
            fim = "Ele não aparece mais no menu."
            return fim if self.manter_ajustes else fim + " Reinicie o PC para a memória e o boot voltarem ao padrão."
        if self.modo == "reverter":
            return "Reinicie o PC para a memória e o boot voltarem ao padrão."
        if self.modo == "servicos":
            return "Já está valendo. O boot mais rápido você nota na próxima vez que ligar o PC."
        if self._precisa_reiniciar():
            quais = ", ".join(f"“{NOMES[i]}”" for i in self.itens_rodando if i in REINICIO)
            return f"Já está valendo. Só {quais} aparece no próximo boot: reinicie quando quiser."
        return "Já está valendo: não precisa reiniciar."

    def _voltar(self, *_):
        if getattr(self, "desinstalado", False):
            self.get_application().quit()
            return
        self.stack.set_visible_child_name("inicio")
        self.atualizar_cartoes()
        if self.voltar_aba == "servicos":
            self._ler_servicos()
        if self.voltar_aba == "navegador":
            self._ler_navegadores()
        if self.voltar_aba == "disco":
            self._ler_discos()
        self.abas.set_visible_child_name(self.voltar_aba)

    def _confirmar(self, titulo, texto):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.YES_NO, text=titulo)
        d.format_secondary_text(texto)
        r = d.run()
        d.destroy()
        return r == Gtk.ResponseType.YES

    def _desfazer(self, *_):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.NONE, text="Desfazer as otimizações?")
        d.format_secondary_text("Volta memória, disco, boot, efeitos visuais e serviços ao padrão do Mint e "
                                "desliga zram, earlyoom, preload e TLP.\nArquivos apagados na limpeza não voltam.")
        purgar = Gtk.CheckButton(label="Desinstalar também esses programas")
        d.get_message_area().pack_start(purgar, False, False, 0)
        purgar.show()
        d.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        classe(d.add_button("Desfazer", Gtk.ResponseType.OK), "destructive-action")
        r = d.run()
        p = purgar.get_active()
        d.destroy()
        if r == Gtk.ResponseType.OK:
            self.iniciar([], modo="reverter", purgar=p)

    def _desinstalar(self, *_):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.NONE, text="Desinstalar o Otimizador Mint?")
        d.format_secondary_text("O programa sai do computador e do menu, junto com os logs e o histórico.")
        area = d.get_message_area()
        desfazer = Gtk.RadioButton.new_with_label(None, "Desfazer as otimizações (volta tudo ao padrão do Mint)")
        manter = Gtk.RadioButton.new_with_label_from_widget(desfazer, "Manter as otimizações (o PC continua otimizado)")
        purgar = Gtk.CheckButton(label="Remover também zram, earlyoom, preload e TLP")
        purgar.set_margin_start(24)
        manter.connect("toggled", lambda b: purgar.set_sensitive(not b.get_active()))
        for w in (desfazer, purgar, manter):
            area.pack_start(w, False, False, 0)
            w.show()
        d.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        classe(d.add_button("Desinstalar", Gtk.ResponseType.OK), "destructive-action")
        r = d.run()
        m, p = manter.get_active(), purgar.get_active()
        d.destroy()
        if r == Gtk.ResponseType.OK:
            self.iniciar([], modo="desinstalar", purgar=p and not m, manter=m)

    def _reiniciar(self, *_):
        if self._confirmar("Reiniciar agora?", "Salve o que estiver aberto antes."):
            subprocess.Popen(["systemctl", "reboot"])

    # ================================================ boot (usado em várias abas)
    def _carregar_boot(self):
        total, blame = analisar_boot()
        GLib.idle_add(self._mostrar_boot, total, blame)

    def _mostrar_boot(self, total, blame):
        self.boot = (total, dict((u, t) for t, u in blame))
        self.v_boot.set_text(fmt_seg(total) if total else "—")
        lento = total > 45
        self.s_boot.set_text(("Lento: veja as abas Serviços e\nInicialização" if lento else "Boot rápido")
                             if total else "não foi possível medir")
        self.sis_boot_total.set_text(fmt_seg(total) if total else "—")
        for f in self.sis_boot_lista.get_children():
            self.sis_boot_lista.remove(f)
        maior = blame[0][0] if blame else 1
        for t, u in blame[:8]:
            barra = classe(Gtk.LevelBar(min_value=0, max_value=1, value=t / maior), "barra-boot")
            barra.set_size_request(160, -1)
            caixa = Gtk.Box(spacing=10)
            caixa.pack_start(barra, False, False, 0)
            r = rotulo(fmt_seg(t), "linha-titulo", xalign=1)
            r.set_width_chars(7)
            caixa.pack_start(r, False, False, 0)
            row, _ = linha_lista(None, u.replace(".service", ""), self._explicar_unidade(u), caixa)
            self.sis_boot_lista.add(row)
        self.sis_boot_lista.show_all()
        self._ler_servicos()
        return False

    @staticmethod
    def _explicar_unidade(u):
        for chave, nome, _e, _un, conta in SERVICOS:
            if u in conta:
                return f"{nome}: pode ser desligado na aba Serviços"
        dicas = {"dev-": "Disco sendo reconhecido (HD é mais lento que SSD)",
                 "accounts-daemon": "Contas de usuário (necessário)",
                 "thermald": "Controle de temperatura (Intel)",
                 "power-profiles-daemon": "Perfis de energia",
                 "polkit": "Permissões de administrador (necessário)",
                 "udisks2": "Pendrives e discos (necessário)",
                 "systemd-journal-flush": "Gravação dos logs (fica mais rápido limpando os logs)",
                 "snapd": "Snap", "plymouth": "Tela de carregamento",
                 "apt-daily": "Verificação de atualizações", "fwupd": "Atualização de firmware"}
        for k, v in dicas.items():
            if u.startswith(k):
                return v
        return "Serviço do sistema"

    # ================================================ ABA INICIALIZAÇÃO
    def _pagina_inicializacao(self):
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22)
        raiz.pack_start(rotulo("Programas que abrem junto com o sistema", "secao"), False, False, 0)
        raiz.pack_start(rotulo("Cada programa a menos aqui deixa o login mais rápido e sobra mais RAM. "
                               "As mudanças valem a partir do próximo login e não precisam de senha.",
                               "intro", wrap=True), False, False, 0)
        self.ini_lista = nova_lista()
        raiz.pack_start(pagina_rolavel(self.ini_lista), True, True, 0)
        rodape = Gtk.Box(spacing=10)
        self.ini_status = rotulo("", "status")
        rodape.pack_start(self.ini_status, True, True, 0)
        b = classe(Gtk.Button(label="Abrir configurações do XFCE"), "botao-secundario")
        b.connect("clicked", lambda *_: lancar(["xfce4-session-settings"]))
        rodape.pack_end(b, False, False, 0)
        raiz.pack_end(rodape, False, False, 0)
        self._ler_autostart()
        return raiz

    def _ler_autostart(self):
        pastas = ["/etc/xdg/autostart", os.path.join(CASA, ".config/autostart")]
        arquivos, sistema = {}, {}
        for f in (os.listdir(pastas[0]) if os.path.isdir(pastas[0]) else []):
            sistema[f] = os.path.join(pastas[0], f)
        for p in pastas:
            if os.path.isdir(p):
                for f in os.listdir(p):
                    if f.endswith(".desktop"):
                        arquivos[f] = os.path.join(p, f)   # o do usuário sobrescreve o do sistema
        entradas = []
        for nome_arq, caminho in arquivos.items():
            kf = GLib.KeyFile()
            try:
                kf.load_from_file(caminho, GLib.KeyFileFlags.KEEP_TRANSLATIONS)
            except GLib.Error:
                continue
            g = "Desktop Entry"
            base_kf = None
            if nome_arq in sistema and caminho != sistema[nome_arq]:
                base_kf = GLib.KeyFile()
                try:
                    base_kf.load_from_file(sistema[nome_arq], GLib.KeyFileFlags.KEEP_TRANSLATIONS)
                except GLib.Error:
                    base_kf = None

            def ler(chave, loc=True):
                for k in (kf, base_kf):
                    if k is None:
                        continue
                    try:
                        v = k.get_locale_string(g, chave, None) if loc else k.get_string(g, chave)
                        if v:
                            return v
                    except GLib.Error:
                        pass
                return ""
            only, notin = ler("OnlyShowIn", False), ler("NotShowIn", False)
            if (only and "XFCE" not in only.split(";")) or "XFCE" in notin.split(";"):
                continue
            ativo = ler("Hidden", False).lower() != "true"
            stem = nome_arq[:-8]
            etiqueta, dica = AUTOSTART_DICAS.get(stem, ("", ""))
            entradas.append((ordem_tag(etiqueta), ler("Name") or stem, ler("Comment"), dica, etiqueta,
                             ler("Icon", False) or "application-x-executable", ativo, nome_arq, caminho))
        entradas.sort(key=lambda e: (e[0], e[1].lower()))
        for row in self.ini_lista.get_children():
            self.ini_lista.remove(row)
        tema = Gtk.IconTheme.get_default()
        ativos = 0
        for _o, nome, comentario, dica, etiqueta, icone, ativo, nome_arq, caminho in entradas:
            sw = Gtk.Switch(active=ativo)
            ativos += ativo
            if icone.startswith("/") or not tema.has_icon(icone):
                icone = "application-x-executable"
            row, _ = linha_lista(icone, nome, dica or comentario, sw, (etiqueta,))
            sw.connect("notify::active", self._alternar_autostart, nome_arq, caminho, nome)
            self.ini_lista.add(row)
        self.ini_lista.show_all()
        self.ini_status.set_text(f"{ativos} de {len(entradas)} programas iniciam com o sistema.")

    def _alternar_autostart(self, sw, _p, nome_arq, origem, nome):
        destino_dir = os.path.join(CASA, ".config/autostart")
        destino = os.path.join(destino_dir, nome_arq)
        kf = GLib.KeyFile()
        try:
            kf.load_from_file(destino if os.path.exists(destino) else origem,
                              GLib.KeyFileFlags.KEEP_COMMENTS | GLib.KeyFileFlags.KEEP_TRANSLATIONS)
            kf.set_boolean("Desktop Entry", "Hidden", not sw.get_active())
            if SIMULAR:
                msg = f"[simulação] {nome}: {'ligaria' if sw.get_active() else 'desligaria'}"
            else:
                os.makedirs(destino_dir, exist_ok=True)
                kf.save_to_file(destino)
                msg = f"{nome} {'ligado' if sw.get_active() else 'desligado'}. Vale a partir do próximo login."
        except GLib.Error as e:
            msg = f"Erro ao salvar {nome}: {e.message}"
        self.ini_status.set_text(msg)

    # ================================================ ABA SERVIÇOS
    def _pagina_servicos(self):
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22)
        raiz.pack_start(rotulo("Serviços em segundo plano", "secao"), False, False, 0)
        raiz.pack_start(rotulo("Só aparecem aqui serviços que podem ser desligados com segurança. "
                               "Desligue os que você não usa: o boot fica mais rápido e sobra RAM. "
                               "Dá para religar a qualquer momento.", "intro", wrap=True), False, False, 0)
        self.serv_lista = nova_lista()
        raiz.pack_start(pagina_rolavel(self.serv_lista), True, True, 0)
        rodape = Gtk.Box(spacing=10)
        self.serv_status = rotulo("", "status")
        rodape.pack_start(self.serv_status, True, True, 0)
        self.serv_aplicar = classe(Gtk.Button(label="Aplicar mudanças"), "botao-principal")
        self.serv_aplicar.connect("clicked", self._aplicar_servicos)
        rodape.pack_end(self.serv_aplicar, False, False, 0)
        raiz.pack_end(rodape, False, False, 0)
        self.serv_switches = {}
        self.serv_original = {}
        return raiz

    def _ler_servicos(self):
        for row in self.serv_lista.get_children():
            self.serv_lista.remove(row)
        self.serv_switches.clear()
        self.serv_original.clear()
        tempos = self.boot[1] if self.boot else {}
        for chave, nome, expl, unidades, conta in SERVICOS:
            estados = [sh("systemctl", "is-enabled", u).strip() for u in unidades]
            if all(e in ("", "not-found") or "No such file" in e for e in estados):
                continue                       # nenhuma parte do grupo existe neste PC
            # "ligado" se qualquer parte do grupo ainda inicia no boot
            ligado = any(e in ("enabled", "enabled-runtime") for e in estados)
            gasto = sum(tempos.get(u, 0) for u in conta)
            etiqueta = f"atrasa o boot {fmt_seg(gasto)}" if gasto >= 1 else ""
            sw = Gtk.Switch(active=ligado)
            row, _ = linha_lista("system-run-symbolic", nome, expl, sw, (etiqueta,))
            sw.connect("notify::active", lambda *_: self._serv_mudou())
            self.serv_lista.add(row)
            self.serv_switches[chave] = sw
            self.serv_original[chave] = ligado
        self.serv_lista.show_all()
        self._serv_mudou()

    def _serv_mudou(self):
        mud = [k for k, sw in self.serv_switches.items() if sw.get_active() != self.serv_original[k]]
        self.serv_aplicar.set_sensitive(bool(mud))
        self.serv_status.set_text(f"{len(mud)} mudança(s) para aplicar." if mud else
                                  "Ligado = inicia com o sistema. Desligar já vale na hora, sem reiniciar.")

    def _aplicar_servicos(self, *_):
        partes = [("ligar:" if sw.get_active() else "desligar:") + k
                  for k, sw in self.serv_switches.items() if sw.get_active() != self.serv_original[k]]
        if partes:
            self.iniciar([], modo="servicos", extra=" ".join(partes))

    # ================================================ ABA ESPAÇO
    def _pagina_espaco(self):
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22)
        topo = Gtk.Box(spacing=10)
        topo.pack_start(rotulo("Para onde foi o espaço do disco", "secao"), False, False, 0)
        self.esp_spinner = Gtk.Spinner()
        topo.pack_start(self.esp_spinner, False, False, 0)
        b = classe(Gtk.Button(label="Analisar de novo"), "botao-secundario")
        b.connect("clicked", lambda *_: self.analisar_espaco())
        topo.pack_end(b, False, False, 0)
        if shutil.which("baobab"):
            b2 = classe(Gtk.Button(label="Mapa visual (baobab)"), "botao-secundario")
            b2.connect("clicked", lambda *_: lancar(["baobab", CASA]))
            topo.pack_end(b2, False, False, 0)
        raiz.pack_start(topo, False, False, 0)

        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.esp_listas = {}
        for chave, titulo in (("pastas", "Maiores pastas da sua pasta pessoal"),
                              ("grandes", "Arquivos grandes (mais de 500 MB)"),
                              ("cache", "Cache de cada programa"),
                              ("kernels", "Kernels instalados")):
            conteudo.pack_start(rotulo(titulo, "secao"), False, False, 0)
            lista = nova_lista()
            self.esp_listas[chave] = lista
            conteudo.pack_start(lista, False, False, 0)
        raiz.pack_start(pagina_rolavel(conteudo), True, True, 0)
        return raiz

    def analisar_espaco(self):
        self.espaco_carregado = True
        self.esp_spinner.start()
        for lista in self.esp_listas.values():
            for row in lista.get_children():
                lista.remove(row)
            lista.add(linha_lista(None, "Analisando…", "isso pode levar alguns segundos no HD")[0])
            lista.show_all()

        def trabalho():
            pastas = []
            for linha in sh("du", "-x", "-b", "-d1", CASA).splitlines():
                tam, _, cam = linha.partition("\t")
                if cam and cam != CASA:
                    pastas.append((int(tam), cam))
            pastas.sort(reverse=True)
            grandes = []
            for linha in sh("find", CASA, "-xdev", "-type", "f", "-size", "+500M", "-printf", "%s\t%p\n").splitlines():
                tam, _, cam = linha.partition("\t")
                grandes.append((int(tam), cam))
            grandes.sort(reverse=True)
            cache = []
            base = os.path.join(CASA, ".cache")
            if os.path.isdir(base):
                for d in os.listdir(base):
                    cam = os.path.join(base, d)
                    if os.path.isdir(cam) and not os.path.islink(cam):
                        cache.append((tamanho_dir(cam), cam))
            cache.sort(reverse=True)
            atual = os.uname().release
            kernels = []
            for linha in sh("dpkg-query", "-W", "-f=${Package} ${db:Status-Abbrev} ${Installed-Size}\n",
                            "linux-image-[0-9]*").splitlines():
                p = linha.split()
                if len(p) >= 3 and p[1].startswith("ii"):
                    kernels.append(p[0].replace("linux-image-", ""))
            GLib.idle_add(self._mostrar_espaco, pastas[:8], grandes[:10], cache[:10], kernels, atual)
        threading.Thread(target=trabalho, daemon=True).start()

    def _botao_abrir(self, caminho, pasta=False):
        b = classe(Gtk.Button.new_from_icon_name("folder-open-symbolic", Gtk.IconSize.BUTTON), "flat")
        b.set_tooltip_text("Abrir pasta")
        b.connect("clicked", lambda *_: abrir(os.path.dirname(caminho) if pasta else caminho))
        return b

    def _mostrar_espaco(self, pastas, grandes, cache, kernels, atual):
        self.esp_spinner.stop()
        for lista in self.esp_listas.values():
            for row in lista.get_children():
                lista.remove(row)

        def com_barra(tam, maior, botao):
            caixa = Gtk.Box(spacing=10)
            barra = classe(Gtk.LevelBar(min_value=0, max_value=1, value=tam / maior if maior else 0),
                           "barra-neutra")
            barra.set_size_request(140, -1)
            caixa.pack_start(barra, False, False, 0)
            t = rotulo(humano(tam), "linha-titulo", xalign=1)
            t.set_width_chars(9)
            caixa.pack_start(t, False, False, 0)
            caixa.pack_start(botao, False, False, 0)
            return caixa

        for tam, cam in pastas:
            self.esp_listas["pastas"].add(linha_lista("folder-symbolic", os.path.basename(cam), cam,
                                                      com_barra(tam, pastas[0][0], self._botao_abrir(cam)))[0])
        if not grandes:
            self.esp_listas["grandes"].add(linha_lista(None, "Nenhum arquivo acima de 500 MB", "")[0])
        for tam, cam in grandes:
            self.esp_listas["grandes"].add(linha_lista("text-x-generic-symbolic", os.path.basename(cam),
                                                       os.path.dirname(cam),
                                                       com_barra(tam, grandes[0][0], self._botao_abrir(cam, True)))[0])
        for tam, cam in cache:
            nome = os.path.basename(cam)
            etiqueta = "protegido" if nome in CACHE_PROTEGIDO else "só o velho é limpo"
            expl = ("Nunca é apagado: o sistema demora para recriar" if etiqueta == "protegido"
                    else "A limpeza apaga só arquivos sem uso há 30+ dias")
            self.esp_listas["cache"].add(linha_lista("folder-symbolic", nome, expl,
                                                     com_barra(tam, cache[0][0], self._botao_abrir(cam)),
                                                     (etiqueta,))[0])
        versoes = sorted(kernels, key=lambda v: [int(x) if x.isdigit() else x for x in re.split(r"[.-]", v)])
        anteriores = [v for v in versoes if v != atual and versoes.index(v) < versoes.index(atual)] \
            if atual in versoes else []
        reserva = anteriores[-1] if anteriores else None
        for v in versoes:
            if v == atual:
                et, expl = "em uso", "Kernel que está rodando agora"
            elif v == reserva:
                et, expl = "reserva", "Fica guardado caso o atual dê problema"
            elif versoes.index(v) > versoes.index(atual if atual in versoes else v):
                et, expl = "reserva", "Mais novo: será usado no próximo boot"
            else:
                et, expl = "antigo", "Pode ser removido marcando “Kernels antigos” na aba Otimizar"
            self.esp_listas["kernels"].add(linha_lista("application-x-firmware-symbolic", v, expl, None, (et,))[0])
        for lista in self.esp_listas.values():
            lista.show_all()
        return False

    # ================================================ ABA SISTEMA
    def _pagina_sistema(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22)
        conteudo.pack_start(rotulo("Manutenção automática", "secao"), False, False, 0)
        auto = nova_lista()
        self.auto_sw = Gtk.Switch(active=os.path.exists(os.path.join(TIMER_DIR, TIMER)))
        row, self.auto_desc = linha_lista("alarm-symbolic", "Limpeza automática toda semana",
                                          "", self.auto_sw)
        auto.add(row)
        self.auto_sw.connect("notify::active", self._alternar_auto)
        conteudo.pack_start(auto, False, False, 0)
        self._descrever_auto()
        topo = Gtk.Box(spacing=12)
        topo.pack_start(rotulo("O que mais atrasa o seu boot", "secao"), False, False, 0)
        self.sis_boot_total = rotulo("…", "cartao-valor")
        topo.pack_end(self.sis_boot_total, False, False, 0)
        topo.pack_end(rotulo("Último boot:", "intro"), False, False, 0)
        conteudo.pack_start(topo, False, False, 0)
        self.sis_boot_lista = nova_lista()
        conteudo.pack_start(self.sis_boot_lista, False, False, 0)

        conteudo.pack_start(rotulo("Chaveiro (senhas salvas)", "secao"), False, False, 0)
        chav = nova_lista()
        caixa_b = Gtk.Box(spacing=4)
        b_abrir = classe(Gtk.Button(label="Abrir Senhas e chaves"), "flat")
        b_abrir.connect("clicked", lambda *_: lancar(["seahorse"]))
        b_ver = classe(Gtk.Button(label="Verificar"), "flat")
        b_ver.connect("clicked", lambda *_: self._mostrar_chaveiro())
        caixa_b.pack_start(b_ver, False, False, 0)
        caixa_b.pack_start(b_abrir, False, False, 0)
        row, self.chav_desc = linha_lista("dialog-password-symbolic", "Pedido de senha ao abrir o navegador",
                                          "", caixa_b)
        self.chav_titulo = row.get_child().get_children()[1].get_children()[0].get_children()[0]
        chav.add(row)
        conteudo.pack_start(chav, False, False, 0)
        self._mostrar_chaveiro()

        conteudo.pack_start(rotulo("Ferramentas do sistema", "secao"), False, False, 0)
        grade = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=10, row_spacing=10,
                            min_children_per_line=2, max_children_per_line=4, homogeneous=True)
        for cmd, icone, nome, desc in FERRAMENTAS:
            if not shutil.which(cmd):
                continue
            b = classe(Gtk.Button(), "ferramenta")
            cx = Gtk.Box(spacing=12)
            img = Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.DND)
            if not Gtk.IconTheme.get_default().has_icon(icone):
                img = Gtk.Image.new_from_icon_name("applications-system", Gtk.IconSize.DND)
            cx.pack_start(img, False, False, 0)
            tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            tx.pack_start(rotulo(nome, "linha-titulo"), False, False, 0)
            tx.pack_start(rotulo(desc, "linha-sub", wrap=True, chars=28), False, False, 0)
            cx.pack_start(tx, True, True, 0)
            b.add(cx)
            b.connect("clicked", lambda _b, c=cmd: lancar([c]))
            grade.add(b)
        conteudo.pack_start(grade, False, False, 0)

        conteudo.pack_start(rotulo("Histórico de otimizações", "secao"), False, False, 0)
        self.hist_lista = nova_lista()
        conteudo.pack_start(self.hist_lista, False, False, 0)

        conteudo.pack_start(rotulo("Desinstalar", "secao"), False, False, 0)
        desin = nova_lista()
        b_desin = classe(Gtk.Button(label="Desinstalar"), "destructive-action")
        b_desin.connect("clicked", self._desinstalar)
        row, _d = linha_lista("user-trash-symbolic", "Remover o Otimizador Mint",
                              "Tira o programa do computador. Você escolhe se as otimizações ficam ou são desfeitas.",
                              b_desin)
        desin.add(row)
        conteudo.pack_start(desin, False, False, 0)
        return pagina_rolavel(conteudo)

    def _mostrar_chaveiro(self):
        info = chaveiro_padrao()
        auto = login_automatico()
        if info is None:
            self.chav_titulo.set_text("Chaveiro: nenhum criado ainda")
            self.chav_desc.set_text("Nada a fazer: o navegador não vai pedir senha do chaveiro.")
            return
        nome, tem_senha = info
        if not tem_senha:
            self.chav_titulo.set_text("Chaveiro sem senha: o navegador não pede mais")
            self.chav_desc.set_text(f"O chaveiro “{nome}” abre sozinho. As senhas salvas ficam no disco sem "
                                    "criptografia: para proteger de novo, coloque uma senha nele no Senhas e chaves.")
        elif auto:
            self.chav_titulo.set_text("O navegador pede a senha do chaveiro")
            self.chav_desc.set_text(
                "Motivo: o PC entra sem senha (login automático), então o chaveiro não destrava sozinho.\n"
                f"Para resolver: abra Senhas e chaves → em Senhas, clique com o botão direito em “{nome}” → "
                "Alterar senha → digite a senha atual → deixe a nova em branco → Continuar.\n"
                "Aviso: as senhas salvas passam a ficar no disco sem criptografia. Depois clique em Verificar.")
        else:
            self.chav_titulo.set_text("Chaveiro destrava no login")
            self.chav_desc.set_text(f"O chaveiro “{nome}” usa senha e o login também: se ele ainda pedir senha "
                                    "ao abrir o navegador, a senha dele é diferente da senha do login. "
                                    "Troque a do chaveiro para a mesma do login no Senhas e chaves.")

    def _mostrar_historico(self):
        for row in self.hist_lista.get_children():
            self.hist_lista.remove(row)
        itens = historico()
        if not itens:
            self.hist_lista.add(linha_lista(None, "Nenhuma otimização feita ainda", "")[0])
        for arq, quando, falhas, lib, resumo in itens:
            b = classe(Gtk.Button(label="Ver log"), "flat")
            b.connect("clicked", lambda _b, a=arq: abrir(a))
            et = f"{falhas} falha(s)" if falhas else "sem falhas"
            extra = f" · {lib} MB liberados" if lib and int(lib) > 0 else ""
            self.hist_lista.add(linha_lista("document-open-recent-symbolic", quando + extra, resumo, b,
                                            (et if falhas else "",))[0])
        self.hist_lista.show_all()

    # ------------------------------------------------ limpeza automática (timer do systemd do usuário)
    def _descrever_auto(self):
        if not self.auto_sw.get_active():
            self.auto_desc.set_text("Apaga o cache velho e compacta os navegadores uma vez por semana, "
                                    "sem pedir senha. Avisa com uma notificação.")
            return
        prox = sh("systemctl", "--user", "show", TIMER, "-p", "NextElapseUSecRealtime", "--value").strip()
        self.auto_desc.set_text("Ligada: cache velho e navegadores, toda semana."
                                + (f" Próxima: {prox}" if prox and prox != "n/a" else ""))

    def _alternar_auto(self, sw, _p):
        servico = TIMER.replace(".timer", ".service")
        script = os.path.realpath(SCRIPT)
        if SIMULAR:
            self.auto_desc.set_text(f"[simulação] {'ligaria' if sw.get_active() else 'desligaria'} a limpeza automática")
            return
        if sw.get_active():
            os.makedirs(TIMER_DIR, exist_ok=True)
            with open(os.path.join(TIMER_DIR, servico), "w") as f:
                f.write("[Unit]\nDescription=Otimizador Mint - limpeza semanal do cache velho\n\n"
                        f"[Service]\nType=oneshot\nNice=10\nIOSchedulingClass=idle\n"
                        f'ExecStart="{script}" --executar "cache navegadores" --automatico\n')
            with open(os.path.join(TIMER_DIR, TIMER), "w") as f:
                f.write("[Unit]\nDescription=Otimizador Mint - limpeza semanal\n\n"
                        "[Timer]\nOnCalendar=weekly\nPersistent=true\nRandomizedDelaySec=1h\n\n"
                        "[Install]\nWantedBy=timers.target\n")
            sh("systemctl", "--user", "daemon-reload")
            sh("systemctl", "--user", "enable", "--now", TIMER)
        else:
            sh("systemctl", "--user", "disable", "--now", TIMER)
            for f in (TIMER, servico):
                try:
                    os.remove(os.path.join(TIMER_DIR, f))
                except OSError:
                    pass
            sh("systemctl", "--user", "daemon-reload")
        self._descrever_auto()

    # ================================================ ABA NAVEGADOR
    def _pagina_navegador(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22)
        conteudo.pack_start(rotulo("Seus navegadores", "secao"), False, False, 0)
        self.nav_lista = nova_lista()
        conteudo.pack_start(self.nav_lista, False, False, 0)

        conteudo.pack_start(rotulo("Ajustes", "secao"), False, False, 0)
        ajustes = nova_lista()
        self.nav_psd = Gtk.Switch()
        row, self.nav_psd_desc = linha_lista("media-flash-symbolic", "Perfil do navegador na RAM", "", self.nav_psd,
                                             ("maior ganho no HD",))
        ajustes.add(row)
        self.nav_psd_row = row
        self.nav_ff = Gtk.Switch()
        row, _ = linha_lista("firefox-symbolic", "Firefox: menos gravações no disco",
                             "Salva a sessão a cada 1 minuto em vez de 15 segundos e guarda o cache na RAM. "
                             "Vale na próxima vez que o Firefox abrir.", self.nav_ff)
        ajustes.add(row)
        self.nav_ff_row = row
        b = classe(Gtk.Button(label="Limpar agora"), "flat")
        b.connect("clicked", lambda *_: self.iniciar(["cache", "navegadores"]))
        row, self.nav_limpa_desc = linha_lista("edit-clear-all-symbolic", "Cache velho e bancos de dados",
                                               "Apaga só o cache sem uso há 30+ dias e compacta histórico e "
                                               "favoritos. Feche o navegador antes, senão ele é pulado.", b)
        ajustes.add(row)
        conteudo.pack_start(ajustes, False, False, 0)
        self.nav_psd.connect("notify::active", self._alternar_psd)
        self.nav_ff.connect("notify::active", self._alternar_ff)
        self.nav_lendo = False

        conteudo.pack_start(rotulo("Extensões instaladas", "secao"), False, False, 0)
        conteudo.pack_start(rotulo("Cada extensão ativa roda junto com as abas e gasta RAM e processador. "
                                   "Remova as que você não usa mais: é o que mais deixa um navegador pesado.",
                                   "intro", wrap=True), False, False, 0)
        self.nav_ext = nova_lista()
        conteudo.pack_start(self.nav_ext, False, False, 0)
        return pagina_rolavel(conteudo)

    def _ler_navegadores(self):
        def trabalho():
            GLib.idle_add(self._mostrar_navegadores, detectar_navegadores(), psd_ligado(), firefox_ajustado())
        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_navegadores(self, navs, psd_on, ff_on):
        for lista in (self.nav_lista, self.nav_ext):
            for row in lista.get_children():
                lista.remove(row)
        if not navs:
            self.nav_lista.add(linha_lista(None, "Nenhum navegador encontrado", "")[0])
        for n in navs:
            botoes = Gtk.Box(spacing=4)
            if n["instalado"]:
                for rot, url in (("Desempenho", n["desempenho"]), ("Extensões", n["ext_url"])):
                    b = classe(Gtk.Button(label=rot), "flat")
                    b.connect("clicked", lambda _b, c=n["cmd"], u=url: lancar([c, u]))
                    botoes.pack_start(b, False, False, 0)
            aberto = n["ram"] > 0
            sub = (f"Usando cerca de {humano(n['ram'])} de RAM agora" if aberto else "Fechado") + \
                f" · perfil {humano(n['perfil'])} · cache {humano(n['cache'])}"
            if n["id"] in ("chrome", "chromium", "brave"):
                sub += "\nEm “Desempenho”, ligue a Economia de memória: as abas paradas liberam RAM."
            self.nav_lista.add(linha_lista(n["icone"], n["nome"], sub, botoes,
                                           ("aberto" if aberto else "",))[0])
            for e in n["extensoes"]:
                det = [n["nome"]]
                if e.get("perfis", 1) > 1:
                    det.append(f"em {e['perfis']} perfis")
                if e.get("tam"):
                    det.append(humano(e["tam"]))
                tags = ("desativada",) if e.get("ativa") is False else ()
                self.nav_ext.add(linha_lista(None, e["nome"], " · ".join(det), None, tags)[0])
        if not any(n["extensoes"] for n in navs):
            self.nav_ext.add(linha_lista(None, "Nenhuma extensão instalada", "Ótimo para o desempenho!")[0])

        compat = [n["nome"] for n in navs if n["psd"]]
        tam = sum(n["perfil"] for n in navs if n["psd"])
        self.nav_lendo = True
        self.nav_psd.set_active(psd_on)
        self.nav_ff.set_active(ff_on)
        self.nav_lendo = False
        self.nav_psd_row.set_sensitive(bool(compat))
        if compat:
            self.nav_psd_desc.set_text(
                f"{' e '.join(compat)} passa a rodar da memória ({humano(tam)}): abre e responde mais rápido "
                "num HD. É salvo no disco a cada hora e ao desligar; numa queda de energia perde no máximo "
                "a última hora de histórico." + (" Ligado." if psd_on else ""))
        else:
            self.nav_psd_desc.set_text("Nenhum navegador compatível (Chrome, Chromium ou Firefox em ~/.mozilla).")
        self.nav_ff_row.set_visible(bool(firefox_perfis()))
        self.nav_lista.show_all()
        self.nav_ext.show_all()
        self.nav_ff_row.set_visible(bool(firefox_perfis()))
        return False

    def _precisa_fechar(self, sw, quero):
        if SIMULAR or not navegador_aberto():
            return False
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO,
                              buttons=Gtk.ButtonsType.OK, text="Feche o navegador primeiro")
        d.format_secondary_text("O perfil não pode ser movido com o navegador aberto. "
                                "Feche todas as janelas dele e tente de novo.")
        d.run()
        d.destroy()
        self.nav_lendo = True
        sw.set_active(not quero)
        self.nav_lendo = False
        return True

    def _alternar_psd(self, sw, _p):
        if self.nav_lendo:
            return
        quero = sw.get_active()
        if self._precisa_fechar(sw, quero):
            return
        self.iniciar(["psd" if quero else "psdoff"])

    def _alternar_ff(self, sw, _p):
        if self.nav_lendo:
            return
        self.iniciar(["firefox" if sw.get_active() else "firefoxoff"])

    # ================================================ ABA DISCO
    def _pagina_disco(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22)
        conteudo.pack_start(rotulo("Seus discos", "secao"), False, False, 0)
        self.dsk_lista = nova_lista()
        conteudo.pack_start(self.dsk_lista, False, False, 0)

        # ---- HD
        self.dsk_hd = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.dsk_hd.pack_start(rotulo("Desfragmentação (HD)", "secao"), False, False, 0)
        self.dsk_hd.pack_start(rotulo(
            "Num HD (disco mecânico) um arquivo pode ficar gravado em vários pedaços espalhados, e a cabeça de "
            "leitura precisa pular de um ponto a outro para juntar tudo. A desfragmentação reorganiza esses "
            "pedaços lado a lado, então os arquivos e programas abrem mais rápido.\n"
            "O ext4 já evita a fragmentação sozinho, por isso ela costuma ser baixa. Ela aumenta quando o disco "
            "passa de 80% cheio ou depois de muitos downloads e arquivos grandes.", "intro", wrap=True),
            False, False, 0)
        lista = nova_lista()
        b = classe(Gtk.Button(label="Analisar"), "flat")
        b.connect("clicked", lambda *_: self.iniciar(["fraganalise"]))
        lista.add(linha_lista("edit-find-symbolic", "Analisar a fragmentação",
                              "Mede quanto os arquivos estão espalhados, numa escala onde 0 a 30 é ótimo, 31 a 55 "
                              "é um pouco fragmentado e 56 ou mais vale desfragmentar. Só lê o disco, não muda "
                              "nada. Leva alguns minutos.", b)[0])
        b = classe(Gtk.Button(label="Desfragmentar"), "flat")
        b.connect("clicked", self._desfragmentar)
        lista.add(linha_lista("view-sort-ascending-symbolic", "Desfragmentar agora",
                              "Junta os pedaços dos arquivos. Roda com prioridade mínima, então dá para continuar "
                              "usando o PC. Pode levar de minutos a mais de uma hora. No fim, mostra a nova "
                              "pontuação.", b)[0])
        self.dsk_auto = Gtk.ComboBoxText()
        for chave, texto in (("off", "Desligado"), ("weekly", "Toda semana"), ("monthly", "Todo mês")):
            self.dsk_auto.append(chave, texto)
        self.dsk_auto.connect("changed", self._mudou_desfrag_auto)
        row, self.dsk_auto_desc = linha_lista("alarm-symbolic", "Desfragmentação automática", "", self.dsk_auto)
        lista.add(row)
        self.dsk_hd.pack_start(lista, False, False, 0)
        conteudo.pack_start(self.dsk_hd, False, False, 0)

        # ---- SSD
        conteudo.pack_start(rotulo("TRIM (SSD)", "secao"), False, False, 0)
        conteudo.pack_start(rotulo(
            "Um SSD não tem peças móveis e lê qualquer ponto na mesma velocidade, por isso nunca deve ser "
            "desfragmentado: não fica mais rápido e gasta a vida útil dele.\n"
            "O problema do SSD é outro: antes de gravar num bloco usado, ele precisa apagá-lo, e isso é lento. "
            "O TRIM avisa o SSD quais blocos ficaram livres (arquivos apagados), e ele os limpa com antecedência. "
            "Assim a gravação continua rápida e o desgaste fica mais bem distribuído.", "intro", wrap=True),
            False, False, 0)
        self.dsk_ssd = nova_lista()
        b = classe(Gtk.Button(label="Rodar o TRIM"), "flat")
        b.connect("clicked", lambda *_: self.iniciar(["trim"]))
        row, _d = linha_lista("media-flash-symbolic", "TRIM agora",
                              "Leva poucos segundos. Útil depois de apagar muitos arquivos grandes.", b)
        self.dsk_ssd.add(row)
        self.dsk_trim_sw = Gtk.Switch()
        self.dsk_trim_sw.connect("notify::active", self._mudou_trim_auto)
        row, self.dsk_trim_desc = linha_lista("alarm-symbolic", "TRIM automático toda semana", "",
                                              self.dsk_trim_sw, ("recomendado",))
        self.dsk_ssd.add(row)
        conteudo.pack_start(self.dsk_ssd, False, False, 0)
        self.dsk_sem_ssd = rotulo("Este computador não tem SSD, então não precisa de TRIM.", "intro")
        conteudo.pack_start(self.dsk_sem_ssd, False, False, 0)
        self.dsk_lendo = False
        return pagina_rolavel(conteudo)

    def _ler_discos(self):
        def trabalho():
            GLib.idle_add(self._mostrar_discos, listar_discos(), ler_fragmentacao(), desfrag_auto(),
                          estado_timer("fstrim.timer"))
        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_discos(self, discos, frag, auto, trim):
        for row in self.dsk_lista.get_children():
            self.dsk_lista.remove(row)
        if not discos:
            self.dsk_lista.add(linha_lista(None, "Nenhum disco encontrado", "")[0])
        tema = Gtk.IconTheme.get_default()
        for d in discos:
            tipo = d["tipo"].replace("fuseblk", "ntfs").replace("ntfs3", "ntfs")
            fisico = "HD (disco mecânico)" if d["hd"] else "SSD"
            linha1 = f"{fisico}{' externo' if d['externo'] else ''} · {tipo} · {humano(d['tamanho'])}"
            if d["uso"]:
                linha1 += f" · {d['uso']}% usado"
            tags = ["HD" if d["hd"] else "SSD"]
            if tipo in ("ntfs", "exfat"):
                linha2 = "Partição do Windows ou de pendrive: desfragmente pelo Windows, não pelo Linux."
            elif d["externo"]:
                linha2 = "Disco externo: não é desfragmentado aqui (poderia ser desconectado no meio)."
            elif not d["hd"]:
                linha2 = "Não precisa desfragmentar: o TRIM mantém a velocidade."
            elif tipo == "btrfs":
                linha2 = "O Btrfs não informa uma pontuação, mas dá para desfragmentar."
            elif d["alvo"] in frag:
                _t, pont, quando = frag[d["alvo"]]
                nivel, conselho = frag_nivel(tipo, pont)
                data = time.strftime("%d/%m às %H:%M", time.localtime(quando))
                linha2 = f"Fragmentação {pont} ({nivel}): {conselho}. Analisado em {data}."
                tags.append(nivel)
            else:
                linha2 = "Fragmentação ainda não analisada: clique em “Analisar” abaixo."
            icone = "drive-harddisk-symbolic" if d["hd"] else "drive-harddisk-solidstate-symbolic"
            if not tema.has_icon(icone):
                icone = "drive-harddisk-symbolic"
            self.dsk_lista.add(linha_lista(icone, f"{d['modelo']} · {d['alvo']}", linha1 + "\n" + linha2,
                                           None, tags)[0])
        self.dsk_lista.show_all()

        tem_hd = any(d["hd"] and not d["externo"] and d["tipo"] in FS_OTIMIZAVEIS for d in discos)
        tem_ssd = any(not d["hd"] and d["tipo"] in FS_OTIMIZAVEIS for d in discos)
        self.dsk_hd.set_visible(tem_hd)
        self.dsk_ssd.set_visible(tem_ssd)
        self.dsk_sem_ssd.set_visible(not tem_ssd)

        freq, ultimo = auto
        self.dsk_lendo = True
        self.dsk_auto.set_active_id(freq if freq in ("weekly", "monthly") else "off")
        ligado, ult, prox = trim
        self.dsk_trim_sw.set_active(ligado)
        self.dsk_lendo = False
        texto = ("Verifica a fragmentação sozinho e só desfragmenta quando a pontuação passa de 30. "
                 "Roda em segundo plano, com prioridade mínima e só com o PC na tomada.")
        if freq:
            texto += " " + (ultimo or "Ainda não rodou.")
        self.dsk_auto_desc.set_text(texto)
        t = "O Mint já vem com ele ligado. Roda sozinho uma vez por semana, em segundos."
        if ligado:
            t += (f" Última vez: {ult}." if ult else "") + (f" Próxima: {prox}." if prox else "")
        else:
            t += " Desligado: o SSD vai ficando mais lento para gravar com o tempo."
        self.dsk_trim_desc.set_text(t)
        return False

    def _desfragmentar(self, *_):
        texto = ("Pode levar de alguns minutos a mais de uma hora, dependendo do tamanho do HD. "
                 "Dá para continuar usando o PC, mas não desligue no meio.")
        if not na_tomada():
            texto += "\n\nO notebook está na bateria: ligue na tomada antes."
        if self._confirmar("Desfragmentar o HD agora?", texto):
            self.iniciar(["desfrag"])

    def _mudou_desfrag_auto(self, combo):
        if self.dsk_lendo:
            return
        self.iniciar([{"weekly": "desfragsemanal", "monthly": "desfragmensal"}.get(combo.get_active_id(),
                                                                                   "desfragautooff")])

    def _mudou_trim_auto(self, sw, _p):
        if self.dsk_lendo:
            return
        self.iniciar(["trimauto" if sw.get_active() else "trimautooff"])

    # ================================================ ABA MONITOR
    def _pagina_monitor(self):
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=22)
        grade = Gtk.Grid(column_spacing=14, column_homogeneous=True)
        c1, self.m_cpu, self.m_cpu_s, self.m_cpu_b = self._cartao("Processador", "utilities-system-monitor-symbolic")
        c2, self.m_ram, self.m_ram_s, self.m_ram_b = self._cartao("Memória", "media-flash-symbolic")
        c3, self.m_zram, self.m_zram_s, _ = self._cartao("zram", "package-x-generic-symbolic", False)
        c4, self.m_hd, self.m_hd_s, _ = self._cartao("Saúde do disco", "drive-harddisk-symbolic", False)
        for i, c in enumerate((c1, c2, c3, c4)):
            grade.attach(c, i, 0, 1, 1)
        raiz.pack_start(grade, False, False, 0)
        topo = Gtk.Box(spacing=10)
        topo.pack_start(rotulo("Programas que mais usam memória", "secao"), False, False, 0)
        topo.pack_end(rotulo("atualiza a cada 3 segundos", "status"), False, False, 0)
        raiz.pack_start(topo, False, False, 0)
        self.m_lista = nova_lista()
        raiz.pack_start(pagina_rolavel(self.m_lista), True, True, 0)
        self.m_hd.set_text("verificando…")
        return raiz

    def _ler_saude_disco(self):
        self.disco_lido = True

        def trabalho():
            GLib.idle_add(self._mostrar_saude_disco, saude_disco())
        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_saude_disco(self, discos):
        if not discos:
            self.m_hd.set_text("sem dados")
            self.m_hd_s.set_text("o disco não informa a saúde (SMART)")
            return False
        d = discos[0]
        ruim = d["falhando"] or d["ruins"] > 0 or d["atributos"] > 0
        self.m_hd.set_text("Atenção!" if ruim else "Saudável")
        partes = [f"{d['horas']:,} h ligado".replace(",", ".")]
        if d["temp"] is not None:
            partes.append(f"{d['temp']:.0f} °C")
        partes.append(f"{d['ruins']} setores ruins")
        self.m_hd_s.set_text(" · ".join(partes) + ("\nFaça backup e pense em trocar o disco" if ruim else ""))
        return False

    def _tick_monitor(self):
        if self.abas.get_visible_child_name() != "monitor":
            return True
        total, ocioso, iowait = ler_cpu()
        t0, o0, w0 = self.cpu_ant
        dt = max(total - t0, 1)
        self.cpu_ant = (total, ocioso, iowait)
        uso = 1 - (ocioso - o0) / dt
        self.m_cpu.set_text(f"{uso:.0%}")
        self.m_cpu_b.set_value(min(max(uso, 0), 1))
        temp = ler_temperatura()
        espera = (iowait - w0) / dt
        self.m_cpu_s.set_text((f"{temp:.0f} °C · " if temp else "") + f"esperando o disco: {espera:.0%}")

        mem = ler_meminfo()
        usada = mem["MemTotal"] - mem["MemAvailable"]
        self.m_ram.set_text(f"{gb(usada)} / {gb(mem['MemTotal'])} GB")
        self.m_ram_b.set_value(usada / mem["MemTotal"])
        swap = mem["SwapTotal"] - mem["SwapFree"]
        self.m_ram_s.set_text(f"swap em uso: {humano(swap * 1024)}")

        z = ler_zram()
        if z is None:
            self.m_zram.set_text("desligado")
            self.m_zram_s.set_text("ative na aba Otimizar")
        elif z[0] < 1024 * 1024:
            self.m_zram.set_text("pronto")
            self.m_zram_s.set_text("ainda sem uso: sobra RAM")
        else:
            self.m_zram.set_text(f"{z[0] / max(z[1], 1):.1f}x")
            self.m_zram_s.set_text(f"guarda {humano(z[0])} em {humano(z[1])} de RAM")

        procs = ler_processos()
        grupos = {}
        for pid, (nome, uid, ticks, rss) in procs.items():
            g = grupos.setdefault(nome, {"rss": 0, "cpu": 0, "pids": [], "meus": True})
            g["rss"] += rss
            antes = self.proc_ant.get(pid)
            if antes and antes[0] == nome:
                g["cpu"] += ticks - antes[2]
            g["pids"].append(pid)
            g["meus"] &= uid == os.getuid()
            if pid == os.getpid():
                g["proprio"] = True
        self.proc_ant = procs
        top = sorted(grupos.items(), key=lambda kv: kv[1]["rss"], reverse=True)[:10]
        for row in self.m_lista.get_children():
            self.m_lista.remove(row)
        maior = top[0][1]["rss"] if top else 1
        for nome, g in top:
            cpu = g["cpu"] / (dt / NCPU) * 100 if dt else 0
            caixa = Gtk.Box(spacing=10)
            barra = classe(Gtk.LevelBar(min_value=0, max_value=1, value=g["rss"] / maior), "barra-neutra")
            barra.set_size_request(120, -1)
            caixa.pack_start(barra, False, False, 0)
            r = rotulo(humano(g["rss"]), "linha-titulo", xalign=1)
            r.set_width_chars(9)
            caixa.pack_start(r, False, False, 0)
            if nome in ESSENCIAIS or nome.startswith("gvfs") or g.get("proprio"):
                caixa.pack_start(rotulo("essencial", "status"), False, False, 0)
            elif g["meus"]:
                b = classe(Gtk.Button(label="Fechar"), "flat")
                b.connect("clicked", self._fechar, nome, list(g["pids"]))
                caixa.pack_start(b, False, False, 0)
            else:
                caixa.pack_start(rotulo("sistema", "status"), False, False, 0)
            n = len(g["pids"])
            sub = f"CPU {cpu:.0f}%" + (f" · {n} processos" if n > 1 else "")
            self.m_lista.add(linha_lista(None, nome, sub, caixa)[0])
        self.m_lista.show_all()
        return True

    def _fechar(self, _b, nome, pids):
        if not self._confirmar(f"Fechar “{nome}”?",
                               "O programa vai ser fechado. O que não foi salvo nele pode ser perdido."):
            return
        import signal
        for pid in pids:
            try:
                if not SIMULAR:
                    os.kill(pid, signal.SIGTERM)
            except OSError:
                pass

    # ------------------------------------------------ captura (só para testes)
    def capturar(self, arquivo):
        import cairo   # desenha a janela direto (funciona mesmo com o compositor desligado)
        a = self.get_allocation()
        sf = cairo.ImageSurface(cairo.FORMAT_ARGB32, a.width, a.height)
        self.draw(cairo.Context(sf))
        sf.write_to_png(arquivo)
        print("captura:", arquivo, flush=True)


def ordem_tag(etiqueta):
    return {PODE: 0, OPCIONAL: 1, "": 2, IMPORTANTE: 3}.get(etiqueta, 2)


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="br.otimizador.mint", flags=Gio.ApplicationFlags.NON_UNIQUE)

    def do_activate(self):
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        jan = Janela(self)
        jan.show_all()
        if CAPTURA:
            roteiro = ["otimizar", "monitor", "navegador", "inicializacao", "servicos", "espaco", "sistema"]

            def passo(i=0):
                if i > 0:
                    jan.capturar(f"{CAPTURA}-{i}-{roteiro[i - 1]}.png")
                if i < len(roteiro):
                    jan.abas.set_visible_child_name(roteiro[i])
                    GLib.timeout_add(9000 if roteiro[i] == "espaco" else 2500, passo, i + 1)
                else:
                    self.quit()
                return False
            GLib.timeout_add(3000, passo)


if __name__ == "__main__":
    if not os.path.exists(SCRIPT):
        print("Não achei o otimizador-mint.sh ao lado deste arquivo.")
        sys.exit(1)
    App().run([sys.argv[0]])
