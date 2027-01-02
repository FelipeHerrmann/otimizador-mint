#!/usr/bin/env python3
"""Control Center - interface gráfica (GTK 3) para o otimizador-mint.sh."""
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

sys.path.insert(0, AQUI)
import tema  # noqa: E402
try:
    import ferramentas_gui  # noqa: E402
except ImportError:        # cópia incompleta (o guardião antigo só levava a janela): segue sem as ferramentas
    class _SemFerramentas:
        class FerramentasMixin:
            pass
        fe = None
    ferramentas_gui = _SemFerramentas()


class _EsteModulo:
    """As janelas das ferramentas usam as funções daqui (rotulo, classe, SCRIPT...)."""
    def __getattr__(self, nome):
        return globals()[nome]


ferramentas_gui.g = _EsteModulo()
try:
    import controle_gui  # noqa: E402
    controle_gui.g = ferramentas_gui.g
    ControleMixin = controle_gui.ControleMixin
except ImportError:
    class ControleMixin:
        pass
try:
    import inicio_gui  # noqa: E402
    inicio_gui.g = ferramentas_gui.g
    AtalhosMixin = inicio_gui.AtalhosMixin
except ImportError:
    inicio_gui = None

    class AtalhosMixin:
        pass
try:
    import headset as _headset  # noqa: E402
except ImportError:
    _headset = None
try:
    import extras_gui  # noqa: E402
    extras_gui.g = ferramentas_gui.g
    ExtrasMixin = extras_gui.ExtrasMixin
except ImportError:
    extras_gui = None

    class ExtrasMixin:
        pass


# ================================================================ utilidades
def liberar_sudo():
    """True se o sudo já vale sem senha ou depois de pedir a senha pela janelinha (fica valendo 30 minutos)."""
    if subprocess.run(["sudo", "-n", "true"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        return True
    return subprocess.run([SCRIPT, "--autorizar"], stdin=subprocess.DEVNULL, capture_output=True).returncode == 0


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


def perfil_aplicado(ativados, mem_kb):
    """Perfil com que a memória foi ajustada da última vez (ou o da RAM, se nunca foi)."""
    for chave in ("memoria", "zram", "earlyoom"):
        det = ativados.get(chave, (0, ""))[1]
        if det in ("2gb", "4gb", "8gb", "16gb", "32gb"):
            return det
    return perfil_da_ram(mem_kb)


def perfil_da_ram(mem_kb):
    """O mesmo corte do script (MemTotal em kB, que sai um pouco abaixo do que está escrito no pente)."""
    if mem_kb <= 3_000_000:
        return "2gb"
    if mem_kb <= 6_000_000:
        return "4gb"
    if mem_kb <= 12_000_000:
        return "8gb"
    return "16gb" if mem_kb <= 24_000_000 else "32gb"


def pouca_ram(perfil):
    return perfil in ("2gb", "4gb")


NOME_PERFIL = {"2gb": "2 GB", "4gb": "4 GB", "8gb": "8 GB", "16gb": "16 GB", "32gb": "32 GB ou mais"}


def detectar():
    mem = ler_meminfo()
    st = os.statvfs("/")
    try:
        fonte = sh("findmnt", "-no", "SOURCE", "/").strip()
        disco = sh("lsblk", "-no", "PKNAME", fonte).split()[0]
        hd = open(f"/sys/block/{disco}/queue/rotational").read().strip() == "1"
    except Exception:
        disco, hd = "", False
    tipo_disco = "HD" if hd else "NVMe" if disco.startswith("nvme") else "eMMC" if disco.startswith("mmcblk") \
        else "SSD"
    vm = sh("systemd-detect-virt").strip() or "none"
    if vm != "none" or disco.startswith(("vd", "xvd")):
        tipo_disco, hd = "Virtual", False
    gpu_fab, gpu_drv = set(), set()
    for card in glob.glob("/sys/class/drm/card[0-9]*/device"):
        gpu_fab.add({"0x8086": "Intel", "0x1002": "AMD", "0x10de": "NVIDIA"}.get(ler_arq(card + "/vendor").strip(),
                                                                              "outra"))
        gpu_drv.add(os.path.basename(os.path.realpath(card + "/driver")))
    distro = "Linux Mint"
    try:
        for linha in open("/etc/os-release"):
            if linha.startswith("PRETTY_NAME="):
                distro = linha.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    try:
        swaps = open("/proc/swaps").read().splitlines()[1:]
    except OSError:
        swaps = []
    zram = any("zram" in l for l in swaps)
    swap_disco = any(l.split()[0].find("zram") < 0 for l in swaps if l.split())
    ps = "/sys/class/power_supply"
    bateria = os.path.isdir(ps) and any(n.startswith("BAT") for n in os.listdir(ps))
    return {
        "mem_total": mem["MemTotal"], "mem_usada": mem["MemTotal"] - mem["MemAvailable"],
        "disco_total": st.f_blocks * st.f_frsize, "disco_livre": st.f_bavail * st.f_frsize,
        "hd": hd, "distro": distro, "zram": zram, "swap_disco": swap_disco, "bateria": bateria, "tipo_disco": tipo_disco,
        "vm": vm != "none", "virt": vm, "gpu_fab": sorted(gpu_fab), "gpu_drv": sorted(gpu_drv),
        "cpufreq": os.path.isdir("/sys/devices/system/cpu/cpu0/cpufreq"), "xfce": bool(shutil.which("xfwm4")),
        "disco_raiz": disco, "nvme": bool(glob.glob("/sys/block/nvme*")),
        "wifi": any(os.path.isdir(f"/sys/class/net/{n}/wireless") for n in os.listdir("/sys/class/net")),
        "timeshift": os.path.exists("/etc/timeshift/timeshift.json"),
        **detectar_jogos(),
    }


FAB_GPU = {"0x8086": "Intel", "0x1002": "AMD", "0x10de": "NVIDIA"}
LANCADORES = [("Steam", "steam", "com.valvesoftware.Steam"), ("Lutris", "lutris", "net.lutris.Lutris"),
              ("Heroic", "heroic", "com.heroicgameslauncher.hgl")]


def placas_video():
    """Uma entrada por placa: card, fabricante, driver, se desenha a tela (boot_vga), monitores ligados nela."""
    placas = []
    for card in sorted(glob.glob("/sys/class/drm/card[0-9]*"), key=lambda c: int(re.sub(r"\D", "", c) or 0)):
        nome = os.path.basename(card)
        if not re.fullmatch(r"card\d+", nome):
            continue
        fab = FAB_GPU.get(ler_arq(card + "/device/vendor").strip())
        if not fab:
            continue
        monitores = [os.path.basename(o).split("-", 1)[1] for o in glob.glob(card + "-*")
                     if ler_arq(o + "/status").strip() == "connected"]
        vram = ler_arq(card + "/device/mem_info_vram_total").strip()
        placas.append({"card": nome, "fab": fab, "drv": os.path.basename(os.path.realpath(card + "/device/driver")),
                       "principal": ler_arq(card + "/device/boot_vga").strip() == "1", "monitores": monitores,
                       "vram": int(vram) if vram.isdigit() else 0,
                       "pci": os.path.basename(os.path.realpath(card + "/device"))})
    return placas


def detectar_jogos():
    """A mesma escolha do script (jogos_detectar): placa dos jogos = a NVIDIA; senão a AMD de mais VRAM; senão a Intel."""
    placas = placas_video()
    jogo = next((p for p in placas if p["fab"] == "NVIDIA"), None) \
        or max((p for p in placas if p["fab"] == "AMD"), key=lambda p: p["vram"], default=None) \
        or next((p for p in placas if p["fab"] == "Intel"), None)
    hibrido = len(placas) > 1
    flatpaks = set(os.listdir("/var/lib/flatpak/app")) if os.path.isdir("/var/lib/flatpak/app") else set()
    flatpaks |= set(os.listdir(os.path.join(CASA, ".local/share/flatpak/app"))) \
        if os.path.isdir(os.path.join(CASA, ".local/share/flatpak/app")) else set()
    lancadores = [n for n, cmd, fp in LANCADORES if shutil.which(cmd) or fp in flatpaks]
    rel = os.uname().release
    return {"placas": placas, "jg_placa": jogo, "jg_fab": jogo["fab"] if jogo else "",
            "jg_hibrido": hibrido, "jg_principal": bool(jogo) and (not hibrido or jogo["principal"]),
            "jg_lancadores": lancadores, "jg_flatpaks": flatpaks,
            "ntsync_kernel": bool(glob.glob(f"/lib/modules/{rel}/kernel/drivers/misc/ntsync.ko*"))
            or os.path.exists("/dev/ntsync") or "CONFIG_NTSYNC=y" in ler_arq(f"/boot/config-{rel}")}


def tamanho_dir(caminho):
    total = 0
    for raiz, _d, arquivos in os.walk(caminho, onerror=lambda e: None):
        for a in arquivos:
            try:
                total += os.lstat(os.path.join(raiz, a)).st_size
            except OSError:
                pass
    return total


def _antigos(pasta, dias=30):
    """Bytes dos arquivos sem acesso há mais de 'dias' (o mesmo critério da limpeza: find -atime +30)."""
    limite = time.time() - dias * 86400
    total = 0
    for raiz, _d, arquivos in os.walk(pasta, onerror=lambda e: None):
        for a in arquivos:
            try:
                st = os.lstat(os.path.join(raiz, a))
                if st.st_atime < limite:
                    total += st.st_size
            except OSError:
                pass
    return total


def estimar_lixo():
    """O que a limpeza apagaria: pacotes .deb baixados, a lixeira e o cache sem uso há 30+ dias."""
    total = sum(tamanho_dir(p) for p in ("/var/cache/apt/archives", os.path.join(CASA, ".local/share/Trash"))
                if os.path.isdir(p))
    cache = os.path.join(CASA, ".cache")
    if os.path.isdir(cache):
        total += _antigos(cache)
    return total


def segundos(txt):
    """'1min 2.5s' / '34.288s' / '812ms' -> segundos"""
    total = 0.0
    for num, un in re.findall(r"([\d.]+)\s*(min|ms|s|h)", txt):
        total += float(num) * {"h": 3600, "min": 60, "s": 1, "ms": 0.001}[un]
    return total


def fmt_seg(s):
    return f"{int(s // 60)}min {int(s % 60)}s" if s >= 60 else f"{s:.1f}s".replace(".", ",")


def analisar_boot():
    """(segundos até a área de trabalho ficar pronta, [(segundos, unidade)] do que atrasou o boot,
    [(segundos, unidade)] do que rodou depois, em segundo plano).

    O "Startup finished" do systemd só termina quando todas as tarefas do boot acabam, inclusive a manutenção
    que roda depois (e2scrub, fstrim, que a "Manutenção fora do boot" atrasa de propósito): ele chegava a dizer
    10 minutos num boot de 25 segundos. Aqui conta firmware + carregador + kernel + o tempo até a área de
    trabalho (graphical.target)."""
    saida = sh("systemd-analyze")
    resumo = saida.split("\n", 1)[0]
    partes = {}
    if " in " in resumo and "=" in resumo:
        for p in resumo.split(" in ", 1)[1].split(" = ")[0].split(" + "):
            m = re.match(r"(.+) \((\w+)\)$", p.strip())
            if m:
                partes[m.group(2)] = segundos(m.group(1))
    m = re.search(r"graphical\.target reached after (.+?) in userspace", saida)
    if partes and m:
        total = sum(v for k, v in partes.items() if k != "userspace") + segundos(m.group(1))
    else:
        total = segundos(resumo.split("=")[-1]) if "=" in resumo else 0
    blame = []
    for linha in sh("systemd-analyze", "blame", "--no-pager").splitlines():
        p = linha.strip().rsplit(" ", 1)
        if len(p) == 2:
            blame.append((segundos(p[0]), p[1]))
    # o que começou depois da área de trabalho pronta não atrasou ninguém
    pronto = sh("systemctl", "show", "-p", "ActiveEnterTimestampMonotonic", "--value", "graphical.target").strip()
    pronto = int(pronto) if pronto.isdigit() else 0
    inicio = {}
    if pronto and blame:
        unidades = [u for _t, u in blame[:30]]
        bloco = sh("systemctl", "show", "-p", "Id", "-p", "InactiveExitTimestampMonotonic", *unidades)
        for b in bloco.split("\n\n"):
            d = dict(l.split("=", 1) for l in b.splitlines() if "=" in l)
            if d.get("Id") and d.get("InactiveExitTimestampMonotonic", "").isdigit():
                inicio[d["Id"]] = int(d["InactiveExitTimestampMonotonic"])
    no_boot = [(t, u) for t, u in blame if not pronto or inicio.get(u, 0) <= pronto]
    depois = [(t, u) for t, u in blame if pronto and inicio.get(u, 0) > pronto]
    return total, no_boot, depois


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


def _gdbus_call(objeto, metodo):
    try:
        return subprocess.run(["gdbus", "call", "--system", "--dest", "org.freedesktop.UDisks2",
                               "--object-path", objeto, "--method", metodo, "{}"],
                              capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return ""


# atributos SMART de SSD SATA que dizem quanto de vida resta (valor normalizado 0-100)
ATA_VIDA = {0xb1: "wear-leveling-count", 0xe7: "ssd-life-left", 0xe9: "media-wearout-indicator",
            0xca: "percent-lifetime-remain", 0xa9: "remaining-lifetime-perc"}
RE_ATA = re.compile(r"\((?:byte )?0x([0-9a-f]+), '([^']+)', (?:uint16 )?\d+, (-?\d+), (-?\d+), (-?\d+), "
                    r"(?:int64 )?(-?\d+), (\d+)")


def ler_atributos_ata(saida):
    """{id: (nome, valor normalizado, valor bruto, unidade)} da resposta do SmartGetAttributes."""
    return {int(m.group(1), 16): (m.group(2), int(m.group(3)), int(m.group(6)), int(m.group(7)))
            for m in RE_ATA.finditer(saida)}


def ler_smart_nvme(saida):
    """(% de desgaste usado, bytes escritos) da resposta do NVMe.Controller.SmartGetAttributes."""
    def num(chave):
        m = re.search(rf"'{chave}': <(?:byte |uint64 |uint16 |uint32 )?(0x[0-9a-f]+|\d+)>", saida)
        return int(m.group(1), 0) if m else None
    return num("percent_used"), num("total_data_written")


def saude_disco():
    """SMART pelo UDisks2 (funciona sem senha): HD, SSD SATA e SSD NVMe."""
    arvore = sh("busctl", "--system", "tree", "org.freedesktop.UDisks2")
    drives = sorted(set(re.findall(r"/org/freedesktop/UDisks2/drives/\S+", arvore)))
    res = []
    for d in drives:
        def prop(nome, iface="org.freedesktop.UDisks2.Drive.Ata"):
            out = sh("busctl", "--system", "get-property", "org.freedesktop.UDisks2", d, iface, nome).strip()
            return out.split(" ", 1)[1].strip('"') if " " in out else None
        modelo = (prop("Model", "org.freedesktop.UDisks2.Drive") or d.rsplit("/", 1)[-1]).strip()
        info = {"modelo": modelo, "falhando": False, "temp": None, "horas": 0, "ruins": 0, "atributos": 0,
                "vida": None, "escrito": None, "alerta": None}
        nvme = "NVMe" in sh("busctl", "--system", "introspect", "org.freedesktop.UDisks2", d)
        if nvme:
            iface = "org.freedesktop.UDisks2.NVMe.Controller"
            temp = prop("SmartTemperature", iface)
            avisos = prop("SmartCriticalWarning", iface) or ""
            usado, escrito = ler_smart_nvme(_gdbus_call(d, iface + ".SmartGetAttributes"))
            info.update(tipo="NVMe", temp=float(temp.split()[-1]) - 273.15 if temp and temp.split()[-1].isdigit()
                        and float(temp.split()[-1]) > 0 else None,
                        horas=int((prop("SmartPowerOnHours", iface) or "0").split()[-1] or 0),
                        vida=100 - usado if usado is not None else None, escrito=escrito,
                        alerta=None if avisos.startswith("0") or not avisos else avisos)
            info["falhando"] = bool(info["alerta"])
            res.append(info)
            continue
        if prop("SmartSupported") != "true":
            continue
        rot = prop("RotationRate", "org.freedesktop.UDisks2.Drive")
        temp = prop("SmartTemperature")
        info.update(tipo="SSD" if rot == "0" else "HD",
                    falhando=prop("SmartFailing") == "true",
                    temp=float(temp) - 273.15 if temp and float(temp) > 0 else None,
                    horas=int(prop("SmartPowerOnSeconds") or 0) // 3600,
                    ruins=int(prop("SmartNumBadSectors") or 0),
                    atributos=int(prop("SmartNumAttributesFailing") or 0))
        if info["tipo"] == "SSD":
            attrs = ler_atributos_ata(_gdbus_call(d, "org.freedesktop.UDisks2.Drive.Ata.SmartGetAttributes"))
            vidas = [attrs[i][1] for i in ATA_VIDA if i in attrs and 0 < attrs[i][1] <= 100]
            info["vida"] = min(vidas) if vidas else None
            if 0xf1 in attrs and attrs[0xf1][3] == 3:          # total-lbas-written, em setores de 512 bytes
                info["escrito"] = attrs[0xf1][2] * 512
        res.append(info)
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
     ".cache/BraveSoftware", "/opt/brave.com/", "brave://settings/system", "brave://extensions", True),
    ("harpy", "Harpy", "harpy-navegador", os.path.join(CASA, ".local/opt/navegador-leve/navegador-leve"),
     ".config/navegador-leve", ".config/navegador-leve/Cache", "/navegador-leve/app/navegador-leve", None, None, True),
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
    return any(sh("pgrep", "-x", n).strip() for n in ("chrome", "chromium", "firefox", "brave", "navegador-leve"))


# nome de cada navegador no profile-sync-daemon -> nome que a página mostra
PSD_NOMES = {"google-chrome": "Google Chrome", "chromium": "Chromium", "firefox": "Firefox", "brave": "Brave",
             "navegador-leve": "Harpy"}
PSD_ID = {"chrome": "google-chrome", "chromium": "chromium", "firefox": "firefox", "brave": "brave",
          "harpy": "navegador-leve"}


def psd_configurados():
    """Navegadores que o perfil na RAM está levando hoje (BROWSERS do ~/.config/psd/psd.conf)."""
    m = re.search(r"^BROWSERS=\(([^)]*)\)", ler_arq(os.path.join(CASA, ".config/psd/psd.conf")), re.M)
    return m.group(1).split() if m else []


HARPY_EXE = os.path.join(CASA, ".local/opt/navegador-leve/app/navegador-leve")
HARPY_PROG = os.path.join(CASA, ".local/share/otimizador-mint/app/harpy-ram.py")
HARPY_UNIT = os.path.join(CASA, ".config/systemd/user/otimizador-harpy-ram.service")


def harpy_instalado():
    return os.access(HARPY_EXE, os.X_OK)


def harpy_ram_estado():
    """(100% na RAM e travado?, ligado?, detalhe) medido no kernel pelo harpy-ram.py."""
    if not os.path.exists(HARPY_UNIT):
        return False, False, ""
    try:
        d = json.loads(sh("python3", "-I", HARPY_PROG, "conferir", "--json"))
    except ValueError:
        return False, True, "não consegui medir"
    if not d["instalado"]:
        return False, True, "o Harpy não está mais instalado: pode desligar"
    det = f"{humano(d['travado'])} de {humano(d['tamanho'])} travados na RAM"
    if d["abertos"]:
        det += " · o Harpy aberto está usando" if d["usando"] == d["abertos"] else \
            " · o Harpy aberto ainda é o de antes da atualização: feche e abra de novo"
    return d["ok"], True, det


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
     None, lambda p, s: pouca_ram(p) or s["zram"] or not s.get("swap_disco"), SEMPRE),
    ("zswap", "desempenho", "media-flash-symbolic", "zswap — memória comprimida com o swap do disco",
     "Comprime na RAM o que iria para o swap do disco; o que está frio de verdade vai para o disco. "
     "Recomendado a partir de 8 GB (não junto com o zram)",
     lambda p, s: not pouca_ram(p) and not s["zram"] and s.get("swap_disco"),
     lambda s: s.get("swap_disco") or s["zram"]),
    ("memoria", "desempenho", "preferences-system-symbolic", "Memória ajustada para a sua RAM",
     None, lambda p, s: True, SEMPRE),
    ("earlyoom", "desempenho", "dialog-warning-symbolic", "Anti-travamento (earlyoom)",
     "Fecha o app mais pesado antes de a RAM acabar e o PC congelar", lambda p, s: True, SEMPRE),
    ("preload", "desempenho", "system-run-symbolic", "Abrir apps mais rápido (preload)",
     "Automático: aprende quais apps você usa e deixa eles pré-carregados (ajuda no HD; num SSD quase não muda). "
     "Para escolher você mesmo os apps, use “Apps pré-carregados na RAM”, mais abaixo",
     lambda p, s: not pouca_ram(p) and s["hd"], lambda s: not s["vm"]),
    ("disco", "desempenho", "drive-harddisk-symbolic", "Otimizar o disco",
     None, lambda p, s: True, SEMPRE),
    ("nvmeapst", "desempenho", "drive-harddisk-solidstate-symbolic", "NVMe sem economia de energia",
     "O SSD não “cochila” entre acessos (APST): acaba com travadinhas de meio segundo de alguns modelos. "
     "Gasta um pouco mais de bateria", lambda p, s: False, lambda s: s.get("nvme", False)),
    ("lazytime", "desempenho", "document-save-symbolic", "Menos gravações no disco (lazytime)",
     "As datas de acesso dos arquivos ficam na RAM e vão ao disco em lote. Faz cópia e confere o fstab antes",
     lambda p, s: not s["vm"], SEMPRE),
    ("animacoes", "desempenho", "preferences-desktop-display-symbolic", "Sem animações e efeitos",
     "Menus, abas e janelas aparecem na hora: tira as animações do GTK, as sombras e transparências das janelas "
     "e o esmaecer das notificações. O tema, os ícones e o compositor ficam como estão. Não pede senha",
     lambda p, s: False, lambda s: s["xfce"] and bool(shutil.which("xfconf-query"))),
    ("compositor", "desempenho", "video-display-symbolic", "Desligar o compositor",
     "Desliga quem desenha a tela com a GPU (e junto as sombras e transparências). Só vale em PCs bem fracos: em GPUs "
     "dos últimos 10 anos, deixar ligado é melhor (a GPU desenha a tela, mais suave e sem “rasgos”)",
     lambda p, s: pouca_ram(p) and not s["vm"], lambda s: s["xfce"]),
    ("grub", "desempenho", "system-reboot-symbolic", "Boot mais rápido",
     "O menu de inicialização espera no máximo 2 segundos", lambda p, s: True, SEMPRE),
    ("rede", "desempenho", "network-wireless-symbolic", "Internet mais estável (BBR)",
     "Controle de tráfego moderno: melhor no Wi-Fi e em conexões ruins", lambda p, s: True, SEMPRE),
    ("wifi", "desempenho", "network-wireless-signal-excellent-symbolic", "Wi-Fi sem economia de energia",
     "Acaba com os picos de latência do adaptador (gasta um pouco mais de bateria)",
     lambda p, s: True, lambda s: s["wifi"]),
    ("dns", "desempenho", "network-server-symbolic", "DNS rápido",
     "Cloudflare 1.1.1.1 e Quad9 na rede atual: sites começam a carregar mais rápido", lambda p, s: True, SEMPRE),
    ("bootlimpo", "desempenho", "system-reboot-symbolic", "Boot sem serviços inúteis",
     "Tira do boot o que não serve para este PC: a conferência do pendrive de instalação (falha em todo "
     "boot) e o controle de duas placas de vídeo, quando só há uma", lambda p, s: True, SEMPRE),
    ("manutencao", "desempenho", "alarm-symbolic", "Manutenção fora do boot",
     "Atualização do apt, índices de busca, man-db e backups esperam 10 min depois de ligar e rodam com "
     "prioridade mínima, sem disputar o disco com você", lambda p, s: True, SEMPRE),
    ("initramfs", "desempenho", "drive-harddisk-symbolic", "Initramfs enxuto",
     "O boot carrega só os módulos deste PC (costuma cair de ~90 para ~30 MB): menos para o disco ler. Os "
     "kernels antigos ficam completos, de reserva. Com o driver da NVIDIA ele pode ficar maior: o app confere e, "
     "se não ficar menor, volta ao completo sozinho", lambda p, s: False,
     lambda s: os.path.exists("/etc/initramfs-tools/initramfs.conf")
     and not os.path.exists(os.path.join(BACKUPS, "initramfs-nao-ajuda"))),
    ("hwpboost", "desempenho", "power-profile-performance-symbolic", "Acelerar depois de ler o disco",
     "O processador sobe a frequência assim que um programa termina de esperar o disco (HWP boost). "
     "Responde mais rápido em tarefas que leem muito. Não liga com o modo Economia (iria contra ele)",
     lambda p, s: modo_do_arquivo_cpu() != "economia" or not os.path.exists(CPU_FIXO_TLP),
     lambda s: os.path.exists("/sys/devices/system/cpu/intel_pstate/hwp_dynamic_boost")),
    ("preempt", "desempenho", "system-run-symbolic", "Resposta com o processador cheio",
     "Preempção completa: o kernel interrompe tarefas pesadas para atender o que você está usando. "
     "Custo mínimo de desempenho bruto", lambda p, s: False,
     lambda s: "PREEMPT_DYNAMIC=y" in ler_arq(f"/boot/config-{os.uname().release}")),
    ("mglru", "desempenho", "dialog-warning-symbolic", "Proteger o que você está usando (MGLRU)",
     "O que você usou no último segundo nunca sai da memória: com a RAM apertada, o PC não fica travando ao "
     "trocar o que está na sua frente. Quem fecha o app pesado quando a RAM acaba é o Anti-travamento (earlyoom)",
     lambda p, s: True, lambda s: os.path.exists("/sys/kernel/mm/lru_gen/min_ttl_ms")),
    ("memfluida", "desempenho", "media-flash-symbolic", "Memória sem travadinhas",
     "O kernel libera memória com antecedência, em segundo plano, e para de reorganizá-la à toa",
     lambda p, s: True, SEMPRE),
    ("videogpu", "desempenho", "video-x-generic-symbolic", "Vídeo pela GPU",
     "Chrome/Chromium/Brave e o Celluloid (mpv) decodificam vídeo na placa de vídeo: o processador fica livre "
     "e o computador esquenta e gasta menos. Instala o driver de vídeo certo para Intel ou AMD",
     lambda p, s: not s["vm"] and ("Intel" in s["gpu_fab"] or "AMD" in s["gpu_fab"]) and "nvidia" not in s["gpu_drv"],
     lambda s: os.path.exists("/dev/dri/renderD128") and not s["vm"]),
    ("aptrapido", "desempenho", "folder-download-symbolic", "apt update mais rápido",
     "Não baixa traduções das descrições dos pacotes (elas ficam em inglês)", lambda p, s: False, SEMPRE),
    ("tlp", "desempenho", "battery-good-symbolic", "Economia de bateria (TLP)",
     "Bateria dura mais e o notebook esquenta menos", lambda p, s: True, lambda s: s["bateria"] and not s["vm"]),
    ("cpu", "desempenho", "system-run-symbolic", "Processador no modo automático",
     None, lambda p, s: True, lambda s: s["cpufreq"]),
    ("cpubat", "desempenho", "battery-full-charging-symbolic", "Desempenho máximo também na bateria",
     "Processador, HD e som sem economia na bateria. A bateria dura menos e o notebook esquenta mais",
     lambda p, s: False, lambda s: s["bateria"] and not s["vm"]),
    ("bateria80", "desempenho", "battery-good-symbolic", "Parar a carga da bateria em 80%",
     "A bateria se desgasta menos parada em 80% do que em 100%: vale para quem deixa o notebook quase sempre na tomada. "
     "Dura menos fora dela; antes de uma viagem, desligue para carregar tudo",
     lambda p, s: False, lambda s: bool(limites_bateria()) and not s["vm"]),
    ("guardiao", "desempenho", "security-high-symbolic", "Manter os ajustes sempre aplicados",
     "Um guardião confere no boot e a cada 20 minutos e reaplica sozinho, sem pedir senha, o que parou de valer "
     "(depois de uma atualização do sistema, por exemplo). Os ajustes do seu usuário são reaplicados no login",
     lambda p, s: True, SEMPRE),
    ("harpyram", "desempenho", "media-flash-symbolic", "Programa do Harpy na RAM",
     "Os arquivos do próprio programa (cerca de 280 MB) ficam travados na memória: o Harpy abre na hora, sem ler "
     "o disco, e continua se atualizando sozinho. É diferente do “Perfil dos navegadores na RAM”, que guarda o "
     "histórico e as abas; os dois podem ficar ligados juntos",
     lambda p, s: False, lambda s: harpy_instalado() and s["mem_total"] > 6000000),
    ("gamemode", "desempenho", "applications-games-symbolic", "GameMode sob medida",
     None, lambda p, s: bool(s.get("jg_lancadores")), lambda s: not s["vm"]),
    ("shadercache", "desempenho", "drive-harddisk-symbolic", "Cache de shaders maior",
     None, lambda p, s: bool(s.get("jg_lancadores")), lambda s: bool(s.get("jg_fab")) and not s["vm"]),
    ("ntsync", "desempenho", "system-run-symbolic", "ntsync para jogos do Windows",
     "Os jogos que rodam pelo Proton ou Wine sincronizam as threads direto no kernel, sem passar pelo "
     "wineserver: menos travadinhas quando o processador está no limite. O Proton-GE e as versões recentes do "
     "Proton usam sozinhos", lambda p, s: bool(s.get("jg_lancadores")), lambda s: s.get("ntsync_kernel", False)),
    ("jogosgpu", "desempenho", "video-display-symbolic", "Jogos na placa de vídeo dedicada",
     None, lambda p, s: bool(s.get("jg_lancadores")),
     lambda s: s.get("jg_hibrido") and not s.get("jg_principal") and s.get("jg_fab") in ("NVIDIA", "AMD")),
    ("mangohud", "desempenho", "utilities-system-monitor-symbolic", "MangoHud: FPS e frametime na tela",
     "Mostra por cima do jogo o FPS, o gráfico do frametime (as travadinhas aparecem como picos), o uso e a "
     "temperatura do processador e da placa de vídeo. Shift direito + F12 mostra e esconde. É só para quem quer ver por "
     "cima do jogo: o XRay mede o FPS sozinho. Num jogo da Steam: mangohud gamemoderun %command%",
     lambda p, s: False, lambda s: bool(s.get("jg_lancadores")) and not s["vm"]),
    ("bandeja", "desempenho", "computer-symbolic", "Ícone na bandeja",
     "Perto do relógio: a temperatura do processador no próprio ícone e, no menu, a da placa de vídeo, o modo do "
     "processador, o perfil das ventoinhas, o RGB, o brilho do monitor e o modo jogo, cada um com um clique",
     lambda p, s: False, SEMPRE),
    ("headset", "desempenho", "audio-headphones-symbolic", "Som no headset quando ele ligar",
     "O som vai para o headset sem fio assim que você liga ele, e volta para a saída de antes quando desliga. Se você "
     "trocar a saída na mão, fica a sua escolha. Não usa o microfone",
     lambda p, s: False, lambda s: os.path.exists(HEADSET_UNIT) or bool(_headset and _headset.receptor())),
    ("atalhojogo", "desempenho", "input-keyboard-symbolic", "Ctrl+Alt+J: modo jogo",
     "Liga e desliga o modo jogo de qualquer lugar, com as partes que você escolheu na página Jogos. Desligando, tudo "
     "volta como estava",
     lambda p, s: False, lambda s: s["xfce"]),
    ("priojogo", "desempenho", "go-top-symbolic", "Prioridade máxima para o jogo",
     "Assim que um jogo abre (Steam, Proton ou Wine), ele passa na frente dos outros programas. "
     "Quando fecha, tudo volta. Só faz diferença quando o processador está cheio; o som e o mouse continuam com a vez deles",
     lambda p, s: False, lambda s: not s["vm"]),
    ("atalhoxray", "desempenho", "input-keyboard-symbolic", "Atalhos do XRay, de dentro do jogo",
     "Com Ctrl+Alt: X abre e fecha o XRay · M leva o mouse até ele e volta para o jogo · B mostra o navegador · N marca "
     "“travou aqui” · G salva os últimos 30 segundos · K, duas vezes, fecha o jogo travado",
     lambda p, s: False, lambda s: s["xfce"]),
    ("apps", "desempenho", "utilities-system-monitor-symbolic", "Ferramentas extras",
     "Instala o btop (monitor) e o BleachBit (limpeza)", lambda p, s: False, SEMPRE),
]
NOMES = {i[0]: i[3] for i in ITENS}
NOMES.update({"gpu": "Placa de vídeo: manter em todo boot", "gpuoff": "Placa de vídeo de volta ao padrão",
              "priojogooff": "Jogo de volta à prioridade normal",
              "regras": "Ligando as regras de prioridade", "regrasoff": "Desligando as regras de prioridade",
              "firewall": "Ligando o firewall", "firewalloff": "Desligando o firewall",
              "nethogs": "Instalando o nethogs", "pontorestauracao": "Criando o ponto de restauração (Timeshift)",
              "atualizarapt": "Atualizando o sistema", "atualizarflatpak": "Atualizando os Flatpaks",
              "atualizarfirmware": "Atualizando o firmware", "bandejaoff": "Tirando o ícone da bandeja", "headsetoff": "Parando de trocar o som",
              "atalhojogooff": "Removendo o atalho Ctrl+Alt+J",
              "atalhoxrayoff": "Removendo os atalhos do XRay",
              "clipes": "Instalando o gravador de clipes", "clipesoff": "Removendo o gravador de clipes"})
NOMES.update({"ap-ponto": "Criar o ponto de restauração", "ap-fechar": "Fechar os programas",
              "ap-pacotes": "Remover os pacotes e as dependências sem uso", "ap-flatpak": "Remover os flatpaks",
              "ap-snap": "Remover os snaps", "ap-programas": "Remover programas instalados à mão",
              "ap-restos": "Apagar configurações, cache e atalhos", "ap-registros": "Limpar registros",
              "ap-conferir": "Conferir se saiu tudo"})
NOMES.update({"reverter": "Desfazendo as otimizações", "desinstalar": "Desinstalando o Control Center", 
              "fraganalise": "Analisando a fragmentação do HD", "desfrag": "Desfragmentando o HD",
              "desfragsemanal": "Desfragmentação automática toda semana",
              "desfragmensal": "Desfragmentação automática todo mês",
              "desfragautooff": "Desligando a desfragmentação automática", "trim": "TRIM no SSD",
              "trimauto": "Ligando o TRIM automático", "trimautooff": "Desligando o TRIM automático",
              "tmpram": "/tmp na RAM", "tmpramoff": "/tmp de volta ao disco",
              "cacheram": "Cache dos programas na RAM", "cacheramoff": "Cache dos programas de volta ao disco",
              "appsram": "Apps pré-carregados na RAM", "appsramoff": "Desligando os apps na RAM",
              "harpyramoff": "Programa do Harpy na RAM: desligado",
              "ventoinhas": "Ligando o controle das ventoinhas", "ventoinhasoff": "Ventoinhas de volta ao automático",
              "it87": "Instalando o driver das ventoinhas da placa-mãe",
              "it87off": "Removendo o driver das ventoinhas da placa-mãe",
              "it87manter": "Driver da placa-mãe carregando em todo boot",
              "openrgb": "Ativando o RGB (OpenRGB embutido, só USB)", "openrgboff": "Removendo o OpenRGB",
              "openrgbsmbus": "RGB: procurando também no SMBus", "openrgbsmbusoff": "RGB: só pelo USB",
              "rgbenergia": "RGB: apagar ao desligar e acender ao ligar",
              "rgbenergiaoff": "RGB: luzes como estão ao desligar",
              "redeplus": "Ajustes de pacotes TCP", "redeplusoff": "Pacotes TCP de volta ao padrão",
              "redeoff": "BBR desligado", "cpufixooff": "Processador: modo fixo desligado",
              "servicos": "Aplicando mudanças nos serviços",
              "psd": "Levando o perfil dos navegadores para a RAM", "psdoff": "Devolvendo o perfil para o disco",
              "firefox": "Firefox: menos gravações no disco", "firefoxoff": "Firefox: voltando ao padrão",
              "wifioff": "Wi-Fi: economia de energia de volta", "dnsoff": "DNS de volta ao do roteador",
              "cpuoff": "Processador: modo padrão", "cpubatoff": "Bateria: economia de energia de volta",
              "bateria80off": "Bateria: carga até 100% de novo",
              "cache": "Cache velho", "navegadores": "Compactar bancos dos navegadores"})
# o que só vale depois de reiniciar (todo o resto já vale na hora)
REINICIO = {"grub": "vale no próximo boot", "preempt": "vale no próximo boot", "bootlimpo": "vale no próximo boot",
            "initramfs": "vale no próximo boot", "tmpram": "vale no próximo boot", "cacheram": "vale no próximo boot",
            "nvmeapst": "vale no próximo boot", "shadercache": "vale no próximo login"}
SEM_SENHA = {"cache", "lixeira", "navegadores", "compositor", "psdoff", "firefox", "firefoxoff", "appsramoff",
             "harpyram", "harpyramoff", "videogpu", "videogpuoff", "compositoroff", "animacoes", "animacoesoff",
             "jogosgpu", "jogosgpuoff", "temphist", "temphistoff", "mangohudoff", "bandeja", "bandejaoff",
             "atalhojogo", "atalhojogooff", "atalhoxray", "atalhoxrayoff"}


def limites_bateria():
    """Os arquivos do limite de carga das baterias que têm esse controle."""
    return sorted(glob.glob("/sys/class/power_supply/BAT*/charge_control_end_threshold"))


def cache_na_ram():
    try:
        return any(l.split()[1] == os.path.join(CASA, ".cache") and l.split()[2] == "tmpfs"
                   for l in open("/proc/mounts") if len(l.split()) > 2)
    except OSError:
        return False


def descricao(iid, perfil, sis):
    if iid == "cache" and cache_na_ram():
        return ("Só o que está sem uso há 30+ dias. Seu ~/.cache está na RAM e já começa vazio a cada boot, "
                "então esta limpeza quase não encontra nada para apagar")
    if iid == "cpu":
        return texto_modo_automatico(sis)
    if iid == "zram":
        pct = {"2gb": 150, "4gb": 100, "8gb": 50, "16gb": 25, "32gb": 12}[perfil]
        return f"Cria {pct}% da RAM de memória extra comprimida (zstd)" + \
            (": com tanta RAM raramente enche, é a reserva para picos" if perfil in ("16gb", "32gb") else
             ": com 2 GB é o que mais ajuda, dá para abrir bem mais coisas" if perfil == "2gb" else "")
    if iid == "memoria":
        if perfil == "32gb":
            return ("Com 32 GB ou mais, quase não usa a memória comprimida e grava no disco em blocos de até 1 GB, "
                    "sem travadas ao copiar arquivos grandes (swappiness 60)")
        if perfil == "2gb":
            return ("Com 2 GB, troca cedo para a memória comprimida o que está parado e grava no disco em blocos "
                    "pequenos, para a RAM não encher de escrita pendente (swappiness 180)")
        if perfil == "16gb":
            return ("Com 16 GB ou mais, usa menos a memória comprimida e grava no disco em blocos menores: sem "
                    "travadas ao copiar arquivos grandes (swappiness 80)")
        if pouca_ram(perfil) and os.path.exists(ZSWAP_GRUB):
            return "Com pouca RAM e o zswap, o sistema troca na hora certa o que está parado (swappiness 100)"
        return ("Usa bem a memória comprimida: o que está parado vai para lá e sobra RAM para o que você usa "
                f"(swappiness {'180' if pouca_ram(perfil) else '100'})")
    if iid == "disco":
        return {"HD": "HD detectado: agendador BFQ, mais fluido com o disco ocupado",
                "SSD": "SSD detectado: agendador mq-deadline, o certo para SSD SATA",
                "NVMe": "SSD NVMe detectado: sem fila extra no Linux (none), o certo para NVMe",
                "eMMC": "Memória eMMC detectada: agendador mq-deadline",
                "Virtual": "Máquina virtual: sem fila extra (quem organiza o disco é o hospedeiro)",
                }.get(sis.get("tipo_disco"), "Agendador certo para cada disco")
    if iid == "gamemode":
        placa = sis.get("jg_placa")
        gpu = {"NVIDIA": " e a placa NVIDIA em desempenho máximo (sem cair o clock entre cenas)",
               "AMD": " e a placa AMD no clock máximo"}.get(sis.get("jg_fab"), "")
        return ("Só enquanto o jogo está aberto: processador no máximo" + gpu + ", compositor desligado, prioridade "
                "maior para o jogo e tela sem apagar. Quando fecha, tudo volta. "
                + (f"Placa dos jogos: {placa['card']} ({placa['fab']})." if placa else ""))
    if iid == "shadercache":
        livre = sis["disco_livre"] / 2**30
        tam = 10 if livre >= 60 else 4 if livre >= 20 else 2
        quem = {"NVIDIA": "do driver NVIDIA", "AMD": "do Mesa (AMD)", "Intel": "do Mesa (Intel)"}.get(sis.get("jg_fab"), "")
        return (f"O cache {quem} passa de ~1 GB para {tam} GB (pelo espaço livre do disco) e não é apagado sozinho: "
                "o driver não recompila no meio do jogo o que já compilou antes. Menos travadas em jogos grandes")
    if iid == "jogosgpu":
        return ("Este PC tem duas placas e a integrada desenha a tela: Steam, Lutris e Heroic passam a abrir os jogos "
                f"na {sis.get('jg_fab')} (a dedicada). Costuma ser a maior diferença de FPS possível num notebook")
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
    ("mintsources", "software-properties", "Fontes de software",
     "Escolha o espelho mais rápido para baixar atualizações"),
    ("timeshift-launcher", "timeshift", "Timeshift", "Pontos de restauração do sistema"),
    ("mintupdate", "mintupdate", "Gerenciador de atualizações", "Atualizações do sistema e dos apps"),
    ("xfce4-taskmanager", "org.xfce.taskmanager", "Gerenciador de tarefas", "Veja o que está gastando CPU e RAM"),
    ("xfce4-session-settings", "org.xfce.session", "Sessão e inicialização", "Configurações de sessão do XFCE"),
    ("baobab", "baobab", "Analisador de disco", "Mapa visual do que ocupa espaço"),
]


CSS = b"""
/* Control Center: grafite, uma cor de destaque (azul #5b8def) e as cores de estado discretas. Sem gradientes. */
@define-color fundo #121316;
@define-color fundo_lateral #0e0f11;
@define-color borda #26282d;
@define-color ok #3fb950;
@define-color ok_texto #6cc77a;
@define-color atencao #d29922;
@define-color atencao_texto #e3b341;
@define-color critico #f85149;
@define-color critico_texto #ff7b72;
window.background { background-color: @fundo; }
headerbar { background-image: none; background-color: @fundo_lateral; border-bottom: 1px solid @borda;
            box-shadow: none; }
.marca-nome { font-size: 11pt; font-weight: 700; letter-spacing: 0.2px; }
.marca-autor { font-size: 8pt; opacity: 0.5; }
.marca { padding: 16px 16px 6px 18px; }
button { background-image: none; background-color: #1c1d21; border: 1px solid #2b2d33; color: #e6e6e9;
         border-radius: 8px; box-shadow: none; text-shadow: none; }
button:hover { background-color: #232429; border-color: #34363d; }
button:active { background-color: #2a2c32; }
button:disabled { opacity: 0.45; }
headerbar button, .titlebar button, button.titlebutton, popover button, modelbutton, button.flat {
    background-color: transparent; border-color: transparent; }
headerbar button:hover, popover modelbutton:hover { background-color: alpha(#ffffff, 0.06); }
scale highlight { background-image: none; background-color: @destaque; }
scale trough { background-color: alpha(#ffffff, 0.10); }
scale slider { background-color: #f2f2f4; border: none; box-shadow: 0 1px 2px alpha(black, 0.4); }
checkbutton check:checked, check:checked, radio:checked { background-color: @destaque; border-color: @destaque;
    color: white; }
radiobutton radio, radio { background-image: none; }
checkbutton check:checked, check:checked { background-image: none; background-color: @destaque;
    border-color: @destaque; color: white; -gtk-icon-source: -gtk-icontheme("object-select-symbolic"); }
radiobutton radio:checked, radio:checked { background-image: none; background-color: @destaque;
    border-color: @destaque; color: white; -gtk-icon-source: -gtk-icontheme("radio-checked-symbolic"); }
spinbutton:focus, entry:focus { border-color: @destaque; }
button.toggle:checked, .efeito:checked, .linked button:checked {
    background-image: none; background-color: alpha(@destaque, 0.16); border-color: alpha(@destaque, 0.55);
    color: #ffffff; }
.cartao { background-color: alpha(@theme_fg_color, 0.035); border: 1px solid @borda;
          border-radius: 12px; padding: 16px 18px; }
.cartao-titulo { font-size: 8.5pt; font-weight: 600; opacity: 0.55; letter-spacing: 1.2px; }
.cartao-valor  { font-size: 17pt; font-weight: 700; }
.cartao-sub    { font-size: 9pt; opacity: 0.62; }
.secao { font-size: 11.5pt; font-weight: 700; margin: 8px 4px 2px 4px; }
.intro { opacity: 0.7; }
.lista { background-color: alpha(@theme_fg_color, 0.03); border-radius: 12px; border: 1px solid @borda; }
.lista row { padding: 10px 14px; background: transparent; }
.lista row:not(:last-child) { border-bottom: 1px solid alpha(@theme_fg_color, 0.055); }
.linha-titulo { font-weight: 600; }
.linha-sub { font-size: 9pt; opacity: 0.6; }
.icone-redondo { background-color: alpha(@theme_fg_color, 0.06); color: #c9ccd3; border-radius: 9px; padding: 8px; }
.botao-principal { background-image: none; background-color: @destaque; color: white; font-weight: 700;
                   font-size: 11.5pt; border-radius: 10px; padding: 10px 28px; border: none; box-shadow: none; }
.botao-principal:hover { background-color: @destaque_hover; }
.botao-principal:disabled { opacity: 0.45; }
.botao-principal label { color: white; }
.botao-secundario { border-radius: 10px; padding: 9px 18px; }
.ferramenta { border-radius: 12px; padding: 14px; }
.atalho { padding: 12px 14px; }
.atalho image { color: @destaque; }
switch { background-image: none; background-color: alpha(@theme_fg_color, 0.16); border: none;
         border-radius: 14px; min-width: 44px; min-height: 22px; padding: 2px; }
switch image { color: transparent; -gtk-icon-source: none; }
switch slider { background-image: none; background-color: #f4f4f6; border: none; border-radius: 50%;
                min-width: 20px; min-height: 20px; margin: 1px; box-shadow: 0 1px 2px alpha(black, 0.35); }
switch:checked { background-image: none; background-color: @destaque; }
levelbar trough { border-radius: 5px; min-height: 8px; background-color: alpha(#ffffff, 0.08); }
levelbar block.filled { background-color: @destaque; border-radius: 5px; }
levelbar block.low, levelbar block.high { background-color: @destaque; border-radius: 5px; }
levelbar block.full { background-color: @atencao; border-radius: 5px; }
levelbar block { border: none; }
.barra-boot block.filled, .barra-boot block.low, .barra-boot block.high, .barra-boot block.full {
    background-color: @atencao; }
.barra-neutra block.filled, .barra-neutra block.low, .barra-neutra block.high, .barra-neutra block.full {
    background-color: @destaque; }
.grande { font-size: 21pt; font-weight: 700; }
.passo-atual { font-size: 11pt; opacity: 0.75; }
progressbar trough { min-height: 10px; border-radius: 5px; background-color: alpha(#ffffff, 0.08); }
progressbar progress { min-height: 10px; border-radius: 5px; background-image: none; background-color: @destaque;
                       border: none; }
.terminal { font-family: monospace; font-size: 9pt; }
.terminal text { background-color: #0b0c0e; color: #c9ccd3; }
.aviso-sim { background-color: alpha(@atencao, 0.16); border-radius: 6px; padding: 4px 10px;
             font-weight: 600; font-size: 9pt; }
.nov-versao { font-size: 13pt; font-weight: 700; }
.nov-item { font-size: 10.5pt; }
.nov-sub { font-size: 10pt; color: alpha(@theme_fg_color, 0.72); }
.nov-ponto { color: @destaque; font-weight: bold; }
.nov-cabecalho { padding: 18px 22px 10px 22px; }
.nov-rodape { padding: 10px 18px; border-top: 1px solid @borda; }
.tag { border-radius: 6px; padding: 2px 8px; font-size: 8pt; font-weight: 600; }
.tag-pode { background-color: alpha(@destaque, 0.14); color: @destaque_claro; }
.tag-imp { background-color: alpha(@atencao, 0.16); color: @atencao_texto; }
.tag-opc { background-color: alpha(@theme_fg_color, 0.08); color: alpha(@theme_fg_color, 0.75); }
.tag-lento { background-color: alpha(@critico, 0.16); color: @critico_texto; }
.status { opacity: 0.68; font-size: 9pt; }
stackswitcher button { padding: 4px 14px; }
.lateral { background-color: @fundo_lateral; border-right: 1px solid @borda; }
.barra-lateral { background: transparent; padding: 6px 0 12px 0; }
.barra-lateral row { padding: 8px 12px; margin: 1px 10px; border-radius: 8px; }
.barra-lateral row:hover { background-color: alpha(@theme_fg_color, 0.05); }
.barra-lateral row:selected { background-image: none; background-color: alpha(@theme_fg_color, 0.08);
    color: @theme_fg_color; box-shadow: inset 3px 0 0 @destaque; }
.barra-lateral row:selected image { color: @destaque_claro; }
.grupo-menu { font-size: 8pt; font-weight: 600; opacity: 0.42; letter-spacing: 1.2px; margin: 12px 0 2px 2px; }
.badge { background-color: @atencao; color: #16171a; border-radius: 9px; padding: 0 7px;
         font-size: 8pt; font-weight: bold; }
.titulo-pagina { font-size: 17pt; font-weight: 700; }
.linha-titulo-grande { font-size: 12pt; font-weight: 700; }
.destaque { background-image: none; background-color: alpha(@destaque, 0.06); border-color: alpha(@destaque, 0.35); }
.barra-aplicar { background-color: #17181b; border-top: 1px solid @borda; padding: 10px 22px; }
.botao-aplicar { font-weight: 600; padding: 6px 22px; border-radius: 8px; }
.faixa-atualizacao { background-image: none; background-color: alpha(@destaque, 0.12);
                     border-bottom: 1px solid alpha(@destaque, 0.4); padding: 8px 22px; }
.faixa-atualizacao image { color: @destaque_claro; }
.cor-paleta { min-width: 30px; min-height: 30px; padding: 0; border-radius: 999px;
    border: 2px solid alpha(@theme_fg_color, 0.15); box-shadow: none; }
.cor-paleta:hover { border-color: alpha(@theme_fg_color, 0.6); }
.cor-escolhida { border: 3px solid @theme_fg_color; }
.efeito { padding: 10px 6px; border-radius: 10px; }
.metrica { background-color: alpha(@theme_fg_color, 0.03); border: 1px solid alpha(@theme_fg_color, 0.06);
           border-radius: 10px; padding: 12px 14px; }
.metrica.botao-apertado { background-color: alpha(@destaque, 0.5); border-color: @destaque; }
.metrica.botao-ja { background-color: alpha(@destaque, 0.12); border-color: alpha(@destaque, 0.45); }
.metrica-valor { font-size: 16pt; font-weight: 700; }
.estado { border-radius: 8px; padding: 4px 14px; font-weight: 700; font-size: 10.5pt; }
.estado-ok, .estado-info { background-color: alpha(@ok, 0.14); color: @ok_texto; }
.estado-atencao { background-color: alpha(@atencao, 0.16); color: @atencao_texto; }
.estado-critico { background-color: alpha(@critico, 0.18); color: @critico_texto; }
.cartao.borda-ok, .cartao.borda-info { border-color: @borda; }
.cartao.borda-atencao { border-color: alpha(@atencao, 0.5); }
.cartao.borda-critico { border-color: alpha(@critico, 0.6); background-color: alpha(@critico, 0.05); }
image.cor-ok { color: @ok_texto; }
image.cor-info { color: #a8b0bd; }
image.cor-atencao { color: @atencao_texto; }
image.cor-critico { color: @critico_texto; }
.barra-ok block.filled { background-color: @ok; }
.barra-atencao block.filled { background-color: @atencao; }
.barra-critico block.filled { background-color: @critico; }
"""


_PROVEDOR = []


def aplicar_tema(cor=None):
    """Carrega o CSS com a cor de destaque (e recarrega na hora quando você troca em Aparência)."""
    if not _PROVEDOR:
        _PROVEDOR.append(Gtk.CssProvider())
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), _PROVEDOR[0],
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    _PROVEDOR[0].load_from_data(tema.css_cores(cor) + CSS)
    try:
        ferramentas_gui.CORES[0] = tema.rgb(cor)
        ferramentas_gui.CIANO = tema.rgb(cor)
    except AttributeError:
        pass


def classe(w, *nomes):
    for n in nomes:
        w.get_style_context().add_class(n)
    return w


def rotulo(texto="", *classes, xalign=0, wrap=False, chars=None):
    if "cartao-titulo" in classes or "grupo-menu" in classes:
        texto = texto.replace(" ", "\u00a0")      # com letter-spacing, o GTK reservava duas linhas para títulos com espaço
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
           "recomendado": "tag-pode", "mais rápido": "tag-pode",
           "placa dos jogos": "tag-pode", "desenha a área de trabalho": "tag-opc", "vale no próximo login": "tag-opc",
           "instável": "tag-imp", "sem resposta": "tag-lento", "atenção": "tag-imp",
           "apaga de vez": "tag-lento", "desgastado": "tag-lento", "NVMe": "tag-opc",
           "informativo": "tag-opc", "crítico": "tag-lento", "importante": "tag-imp",
           "pausado no jogo": "tag-opc", "pausa nos jogos": "tag-opc", "prioridade baixa": "tag-opc",
           "mais nova": "tag-pode", "instalada": "tag-opc"}.get(texto, "tag-opc")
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


def girador():
    """Spinner que só gira enquanto dá para ver. Um ativo escondido redesenhava a janela 60 vezes por segundo, para sempre."""
    s = Gtk.Spinner()
    s.connect("map", lambda s: s.start())
    s.connect("unmap", lambda s: s.stop())
    return s


def nova_lista():
    return classe(Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE), "lista")


def _estado_rgb():
    import rgb
    return bool(rgb.programa()), rgb.usb_liberado(), rgb.smbus_ligado(), rgb.energia_ligada()


def ventoinhas_mod():
    import ventoinhas
    return ventoinhas


# ================================================================ editor de curva das ventoinhas
class EditorCurva(Gtk.DrawingArea):
    """Curva temperatura -> % arrastável. Clique duplo põe um ponto; botão direito tira."""
    T0, T1 = 20, 100

    def __init__(self, pontos, minimo=0, mudou=None):
        super().__init__()
        self.pontos = [list(p) for p in sorted(pontos)]
        self.minimo = minimo
        self.mudou = mudou
        self.agora = None          # temperatura atual (linha tracejada)
        self.arrastando = None
        self.set_size_request(-1, 220)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.POINTER_MOTION_MASK)
        self.connect("draw", self._desenhar)
        self.connect("button-press-event", self._apertou)
        self.connect("button-release-event", lambda *_: setattr(self, "arrastando", None))
        self.connect("motion-notify-event", self._moveu)

    def _area(self):
        a = self.get_allocation()
        return 44, 12, a.width - 56, a.height - 40      # x, y, largura, altura do gráfico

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
        cor = self.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        fg = (cor.red, cor.green, cor.blue)
        cr.set_line_width(1)
        cr.select_font_face("Sans")
        cr.set_font_size(10)
        for t in range(self.T0, self.T1 + 1, 10):            # grade
            px, _ = self._xy(t, 0)
            cr.set_source_rgba(*fg, 0.08)
            cr.move_to(px, y); cr.line_to(px, y + h); cr.stroke()
            cr.set_source_rgba(*fg, 0.55)
            cr.move_to(px - 10, y + h + 16); cr.show_text(f"{t}°")
        for p in range(0, 101, 25):
            _, py = self._xy(0, p)
            cr.set_source_rgba(*fg, 0.08)
            cr.move_to(x, py); cr.line_to(x + w, py); cr.stroke()
            cr.set_source_rgba(*fg, 0.55)
            cr.move_to(4, py + 4); cr.show_text(f"{p} %")
        if self.minimo:                                       # abaixo do mínimo a ventoinha não vai
            _, pm = self._xy(0, self.minimo)
            cr.set_source_rgba(*fg, 0.05)
            cr.rectangle(x, pm, w, y + h - pm); cr.fill()
        pts = sorted(self.pontos)
        linha = [self._xy(self.T0, pts[0][1])] + [self._xy(t, p) for t, p in pts] + [self._xy(self.T1, pts[-1][1])]
        cr.move_to(*linha[0])
        for px, py in linha[1:]:
            cr.line_to(px, py)
        cr.line_to(x + w, y + h); cr.line_to(x, y + h); cr.close_path()
        cr.set_source_rgba(*tema.rgb(), 0.16); cr.fill()
        cr.set_line_width(2.5)
        cr.set_source_rgba(*tema.rgb(), 1)
        cr.move_to(*linha[0])
        for px, py in linha[1:]:
            cr.line_to(px, py)
        cr.stroke()
        for t, p in pts:
            px, py = self._xy(t, p)
            cr.arc(px, py, 6, 0, 6.2832)
            cr.set_source_rgba(*tema.rgb(), 1); cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, 0.9); cr.set_line_width(1.5); cr.stroke()
        if self.agora is not None and self.T0 <= self.agora <= self.T1:
            import ventoinhas as vt
            px, _ = self._xy(self.agora, 0)
            p = max(self.minimo, vt.na_curva(pts, self.agora))
            cr.set_source_rgba(0.98, 0.62, 0.2, 0.9)
            cr.set_line_width(1.5); cr.set_dash([4, 3])
            cr.move_to(px, y); cr.line_to(px, y + h); cr.stroke(); cr.set_dash([])
            _, py = self._xy(0, p)
            cr.arc(px, py, 5, 0, 6.2832); cr.fill()
            cr.move_to(min(px + 8, x + w - 90), y + 12)
            cr.show_text(f"agora {self.agora:.0f}° · {p:.0f} %")
        return False

    def _perto(self, px, py):
        for i, (t, p) in enumerate(self.pontos):
            qx, qy = self._xy(t, p)
            if abs(qx - px) < 10 and abs(qy - py) < 10:
                return i
        return None

    def _apertou(self, _w, ev):
        i = self._perto(ev.x, ev.y)
        if ev.button == 3 and i is not None and len(self.pontos) > 2:
            del self.pontos[i]
        elif ev.type == Gdk.EventType._2BUTTON_PRESS and i is None and len(self.pontos) < 8:
            self.pontos.append(list(self._tp(ev.x, ev.y)))
            self.pontos.sort()
        elif ev.button == 1 and i is not None:
            self.arrastando = i
            return True
        else:
            return False
        self.queue_draw()
        if self.mudou:
            self.mudou(self.pontos)
        return True

    def _moveu(self, _w, ev):
        if self.arrastando is None:
            return False
        i = self.arrastando
        t, p = self._tp(ev.x, ev.y)
        ant = self.pontos[i - 1][0] + 1 if i > 0 else self.T0
        prox = self.pontos[i + 1][0] - 1 if i + 1 < len(self.pontos) else self.T1
        self.pontos[i] = [max(ant, min(prox, t)), p]
        self.queue_draw()
        if self.mudou:
            self.mudou(self.pontos)
        return True

    def definir(self, pontos):
        self.pontos = [list(p) for p in sorted(pontos)]
        self.queue_draw()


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
            _ano, mes, dia = partes[1].split("-")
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


# ================================================================ estado real dos ajustes
# Cada detector devolve (agora, configurado, detalhe):
#   agora       = o efeito está valendo neste momento
#   configurado = o otimizador deixou ligado (vale nos próximos boots)
ATIVADOS = os.path.join(LOG_DIR, "ativados.txt")
SYSCTL_FILE = "/etc/sysctl.d/99-zz-otimizador-mint.conf"
REDE_FILE = "/etc/sysctl.d/99-zz-otimizador-rede.conf"
PACOTES_FILE = "/etc/sysctl.d/99-zz-otimizador-pacotes.conf"
APT_FILE = "/etc/apt/apt.conf.d/99-otimizador-mint"
UDEV_FILE = "/etc/udev/rules.d/60-otimizador-iosched.rules"
WIFI_NM = "/etc/NetworkManager/conf.d/zz-otimizador-wifi.conf"
WIFI_NM_ANTIGO = "/etc/NetworkManager/conf.d/99-otimizador-wifi.conf"
WIFI_GUARDA = "/etc/systemd/system/otimizador-wifi.service"
ZSWAP_GRUB = "/etc/default/grub.d/99-otimizador-zswap.cfg"
CPU_TLP = "/etc/tlp.d/99-otimizador-cpu.conf"
CPU_SERV = "/etc/systemd/system/otimizador-cpu.service"
CPU_BAT = "/etc/tlp.d/99-otimizador-bateria-desempenho.conf"
BATERIA_UNIT = "/etc/systemd/system/otimizador-mint-bateria.service"
CPU_FIXO_TLP = "/etc/tlp.d/99-zz-otimizador-governor.conf"
CPU_FIXO_SERV = "/etc/systemd/system/otimizador-governor.service"
TMP_UNIT = "/etc/systemd/system/tmp.mount"
APPS_RAM_AUTO = os.path.join(CASA, ".config/autostart/otimizador-apps-ram.desktop")
APPS_RAM_LISTA = os.path.join(LOG_DIR, "apps-ram.txt")
BACKUPS = "/var/backups/otimizador-mint"
LIMPEZAS = {"apt", "cache", "journal", "flatpak", "temp", "kernels", "navegadores", "lixeira"}


def cache_unit():
    nome = sh("systemd-escape", "--path", "--suffix=mount", os.path.join(CASA, ".cache")).strip()
    return f"/etc/systemd/system/{nome}" if nome else ""


def ler_arq(caminho, padrao=""):
    try:
        with open(caminho) as f:
            return f.read().strip()
    except OSError:
        return padrao


def ler_sysctl(chave):
    return ler_arq("/proc/sys/" + chave.replace(".", "/"))


def fmt_data(epoch):
    return time.strftime("%d/%m às %H:%M", time.localtime(epoch))


def ler_ativados():
    """{chave: (data, detalhe)} gravado pelo script a cada ajuste aplicado."""
    res = {}
    for linha in ler_arq(ATIVADOS).splitlines():
        p = linha.split("|", 2)
        if len(p) == 3 and p[1].isdigit():
            res[p[0]] = (int(p[1]), p[2])
    return res


def servico(unidade):
    ativo = sh("systemctl", "is-active", unidade).strip() == "active"
    ligado = sh("systemctl", "is-enabled", unidade).strip() in ("enabled", "enabled-runtime", "static", "generated")
    return ativo, ligado


def tipo_montagem(ponto):
    return sh("findmnt", "-no", "FSTYPE", ponto).strip()


def interfaces_wifi():
    return [n for n in os.listdir("/sys/class/net") if os.path.isdir(f"/sys/class/net/{n}/wireless")]


def conexoes_ativas():
    """[(uuid, tipo, dispositivo)] das conexões Wi-Fi/cabo ligadas."""
    res = []
    for linha in sh("nmcli", "-t", "-f", "UUID,TYPE,DEVICE", "con", "show", "--active").splitlines():
        p = linha.split(":")
        if len(p) >= 3 and p[1] in ("802-11-wireless", "802-3-ethernet"):
            res.append((p[0], p[1], p[2]))
    return res


def dns_em_uso():
    """{dispositivo: [servidores]} segundo o systemd-resolved."""
    res = {}
    for linha in sh("resolvectl", "dns").splitlines():
        m = re.match(r"Link \d+ \(([^)]+)\):\s*(.*)", linha)
        if m and m.group(2).strip():
            res[m.group(1)] = m.group(2).split()
    return res


def estado_ajustes(perfil, sis):
    e = {}
    sw, pr = ler_sysctl("vm.swappiness"), ler_sysctl("vm.vfs_cache_pressure")
    conf = os.path.exists(SYSCTL_FILE)
    nomes_perfil = NOME_PERFIL
    outro = f"feito para outro perfil: aplique de novo para usar o de {nomes_perfil[perfil]}"
    esperado_sw = {"2gb": "180", "4gb": "180", "8gb": "100", "16gb": "80", "32gb": "60"}[perfil]
    if pouca_ram(perfil) and os.path.exists(ZSWAP_GRUB):
        esperado_sw = "100"       # 180 é só para o zram
    if conf and sw in ("60", "80", "100", "180") and sw != esperado_sw:
        e["memoria"] = (False, True, f"swappiness {sw}, {outro}")
    else:
        e["memoria"] = (conf and sw == esperado_sw, conf, f"swappiness {sw}, vfs_cache_pressure {pr}")
    z = ler_zram()
    _ativo, ligado = servico("zramswap")
    pct = re.search(r"^PERCENT=(\d+)", ler_arq("/etc/default/zramswap"), re.M)
    esperado_pct = {"2gb": "150", "4gb": "100", "8gb": "50", "16gb": "25", "32gb": "12"}[perfil]
    if ligado and pct and pct.group(1) != esperado_pct:
        e["zram"] = (False, True, f"{pct.group(1)}% da RAM, {outro}")
    else:
        e["zram"] = (sis.get("zram", False) or bool(z), ligado,
                     f"{humano(z[0])} comprimidos em {humano(z[1])} de RAM" if z else "")
    g_ativo = sh("systemctl", "is-active", "otimizador-mint-guardiao.timer").strip() == "active"
    g = ler_guardiao()
    det_g = ""
    if g.get("ultima"):
        det_g = f"última conferência {fmt_data(g['ultima'])}"
        hist = g.get("historico", [])
        if hist:
            u = hist[-1]
            det_g += (f" · reaplicou {', '.join(nome_ajuste(k) for k in u['itens'])} em {fmt_data(u['quando'])}"
                      + ("" if u.get("ok") else " (com falhas)"))
    e["guardiao"] = (g_ativo, os.path.exists(GUARDIAO_TIMER), det_g)
    zs_conf = os.path.exists(ZSWAP_GRUB)
    zs_agora = ler_arq("/sys/module/zswap/parameters/enabled").strip() == "Y"
    comp = ler_arq("/sys/module/zswap/parameters/compressor").strip()
    usado = ler_arq("/sys/kernel/debug/zswap/stored_pages").strip()
    e["zswap"] = (zs_agora, zs_conf, (f"{comp}, até {ler_arq('/sys/module/zswap/parameters/max_pool_percent').strip()}"
                                      "% da RAM" + (f", {humano(int(usado) * 4096)} guardados" if usado.isdigit() else ""))
                  if zs_agora else "")
    for s in ("earlyoom", "preload", "tlp"):
        a, l = servico(s)
        e[s] = (a, l, "serviço rodando" if a else "")
    m = re.search(r"-m (\d+)", ler_arq("/etc/default/earlyoom"))
    esperado_m = {"2gb": "10", "4gb": "8", "8gb": "5", "16gb": "3", "32gb": "2"}[perfil]
    if e["earlyoom"][1] and m and m.group(1) != esperado_m:
        e["earlyoom"] = (False, True, f"age com {m.group(1)}% de RAM livre, {outro}")
    raiz = sis.get("disco_raiz", "")
    agend = ler_arq(f"/sys/block/{raiz}/queue/scheduler") if raiz else ""
    tipo = sis.get("tipo_disco", "HD" if sis.get("hd") else "SSD")
    esperado = {"HD": "[bfq]", "SSD": "[mq-deadline]", "NVMe": "[none]", "eMMC": "[mq-deadline]",
                "Virtual": "[none]"}.get(tipo, "[")
    regra = ler_arq(UDEV_FILE)
    conf = bool(regra) and (tipo == "HD" or "nvme" in regra)     # regra antiga só tinha o HD
    conf = conf and (tipo not in ("eMMC", "Virtual") or "mmcblk" in regra)   # antes da 1.14 não tinha eMMC/virtual
    agora = esperado in agend
    em_uso = re.search(r"\[([^\]]+)\]", agend)
    nome_ag = {"bfq": "BFQ", "mq-deadline": "mq-deadline", "none": "nenhum (o SSD organiza)"}.get(
        em_uso.group(1), em_uso.group(1)) if em_uso else "?"
    e["disco"] = (agora, conf, f"agendador em uso: {nome_ag}")      # o TRIM tem interruptor próprio, abaixo
    # ---- 1.9: boot, kernel e vídeo
    initrd = f"/boot/initrd.img-{os.uname().release}"
    dep = bool(re.search(r"^MODULES=dep", ler_arq("/etc/initramfs-tools/initramfs.conf"), re.M))
    tam = os.path.getsize(initrd) if os.path.exists(initrd) else 0
    antes = ler_arq(os.path.join(BACKUPS, "initramfs-antes-mb")).strip()
    # vale se ficou menor que o completo de antes (sem essa medida, das versões antigas: menor que 60 MB)
    menor = tam < int(antes) * 2**20 if antes.isdigit() else tam < 60 * 2**20
    if os.path.exists(os.path.join(BACKUPS, "initramfs-nao-ajuda")) and not dep:
        e["initramfs"] = (False, False, "neste PC o enxuto fica maior (firmware da placa de vídeo)")
    else:
        e["initramfs"] = (dep and 0 < tam and menor, dep, f"initramfs de {humano(tam)}" if tam else "")
    boot_ok = os.path.exists(os.path.join(BACKUPS, "boot-limpo"))
    casper = sh("systemctl", "is-enabled", "casper-md5check.service").strip()
    e["bootlimpo"] = (boot_ok and casper in ("masked", ""), boot_ok, "")
    dropins = glob.glob("/etc/systemd/system/*.service.d/zz-otimizador-mint.conf")
    e["manutencao"] = (bool(dropins), bool(dropins), f"{len(dropins)} tarefas esperando 10 min" if dropins else "")
    for chave, arq, valor, sysfs in (
            ("hwpboost", "otimizador-hwpboost.conf", "1", "/sys/devices/system/cpu/intel_pstate/hwp_dynamic_boost"),
            ("mglru", "otimizador-mglru.conf", "1000", "/sys/kernel/mm/lru_gen/min_ttl_ms")):
        conf = os.path.exists(f"/etc/tmpfiles.d/{arq}")
        e[chave] = (conf and ler_arq(sysfs) == valor, conf, "")
    conf = os.path.exists("/etc/sysctl.d/99-zz-otimizador-reclaim.conf")
    e["memfluida"] = (conf and ler_sysctl("vm.watermark_scale_factor") == "125", conf,
                      f"watermark_scale_factor {ler_sysctl('vm.watermark_scale_factor')}")
    conf = "preempt=full" in ler_arq("/etc/default/grub")
    e["preempt"] = ("preempt=full" in ler_arq("/proc/cmdline"), conf, "")
    marca = "otimizador-mint: video pela GPU"
    video = any(marca in ler_arq(f) for f in glob.glob(os.path.join(CASA, ".local/share/applications/*.desktop"))) \
        or marca in ler_arq(os.path.join(CASA, ".config/mpv/mpv.conf"))
    e["videogpu"] = (video, video, "")
    apst = ler_arq("/sys/module/nvme_core/parameters/default_ps_max_latency_us")
    tem_conf = os.path.exists("/etc/modprobe.d/otimizador-nvme.conf")
    e["nvmeapst"] = (apst == "0", tem_conf, "APST desligado" if apst == "0" else "")
    lazy = "lazytime" in sh("findmnt", "-no", "OPTIONS", "/")
    e["lazytime"] = (lazy, lazy, "/ montado com lazytime" if lazy else "")
    comp = sh("xfconf-query", "-c", "xfwm4", "-p", "/general/use_compositing").strip()
    e["compositor"] = (comp == "false", comp == "false", "compositor do xfwm4 desligado" if comp == "false" else "")
    def xq(canal, prop):
        return sh("xfconf-query", "-c", canal, "-p", prop).strip()
    gtk_anim = xq("xsettings", "/Gtk/EnableAnimations")
    sombra = xq("xfwm4", "/general/show_frame_shadow")
    ini = ler_arq(os.path.join(CASA, ".config/gtk-3.0/settings.ini"))
    anim_conf = os.path.exists(os.path.join(CASA, ".local/share/otimizador-mint/animacoes-antes.txt")) or \
        "gtk-enable-animations=0" in ini
    anim_agora = gtk_anim == "false" and sombra == "false"
    e["animacoes"] = (anim_agora, anim_conf, "animações do GTK, sombras e transparências desligadas" if anim_agora
                      else ("algum programa religou parte dos efeitos: aplique de novo" if anim_conf else ""))
    grub = re.search(r"^GRUB_TIMEOUT=(\S+)", ler_arq("/etc/default/grub"), re.M)
    g = grub.group(1).strip('"') if grub else "?"
    rapido = g.isdigit() and int(g) <= 2
    e["grub"] = (rapido, rapido, f"espera de {g} s no menu de boot")
    cc, qd = ler_sysctl("net.ipv4.tcp_congestion_control"), ler_sysctl("net.core.default_qdisc")
    e["rede"] = (cc == "bbr", os.path.exists(REDE_FILE), f"controle {cc}, fila {qd}")
    fo = ler_sysctl("net.ipv4.tcp_fastopen")
    e["redeplus"] = (fo == "3" and ler_sysctl("net.ipv4.tcp_mtu_probing") == "1", os.path.exists(PACOTES_FILE),
                     f"fast open {fo}, MTU automático {ler_sysctl('net.ipv4.tcp_mtu_probing')}")
    ps = [sh("iw", "dev", i, "get", "power_save").strip().split(":")[-1].strip() for i in interfaces_wifi()]
    wifi_off = bool(ps) and all(x == "off" for x in ps)
    if os.path.exists(WIFI_NM_ANTIGO) and not os.path.exists(WIFI_NM):
        # configuração da versão antiga: o Ubuntu religa a economia; precisa aplicar de novo
        e["wifi"] = (False, True, "configuração antiga, que o Ubuntu desfaz: aplique de novo")
    else:
        guarda = servico("otimizador-wifi.service")[0]
        if os.path.exists(WIFI_NM) and not os.path.exists(WIFI_GUARDA):
            # 1.10 ou antes: sem o guarda, o driver e a suspensão religam a economia
            e["wifi"] = (False, True, "versão antiga, sem o guarda: a economia volta sozinha · "
                         "agora: " + ("desligada" if wifi_off else "ligada"))
        else:
            e["wifi"] = (wifi_off and guarda, os.path.exists(WIFI_NM),
                         "economia de energia: " + ("desligada" if wifi_off else "ligada")
                         + (" · conferida em cada conexão" if guarda else ""))
    dns_manual, servs = False, []
    usados = dns_em_uso()
    for uuid, _t, dev in conexoes_ativas():
        if sh("nmcli", "-g", "ipv4.ignore-auto-dns", "con", "show", uuid).strip() == "yes":
            dns_manual = True
        servs += usados.get(dev, [])
    if dns_manual and not os.path.exists("/etc/otimizador-mint/dns"):
        # da versão antiga: vale só nas redes que estavam ativas; aplicar de novo leva para todas
        servs = ["só nesta rede; aplique de novo para valer em todas"] + servs
        dns_manual_ok = False
    else:
        dns_manual_ok = dns_manual
    e["dns"] = (dns_manual_ok, dns_manual, "em uso: " + ", ".join(dict.fromkeys(s for s in servs if ":" not in s))
                if servs else "")
    e["aptrapido"] = (os.path.exists(APT_FILE),) * 2 + ("",)
    cpu = cpu_estado()
    tem_cpu = os.path.exists(CPU_TLP) or os.path.exists(CPU_SERV)
    rapido = cpu["epp"] == "performance" if cpu["epp"] else cpu["gov"] == "performance"
    if cpu["epp"] and os.path.exists(CPU_SERV) and cpu["gov"] == "performance":
        rapido = False          # o Automático deixa o clock descer parado; "performance" no governor prende alto
    cpu_ok = tem_cpu and (rapido or (os.path.exists(CPU_TLP) and not na_tomada()))   # na bateria o TLP economiza
    e["cpu"] = (cpu_ok, tem_cpu, f"agora: {cpu['gov']}" + (f", {cpu['epp']}" if cpu["epp"] else "")
                + ("" if na_tomada() else " (na bateria fica econômico)"))
    e["cpubat"] = (os.path.exists(CPU_BAT),) * 2 + ("",)
    lims = [ler_arq(f) for f in limites_bateria()]
    e["bateria80"] = (os.path.exists(BATERIA_UNIT) and all(x == "80" for x in lims), os.path.exists(BATERIA_UNIT),
                      "limite agora: " + ", ".join(f"{x}%" for x in lims) if lims else "")
    fixo = os.path.exists(CPU_FIXO_TLP) or os.path.exists(CPU_FIXO_SERV)
    modo = modo_do_arquivo_cpu() if fixo else ""
    valendo = fixo
    if fixo and modo in ("desempenho", "equilibrado", "economia"):
        g, ep, _t = cpu_esperado(modo, cpu["govs"], cpu["hwp"])
        valendo = cpu["gov"] == g and (not cpu["epp"] or cpu["epp"] == ep)
    det = f"governor {cpu['gov']}" + (f", preferência {cpu['epp']}" if cpu["epp"] else "") if fixo else ""
    # ajustes de versões antigas que mexem nas mesmas chaves do TLP: o Corrigir tira eles
    if fixo and (tem_cpu or re.search(r"^(CPU_|PLATFORM_)", ler_arq(CPU_BAT), re.M)):
        valendo = False
        det = "ajustes de versões antigas competem com ele · " + det
    e["cpufixo"] = (valendo, fixo, det)
    psd = psd_ligado()
    e["psd"] = (psd, psd, "")
    ff = firefox_ajustado()
    e["firefox"] = (ff, ff, "")
    apps = bool(shutil.which("btop")) and bool(shutil.which("bleachbit"))
    e["apps"] = (apps, apps, "btop e BleachBit instalados" if apps else "")
    tmp_agora = tipo_montagem("/tmp") == "tmpfs"
    unidade = ler_arq(TMP_UNIT)
    lim = re.search(r"size=(\d+)%", unidade)
    if lim and int(lim.group(1)) > 25:
        e["tmpram"] = (False, True, f"limite antigo de {lim.group(1)}% da RAM: aplique de novo para 25%")
    else:
        e["tmpram"] = (tmp_agora, bool(unidade),
                       ("/tmp em tmpfs" + (f", até {lim.group(1)}% da RAM" if lim else "")) if tmp_agora else "")
    cu = cache_unit()
    cache_agora = tipo_montagem(os.path.join(CASA, ".cache")) == "tmpfs"
    e["cacheram"] = (cache_agora, bool(cu) and os.path.exists(cu), "~/.cache em tmpfs" if cache_agora else "")
    e["appsram"] = (os.path.exists(APPS_RAM_AUTO),) * 2 + ("",)
    e["harpyram"] = harpy_ram_estado()
    freq, _ult = desfrag_auto()
    e["desfragauto"] = (bool(freq), bool(freq), {"weekly": "toda semana", "monthly": "todo mês"}.get(freq, ""))
    a, l = servico("fstrim.timer")
    e["trimauto"] = (l, l, "")
    e.update(estado_jogos(sis))
    return e


MANGOHUD_CONF = os.path.join(CASA, ".config", "MangoHud", "MangoHud.conf")
GAMEMODE_INI = "/etc/gamemode.ini"
JG_AJUDANTE = "/usr/local/bin/otimizador-mint-jogo"
SHADER_ENV = "/etc/profile.d/otimizador-jogos.sh"
NTSYNC_MOD = "/etc/modules-load.d/otimizador-ntsync.conf"
NTSYNC_UDEV = "/etc/udev/rules.d/60-otimizador-ntsync.rules"
JG_MARCA = "otimizador-mint: jogos na placa dedicada"
JG_VARS = ("__NV_PRIME_RENDER_OFFLOAD", "DRI_PRIME")


def jogosgpu_onde():
    """Lançadores que o otimizador mandou para a placa dedicada (atalhos e Flatpaks)."""
    onde = [os.path.basename(f)[:-8] for f in glob.glob(os.path.join(CASA, ".local/share/applications/*.desktop"))
            if JG_MARCA in ler_arq(f)]
    for _n, _cmd, fp in LANCADORES:
        if any(v in ler_arq(os.path.join(CASA, ".local/share/flatpak/overrides", fp)) for v in JG_VARS):
            onde.append(fp)
    return onde


HEADSET_UNIT = os.path.join(CASA, ".config/systemd/user/otimizador-mint-headset.service")


def estado_jogos(sis):
    e = {}
    ini = ler_arq(GAMEMODE_INI)
    conf = "Gerado pelo Otimizador Mint" in ini or "Gerado pelo Control Center" in ini
    placa = sis.get("jg_placa")
    ok = conf and bool(shutil.which("gamemoded")) and os.path.exists(JG_AJUDANTE)
    det = f"placa dos jogos: {placa['card']} ({placa['fab']})" if conf and placa else ""
    dev = re.search(r"^gpu_device=(\d+)", ini, re.M)
    if conf and placa and placa["fab"] == "AMD" and (not dev or f"card{dev.group(1)}" != placa["card"]):
        ok, det = False, f"a placa AMD agora é a {placa['card']}: aplique de novo"
    elif conf and placa and placa["fab"] == "NVIDIA" and not shutil.which("nvidia-settings"):
        ok, det = False, "falta o nvidia-settings para o modo desempenho da placa: aplique de novo"
    e["gamemode"] = (ok, conf, det)
    vivo = os.path.exists(HEADSET_UNIT) and sh("systemctl", "--user", "is-active", "otimizador-mint-headset.service").strip() == "active"
    e["headset"] = (vivo, os.path.exists(HEADSET_UNIT), "")
    auto = os.path.join(CASA, ".config/autostart/control-center-fh-bandeja.desktop")
    rodando = bool(sh("pgrep", "-f", "bandeja.py").strip())
    e["bandeja"] = (os.path.exists(auto) and rodando, os.path.exists(auto),
                    "no painel agora" if rodando else "abre no próximo login" if os.path.exists(auto) else "")
    at = sh("xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", "/commands/custom/<Primary><Alt>j").strip() \
        if shutil.which("xfconf-query") else ""
    e["atalhojogo"] = ("bandeja.py --modo-jogo" in at, "bandeja.py --modo-jogo" in at, "")
    at = sh("xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", "/commands/custom/<Primary><Alt>x").strip() \
        if shutil.which("xfconf-query") else ""
    # o K entrou por último; se outro programa já usava a tecla, não há o que corrigir
    novo = "painel_jogo.py" in at and sh("xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p",
                                         "/commands/custom/<Primary><Alt>k").strip() != ""
    e["atalhoxray"] = (novo, "painel_jogo.py" in at, "" if novo or "painel_jogo.py" not in at else
                       "há atalhos novos: clique em Corrigir")
    conf = os.path.exists("/etc/otimizador-mint/prioridade-jogo")
    serv = os.path.isdir("/sys/fs/cgroup/system.slice/otimizador-mint-regras.service")
    agora = {}
    if conf and serv:
        try:
            agora = json.load(open("/run/otimizador-mint-regras.json"))
        except (OSError, ValueError):
            pass
    e["priojogo"] = (conf and serv, conf, "" if not conf else "o serviço que percebe o jogo está parado" if not serv
                     else f"valendo agora: {agora['jogo']}" if agora.get("threads") else "esperando um jogo abrir")
    mh = ler_arq(MANGOHUD_CONF)
    mh_conf = "Gerado pelo Control Center" in mh or "Gerado pelo Otimizador Mint" in mh
    e["mangohud"] = (mh_conf and bool(shutil.which("mangohud")), mh_conf,
                     ("só o FPS" if "(minimo)" in mh else "completo")
                     + ("" if "log_interval=0" in mh else "; escolha o estilo de novo para gravar o FPS no relatório do XRay")
                     if mh_conf else "")
    env = ler_arq(SHADER_ENV)
    mesa = re.search(r"MESA_SHADER_CACHE_MAX_SIZE=(\d+)G", env)
    nv = re.search(r"DISK_CACHE_SIZE=(\d+)", env)
    gbs = int(mesa.group(1)) if mesa else int(nv.group(1)) // 2**30 if nv else 0
    vale = bool(env) and ("__GL_SHADER_DISK_CACHE_SIZE" in os.environ or "MESA_SHADER_CACHE_MAX_SIZE" in os.environ)
    e["shadercache"] = (vale, bool(env), f"até {gbs} GB" if env and gbs else "")
    try:
        modo = os.stat("/dev/ntsync").st_mode
    except OSError:
        modo = 0
    conf = os.path.exists(NTSYNC_MOD) and os.path.exists(NTSYNC_UDEV)
    e["ntsync"] = (bool(modo) and modo & 0o006 == 0o006, conf, "/dev/ntsync pronto para os jogos" if modo else "")
    onde = jogosgpu_onde()
    e["jogosgpu"] = (bool(onde), bool(onde), ("na dedicada: " + ", ".join(onde)) if onde else "")
    return e


# quando não há registro (ajuste feito antes da versão 1.3), a data vem do arquivo que ele criou
ARQ_DO_AJUSTE = {
    "memoria": [SYSCTL_FILE], "rede": [REDE_FILE], "redeplus": [PACOTES_FILE], "aptrapido": [APT_FILE],
    "cpu": [CPU_TLP, CPU_SERV], "cpubat": [CPU_BAT], "bateria80": [BATERIA_UNIT], "cpufixo": [CPU_FIXO_TLP, CPU_FIXO_SERV],
    "zram": ["/etc/default/zramswap"], "zswap": [ZSWAP_GRUB],
    "animacoes": [os.path.join(CASA, ".local/share/otimizador-mint/animacoes-antes.txt")],
    "earlyoom": ["/etc/default/earlyoom"], "disco": [UDEV_FILE], "tmpram": [TMP_UNIT], "appsram": [APPS_RAM_AUTO],
    "harpyram": [HARPY_UNIT], "wifi": [WIFI_NM, WIFI_NM_ANTIGO],
    "lazytime": [os.path.join(BACKUPS, "lazytime-pontos")], "dns": [os.path.join(BACKUPS, "dns-conexoes")],
    "desfragauto": [DESFRAG_TIMER], "gamemode": ["/etc/gamemode.ini"],
    "shadercache": ["/etc/profile.d/otimizador-jogos.sh"], "ntsync": ["/etc/modules-load.d/otimizador-ntsync.conf"],
}


def data_ativacao(chave, ativados):
    if chave in ativados:
        return ativados[chave][0]
    for arq in ARQ_DO_AJUSTE.get(chave, []):
        try:
            return int(os.path.getmtime(arq))
        except OSError:
            pass
    return None


VERDE, AMARELO, CINZA = "#6cc77a", "#e3b341", "#8b8f98"
# só passam a valer depois de reiniciar
SO_NO_BOOT = {"grub", "tmpram", "cacheram", "nvmeapst", "preempt", "shadercache"}


def espera_boot(chave, estado):
    """Configurado e só falta reiniciar (não é problema)."""
    agora, conf, det = estado
    return conf and not agora and chave in SO_NO_BOOT and "aplique de novo" not in det


def precisa_corrigir(chave, estado):
    """Ligado, mas sem efeito: precisa aplicar de novo."""
    agora, conf, _det = estado
    return conf and not agora and not espera_boot(chave, estado)


def texto_status(chave, estado, ativados):
    """Linha de status (com cores, em markup) mostrada embaixo de cada ajuste."""
    if chave in LIMPEZAS:
        if chave in ativados:
            return f'<span foreground="{CINZA}">Última vez: {fmt_data(ativados[chave][0])}</span>'
        return f'<span foreground="{CINZA}">Última vez: sem registro ainda</span>'
    if estado is None:
        return ""
    agora, conf, det = estado
    det = GLib.markup_escape_text(det) if det else ""
    quando = data_ativacao(chave, ativados)
    desde = f" desde {fmt_data(quando)}" if quando and conf else ""
    if agora and conf:
        return f'<span foreground="{VERDE}">● Ativo agora{desde}</span>' + (f" · {det}" if det else "")
    if espera_boot(chave, estado):
        return f'<span foreground="{AMARELO}">◐ Configurado{desde}: vale depois de reiniciar</span>'
    if conf:
        return (f'<span foreground="{AMARELO}">⚠ Configurado{desde}, mas não está valendo agora. '
                f'Aplique de novo</span>' + (f" · {det}" if det else ""))
    if agora:
        return f'<span foreground="{AMARELO}">◐ Desligado: some depois de reiniciar</span>' + (f" · {det}" if det else "")
    return f'<span foreground="{CINZA}">○ Inativo</span>' + (f" · {det}" if det else "")


# ================================================================ processador
CPU_DIR = "/sys/devices/system/cpu"
MODOS_CPU = [
    ("desempenho", "Desempenho máximo",
     "O processador sobe ao máximo na hora e o turbo fica livre. Programas, compilação e jogos respondem "
     "mais rápido. Parado, ele ainda descansa (em Intel e AMD modernos), sem esquentar à toa."),
    ("equilibrado", "Equilibrado",
     "Meio-termo fixo: acelera um pouco menos rápido que o Automático e gasta menos energia. Turbo ligado."),
    ("economia", "Economia",
     "Prefere frequências baixas e desliga o turbo. Mais silencioso, frio e com bateria durando mais."),
]


def cpu_estado():
    base = f"{CPU_DIR}/cpu0/cpufreq"
    turbo = ""
    if os.path.exists(f"{CPU_DIR}/intel_pstate/no_turbo"):
        turbo = "ligado" if ler_arq(f"{CPU_DIR}/intel_pstate/no_turbo") == "0" else "desligado"
    elif os.path.exists(f"{CPU_DIR}/cpufreq/boost"):
        turbo = "ligado" if ler_arq(f"{CPU_DIR}/cpufreq/boost") == "1" else "desligado"
    freqs = []
    for f in glob.glob(f"{CPU_DIR}/cpu[0-9]*/cpufreq/scaling_cur_freq"):
        try:
            freqs.append(int(ler_arq(f)))
        except ValueError:
            pass
    modelo = ""
    for linha in ler_arq("/proc/cpuinfo").splitlines():
        if linha.startswith("model name"):
            modelo = re.sub(r"\(R\)|\(TM\)|CPU|@.*", "", linha.split(":", 1)[1]).split()
            modelo = " ".join(modelo)
            break
    return {
        "driver": ler_arq(f"{base}/scaling_driver"), "gov": ler_arq(f"{base}/scaling_governor"),
        "govs": ler_arq(f"{base}/scaling_available_governors").split(),
        "epp": ler_arq(f"{base}/energy_performance_preference"), "turbo": turbo,
        "mhz": sum(freqs) // len(freqs) // 1000 if freqs else 0, "nucleos": nucleos_fisicos(), "threads": NCPU,
        "modelo": modelo,
        "max_mhz": int(ler_arq(f"{base}/cpuinfo_max_freq", "0") or 0) // 1000,
        "hwp": ler_arq(f"{CPU_DIR}/intel_pstate/status") == "active"
        or ler_arq(f"{base}/scaling_driver") == "amd-pstate-epp",
    }


def nucleos_fisicos():
    """Núcleos de verdade (os threads do SMT/Hyper-Threading não contam)."""
    n = {(ler_arq(d + "/physical_package_id").strip(), ler_arq(d + "/die_id").strip(), ler_arq(d + "/core_id").strip())
         for d in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/topology")}
    return len(n) or NCPU


def tem_bateria():
    """Notebook: bateria do próprio PC (não a de mouse ou teclado)."""
    return any(ler_arq(b + "/type").strip() == "Battery" and ler_arq(b + "/scope").strip() != "Device"
               for b in glob.glob("/sys/class/power_supply/*"))


def cpu_esperado(modo, govs, hwp=False):
    """O mesmo cálculo do script: (governor, EPP, turbo)."""
    if modo == "desempenho":
        # notebook com HWP/EPP: "powersave" + EPP "performance" (sobe na hora, descansa parado);
        # PC de mesa: clock sempre alto (o dinâmico é o modo Automático)
        g, e, t = ("powersave" if hwp and tem_bateria() else "performance"), "performance", "ligado"
    elif modo == "equilibrado":
        g = "schedutil" if "schedutil" in govs else "ondemand" if "ondemand" in govs else "powersave"
        e, t = "balance_performance", "ligado"
    else:
        g, e, t = "powersave", "power", "desligado"
    if govs and g not in govs:
        g = govs[0]
    return g, e, t


def cpu_modo_atual(c):
    for modo, *_ in MODOS_CPU:
        g, e, t = cpu_esperado(modo, c["govs"], c["hwp"])
        if c["gov"] == g and (not c["epp"] or c["epp"] == e) and (not c["turbo"] or c["turbo"] == t):
            return modo
    return None


# ================================================================ apps na RAM
APPS_CONHECIDOS = [
    ("Firefox", "firefox", "/usr/lib/firefox"), ("Thunderbird", "thunderbird", "/usr/lib/thunderbird"),
    ("Google Chrome", "google-chrome", "/opt/google/chrome"), ("Chromium", "chromium", "/usr/lib/chromium"),
    ("Brave", "brave-browser", "/opt/brave.com/brave"), ("Microsoft Edge", "microsoft-edge", "/opt/microsoft/msedge"),
    ("VS Code", "com.visualstudio.code", "/usr/share/code"), ("LibreOffice", "libreoffice-main", "/usr/lib/libreoffice"),
    ("GIMP", "gimp", "/usr/lib/gimp"), ("Inkscape", "inkscape", "/usr/lib/inkscape"),
    ("Discord", "discord", "/usr/share/discord"), ("Spotify", "spotify-client", "/usr/share/spotify"),
    ("Telegram", "telegram", "/opt/telegram"), ("OnlyOffice", "onlyoffice-desktopeditors", "/opt/onlyoffice"),
    ("Steam", "steam", os.path.join(CASA, ".local/share/Steam/ubuntu12_64")),
]


def listar_apps_ram():
    """Apps instalados que dá para pré-carregar: [(nome, ícone, pasta)]."""
    apps = [(n, i, p) for n, i, p in APPS_CONHECIDOS if os.path.isdir(p) and " " not in p]
    for base in ("/var/lib/flatpak/app", os.path.join(CASA, ".local/share/flatpak/app")):
        for pasta in sorted(glob.glob(os.path.join(base, "*", "current", "active", "files"))):
            app_id = pasta.split("/app/")[1].split("/")[0]
            if " " not in pasta:
                apps.append((app_id.split(".")[-1].replace("-", " ").title() + " (Flatpak)", app_id, pasta))
    return apps


def residencia(pasta):
    """(tamanho em bytes, % que já está na RAM) usando o vmtouch, se existir."""
    tam = tamanho_dir(pasta)
    if not shutil.which("vmtouch"):
        return tam, None
    m = re.search(r"Resident Pages:.*?([\d.]+)%", sh("vmtouch", pasta))
    return tam, float(m.group(1)) if m else None


def apps_ram_escolhidos():
    return set(l.strip() for l in ler_arq(APPS_RAM_LISTA).splitlines() if l.strip())


# ================================================================ rede
DNS_CANDIDATOS = [("Cloudflare", "1.1.1.1"), ("Google", "8.8.8.8"), ("Quad9", "9.9.9.9"),
                  ("OpenDNS", "208.67.222.222"), ("AdGuard", "94.140.14.14")]
DOMINIOS_TESTE = ["google.com", "youtube.com", "wikipedia.org", "github.com", "mercadolivre.com.br",
                  "gov.br", "uol.com.br", "debian.org"]


def placas_rede():
    lista = []
    conexoes = {}
    for linha in sh("nmcli", "-t", "-f", "DEVICE,CONNECTION", "dev").splitlines():
        p = linha.split(":", 1)
        if len(p) == 2:
            conexoes[p[0]] = p[1]
    for n in sorted(os.listdir("/sys/class/net")):
        base = f"/sys/class/net/{n}"
        if n == "lo" or not os.path.exists(base + "/device"):
            continue
        d = {"nome": n, "wifi": os.path.isdir(base + "/wireless"), "estado": ler_arq(base + "/operstate"),
             "mtu": ler_arq(base + "/mtu"), "conexao": conexoes.get(n, ""), "ip": ""}
        m = re.search(r"inet (\S+)", sh("ip", "-4", "-o", "addr", "show", "dev", n))
        d["ip"] = m.group(1).split("/")[0] if m else ""
        if d["wifi"]:
            link = sh("iw", "dev", n, "link")
            for chave, rx in (("sinal", r"signal: (-?\d+) dBm"), ("taxa", r"[tr]x bitrate:\s*([\d.]+) MBit/s"),
                              ("freq", r"freq: (\d+)")):
                m = re.search(rx, link)
                d[chave] = m.group(1) if m else ""
            d["economia"] = sh("iw", "dev", n, "get", "power_save").strip().split(":")[-1].strip()
        else:
            eth = sh("ethtool", n)
            d["cabo"] = "Link detected: yes" in eth
            m = re.search(r"Speed: (\d+)Mb/s", eth)
            d["velocidade"] = m.group(1) if m else ""
            m = re.search(r"Duplex: (\w+)", eth)
            d["duplex"] = m.group(1).lower() if m and m.group(1) != "Unknown!" else ""
            m = re.search(r"Auto-negotiation: (\w+)", eth)
            d["autoneg"] = m.group(1) if m else ""
            bloco = re.search(r"Supported link modes:(.*?)\n\s*Supported pause", eth, re.S)
            d["modos"] = re.findall(r"(\d+)baseT/(Half|Full)", bloco.group(1)) if bloco else []
        lista.append(d)
    return lista


def gateway_padrao():
    m = re.search(r"default via (\S+) dev (\S+)", sh("ip", "route", "show", "default"))
    return (m.group(1), m.group(2)) if m else ("", "")


def ping_stats(host, n=10):
    out = sh("ping", "-n", "-q", "-c", str(n), "-i", "0.2", "-W", "2", host)
    perda = re.search(r"([\d.]+)% packet loss", out)
    rtt = re.search(r"= ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms", out)
    return {"perda": float(perda.group(1)) if perda else 100.0,
            "media": float(rtt.group(2)) if rtt else None, "variacao": float(rtt.group(4)) if rtt else None}


def dns_roteador(dev):
    for linha in sh("nmcli", "-g", "DHCP4.OPTION", "dev", "show", dev).replace(" | ", "\n").splitlines():
        if "domain_name_servers" in linha:
            return linha.split("=", 1)[1].split()[0].strip()
    return ""


def dns_tempo(ip):
    """Mediana do tempo de resposta (ms) para os domínios de teste, e quantas falharam."""
    tempos, falhas = [], 0
    for dom in DOMINIOS_TESTE:
        m = re.search(r"Query time: (\d+) msec",
                      sh("dig", f"@{ip}", dom, "+tries=1", "+time=2", "+noall", "+stats"))
        if m:
            tempos.append(int(m.group(1)))
        else:
            falhas += 1
    tempos.sort()
    return (tempos[len(tempos) // 2] if tempos else None), falhas


def mtu_caminho(host="1.1.1.1"):
    for carga in (1472, 1464, 1452, 1440, 1420, 1400, 1372, 1300, 1200):
        if " 0% packet loss" in sh("ping", "-n", "-q", "-M", "do", "-s", str(carga), "-c", "1", "-W", "2", host):
            return carga + 28
    return None


def sinal_texto(dbm):
    try:
        v = int(dbm)
    except (TypeError, ValueError):
        return ""
    if v >= -55:
        return "ótimo"
    if v >= -67:
        return "bom"
    if v >= -75:
        return "fraco"
    return "muito fraco"


def nome_item(iid):
    """Nome legível de um item, inclusive os que levam parâmetro (cpumodo=..., eth=...)."""
    base, _, arg = iid.partition("=")
    if base == "profunda":
        return "Limpeza profunda"
    if base == "cpumodo":
        return f"Processador: modo {arg}"
    if base == "cpufixo":
        return f"Processador: modo {arg} (fica depois de reiniciar)"
    if base == "cpufixooff":
        return "Processador: padrão do sistema"
    if base == "mangohud":
        return "MangoHud: " + ("só o FPS" if arg == "minimo" else "completo")
    if base == "dnsusar":
        nome = next((n for n, ip in DNS_CANDIDATOS if ip == arg), "do roteador" if arg == "roteador" else arg)
        return f"DNS: usar {nome}"
    if base == "eth":
        ifc, _, modo = arg.partition(":")
        if modo == "auto":
            return f"Placa {ifc}: negociação automática"
        vel, _, dup = modo.partition(":")
        return f"Placa {ifc}: {vel} Mb/s {dup} duplex"
    if iid not in NOMES and iid.endswith("off") and iid[:-3] in NOMES:
        return f"Desligar: {NOMES[iid[:-3]]}"
    return NOMES.get(iid, iid)


DNS_TESTE = os.path.join(LOG_DIR, "dns-teste.json")


def guardar_teste_dns(validos, em_uso):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(DNS_TESTE, "w") as f:
            json.dump({"data": int(time.time()), "em_uso": list(em_uso),
                       "resultados": [{"nome": n, "ip": ip, "ms": ms} for n, ip, ms, _f in validos]}, f)
    except OSError:
        pass


def dns_recomendado():
    """IP do DNS público que o último teste mostrou ser mais rápido que o atual, ou None.
    Sem teste, ou se o roteador/atual já é o mais rápido, não recomenda trocar."""
    try:
        teste = json.load(open(DNS_TESTE))
    except (OSError, ValueError):
        return None
    res = teste.get("resultados", [])
    if not res or time.time() - teste.get("data", 0) > 30 * 86400:
        return None
    melhor = res[0]
    if melhor["nome"].startswith("Roteador") or melhor["ip"] in teste.get("em_uso", []):
        return None
    atual = [r["ms"] for r in res if r["ip"] in teste.get("em_uso", []) or r["nome"].startswith("Roteador")]
    if atual and min(atual) - melhor["ms"] < 5:          # diferença pequena: não vale trocar
        return None
    return melhor["ip"]


def nome_ajuste(chave):
    extras = {"cpufixo": "Modo do processador", "desfragauto": "Desfragmentação automática",
              "trimauto": "TRIM automático", "tmpram": "/tmp na RAM", "cacheram": "Cache na RAM",
              "appsram": "Apps na RAM", "redeplus": "Ajustes de pacotes TCP", "dns": "DNS rápido",
              "cpumodo": "Modo do processador"}
    return extras.get(chave) or NOMES.get(chave, chave)


def conferir_item(item, est, cpu):
    """Confere no sistema se o item aplicado ficou valendo: ("ok"|"reinicio"|"falha", texto) ou None."""
    base, _, arg = item.partition("=")
    if base == "cpumodo":
        g, e, _t = cpu_esperado(arg, cpu["govs"], cpu["hwp"])
        ok = cpu["gov"] == g and (not cpu["epp"] or cpu["epp"] == e)
        return ("ok" if ok else "falha",
                f"governor {cpu['gov']}" + (f", preferência {cpu['epp']}" if cpu["epp"] else "")
                + (f", turbo {cpu['turbo']}" if cpu["turbo"] else ""))
    if base == "eth":
        ifc, _, modo = arg.partition(":")
        eth = sh("ethtool", ifc)
        auto = re.search(r"Auto-negotiation: (\w+)", eth)
        auto = auto.group(1) if auto else "?"
        ok = (modo == "auto") == (auto == "on")
        sem_cabo = "Link detected: yes" not in eth
        return ("ok" if ok else "falha",
                f"negociação automática {auto}" + (" (sem cabo agora: vale quando conectar)" if sem_cabo else ""))
    if base == "dnsusar":
        chave, esperado = "dns", arg != "roteador"
        if esperado:
            agora, conf, det = est["dns"]
            return ("ok", det) if arg in det else ("falha", det or "DNS não mudou")
    elif base in ("desfragsemanal", "desfragmensal"):
        chave, esperado = "desfragauto", True
    elif base.endswith("off") and base[:-3] in est:
        chave, esperado = base[:-3], False
    elif base in est:
        chave, esperado = base, True
    else:
        return None
    agora, conf, det = est[chave]
    if esperado:
        if conf and agora:
            return "ok", "ativo agora" + (f" ({det})" if det else "")
        if espera_boot(chave, (agora, conf, det)):
            return "reinicio", "configurado: vale depois de reiniciar"
        return "falha", ("configurado, mas não está valendo" if conf else "não ficou ativo") + \
            (f" ({det})" if det else "")
    if not conf and not agora:
        return "ok", "desligado"
    if not conf:
        return "reinicio", "desligado: o efeito some depois de reiniciar"
    return "falha", "continua ligado"


# ================================================================ organização da janela
# (grupo, [(página, título, ícone, o que tem nela)])
PAGINAS = [
    ("Visão geral", [
        ("inicio", "Início", "go-home-symbolic", "Resumo do computador e otimização em um clique"),
    ]),
    ("Desempenho", [
        ("processador", "Processador e energia", "power-profile-performance-symbolic",
         "Modo do processador, energia e bateria"),
        ("placavideo", "Placa de vídeo", "video-display-symbolic",
         "Limite de energia, overclock leve, vídeo pela placa e efeitos da tela"),
        ("memoria", "Memória", "media-flash-symbolic", "RAM, zram e o que roda direto na memória"),
        ("disco", "Disco", "drive-harddisk-symbolic", "Desempenho, desfragmentação e TRIM"),
        ("rede", "Rede", "network-wireless-symbolic", "Análise, DNS mais rápido e ajustes de pacotes"),
        ("navegador", "Navegador", "web-browser-symbolic", "Perfil na RAM, extensões, cache e chaveiro"),
        ("jogos", "Jogos", "applications-games-symbolic",
         "XRay, modo jogo, frametime estável e o jogo na placa certa"),
        ("inicializacao", "Inicialização", "system-run-symbolic",
         "Boot, o que mais atrasa, programas e serviços que abrem com o sistema"),
    ]),
    ("Hardware", [
        ("saude", "Saúde dos componentes", "computer-symbolic",
         "Processador, placa de vídeo, memória, placa-mãe, bateria, discos e periféricos: temperatura, erros e testes"),
        ("ventoinhas", "Ventoinhas e RGB", "weather-windy-symbolic",
         "Curva de cada ventoinha, perfis prontos e o RGB"),
        ("monitor", "Uso agora", "utilities-system-monitor-symbolic", "Processador, RAM, temperatura e disco ao vivo"),
    ]),
    ("Programas e espaço", [
        ("processos", "Processos", "system-run-symbolic",
         "O que está pesando agora, fechar ou baixar a prioridade, e regras durante os jogos"),
        ("programas", "Desinstalar programas", "edit-delete-symbolic",
         "Remove o programa e tudo que ele deixou, sem mexer no que os outros usam"),
        ("limpeza", "Limpeza", "edit-clear-all-symbolic", "Apaga só o que é lixo de verdade, na hora ou toda semana"),
        ("espaco", "Espaço em disco", "folder-symbolic", "O que está ocupando o disco"),
    ]),
    ("Sistema", [
        ("atualizacoes", "Atualizações", "system-software-update-symbolic",
         "Sistema, Flatpaks, driver de vídeo e firmware"),
        ("firewall", "Firewall e conexões", "security-high-symbolic",
         "Firewall num botão, quem recebe conexões e quanto cada programa usa de rede"),
        ("relatorio", "Relatório do PC", "x-office-document-symbolic",
         "Um PDF com as peças, a saúde, as temperaturas e os benchmarks"),
    ]),
    ("Control Center", [
        ("sistema", "Configurações", "emblem-system-symbolic",
         "Atualizar o app, aparência, ícone na bandeja, serviços do app, histórico e desinstalar"),
    ]),
]
TITULOS = {n: (t, d) for _g, ps in PAGINAS for n, t, _i, d in ps}

# página de cada ajuste (para o número de alertas no menu lateral)
PAGINA_DO_AJUSTE = {
    "zram": "memoria", "zswap": "memoria", "memoria": "memoria", "earlyoom": "memoria", "preload": "memoria",
    "tmpram": "memoria", "cacheram": "memoria", "appsram": "memoria",
    "cpufixo": "processador", "tlp": "processador", "cpu": "processador", "cpubat": "processador",
    "bateria80": "processador",
    "compositor": "placavideo", "animacoes": "placavideo",
    "disco": "disco", "lazytime": "disco", "nvmeapst": "disco", "desfragauto": "disco", "trimauto": "disco",
    "rede": "rede", "redeplus": "rede", "wifi": "rede", "dns": "rede",
    "psd": "navegador", "firefox": "navegador", "harpyram": "navegador",
    "grub": "inicializacao", "aptrapido": "atualizacoes", "guardiao": "sistema", "apps": "sistema",
    "bandeja": "sistema", "headset": "sistema", "atalhojogo": "sistema", "atalhoxray": "jogos", "priojogo": "jogos",
    "bootlimpo": "inicializacao", "manutencao": "inicializacao", "initramfs": "inicializacao",
    "hwpboost": "processador", "preempt": "processador", "videogpu": "placavideo",
    "mglru": "memoria", "memfluida": "memoria",
    "gamemode": "jogos", "shadercache": "jogos", "ntsync": "jogos", "jogosgpu": "jogos", "mangohud": "jogos",
}

# ajustes que não estão na lista ITENS: (ícone, título, descrição, etiquetas)
EXTRA_AJUSTES = {
    "tmpram": ("folder-symbolic", "/tmp na RAM",
               "Temporários de instaladores, compactadores e programas deixam de gravar no disco. Usa só a RAM "
               "que ocuparem (no máximo metade dela) e somem ao desligar.", ("vale no próximo boot",)),
    "cacheram": ("folder-download-symbolic", "Cache dos programas (~/.cache) na RAM", "",
                 ("vale no próximo boot",)),
    "trimauto": ("alarm-symbolic", "TRIM automático toda semana", "", ("recomendado",)),
}

MODOS_CPU_UI = [("padrao", "Padrão do sistema",
                 "O Control Center não mexe no processador: o Mint (e o TLP, se estiver ligado) decide sozinho."),
                ("automatico", "Automático (recomendado)", "")] + MODOS_CPU


def texto_modo_automatico(sis):
    """O modo Automático muda conforme o PC: num notebook depende da tomada, num PC de mesa vale sempre."""
    if sis.get("bateria"):
        return ("O melhor para notebook. Na tomada, o processador acelera na hora quando você precisa; na bateria, "
                "ele volta a economizar sozinho para a bateria durar.")
    return ("O melhor para PC de mesa. O processador acelera na hora quando você precisa e descansa sozinho quando "
            "está parado, sem ficar no máximo o tempo todo.")


def texto_modo_fixo(modo, texto, sis):
    if modo == "desempenho" and not sis.get("bateria"):
        return ("O clock fica sempre alto, mesmo parado, e o turbo livre: a resposta mais rápida possível, para "
                "jogos competitivos e trabalho pesado. Gasta uns watts a mais e esquenta um pouco. Para o dia a dia, "
                "o Automático rende igual e deixa o processador descansar.")
    if modo == "desempenho" and sis.get("bateria"):
        return texto + " No notebook vale também na bateria: ela dura menos e ele esquenta mais."
    if modo == "economia" and not sis.get("bateria"):
        return texto.replace(" e com bateria durando mais", "") + " Num PC de mesa, só vale a pena se o barulho incomoda."
    return texto
AZUL = "#8fbff0"
LIMPEZA_RAPIDA = ["apt", "cache", "journal", "flatpak", "temp"]


def modo_do_arquivo_cpu():
    """Modo registrado; sem registro (versões antigas), deduz pelo que está gravado no TLP."""
    det = ler_ativados().get("cpufixo", (0, ""))[1]
    if det in ("desempenho", "equilibrado", "economia"):
        return det
    m = re.search(r"^CPU_ENERGY_PERF_POLICY_ON_AC=(\S+)", ler_arq(CPU_FIXO_TLP), re.M)
    epp = m.group(1) if m else ""
    if not epp:   # sem TLP: o serviço grava o comando com o EPP
        m = re.search(r"echo (performance|balance_performance|power) ", ler_arq(CPU_FIXO_SERV))
        epp = m.group(1) if m else ""
    return {"performance": "desempenho", "power": "economia"}.get(epp, "equilibrado")


def modo_cpu_fixo(est, _ativados=None):
    """Modo que o app deixou no processador: um dos fixos, 'automatico' (o ajuste "cpu") ou 'padrao'."""
    if est.get("cpufixo", (False, False, ""))[1]:
        return modo_do_arquivo_cpu()
    if est.get("cpu", (False, False, ""))[1]:
        return "automatico"
    return "padrao"


# ================================================================ atualizações
SITE = os.environ.get("OTIMIZADOR_SITE", "https://otimizador-mint.onrender.com").rstrip("/")
GITHUB_SCRIPT = ("https://raw.githubusercontent.com/FelipeHerrmann/otimizador-mint/main/"
                 "otimizador-mint/otimizador-mint.sh")
GITHUB_ZIP = "https://codeload.github.com/FelipeHerrmann/otimizador-mint/zip/refs/heads/main"
APP_INSTALADO = os.path.join(CASA, ".local/share/otimizador-mint/app")
CONFIG = os.path.join(CASA, ".config/otimizador-mint.json")


def ler_config():
    try:
        return json.load(open(CONFIG))
    except (OSError, ValueError):
        return {}


def gravar_config(**valores):
    cfg = ler_config()
    cfg.update(valores)
    try:
        os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
        with open(CONFIG, "w") as f:
            json.dump(cfg, f)
    except OSError:
        pass


def versao_tupla(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")) or (0,)


def versao_local():
    m = re.search(r'^VERSAO="([^"]+)"', ler_arq(SCRIPT), re.M)
    return m.group(1) if m else "0"


def baixar(url, timeout=60):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": f"otimizador-mint/{versao_local()}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def buscar_atualizacao():
    """Pergunta ao site qual é a versão mais nova. Se o site não responder, olha o GitHub.
    Devolve {versao, zip, sha256, novidades, fonte} ou None (sem internet)."""
    try:      # o site grátis do Render "dorme": a primeira resposta pode levar ~30 s
        info = json.loads(baixar(SITE + "/versao", timeout=75))
        return {"versao": info["versao"], "zip": info["zip"], "sha256": info.get("sha256"),
                "novidades": info.get("novidades", []), "fonte": "site"}
    except Exception:
        pass
    try:
        m = re.search(rb'^VERSAO="([^"]+)"', baixar(GITHUB_SCRIPT, timeout=30), re.M)
        if m:
            return {"versao": m.group(1).decode(), "zip": GITHUB_ZIP, "sha256": None, "novidades": [],
                    "fonte": "GitHub"}
    except Exception:
        pass
    return None


def instalar_atualizacao(info):
    """Baixa, confere e instala a versão nova (só na pasta do usuário, sem senha).
    Devolve (ok, mensagem)."""
    import hashlib
    import io
    import tempfile
    import zipfile
    try:
        dados = baixar(info["zip"], timeout=180)
    except Exception as e:
        return False, f"Não consegui baixar: {e}"
    if info.get("sha256") and hashlib.sha256(dados).hexdigest() != info["sha256"]:
        return False, "O arquivo baixado não confere com o do site (SHA-256 diferente). Nada foi instalado."
    tmp = tempfile.mkdtemp(prefix="otimizador-atualizacao-")
    try:
        with zipfile.ZipFile(io.BytesIO(dados)) as z:
            # zip do site: otimizador-mint/...   zip do GitHub: otimizador-mint-main/otimizador-mint/...
            alvo = next((n for n in z.namelist() if n.endswith("otimizador-mint/instalar.sh")), None)
            if not alvo:
                return False, "O pacote baixado não tem o instalador."
            prefixo = alvo[:-len("instalar.sh")]
            for n in z.namelist():
                if n.startswith(prefixo) and not n.endswith("/"):
                    z.extract(n, tmp)          # o zipfile já impede caminhos para fora da pasta
        pasta = os.path.join(tmp, prefixo)
        nova = re.search(r'^VERSAO="([^"]+)"', ler_arq(os.path.join(pasta, "otimizador-mint.sh")), re.M)
        if not nova or not os.path.exists(os.path.join(pasta, "otimizador-mint-gui.py")):
            return False, "O pacote baixado está incompleto. Nada foi instalado."
        if versao_tupla(nova.group(1)) < versao_tupla(versao_local()):
            return False, f"O pacote é mais antigo ({nova.group(1)}) que o instalado. Nada foi instalado."
        r = subprocess.run(["bash", os.path.join(pasta, "instalar.sh")], capture_output=True, text=True,
                           timeout=180)
        if r.returncode != 0:
            return False, "O instalador falhou: " + (r.stderr or r.stdout).strip()[-300:]
        return True, nova.group(1)
    except Exception as e:
        return False, f"Erro ao instalar: {e}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def ler_novidades(texto):
    """[{versao, itens: [(texto, [subitens])]}] de um NOVIDADES.md, a mais nova primeiro."""
    blocos = []
    for linha in texto.splitlines():
        if linha.startswith("## "):
            blocos.append({"versao": linha[3:].split()[0], "itens": []})
        elif not blocos:
            continue
        elif linha.startswith("- "):
            blocos[-1]["itens"].append((linha[2:].strip(), []))
        elif re.match(r"\s{2,}- ", linha) and blocos[-1]["itens"]:
            blocos[-1]["itens"][-1][1].append(linha.strip()[2:].strip())
    return blocos


def novidades_locais():
    return ler_novidades(ler_arq(os.path.join(AQUI, "NOVIDADES.md")))


def novidades_do_site(info):
    """Os blocos que o site manda: com subitens ("detalhes") nas versões novas do site, só texto nas antigas."""
    r = []
    for b in info.get("novidades", []):
        itens = b.get("detalhes") or [(t, []) for t in b.get("itens", [])]
        r.append({"versao": b["versao"], "itens": [(t, list(sub)) for t, sub in itens]})
    return r


def pango_md(texto):
    """**negrito** do Markdown para o Pango, com o resto escapado."""
    partes = re.split(r"\*\*(.+?)\*\*", texto)
    return "".join(GLib.markup_escape_text(p) if i % 2 == 0 else f"<b>{GLib.markup_escape_text(p)}</b>"
                   for i, p in enumerate(partes))


# ================================================================ janela
class Janela(ferramentas_gui.FerramentasMixin, ControleMixin, AtalhosMixin, ExtrasMixin, Gtk.ApplicationWindow):
    # ================================================ ABA OTIMIZAR
    def _cartao(self, titulo, icone, barra=True):
        c = classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6), "cartao")
        topo = Gtk.Box(spacing=8)
        img = Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.MENU)
        img.set_opacity(0.7)
        topo.pack_start(img, False, False, 0)
        topo.pack_start(rotulo(titulo.upper(), "cartao-titulo"), False, False, 0)
        valor = rotulo("", "cartao-valor")
        valor.set_ellipsize(3)
        sub = rotulo("", "cartao-sub", wrap=True, chars=24)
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

    def atualizar_cartoes(self):
        s = detectar()
        self.sis.update(s)
        uso = s["mem_usada"] / s["mem_total"]
        self.v_ram.set_text(f"{gb(s['mem_usada'])} / {gb(s['mem_total'])} GB")
        self.s_ram.set_text(f"{uso:.0%} em uso" + (" · zram ativo" if s["zram"] else ""))
        self.b_ram.set_value(uso)
        self.v_disco.set_text(f"{humano(s['disco_livre'])} livres")
        self.s_disco.set_text(f"de {humano(s['disco_total'])} · {s.get('tipo_disco', 'HD' if s['hd'] else 'SSD')}")
        self.b_disco.set_value(1 - s["disco_livre"] / s["disco_total"])
        if s["disco_livre"] / s["disco_total"] < 0.15:
            self.s_disco.set_markup(f'<span foreground="{AMARELO}">⚠ Pouco espaço: abaixo de 15% livre o ext4 '
                                    f'fragmenta e fica lento. Veja Espaço em disco</span>')
            self.s_disco.set_line_wrap(True)
        self.v_lixo.set_text("calculando…")
        self.s_lixo.set_text("cache sem uso há 30+ dias,\npacotes baixados e lixeira")
        threading.Thread(target=lambda: GLib.idle_add(self.v_lixo.set_text, humano(estimar_lixo())),
                         daemon=True).start()
        self._atualizar_status()

    def __init__(self, app):
        super().__init__(application=app)
        self.sis = detectar()
        self.perfil = perfil_aplicado(ler_ativados(), self.sis["mem_total"])
        self.descs, self.passos = {}, {}
        self.status_lbl, self.sw_estado, self.estados, self.ativados = {}, {}, {}, {}
        self.acoes, self.pendentes, self.limpa_checks = {}, {}, {}
        self.lendo_estado = False
        self.cpu_modo = None
        self.cpu_radios = {}
        self.processo = None
        self.liberado = None
        self.voltar_aba = "inicio"
        self.boot = None
        self.espaco_carregado = False
        self.disco_lido = False
        self.cpu_ant = ler_cpu()
        self.proc_ant = ler_processos()
        GLib.timeout_add_seconds(3, self._tick_monitor)

        area = Gdk.Display.get_default().get_monitor(0).get_workarea()
        self.set_default_size(min(1120, area.width - 40), min(760, area.height - 50))
        icone = os.path.join(AQUI, "otimizador-mint.svg")
        if os.path.exists(icone):
            self.set_icon_from_file(icone)
        else:
            self.set_icon_name("otimizador-mint")

        # páginas (cada uma com título e descrição no topo)
        self.abas = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=150)
        construtores = {
            "inicio": self._pagina_inicio, "limpeza": self._pagina_limpeza, "memoria": self._pagina_memoria,
            "processador": self._pagina_processador, "disco": self._pagina_disco, "rede": self._pagina_rede,
            "navegador": self._pagina_navegador, "jogos": self._pagina_jogos,
            "inicializacao": self._pagina_inicializacao_completa,
            "monitor": self._pagina_monitor, "espaco": self._pagina_espaco, "sistema": self._pagina_sistema,
            "programas": self._pagina_programas, "saude": self._pagina_saude,
            "placavideo": self._pagina_placavideo, "processos": self._pagina_processos,
            "atualizacoes": self._pagina_atualizacoes, "firewall": self._pagina_firewall,
            "relatorio": self._pagina_relatorio,
            "ventoinhas": self._pagina_ventoinhas,
        }
        for _g, paginas in PAGINAS:
            for nome, titulo, _i, desc in paginas:
                caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                cab = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=24, margin_end=24,
                              margin_top=18)
                cab.pack_start(rotulo(titulo, "titulo-pagina"), False, False, 0)
                cab.pack_start(rotulo(desc, "intro"), False, False, 0)
                caixa.pack_start(cab, False, False, 0)
                caixa.pack_start(construtores[nome](), True, True, 0)
                self.abas.add_named(caixa, nome)
        self.abas.connect("notify::visible-child-name", self._trocou_aba)

        # barra que aparece quando há mudanças para aplicar
        self.barra = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_UP, transition_duration=180)
        caixa = classe(Gtk.Box(spacing=12), "barra-aplicar")
        img = Gtk.Image.new_from_icon_name("document-edit-symbolic", Gtk.IconSize.BUTTON)
        caixa.pack_start(img, False, False, 0)
        textos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.barra_titulo = rotulo("", "linha-titulo")
        self.barra_lista = rotulo("", "linha-sub")
        self.barra_lista.set_ellipsize(3)
        textos.pack_start(self.barra_titulo, False, False, 0)
        textos.pack_start(self.barra_lista, False, False, 0)
        caixa.pack_start(textos, True, True, 0)
        b = Gtk.Button(label="Descartar")
        b.connect("clicked", self._descartar)
        aplicar = classe(Gtk.Button(label="Aplicar"), "suggested-action", "botao-aplicar")
        aplicar.connect("clicked", self._aplicar_pendentes)
        caixa.pack_end(aplicar, False, False, 0)
        caixa.pack_end(b, False, False, 0)
        self.barra.add(caixa)

        coluna = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        coluna.pack_start(self._aviso_atualizacao(), False, False, 0)
        coluna.pack_start(self.abas, True, True, 0)
        coluna.pack_end(self.barra, False, False, 0)
        self.conteudo = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=200)
        self.conteudo.add_named(coluna, "paginas")
        self.conteudo.add_named(self._pagina_progresso(), "progresso")

        corpo = Gtk.Box()
        lateral = classe(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER), "lateral")
        lateral.set_size_request(224, -1)
        coluna_lateral = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        coluna_lateral.pack_start(self._marca(), False, False, 0)
        coluna_lateral.pack_start(self._montar_menu(), True, True, 0)
        lateral.add(coluna_lateral)
        corpo.pack_start(lateral, False, False, 0)
        corpo.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
        corpo.pack_start(self.conteudo, True, True, 0)
        self.add(corpo)
        self._montar_cabecalho()

        self._aplicar_perfil()
        self.atualizar_cartoes()
        threading.Thread(target=self._carregar_boot, daemon=True).start()
        self._ir("inicio")
        if ler_config().get("procurar_ao_abrir", True) and not CAPTURA:
            GLib.timeout_add_seconds(3, lambda: (self._procurar_atualizacao(), False)[1])
        if not CAPTURA and not SIMULAR:
            GLib.timeout_add(900, self._novidades_ao_abrir)

    # ------------------------------------------------ cabeçalho e menu lateral
    def _montar_cabecalho(self):
        self.hb = Gtk.HeaderBar(show_close_button=True, title="Control Center")
        self.set_titlebar(self.hb)
        if SIMULAR:
            self.hb.pack_start(classe(Gtk.Label(label="SIMULAÇÃO"), "aviso-sim"))
        menu = Gtk.MenuButton()
        menu.add(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        pop = Gtk.Popover()
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin=8)
        for texto, acao in (("Procurar atualizações", lambda *_: (self._ir("sistema"),
                                                                 self._procurar_atualizacao(manual=True))),
                            ("Desfazer todas as otimizações…", self._desfazer),
                            ("Abrir a pasta de logs", lambda *_: abrir(LOG_DIR)),
                            ("Sobre o Control Center", self._sobre)):
            b = Gtk.ModelButton(text=texto)
            b.connect("clicked", acao)
            caixa.pack_start(b, False, False, 0)
        caixa.show_all()
        pop.add(caixa)
        menu.set_popover(pop)
        self.hb.pack_end(menu)

    def _marca(self):
        caixa = classe(Gtk.Box(spacing=10), "marca")
        tema = Gtk.IconTheme.get_default()
        try:
            img = Gtk.Image.new_from_pixbuf(tema.load_icon("otimizador-mint", 34, 0))
        except GLib.Error:
            img = Gtk.Image.new_from_icon_name("computer-symbolic", Gtk.IconSize.DND)
        caixa.pack_start(img, False, False, 0)
        textos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        textos.set_valign(Gtk.Align.CENTER)
        textos.pack_start(rotulo("Control Center", "marca-nome"), False, False, 0)
        textos.pack_start(rotulo("By Felipe Herrmann", "marca-autor"), False, False, 0)
        caixa.pack_start(textos, False, False, 0)
        return caixa

    def _sobre(self, *_):
        d = Gtk.AboutDialog(transient_for=self, modal=True, program_name="Control Center",
                            version=versao_local(), license_type=Gtk.License.MIT_X11,
                            authors=["Felipe Herrmann"], copyright="© 2026 Felipe Herrmann",
                            comments="By Felipe Herrmann. Otimiza o Linux Mint e cuida da saúde do PC, das "
                                     "ventoinhas, do RGB e dos jogos, com desfazer e confirmação.",
                            website="https://otimizador-mint.onrender.com", website_label="Site e download")
        d.set_logo_icon_name("otimizador-mint")
        d.run()
        d.destroy()

    def _montar_menu(self):
        self.menu = classe(Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE), "barra-lateral")
        self.menu_rows, self.menu_badges = {}, {}
        tema = Gtk.IconTheme.get_default()
        for grupo, paginas in PAGINAS:
            cab = Gtk.ListBoxRow(selectable=False, activatable=False)
            cab.add(rotulo(grupo.upper(), "grupo-menu"))
            self.menu.add(cab)
            for nome, titulo, icone, _d in paginas:
                row = Gtk.ListBoxRow()
                caixa = Gtk.Box(spacing=11)
                caixa.pack_start(Gtk.Image.new_from_icon_name(
                    icone if tema.has_icon(icone) else "preferences-system-symbolic", Gtk.IconSize.MENU),
                    False, False, 0)
                caixa.pack_start(rotulo(titulo), True, True, 0)
                badge = classe(rotulo(""), "badge")
                badge.set_no_show_all(True)
                caixa.pack_end(badge, False, False, 0)
                row.add(caixa)
                self.menu.add(row)
                self.menu_rows[nome] = row
                self.menu_badges[nome] = badge
        self.menu.connect("row-selected", self._menu_selecionou)
        return self.menu

    def _menu_selecionou(self, _lb, row):
        for nome, r in self.menu_rows.items():
            if r is row:
                self.abas.set_visible_child_name(nome)
                self.hb.set_subtitle(TITULOS[nome][0])

    def _ir(self, nome):
        if nome in self.menu_rows:
            self.menu.select_row(self.menu_rows[nome])

    def _ao_vivo(self, pagina, lista=None):
        """A página deve se atualizar agora? Só aberta e visível: minimizada, para; sem o foco (com um jogo na frente,
        por exemplo), atualiza uma vez a cada 4. Com o mouse num botão da lista ela espera, para ele não sumir no clique."""
        if self.abas.get_visible_child_name() != pagina or self.conteudo.get_visible_child_name() != "paginas":
            return False
        jan = self.get_window()
        if not jan or jan.get_state() & Gdk.WindowState.ICONIFIED:
            return False
        if not self.is_active():
            self.sem_foco = getattr(self, "sem_foco", {})
            self.sem_foco[pagina] = (self.sem_foco.get(pagina, 0) + 1) % 4
            return self.sem_foco[pagina] == 0
        if lista is not None and self._mouse_em_botao(lista):
            return False
        return True

    def _mouse_em_botao(self, w):
        if isinstance(w, Gtk.Button):
            return bool(w.get_state_flags() & Gtk.StateFlags.PRELIGHT)
        return isinstance(w, Gtk.Container) and any(self._mouse_em_botao(c) for c in w.get_children())

    def _trocou_aba(self, *_):
        aba = self.abas.get_visible_child_name()
        if inicio_gui and aba in TITULOS and self.get_visible():
            if aba == "inicio":
                self._atalho_modo()
            else:
                inicio_gui.contar(aba)
        if aba == "espaco" and not self.espaco_carregado:
            self.analisar_espaco()
        if aba == "programas" and not self.ap_lidos:
            self._ler_programas()
        if aba == "monitor":
            self._tick_monitor(forcar=True)
            if not self.disco_lido:
                self._ler_saude_disco()
        if aba == "sistema":
            self._mostrar_historico()
        if aba == "navegador":
            self._ler_navegadores()
        if aba == "disco":
            self._ler_discos()
        if aba == "saude":
            self._ler_saude_completa()
        if aba == "ventoinhas":
            self._vt_ler()
        if aba in ("memoria", "processador"):
            self._ler_cpuram()
        if aba == "rede":
            self._ler_rede()

    # ================================================ INÍCIO
    def _pagina_inicio(self):
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin=22, margin_top=14)
        grade = Gtk.Grid(column_spacing=14, column_homogeneous=True)
        c1, self.v_ram, self.s_ram, self.b_ram = self._cartao("Memória", "media-flash-symbolic")
        c2, self.v_disco, self.s_disco, self.b_disco = self._cartao("Disco", "drive-harddisk-symbolic")
        c3, self.v_lixo, self.s_lixo, _ = self._cartao("Lixo encontrado", "user-trash-symbolic", False)
        c4, self.v_boot, self.s_boot, _ = self._cartao("Tempo de boot", "system-reboot-symbolic", False)
        for i, c in enumerate((c1, c2, c3, c4)):
            grade.attach(c, i, 0, 1, 1)
        raiz.pack_start(grade, False, False, 0)
        if inicio_gui:
            self._secao_atalhos(raiz)

        # otimização recomendada
        rec = classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10), "cartao", "destaque")
        topo = Gtk.Box(spacing=10)
        img = classe(Gtk.Image.new_from_icon_name("starred-symbolic", Gtk.IconSize.LARGE_TOOLBAR), "icone-redondo")
        topo.pack_start(img, False, False, 0)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        t.pack_start(rotulo("Otimização recomendada", "linha-titulo-grande"), False, False, 0)
        hd = self.sis.get("tipo_disco", "HD" if self.sis["hd"] else "SSD")
        maquina = f"máquina virtual ({self.sis['virt']})" if self.sis["vm"] else \
            "notebook" if self.sis["bateria"] else "computador de mesa"
        gpu = "/".join(f for f in self.sis["gpu_fab"] if f != "outra")
        t.pack_start(rotulo(f"{self.sis['distro']} · {gb(self.sis['mem_total'])} GB de RAM · {hd} · {maquina}"
                            + (f" · vídeo {gpu}" if gpu else ""), "intro"), False, False, 0)
        topo.pack_start(t, True, True, 0)
        perfil = classe(Gtk.Box(), "linked")
        self.bt_perfil = {}
        primeiro = None
        for chave in ("2gb", "4gb", "8gb", "16gb", "32gb"):
            b = Gtk.RadioButton.new_with_label_from_widget(primeiro, {"32gb": "32 GB+"}.get(chave, NOME_PERFIL[chave]))
            primeiro = primeiro or b
            b.set_mode(False)
            b.connect("toggled", self._trocou_perfil)
            perfil.pack_start(b, False, False, 0)
            self.bt_perfil[chave] = b
        self.bt_perfil[self.perfil].set_active(True)
        perfil.set_valign(Gtk.Align.CENTER)
        perfil.set_tooltip_text("Perfil de RAM: muda o tamanho do zram, o swappiness e outros ajustes")
        topo.pack_end(perfil, False, False, 0)
        rec.pack_start(topo, False, False, 0)
        self.rec_desc = rotulo("", "intro", wrap=True)
        rec.pack_start(self.rec_desc, False, False, 0)
        rodape = Gtk.Box(spacing=10)
        self.rec_timeshift = Gtk.CheckButton(label="Criar um ponto de restauração no Timeshift antes")
        self.rec_timeshift.set_sensitive(self.sis["timeshift"])
        if not self.sis["timeshift"]:
            self.rec_timeshift.set_tooltip_text("Configure o Timeshift primeiro (Configurações → Ferramentas do sistema)")
        rodape.pack_start(self.rec_timeshift, False, False, 0)
        otimizar = classe(Gtk.Button(), "botao-principal")
        cb = Gtk.Box(spacing=8)
        cb.pack_start(Gtk.Image.new_from_icon_name("starred-symbolic", Gtk.IconSize.BUTTON), False, False, 0)
        cb.pack_start(Gtk.Label(label="Otimizar agora"), False, False, 0)
        otimizar.add(cb)
        otimizar.connect("clicked", self._otimizar_recomendado)
        rapida = classe(Gtk.Button(label="Só limpeza rápida"), "botao-secundario")
        rapida.connect("clicked", lambda *_: self.iniciar(LIMPEZA_RAPIDA))
        rodape.pack_end(otimizar, False, False, 0)
        rodape.pack_end(rapida, False, False, 0)
        rec.pack_start(rodape, False, False, 0)
        raiz.pack_start(rec, False, False, 0)

        # saúde dos ajustes
        topo = Gtk.Box(spacing=10)
        topo.pack_start(rotulo("Seus ajustes", "secao"), False, False, 0)
        self.b_reiniciar_agora = classe(Gtk.Button(), "suggested-action", "botao-aplicar")
        cx = Gtk.Box(spacing=8)
        cx.pack_start(Gtk.Image.new_from_icon_name("system-reboot-symbolic", Gtk.IconSize.BUTTON), False, False, 0)
        cx.pack_start(Gtk.Label(label="Reiniciar agora"), False, False, 0)
        self.b_reiniciar_agora.add(cx)
        self.b_reiniciar_agora.set_tooltip_text("Aplica de novo o que não está valendo e reinicia o PC")
        self.b_reiniciar_agora.connect("clicked", self._reiniciar_agora)
        self.b_reiniciar_agora.set_no_show_all(True)
        cx.show_all()
        topo.pack_end(self.b_reiniciar_agora, False, False, 0)
        self.saude_resumo = rotulo("", "intro")
        topo.pack_end(self.saude_resumo, False, False, 0)
        raiz.pack_start(topo, False, False, 0)
        self.saude_lista = nova_lista()
        raiz.pack_start(self.saude_lista, False, False, 0)
        return pagina_rolavel(raiz)

    def _recomendados(self):
        """Ajustes de desempenho recomendados para este PC que ainda não estão ligados."""
        rec = [i[0] for i in ITENS if i[1] == "desempenho" and i[0] not in ("timeshift", "apps", "dns")
               and i[6](self.sis) and i[5](self.perfil, self.sis)]
        if modo_cpu_fixo(self.estados, self.ativados) not in ("padrao", "automatico"):
            rec = [r for r in rec if r != "cpu"]      # um modo fixo escolhido já cuida do processador
        faltam = [r for r in rec if not self.estados.get(r, (False, False, ""))[1]]
        dns = dns_recomendado()          # só troca o DNS se o teste mostrou um mais rápido
        if dns:
            faltam.append(f"dnsusar={dns}")
        return rec, faltam

    def _otimizar_recomendado(self, *_):
        _rec, faltam = self._recomendados()
        itens = (["timeshift"] if self.rec_timeshift.get_active() else []) + \
            [i[0] for i in ITENS if i[1] == "limpeza" and i[5](self.perfil, self.sis)] + faltam
        self.iniciar(itens)

    def _trocou_perfil(self, botao):
        if botao.get_active():
            self.perfil = next(k for k, b in self.bt_perfil.items() if b is botao)
            self._aplicar_perfil()

    def _limites_perfil(self):
        pouca = pouca_ram(self.perfil)
        if "cacheram" in self.sw_estado:
            row = self.sw_estado["cacheram"].get_ancestor(Gtk.ListBoxRow)
            row.set_sensitive(not pouca or self.estados.get("cacheram", (False, False, ""))[1])
            row.set_tooltip_text(f"Com {NOME_PERFIL[self.perfil]} a RAM já fica apertada com o zram" if pouca else None)
        if hasattr(self, "apps_botoes"):
            for b in self.apps_botoes:
                b.set_sensitive(not pouca)
            self.apps_total.set_tooltip_text(f"Com {NOME_PERFIL[self.perfil]} não sobra RAM para pré-carregar apps"
                                             if pouca else None)

    def _teto_ram(self, apps_sel=0):
        """Soma do máximo que zram, /tmp, cache, perfil do navegador e apps podem ocupar na RAM."""
        total = self.sis["mem_total"] * 1024
        est = self.estados
        partes, soma = [], 0
        if est.get("zram", (0, 0, ""))[1]:
            z = int(ler_arq("/sys/block/zram0/disksize", "0") or 0) // 3      # zstd comprime ~3x
            partes.append(f"zram ~{humano(z)}")
            soma += z
        if est.get("zswap", (0, 0, ""))[1]:
            z = total // 4
            partes.append(f"zswap até {humano(z)}")
            soma += z
        if est.get("tmpram", (0, 0, ""))[1]:
            m = re.search(r"size=(\d+)%", ler_arq(TMP_UNIT))
            t = total * int(m.group(1)) // 100 if m else total // 2
            partes.append(f"/tmp até {humano(t)}")
            soma += t
        if est.get("cacheram", (0, 0, ""))[1]:
            c = {"2gb": 512, "4gb": 512, "8gb": 1536, "16gb": 2048, "32gb": 4096}[self.perfil] * 2**20
            partes.append(f"cache até {humano(c)}")
            soma += c
        if est.get("psd", (0, 0, ""))[1]:
            u = re.search(r"(\d+)", sh("du", "-sb", f"/run/user/{os.getuid()}/psd") or "")
            n = int(u.group(1)) if u else 0
            if n:
                partes.append(f"perfis dos navegadores {humano(n)}")
                soma += n
        if est.get("harpyram", (0, 0, ""))[1]:
            n = tamanho_dir(os.path.dirname(HARPY_EXE))
            partes.append(f"Harpy {humano(n)}")
            soma += n
        if apps_sel:
            partes.append(f"apps {humano(apps_sel)}")
            soma += apps_sel
        if not partes:
            return ""
        pct = soma / total
        texto = (f"Teto do que esses recursos podem ocupar (não é o uso real): {', '.join(partes)}. "
                 f"Total {humano(soma)} de {humano(total)} ({pct:.0%}).")
        if pct > 0.75:
            texto += " Se tudo enchesse junto, faltaria RAM para os programas: desligue algum."
        return texto

    def _aplicar_perfil(self):
        for chave, d in self.descs.items():
            if any(i[0] == chave for i in ITENS):
                d.set_text(descricao(chave, self.perfil, self.sis))
        self._descrever_recomendado()
        self._limites_perfil()

    def _descrever_recomendado(self):
        if not hasattr(self, "rec_desc"):
            return
        rec, faltam = self._recomendados()
        limpeza = [NOMES[i[0]].lower() for i in ITENS if i[1] == "limpeza" and i[5](self.perfil, self.sis)]
        if faltam:
            texto = (f"Liga {len(faltam)} ajuste{'s' if len(faltam) > 1 else ''} pensado{'s' if len(faltam) > 1 else ''}"
                     f" para este PC: {', '.join(nome_item(f) if '=' in f else nome_ajuste(f) for f in faltam)}.")
        else:
            texto = f"Os {len(rec)} ajustes recomendados para este PC já estão ligados."
        texto += f"\nE faz a limpeza: {', '.join(limpeza)}. Tudo pode ser desfeito depois."
        if not os.path.exists(DNS_TESTE):
            texto += "\nDNS: rode a análise na página Rede para saber se vale trocar o do roteador."
        self.rec_desc.set_text(texto)

    # ================================================ LIMPEZA
    def _pagina_limpeza(self):
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        raiz.pack_start(rotulo(
            "Marque o que limpar e clique em “Limpar agora”. Do cache só sai o que está sem uso há mais de 30 "
            "dias; senhas, histórico e arquivos seus não são tocados.", "intro", wrap=True), False, False, 0)
        lista = nova_lista()
        for iid, g, icone, nome, _d, padrao, visivel in ITENS:
            if g != "limpeza" or not visivel(self.sis):
                continue
            ck = Gtk.CheckButton(active=padrao(self.perfil, self.sis))
            row, d = linha_lista(icone, nome, descricao(iid, self.perfil, self.sis), ck,
                                 ("apaga de vez",) if iid == "lixeira" else ())
            self._status_label(iid, d)
            row.set_activatable(True)
            lista.add(row)
            self.limpa_checks[iid] = ck
        lista.connect("row-activated", lambda _l, r: [ck.set_active(not ck.get_active())
                                                      for ck in self.limpa_checks.values()
                                                      if ck.get_ancestor(Gtk.ListBoxRow) is r])
        raiz.pack_start(lista, False, False, 0)
        rodape = Gtk.Box(spacing=10)
        self.limpa_info = rotulo("", "intro")
        rodape.pack_start(self.limpa_info, False, False, 0)
        b = classe(Gtk.Button(label="Limpar agora"), "botao-principal")
        b.connect("clicked", lambda *_: self.iniciar([i for i, ck in self.limpa_checks.items() if ck.get_active()]))
        rodape.pack_end(b, False, False, 0)
        raiz.pack_start(rodape, False, False, 6)
        self._secao_limpeza_profunda(raiz)
        self._secao_limpeza_auto(raiz)
        return pagina_rolavel(raiz)

    # ================================================ ajustes com interruptor (todas as páginas)
    def _linha_ajuste(self, chave):
        item = next((i for i in ITENS if i[0] == chave), None)
        if item:
            icone, titulo, desc, tags = item[2], item[3], descricao(chave, self.perfil, self.sis), \
                (REINICIO.get(chave, ""),)
        else:
            icone, titulo, desc, tags = EXTRA_AJUSTES[chave]
        sw = self._sw_ajuste(chave, chave, chave + "off")
        row, d = linha_lista(icone, titulo, desc, sw, tags)
        self.descs[chave] = d
        self._status_label(chave, d)
        return row

    def _secao_ajustes(self, caixa, titulo, chaves, intro=None):
        visiveis = []
        for c in chaves:
            item = next((i for i in ITENS if i[0] == c), None)
            if item and not item[6](self.sis):
                continue
            visiveis.append(c)
        if not visiveis:
            return None
        caixa.pack_start(rotulo(titulo, "secao"), False, False, 0)
        if intro:
            caixa.pack_start(rotulo(intro, "intro", wrap=True), False, False, 0)
        lista = nova_lista()
        for c in visiveis:
            lista.add(self._linha_ajuste(c))
        caixa.pack_start(lista, False, False, 0)
        return lista

    def _sw_ajuste(self, chave, ligar, desligar):
        """Interruptor que mostra o estado real; mudar só marca para aplicar (barra embaixo)."""
        sw = Gtk.Switch()
        self.sw_estado[chave] = sw
        self.acoes[chave] = (ligar, desligar)
        sw.connect("notify::active", lambda s, _p: self._mudou_ajuste(chave, s.get_active()))
        return sw

    def _mudou_ajuste(self, chave, quero):
        if self.lendo_estado:
            return
        real = modo_cpu_fixo(self.estados, self.ativados) if chave == "cpumodo" else \
            self.estados.get(chave, (False, False, ""))[1]
        if quero == real:
            self.pendentes.pop(chave, None)
        else:
            self.pendentes[chave] = quero
        self._mostrar_pendencia(chave)
        par = {"zram": "zswap", "zswap": "zram"}.get(chave)
        if quero and par in self.sw_estado and self.sw_estado[par].get_active():
            self.sw_estado[par].set_active(False)      # só um dos dois
        self._atualizar_barra()

    def _texto_modo_cpu(self, est, ativados):
        nomes = dict((m, n) for m, n, _t in MODOS_CPU_UI)
        modo = modo_cpu_fixo(est, ativados)
        if modo == "padrao":
            return f'<span foreground="{CINZA}">○ O app não mexe no processador: o sistema decide sozinho.</span>'
        chave = "cpu" if modo == "automatico" else "cpufixo"
        agora, _conf, det = est[chave]
        quando = data_ativacao(chave, ativados)
        desde = f" desde {fmt_data(quando)}" if quando else ""
        if agora:
            return f'<span foreground="{VERDE}">● Modo “{nomes[modo]}” valendo{desde}</span> · {det}'
        return (f'<span foreground="{AMARELO}">⚠ Modo “{nomes[modo]}” escolhido{desde}, mas o processador '
                f'está em outro modo agora. Escolha de novo e aplique</span> · {det}')

    def _item_corrigir(self, chave):
        return comando_corrigir(chave, self.estados, self.ativados)

    def _itens_pendentes(self):
        """Mudanças da barra Aplicar, no formato de comandos."""
        ordem = [i[0] for i in ITENS]
        itens = []
        for chave, q in sorted(self.pendentes.items(), key=lambda kv: ordem.index(kv[0]) if kv[0] in ordem else 99):
            if chave == "cpumodo":
                if q == "padrao":
                    itens += ["cpufixooff", "cpuoff"]
                elif q == "automatico":
                    itens += ["cpufixooff", "cpu"]
                else:
                    itens.append(f"cpufixo={q}")       # o modo fixo tira o automático sozinho
            else:
                ligar, desligar = self.acoes[chave]
                itens.append(ligar if q else desligar)
        return itens

    def _reiniciar_agora(self, *_):
        alertas = getattr(self, "alertas", [])
        no_boot = getattr(self, "no_boot", [])
        itens = [self._item_corrigir(k) for k in alertas] + self._itens_pendentes()
        itens = list(dict.fromkeys(itens))
        texto = []
        if alertas:
            texto.append("Aplica de novo o que está ligado mas não está valendo: "
                         + ", ".join(nome_ajuste(k) for k in alertas) + ".")
        if self.pendentes:
            texto.append(f"Aplica as {len(self.pendentes)} mudanças da barra de baixo.")
        if no_boot:
            texto.append("Começam a valer no boot: " + ", ".join(nome_ajuste(k) for k in no_boot) + ".")
        texto.append("Depois reinicia o PC. Salve o que estiver aberto antes.")
        if not self._confirmar("Aplicar e reiniciar agora?", "\n\n".join(texto)):
            return
        if not itens:
            subprocess.Popen(["systemctl", "reboot"])
            return
        self.pendentes.clear()
        self._atualizar_barra()
        self.reiniciar_depois = True
        self.iniciar(itens)

    def _contagem_reinicio(self, segundos):
        if segundos <= 0:
            self.contagem_id = None
            self.p_titulo.set_text("Reiniciando…")
            subprocess.Popen(["systemctl", "reboot"])
            return False
        self.p_titulo.set_text(f"Reiniciando em {segundos} s…")
        self.contagem_id = GLib.timeout_add_seconds(1, self._contagem_reinicio, segundos - 1)
        return False

    def _mostrar_pendencia(self, chave):
        if chave in self.pendentes:
            q = self.pendentes[chave]
            acao = (f"vai mudar para “{dict((m, n) for m, n, _t in MODOS_CPU_UI)[q]}”" if chave == "cpumodo"
                    else "vai ser ligado" if q else "vai ser desligado")
            texto = f'<span foreground="{AZUL}">→ {acao.capitalize()} quando você clicar em Aplicar</span>'
        else:
            texto = texto_status("cpufixo" if chave == "cpumodo" else chave,
                                 self.estados.get("cpufixo" if chave == "cpumodo" else chave), self.ativados)
        if chave == "cpumodo":
            self.cpu_modo_status.set_markup(texto if chave in self.pendentes
                                            else self._texto_modo_cpu(self.estados, self.ativados))
            return
        for lbl in self.status_lbl.get(chave, []):
            lbl.set_markup(texto)
            lbl.set_visible(bool(texto))

    def _atualizar_barra(self):
        n = len(self.pendentes)
        if hasattr(self, "b_reiniciar_agora"):
            self.b_reiniciar_agora.set_visible(bool(getattr(self, "alertas", []) or getattr(self, "no_boot", [])
                                                    or self.pendentes))
        self.barra.set_reveal_child(n > 0)
        if n:
            self.barra_titulo.set_text(f"{n} mudança{'s' if n > 1 else ''} para aplicar")
            nomes = []
            for chave, q in self.pendentes.items():
                if chave == "cpumodo":
                    nomes.append(f"processador: {dict((m, n_) for m, n_, _t in MODOS_CPU_UI)[q].lower()}")
                else:
                    n_ = nome_ajuste(chave)
                    nomes.append(f"{'ligar' if q else 'desligar'} {n_[0].lower() + n_[1:]}")
            self.barra_lista.set_text(", ".join(nomes) + ". Fica valendo até você mudar de novo.")

    def _aplicar_pendentes(self, *_):
        itens = self._itens_pendentes()
        self.pendentes.clear()
        self._atualizar_barra()
        if itens:
            self.iniciar(itens)

    def _descartar(self, *_):
        self.pendentes.clear()
        self._atualizar_barra()
        self._mostrar_status(self.estados, self.ativados)

    def _mostrar_status(self, est, ativados):
        self.estados, self.ativados = est, ativados
        for chave, labels in self.status_lbl.items():
            texto = texto_status(chave, est.get(chave), ativados)
            for lbl in labels:
                lbl.set_markup(texto)
                lbl.set_visible(bool(texto))
        self.lendo_estado = True
        for chave, sw in self.sw_estado.items():
            if chave in est:
                sw.set_active(self.pendentes.get(chave, est[chave][1]))
        modo = self.pendentes.get("cpumodo", modo_cpu_fixo(est, ativados))
        if modo in self.cpu_radios:
            self.cpu_radios[modo].set_active(True)
        self.lendo_estado = False
        for chave in self.pendentes:
            self._mostrar_pendencia(chave)
        if hasattr(self, "cpu_modo_status") and "cpumodo" not in self.pendentes:
            self.cpu_modo_status.set_markup(self._texto_modo_cpu(est, ativados))
        fixo = modo_cpu_fixo(est, ativados) != "padrao"
        if "cpu" in self.sw_estado:
            self.sw_estado["cpu"].get_ancestor(Gtk.ListBoxRow).set_sensitive(not fixo)
            if fixo:
                for lbl in self.status_lbl.get("cpu", []):
                    lbl.set_markup(f'<span foreground="{CINZA}">Controlado pelo “Modo do processador” acima. '
                                   'Para usar este, escolha “Padrão do sistema”.</span>')
        if "cpubat" in self.descs:
            self.descs["cpubat"].set_text(
                "HD sem desligar o motor, SATA e som sem economia na bateria (o processador segue o modo "
                "escolhido acima). A bateria dura menos" if fixo else descricao("cpubat", self.perfil, self.sis))
        self._limites_perfil()

        # alertas: configurado, mas sem efeito
        alertas = [k for k, v in est.items() if precisa_corrigir(k, v)]
        no_boot = [k for k, v in est.items() if espera_boot(k, v)]
        ativos = [k for k, (a, c, _d) in est.items() if c and a and k in PAGINA_DO_AJUSTE]
        for pagina, badge in self.menu_badges.items():
            n = sum(1 for k in alertas if PAGINA_DO_AJUSTE.get(k) == pagina)
            badge.set_text(str(n))
            badge.set_visible(n > 0)
        if hasattr(self, "saude_lista"):
            for row in self.saude_lista.get_children():
                self.saude_lista.remove(row)
            partes = [f"{len(ativos)} ativos"]
            if no_boot:
                partes.append(f"{len(no_boot)} esperando reiniciar")
            if alertas:
                partes.append(f"{len(alertas)} precisa{'m' if len(alertas) > 1 else ''} de atenção")
            self.saude_resumo.set_text(" · ".join(partes))
            self.alertas, self.no_boot = alertas, no_boot
            self.b_reiniciar_agora.set_visible(bool(alertas or no_boot or self.pendentes))
            for k in alertas:
                b = classe(Gtk.Button(label="Corrigir"), "flat")
                b.connect("clicked", lambda _b, c=k: self.iniciar([self._item_corrigir(c)]))
                ir = classe(Gtk.Button(label="Ver"), "flat")
                ir.connect("clicked", lambda _b, p=PAGINA_DO_AJUSTE.get(k, "inicio"): self._ir(p))
                cx = Gtk.Box(spacing=4)
                cx.pack_start(ir, False, False, 0)
                cx.pack_start(b, False, False, 0)
                det = est[k][2]
                self.saude_lista.add(linha_lista("dialog-warning-symbolic", nome_ajuste(k),
                                                 "Está ligado, mas não está valendo agora. “Corrigir” aplica de novo."
                                                 + (f" ({det})" if det else ""), cx, ("atenção",))[0])
            for k in no_boot:
                self.saude_lista.add(linha_lista("view-refresh-symbolic", nome_ajuste(k),
                                                 "Configurado: começa a valer quando você reiniciar o PC.", None,
                                                 ("vale no próximo boot",))[0])
            if not alertas and not no_boot:
                self.saude_lista.add(linha_lista(
                    "emblem-ok-symbolic", "Tudo valendo",
                    f"Os {len(ativos)} ajustes ligados foram conferidos agora no sistema e estão funcionando. "
                    "Eles continuam depois de reiniciar, até você desligar.")[0])
            self.saude_lista.show_all()
        self._descrever_recomendado()
        return False

    # ================================================ MEMÓRIA
    def _pagina_memoria(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        self._secao_ajustes(conteudo, "Memória e swap", ["zram", "zswap", "memoria", "earlyoom", "preload"],
                            "Use o zram ou o zswap, não os dois: ligar um desliga o outro. Com swap no disco e "
                            "8 GB ou mais, o zswap é o melhor; com 4 GB ou sem swap no disco, o zram.")
        self._secao_ajustes(conteudo, "Ajustes finos da memória", ["mglru", "memfluida"],
                            "Recursos do kernel que deixam a memória mais previsível: sem congelar quando ela acaba e "
                            "sem trabalho à toa em segundo plano.")
        self._secao_ajustes(conteudo, "Pastas na memória RAM", ["tmpram", "cacheram"],
                            "Ler e gravar na RAM é milhares de vezes mais rápido que num HD. Estas opções põem na "
                            "RAM coisas que são temporárias de qualquer jeito. Valem a partir do próximo boot, porque "
                            "trocar com o sistema rodando apagaria arquivos abertos.")
        self.cache_ram_desc = self.descs["cacheram"]

        conteudo.pack_start(rotulo("Apps pré-carregados na RAM", "secao"), False, False, 0)
        conteudo.pack_start(rotulo(
            "Marque os apps que você mais usa: os arquivos deles são lidos para a RAM 45 s depois do login, com "
            "prioridade mínima, e eles abrem quase na hora. É o cache do Linux: se a memória apertar, o sistema "
            "libera sozinho.", "intro", wrap=True), False, False, 0)
        self.apps_lista = nova_lista()
        conteudo.pack_start(self.apps_lista, False, False, 0)
        rodape = Gtk.Box(spacing=10)
        self.apps_total = rotulo("", "intro")
        rodape.pack_start(self.apps_total, False, False, 0)
        b_off = classe(Gtk.Button(label="Desligar"), "flat")
        b_off.connect("clicked", lambda *_: self.iniciar(["appsramoff"]))
        b_on = classe(Gtk.Button(label="Carregar na RAM"), "botao-secundario")
        b_on.connect("clicked", self._aplicar_apps_ram)
        self.apps_botoes = (b_on,)
        rodape.pack_end(b_on, False, False, 0)
        rodape.pack_end(b_off, False, False, 0)
        conteudo.pack_start(rodape, False, False, 0)
        self.apps_status = rotulo("", "linha-sub", wrap=True)
        self.status_lbl.setdefault("appsram", []).append(self.apps_status)
        conteudo.pack_start(self.apps_status, False, False, 0)
        self.ram_teto = rotulo("", "intro", wrap=True)
        conteudo.pack_start(self.ram_teto, False, False, 0)
        conteudo.pack_start(rotulo("O perfil dos navegadores na RAM e o programa do Harpy na RAM ficam na página "
                                   "Navegador.", "intro"), False, False, 0)
        self.apps_checks = {}
        return pagina_rolavel(conteudo)

    # ================================================ PROCESSADOR E ENERGIA
    def _pagina_processador(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        lista = nova_lista()
        row, self.cpu_desc = linha_lista("utilities-system-monitor-symbolic", "…", "")
        self.cpu_titulo = row.get_child().get_children()[1].get_children()[0].get_children()[0]
        lista.add(row)
        conteudo.pack_start(lista, False, False, 0)

        modo_inicio = len(conteudo.get_children())
        conteudo.pack_start(rotulo("Modo do processador", "secao"), False, False, 0)
        conteudo.pack_start(rotulo(
            ("Escolha um só. O Automático é o recomendado" + (" para notebook: depende de estar na tomada"
             if self.sis.get("bateria") else " para PC de mesa") + ". Os outros deixam o processador sempre no "
             "mesmo modo" + (", na tomada e na bateria" if self.sis.get("bateria") else "") + ". Vale também "
             "depois de reiniciar, até você trocar. Por trás ele ajusta o governor, a preferência de energia "
             "(EPP), o turbo e o perfil de energia do sistema."), "intro", wrap=True),
            False, False, 0)
        self.cpu_modo_status = rotulo("", "linha-sub", wrap=True)
        conteudo.pack_start(self.cpu_modo_status, False, False, 0)
        modos = nova_lista()
        grupo = None
        for modo, nome, texto in MODOS_CPU_UI:
            texto = texto_modo_automatico(self.sis) if modo == "automatico" else texto_modo_fixo(modo, texto, self.sis)
            r = Gtk.RadioButton.new_from_widget(grupo)
            grupo = grupo or r
            r.connect("toggled", lambda b, m=modo: b.get_active() and self._mudou_ajuste("cpumodo", m))
            self.cpu_radios[modo] = r
            icone = {"padrao": "emblem-default-symbolic", "automatico": "starred-symbolic",
                     "desempenho": "power-profile-performance-symbolic",
                     "equilibrado": "power-profile-balanced-symbolic",
                     "economia": "power-profile-power-saver-symbolic"}[modo]
            if not Gtk.IconTheme.get_default().has_icon(icone):
                icone = "preferences-system-symbolic"
            row, _d = linha_lista(icone, nome, texto, r)
            row.set_activatable(True)
            modos.add(row)
        modos.connect("row-activated", lambda _l, row: [r.set_active(True) for r in self.cpu_radios.values()
                                                         if r.get_ancestor(Gtk.ListBoxRow) is row])
        conteudo.pack_start(modos, False, False, 0)
        if not self.sis.get("cpufreq", True):
            # máquina virtual ou processador sem controle de frequência: quem decide é o hospedeiro
            for w in conteudo.get_children()[modo_inicio:]:
                w.set_no_show_all(True)
                w.hide()
            aviso = rotulo("Este sistema não controla a frequência do processador (máquina virtual ou driver sem "
                           "suporte): os modos não se aplicam aqui.", "intro", wrap=True)
            conteudo.pack_start(aviso, False, False, 0)

        self._secao_ajustes(conteudo, "Energia", ["tlp", "bateria80", "cpubat"])      # o "cpu" é o modo Automático acima
        self._secao_ajustes(conteudo, "Ajustes finos do processador", ["hwpboost", "preempt"])
        return pagina_rolavel(conteudo)

    def _mostrar_cpuram(self, cpu, apps, escolhidos, mem):
        th = cpu.get("threads", cpu["nucleos"])
        self.cpu_titulo.set_text(f"{cpu['modelo'] or 'Processador'} · {cpu['nucleos']} núcleos"
                                 + (f", {th} threads" if th != cpu["nucleos"] else ""))
        partes = [f"governor {cpu['gov']}"]
        if cpu["epp"]:
            partes.append(f"preferência {cpu['epp']}")
        if cpu["turbo"]:
            partes.append(f"turbo {cpu['turbo']}")
        partes.append(f"{cpu['mhz']} MHz agora" + (f" (máx. {cpu['max_mhz']})" if cpu["max_mhz"] else ""))
        self.cpu_desc.set_text("Agora: " + " · ".join(partes) + f"\nDriver {cpu['driver']}. "
                               + ("Na tomada." if na_tomada() else "Na bateria."))
        self.cpu_modo = cpu_modo_atual(cpu)

        tam = {"2gb": "512 MB", "4gb": "512 MB", "8gb": "1,5 GB", "16gb": "2 GB", "32gb": "4 GB"}[self.perfil]
        cache = tamanho_dir(os.path.join(CASA, ".cache"))
        self.cache_ram_desc.set_text(
            f"Navegadores, miniaturas e outros programas guardam cache na RAM (até {tam}). Hoje o ~/.cache tem "
            f"{humano(cache)} no disco. Começa vazio a cada boot e os programas refazem o que precisarem.")

        for row in self.apps_lista.get_children():
            self.apps_lista.remove(row)
        self.apps_checks = {}
        if not apps:
            self.apps_lista.add(linha_lista(None, "Nenhum app grande conhecido encontrado", "")[0])
        tema = Gtk.IconTheme.get_default()
        for nome, icone, pasta, tam_b, pct in apps:
            ck = Gtk.CheckButton(active=pasta in escolhidos)
            ck.connect("toggled", lambda *_: self._somar_apps())
            self.apps_checks[pasta] = (ck, tam_b)
            sub = f"{pasta} · {humano(tam_b)}"
            if pct is not None:
                sub += f" · {pct:.0f}% já na RAM agora"
            self.apps_lista.add(linha_lista(icone if tema.has_icon(icone) else "application-x-executable",
                                            nome, sub, ck)[0])
        self.apps_lista.show_all()
        self.mem_total = mem["MemTotal"] * 1024
        self._somar_apps()
        self._limites_perfil()
        return False

    # ================================================ INICIALIZAÇÃO (programas + serviços)
    def _pagina_boot(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        self._secao_ajustes(conteudo, "Ligar mais rápido", ["bootlimpo", "manutencao", "initramfs", "grub"],
                            "Num HD, o boot é quase todo espera de disco: quanto menos coisa ele lê e quanto menos "
                            "tarefas disputam o disco, mais rápido o PC fica pronto.")
        self._secao_boot_lento(conteudo)
        return pagina_rolavel(conteudo)

    def _pagina_inicializacao_completa(self):
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        interna = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        interna.add_titled(self._pagina_boot(), "boot", "Boot")
        interna.add_titled(self._pagina_inicializacao(), "programas", "Programas ao entrar")
        interna.add_titled(self._pagina_servicos(), "servicos", "Serviços do sistema")
        troca = Gtk.StackSwitcher(stack=interna, halign=Gtk.Align.START, margin_start=22, margin_top=12)
        caixa.pack_start(troca, False, False, 0)
        caixa.pack_start(interna, True, True, 0)
        self.inicio_interna = interna
        return caixa

    # ================================================ voltar da tela de progresso
    def _voltar(self, *_):
        if getattr(self, "contagem_id", None):          # "Cancelar reinício"
            GLib.source_remove(self.contagem_id)
            self.contagem_id = None
            self.p_titulo.set_text("Reinício cancelado")
            self.p_atual.set_text("Os ajustes foram aplicados. Reinicie quando quiser.")
            self.p_voltar.set_label("Voltar")
            self.p_reiniciar.show()
            return
        if getattr(self, "desinstalado", False):
            self.get_application().quit()
            return
        self.conteudo.set_visible_child_name("paginas")
        self.menu.set_sensitive(True)
        self.atualizar_cartoes()
        if self.voltar_aba == "inicializacao":
            self._ler_servicos()
        if self.voltar_aba == "navegador":
            self._ler_navegadores()
        if self.voltar_aba == "programas":
            self._ler_programas()
        if self.voltar_aba == "disco":
            self._ler_discos()
        if self.voltar_aba in ("memoria", "processador"):
            self._ler_cpuram()
        if self.voltar_aba == "rede":
            self._ler_rede()
        self._ir(self.voltar_aba)

    # ================================================ atualizações do app
    def _secao_atualizacao(self, conteudo):
        conteudo.pack_start(rotulo("Atualização do Control Center", "secao"), False, False, 0)
        lista = nova_lista()
        caixa = Gtk.Box(spacing=6)
        self.atu_spin = Gtk.Spinner()
        caixa.pack_start(self.atu_spin, False, False, 0)
        self.atu_b_procurar = classe(Gtk.Button(label="Procurar agora"), "flat")
        self.atu_b_procurar.connect("clicked", lambda *_: self._procurar_atualizacao(manual=True))
        caixa.pack_start(self.atu_b_procurar, False, False, 0)
        self.atu_b_atualizar = classe(Gtk.Button(label="Atualizar"), "suggested-action")
        self.atu_b_atualizar.connect("clicked", self._atualizar_app)
        self.atu_b_atualizar.set_no_show_all(True)
        caixa.pack_start(self.atu_b_atualizar, False, False, 0)
        row, self.atu_desc = linha_lista("software-update-available-symbolic",
                                         f"Control Center {versao_local()}",
                                         f"Procura a versão nova em {SITE.split('//')[-1]} (ou no GitHub). "
                                         "Atualizar não pede senha e mantém todos os seus ajustes.", caixa)
        lista.add(row)
        self.atu_auto = Gtk.Switch(active=ler_config().get("procurar_ao_abrir", True))
        self.atu_auto.connect("notify::active",
                              lambda sw, _p: gravar_config(procurar_ao_abrir=sw.get_active()))
        lista.add(linha_lista("alarm-symbolic", "Procurar atualizações ao abrir o app",
                              "Uma consulta rápida ao site, em segundo plano. Nada é instalado sem você mandar.",
                              self.atu_auto)[0])
        conteudo.pack_start(lista, False, False, 0)
        b_nov = classe(Gtk.Button(label="Ver novidades"), "botao-secundario")
        b_nov.set_valign(Gtk.Align.CENTER)
        b_nov.connect("clicked", self._ver_novidades)
        self.atu_novidades_row, self.atu_novidades = linha_lista(
            "starred-symbolic", "Novidades", "O que mudou em cada versão do app.", b_nov)
        lista.add(self.atu_novidades_row)
        self.atu_info = None

    def _aviso_atualizacao(self):
        """Faixa no topo de todas as páginas quando há versão nova (cores do app, não do tema)."""
        self.info_atu = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN, transition_duration=200)
        caixa = classe(Gtk.Box(spacing=12), "faixa-atualizacao")
        caixa.pack_start(Gtk.Image.new_from_icon_name("software-update-available-symbolic", Gtk.IconSize.BUTTON),
                         False, False, 0)
        self.info_atu_txt = rotulo("", "linha-titulo")
        caixa.pack_start(self.info_atu_txt, True, True, 0)
        fechar = classe(Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.BUTTON), "flat")
        fechar.connect("clicked", lambda *_: self.info_atu.set_reveal_child(False))
        atualizar = classe(Gtk.Button(label="Atualizar agora"), "suggested-action")
        atualizar.connect("clicked", lambda *_: (self.info_atu.set_reveal_child(False), self._atualizar_app()))
        novidades = Gtk.Button(label="Ver novidades")
        novidades.connect("clicked", lambda *_: self._ver_novidades())
        caixa.pack_end(fechar, False, False, 0)
        caixa.pack_end(atualizar, False, False, 0)
        caixa.pack_end(novidades, False, False, 0)
        self.info_atu.add(caixa)
        return self.info_atu

    def _procurar_atualizacao(self, manual=False):
        self.atu_b_procurar.set_sensitive(False)
        self.atu_spin.start()
        if manual:
            self.atu_desc.set_text("Procurando… (o site pode levar até 30 s para acordar)")

        def trabalho():
            GLib.idle_add(self._mostrar_atualizacao, buscar_atualizacao(), manual)
        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_atualizacao(self, info, manual):
        self.atu_spin.stop()
        self.atu_b_procurar.set_sensitive(True)
        atual = versao_local()
        quando = time.strftime("%d/%m às %H:%M")
        gravar_config(ultima_busca=int(time.time()))
        if info is None:
            if manual:
                self.atu_desc.set_text(f"Sem resposta do site nem do GitHub ({quando}). Confira a internet.")
            return False
        if versao_tupla(info["versao"]) <= versao_tupla(atual):
            self.atu_desc.set_text(f"Você já tem a versão mais nova ({atual}). Conferido em {quando}"
                                   + ("" if info["fonte"] == "site" else ", pelo GitHub") + ".")
            self.atu_b_atualizar.hide()
            self.atu_novidades.set_text("O que mudou em cada versão do app.")
            return False
        self.atu_info = info
        self.atu_desc.set_text(f"Versão {info['versao']} disponível (você tem a {atual}). "
                               + ("O download é conferido pelo SHA-256 antes de instalar."
                                  if info.get("sha256") else "Vem do GitHub, por HTTPS."))
        self.atu_b_atualizar.set_label(f"Atualizar para {info['versao']}")
        self.atu_b_atualizar.show()
        n = len([b for b in novidades_do_site(info) if versao_tupla(b["versao"]) > versao_tupla(atual)])
        if n:
            self.atu_novidades.set_text(f"{n} {'versão nova' if n == 1 else 'versões novas'} desde a sua: veja o "
                                        "que muda antes de atualizar.")
        self.info_atu_txt.set_text(f"A versão {info['versao']} do Control Center está disponível "
                                   f"(você tem a {atual}).")
        self.info_atu.set_reveal_child(True)
        return False

    # ------------------------------------------------ novidades
    def _janela_novidades(self, blocos, titulo, subtitulo, atualizar=None, automatica=False):
        """Uma versão por cartão (só a mais nova aberta), com rolagem, X para fechar e "não mostrar mais".
        atualizar: versão a instalar (põe o botão de atualizar). automatica: aberta sozinha depois de atualizar."""
        j = Gtk.Window(transient_for=self, modal=True, type_hint=Gdk.WindowTypeHint.DIALOG)
        j.set_default_size(680, 560)
        j.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        hb = Gtk.HeaderBar(show_close_button=True, title=titulo, subtitle=subtitulo)
        j.set_titlebar(hb)
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        topo = classe(Gtk.Box(spacing=14), "nov-cabecalho")
        icone = Gtk.Image.new_from_icon_name("otimizador-mint", Gtk.IconSize.DIALOG)
        icone.set_pixel_size(48)
        topo.pack_start(icone, False, False, 0)
        tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        n = len(blocos)
        tx.pack_start(rotulo("O que tem de novo" if not automatica or not blocos else
                             f"Novidades da versão {blocos[0]['versao']}" if n == 1 else
                             "O que mudou desde a última vez", "grande"), False, False, 0)
        tx.pack_start(rotulo(f"{n} versões, da mais nova para a mais antiga. Clique numa versão para abrir."
                             if n > 1 else "Tudo o que mudou nesta versão.", "linha-sub", wrap=True), False, False, 0)
        topo.pack_start(tx, True, True, 0)
        raiz.pack_start(topo, False, False, 0)
        lista = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=18, margin_top=4)
        atual = versao_local()
        for i, b in enumerate(blocos):
            cartao = classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), "cartao")
            cab = Gtk.Box(spacing=10, hexpand=True)
            cab.pack_start(rotulo(f"Versão {b['versao']}", "nov-versao"), False, False, 0)
            if i == 0 and len(blocos) > 1:
                cab.pack_start(classe(rotulo("mais nova", xalign=0.5), "tag", "tag-pode"), False, False, 0)
            if b["versao"] == atual and not atualizar:
                cab.pack_start(classe(rotulo("instalada", xalign=0.5), "tag", "tag-opc"), False, False, 0)
            cab.pack_end(rotulo(f"{len(b['itens'])} {'mudança' if len(b['itens']) == 1 else 'mudanças'}",
                                "linha-sub"), False, False, 0)
            corpo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, margin_top=4)
            for texto, subs in b["itens"]:
                linha = Gtk.Box(spacing=8)
                ponto = classe(rotulo("•"), "nov-ponto")
                ponto.set_valign(Gtk.Align.START)
                linha.pack_start(ponto, False, False, 0)
                t = classe(rotulo("", wrap=True, chars=70), "nov-item")
                t.set_markup(pango_md(texto))
                linha.pack_start(t, True, True, 0)
                corpo.pack_start(linha, False, False, 0)
                for sub in subs:
                    ls = Gtk.Box(spacing=8, margin_start=22)
                    ls.pack_start(classe(rotulo("–"), "nov-sub"), False, False, 0)
                    ts = classe(rotulo("", wrap=True, chars=66), "nov-sub")
                    ts.set_markup(pango_md(sub))
                    ls.pack_start(ts, True, True, 0)
                    corpo.pack_start(ls, False, False, 0)
            exp = Gtk.Expander(expanded=(i == 0))
            exp.set_label_widget(cab)
            exp.add(corpo)
            cartao.pack_start(exp, False, False, 0)
            lista.pack_start(cartao, False, False, 0)
        if not blocos:
            lista.pack_start(rotulo("Nenhuma novidade listada.", "intro"), False, False, 0)
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        rol.add(lista)
        raiz.pack_start(rol, True, True, 0)
        rodape = classe(Gtk.Box(spacing=10), "nov-rodape")
        nao_mostrar = Gtk.CheckButton(label="Não mostrar mais as novidades sozinhas")
        nao_mostrar.set_tooltip_text("O app não abre mais esta janela sozinho, nem depois de atualizar nem antes "
                                     "de instalar uma versão nova. Ela continua em Sistema > Ver novidades.")
        nao_mostrar.set_active(not ler_config().get("mostrar_novidades", True))
        nao_mostrar.connect("toggled", lambda c: gravar_config(mostrar_novidades=not c.get_active()))
        rodape.pack_start(nao_mostrar, False, False, 0)
        resposta = {"ok": False}
        if atualizar:
            b_at = classe(Gtk.Button(label=f"Atualizar para {atualizar}"), "suggested-action")
            b_at.connect("clicked", lambda *_: (resposta.update(ok=True), j.destroy()))
            rodape.pack_end(b_at, False, False, 0)
            b_nao = Gtk.Button(label="Agora não")
            b_nao.connect("clicked", lambda *_: j.destroy())
            rodape.pack_end(b_nao, False, False, 0)
        else:
            b_ok = classe(Gtk.Button(label="Entendi"), "suggested-action")
            b_ok.connect("clicked", lambda *_: j.destroy())
            rodape.pack_end(b_ok, False, False, 0)
        raiz.pack_start(rodape, False, False, 0)
        j.add(raiz)
        j.connect("key-press-event", lambda _w, ev: ev.keyval == Gdk.KEY_Escape and (j.destroy(), True)[1])
        j.show_all()
        if atualizar:
            laco = GLib.MainLoop()
            j.connect("destroy", lambda *_: laco.quit())
            laco.run()
        return resposta["ok"]

    def _ver_novidades(self, *_):
        """Botão "Ver novidades": as da versão nova (se houver) ou as já instaladas."""
        info = self.atu_info
        if info and versao_tupla(info["versao"]) > versao_tupla(versao_local()):
            blocos = [b for b in novidades_do_site(info)
                      if versao_tupla(b["versao"]) > versao_tupla(versao_local())]
            if self._janela_novidades(blocos, "Novidades", f"versão {versao_local()} → {info['versao']}",
                                      atualizar=info["versao"]):
                self._atualizar_app(confirmado=True)
            return
        self._janela_novidades(novidades_locais()[:12], "Novidades", f"você tem a versão {versao_local()}")

    def _novidades_ao_abrir(self):
        """Primeira abertura numa versão nova (atualizou pelo app, pelo git ou pelo instalar.sh): mostra o que
        mudou desde a última versão aberta, uma vez. Na primeira vez que o app abre, só guarda a versão."""
        cfg = ler_config()
        atual = versao_local()
        vista = cfg.get("versao_vista")
        gravar_config(versao_vista=atual)
        if not vista or versao_tupla(atual) <= versao_tupla(vista) or not cfg.get("mostrar_novidades", True):
            return False
        blocos = [b for b in novidades_locais() if versao_tupla(vista) < versao_tupla(b["versao"]) <= versao_tupla(atual)]
        if blocos:
            self._janela_novidades(blocos, "Novidades", f"atualizado da {vista} para a {atual}", automatica=True)
        return False

    def _atualizar_app(self, *_, confirmado=False):
        info = self.atu_info
        if not info:
            return
        if SIMULAR:
            self._confirmar("Modo simulação", "Na simulação nada é instalado. Abra o app normal para atualizar.")
            return
        if not confirmado:
            blocos = [b for b in novidades_do_site(info) if versao_tupla(b["versao"]) > versao_tupla(versao_local())]
            if blocos and ler_config().get("mostrar_novidades", True):
                if not self._janela_novidades(blocos, "Atualizar o Control Center",
                                              f"versão {versao_local()} → {info['versao']}", atualizar=info["versao"]):
                    return
            elif not self._confirmar(f"Atualizar para a versão {info['versao']}?",
                                     "Leva alguns segundos. Seus ajustes continuam como estão, e o app reabre na "
                                     "versão nova."):
                return
        self.atu_b_atualizar.set_sensitive(False)
        self.atu_b_procurar.set_sensitive(False)
        self.atu_spin.start()
        self.atu_desc.set_text(f"Baixando a versão {info['versao']}…")
        self.info_atu.set_reveal_child(False)

        def trabalho():
            GLib.idle_add(self._atualizado, *instalar_atualizacao(info))
        threading.Thread(target=trabalho, daemon=True).start()

    def _atualizado(self, ok, msg):
        self.atu_spin.stop()
        self.atu_b_procurar.set_sensitive(True)
        self.atu_b_atualizar.set_sensitive(True)
        if not ok:
            self.atu_desc.set_text(msg)
            return False
        self.atu_desc.set_text(f"Atualizado para a versão {msg}. Reabrindo…")
        nova_gui = os.path.join(APP_INSTALADO, "otimizador-mint-gui.py")
        if self._confirmar(f"Atualizado para a versão {msg}", "Reabrir o app agora na versão nova?"):
            os.execv(sys.executable, [sys.executable, nova_gui, "--pagina", "sistema"])
        return False

    # ================================================ progresso (comum a todas as abas)
    def _pagina_progresso(self):
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=28)
        topo = Gtk.Box(spacing=16)
        self.p_icone = Gtk.Spinner()
        self.p_icone.set_size_request(40, 40)
        self.p_img_ok = classe(Gtk.Image.new_from_icon_name("emblem-ok-symbolic", Gtk.IconSize.DIALOG), "icone-redondo")
        self.p_img_ok.set_no_show_all(True)
        textos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.p_titulo = rotulo("Otimizando…", "grande")
        self.p_atual = rotulo("", "passo-atual", wrap=True)
        textos.pack_start(self.p_titulo, False, False, 0)
        textos.pack_start(self.p_atual, False, False, 0)
        self.p_confirma = rotulo("", "passo-atual", wrap=True)
        self.p_confirma.set_no_show_all(True)
        textos.pack_start(self.p_confirma, False, False, 0)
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
        pilha.add_named(girador(), "rodando")
        pilha.add_named(Gtk.Image.new_from_icon_name("emblem-ok-symbolic", Gtk.IconSize.BUTTON), "ok")
        caixa.pack_start(pilha, False, False, 0)
        caixa.pack_start(rotulo(nome_item(iid)), True, True, 0)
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
        unico = None if modo in ("executar", "apps") else modo
        for iid in ([unico] if unico else itens):
            self._linha_passo(iid)
        self.p_passos.show_all()
        self.p_texto.get_buffer().set_text("")
        self.p_titulo.set_text({"executar": "Otimizando…", "reverter": "Desfazendo…", "desinstalar": "Desinstalando…",
                                "servicos": "Aplicando…", "apps": "Desinstalando…"}[modo])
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
        self.p_confirma.hide()
        self.liberado = None
        self.falhas = []
        self.modo = modo
        self.itens_rodando = list(itens)
        self.atual = unico
        if unico:
            self.passos[unico].set_visible_child_name("rodando")
        self.conteudo.set_visible_child_name("progresso")
        self.menu.set_sensitive(False)

        argv = [SCRIPT, "--perfil", self.perfil]
        if modo == "reverter":
            argv += ["--reverter"] + (["--purgar"] if purgar else [])
        elif modo == "desinstalar":
            argv += ["--desinstalar"] + (["--purgar"] if purgar else []) + (["--manter-ajustes"] if manter else [])
        elif modo == "apps":
            argv += ["--desinstalar-apps", extra]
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
            self.p_atual.set_text(f"Passo {n} de {total}: {nome_item(iid)}")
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
            nomes = sorted({nome_item(i) for i, _c in self.falhas})
            self.p_titulo.set_text("Concluído com problemas")
            self.p_atual.set_text("Não funcionou: " + ", ".join(nomes) + ". Abra “Ver detalhes” para ver o erro.")
            self.p_reiniciar.set_visible(self._precisa_reiniciar())
        else:
            self.p_titulo.set_text("Não foi possível concluir")
            if not self.p_atual.get_text() or self.p_atual.get_text().startswith(("Aguard", "Passo", "Simul")):
                self.p_atual.set_text("Veja os detalhes abaixo.")
        if self.modo == "executar" and codigo in (0, 2) and not SIMULAR:
            self._confirmar_resultado()
        if self.modo == "apps":
            self._apagar_plano()
        if self.modo == "desinstalar" and codigo in (0, 2) and not SIMULAR:
            self.desinstalado = True
            self.p_titulo.set_text("Control Center desinstalado" + ("" if ok else " (com avisos)"))
            self.p_voltar.set_label("Fechar")
        if getattr(self, "reiniciar_depois", False):
            self.reiniciar_depois = False
            if SIMULAR:
                self.p_atual.set_text(self.p_atual.get_text() + " Na simulação o PC não reinicia.")
            elif codigo == 0:
                self.p_atual.set_text("Tudo aplicado. Salve o que estiver aberto: o PC reinicia sozinho.")
                self.p_voltar.set_label("Cancelar reinício")
                self.p_reiniciar.hide()
                self._contagem_reinicio(10)
            else:
                self.p_atual.set_text(self.p_atual.get_text() + " Por isso o reinício foi cancelado.")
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
        if self.modo == "apps":
            return "Nada foi mudado." if SIMULAR else "Conferido: o programa e os restos dele saíram."
        if self.modo == "servicos":
            return "Já está valendo. O boot mais rápido você nota na próxima vez que ligar o PC."
        if self._precisa_reiniciar():
            quais = ", ".join(f"“{NOMES[i]}”" for i in self.itens_rodando if i in REINICIO)
            return f"Já está valendo. Só {quais} aparece no próximo boot: reinicie quando quiser."
        return "Já está valendo: não precisa reiniciar."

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
                              buttons=Gtk.ButtonsType.NONE, text="Desinstalar o Control Center?")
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
        total, blame, depois = analisar_boot()
        GLib.idle_add(self._mostrar_boot, total, blame, depois)

    def _mostrar_boot(self, total, blame, depois=()):
        self.boot = (total, dict((u, t) for t, u in blame))
        self.v_boot.set_text(fmt_seg(total) if total else "—")
        lento = total > 45
        self.s_boot.set_text(("Lento: veja o que atrasa em Inicialização" if lento else "até a área de trabalho")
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
        grandes = [(t, u) for t, u in depois if t >= 5][:4]
        if grandes:
            self.sis_boot_lista.add(linha_lista(
                "dialog-information-symbolic", "Depois que a área de trabalho ficou pronta (não atrasa você)",
                "Rodaram em segundo plano: " + ", ".join(f"{u.replace('.service', '')} ({fmt_seg(t)})"
                                                         for t, u in grandes)
                + ". São tarefas de manutenção do sistema; elas não entram no tempo do boot.")[0])
        self.sis_boot_lista.show_all()
        self._ler_servicos()
        return False

    @staticmethod
    def _explicar_unidade(u):
        for _chave, nome, _e, _un, conta in SERVICOS:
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
        raiz.pack_start(rotulo("Serviços do sistema", "secao"), False, False, 0)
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
    # ================================================ SAÚDE DOS DISCOS
    SD_ICONE_NIVEL = {"ok": "emblem-ok-symbolic", "info": "dialog-information-symbolic",
                      "atencao": "dialog-warning-symbolic", "critico": "dialog-error-symbolic"}
    SD_TAG_NIVEL = {"info": "informativo", "atencao": "atenção", "critico": "crítico"}

    def _pagina_saude(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=22, margin_top=14)
        topo = Gtk.Box(spacing=10)
        topo.pack_start(rotulo(
            "Processador, placa de vídeo, memória, placa-mãe, bateria e discos, lidos dos sensores e do registro do "
            "sistema. Os números de cima atualizam a cada 2 segundos. Nada aqui pede senha, só o autoteste do disco "
            "e o teste completo da memória.", "intro", wrap=True, chars=70), True, True, 0)
        self.sd_quando = rotulo("", "status")
        topo.pack_end(self.sd_quando, False, False, 0)
        b = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        b.set_tooltip_text("Ler de novo")
        b.connect("clicked", lambda *_: self._ler_saude_completa(forcar=True))
        b.set_valign(Gtk.Align.CENTER)
        topo.pack_end(b, False, False, 0)
        conteudo.pack_start(topo, False, False, 0)
        self.sc_resumo = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=10, row_spacing=10,
                                     max_children_per_line=4, homogeneous=False)
        conteudo.pack_start(self.sc_resumo, False, False, 0)
        self.sc_caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.sc_caixa.pack_start(rotulo("Lendo os componentes…", "intro"), False, False, 0)
        conteudo.pack_start(self.sc_caixa, False, False, 0)
        self.sd_titulo = rotulo("Discos", "secao")
        conteudo.pack_start(self.sd_titulo, False, False, 0)
        self.sd_caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.sd_caixa.pack_start(rotulo("Lendo os discos…", "intro"), False, False, 0)
        conteudo.pack_start(self.sd_caixa, False, False, 0)
        conteudo.pack_start(rotulo("Como fazer o PC durar mais", "secao"), False, False, 0)
        self.sd_dicas = nova_lista()
        conteudo.pack_start(self.sd_dicas, False, False, 0)
        self.sd_lido = 0
        self.sd_w = {}
        self.sd_ocupado = set()
        self.sc_comps = []
        self.sc_w = {}
        self.sc_vivo = False
        GLib.timeout_add_seconds(2, self._sc_tick)
        return pagina_rolavel(conteudo)

    def _ler_saude_completa(self, forcar=False):
        if not forcar and time.time() - self.sd_lido < 60:
            return
        if getattr(self, "sd_lendo", False) or self.sd_ocupado or any(w.get("ocupado") for w in self.sc_w.values()):
            return
        self.sd_lendo = True
        self.sd_quando.set_text("lendo…")

        def trabalho():
            try:
                import saude_componentes
                comps, erro_c = saude_componentes.ler(), ""
            except Exception as e:     # noqa: BLE001 - mostra na página em vez de derrubar a janela
                comps, erro_c = [], str(e)
            try:
                import saude_discos
                discos = saude_discos.ler()
                saude_discos.registrar(discos)
                extra = {d["id"]: (saude_discos.estimativa(d), saude_discos.ultimo_teste_velocidade(d)) for d in discos}
                erro = ""
            except Exception as e:     # noqa: BLE001
                discos, extra, erro = [], {}, str(e)
            GLib.idle_add(self._mostrar_saude_completa, comps, erro_c, discos, extra, erro)
        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_saude_completa(self, comps, erro_c, discos, extra, erro):
        import saude_discos
        self.sd_lendo = False
        self.sd_lido = time.time()
        self.sd_quando.set_text("lido às " + time.strftime("%H:%M"))
        # ---- resumo: uma pílula por componente
        for w in self.sc_resumo.get_children():
            self.sc_resumo.remove(w)
        for c in comps:
            self.sc_resumo.add(self._pilula(self._sc_icone(c["tipo"]), c["titulo"], c["nivel"], saude_discos))
        for d in discos:
            self.sc_resumo.add(self._pilula("drive-harddisk-symbolic", d["modelo"], d["nivel"], saude_discos))
        self.sc_resumo.show_all()
        # ---- componentes
        for w in self.sc_caixa.get_children():
            self.sc_caixa.remove(w)
        self.sc_w = {}
        self.sc_comps = comps
        if erro_c or not comps:
            self.sc_caixa.pack_start(rotulo(f"Não deu para ler os componentes: {erro_c}" if erro_c else
                                            "Nenhum componente encontrado.", "intro", wrap=True), False, False, 0)
        for c in comps:
            self.sc_caixa.pack_start(self._cartao_comp(c, saude_discos), False, False, 0)
        self.sc_caixa.show_all()
        for w in self.sc_w.values():
            w["progresso"].set_reveal_child(False)
        # ---- discos
        for w in self.sd_caixa.get_children():
            self.sd_caixa.remove(w)
        self.sd_w = {}
        if erro or not discos:
            self.sd_caixa.pack_start(rotulo(f"Não deu para ler os discos: {erro}" if erro else
                                            "Nenhum disco encontrado.", "intro", wrap=True), False, False, 0)
        for d in discos:
            est, vel = extra.get(d["id"], (None, None))
            self.sd_caixa.pack_start(self._cartao_disco(d, est, vel, saude_discos), False, False, 0)
        self.sd_caixa.show_all()
        for w in self.sd_w.values():
            w["progresso"].set_reveal_child(False)
        self._dicas_discos(discos, comps)
        # autoteste que já estava rodando (aberto por outra vez ou pelo app Discos)
        for d in discos:
            if d["teste_status"] == "inprogress":
                self._acompanhar_teste(d)
        return False

    SC_ICONES = {"cpu": ("cpu-symbolic", "power-profile-performance-symbolic", "applications-system-symbolic"),
                 "gpu": ("video-card-symbolic", "video-display-symbolic"),
                 "ram": ("memory-symbolic", "media-flash-symbolic"),
                 "placa": ("computer-symbolic",),
                 "bateria": ("battery-good-symbolic", "battery-symbolic"),
                 "outros": ("preferences-desktop-peripherals-symbolic", "network-wired-symbolic", "computer-symbolic"),
                 "telas": ("video-display-symbolic",),
                 "audio": ("audio-speakers-symbolic", "audio-card-symbolic"),
                 "entrada": ("input-keyboard-symbolic", "input-mouse-symbolic")}

    def _sc_icone(self, tipo):
        tema = Gtk.IconTheme.get_default()
        opcoes = self.SC_ICONES.get(tipo, ("computer-symbolic",))
        return next((i for i in opcoes if tema.has_icon(i)), opcoes[-1])

    def _pilula(self, icone, titulo, nivel, sd):
        c = classe(Gtk.Box(spacing=8), "metrica")
        c.pack_start(classe(Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.MENU), f"cor-{nivel}"), False, False, 0)
        t = rotulo(titulo, "linha-titulo")
        t.set_ellipsize(3)
        t.set_max_width_chars(26)
        c.pack_start(t, False, False, 0)
        c.pack_start(rotulo(sd.NOME_NIVEL[nivel], "linha-sub"), False, False, 0)
        return c

    def _sc_grade(self, grade, metricas):
        for w in grade.get_children():
            grade.remove(w)
        for i, m in enumerate(metricas[:4]):
            grade.attach(self._metrica(m["titulo"], m["valor"], m["sub"], m["frac"], m["nivel"]), i, 0, 1, 1)
        grade.show_all()

    def _cartao_comp(self, c, sd):
        nivel = c["nivel"]
        caixa = classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14), "cartao", f"borda-{nivel}")
        topo = Gtk.Box(spacing=14)
        img = classe(Gtk.Image.new_from_icon_name(self._sc_icone(c["tipo"]), Gtk.IconSize.DIALOG), f"cor-{nivel}")
        topo.pack_start(img, False, False, 0)
        textos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        textos.pack_start(rotulo(c["titulo"], "linha-titulo-grande"), False, False, 0)
        textos.pack_start(rotulo(c["sub"], "cartao-sub", wrap=True), False, False, 0)
        if c.get("ident"):
            textos.pack_start(rotulo(c["ident"], "status", wrap=True), False, False, 0)
        topo.pack_start(textos, True, True, 0)
        estado = classe(rotulo(sd.NOME_NIVEL[nivel], "estado", f"estado-{nivel}", xalign=0.5), "estado")
        estado.set_valign(Gtk.Align.CENTER)
        topo.pack_end(estado, False, False, 0)
        caixa.pack_start(topo, False, False, 0)
        caixa.pack_start(rotulo(c["resumo"], "intro", wrap=True), False, False, 0)
        w = {"comp": c, "ocupado": False}
        w["grade"] = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        self._sc_grade(w["grade"], c["metricas"])
        caixa.pack_start(w["grade"], False, False, 0)
        for icone, titulo, texto in c.get("faixas", []):
            caixa.pack_start(self._faixa(icone, titulo, texto), False, False, 0)
        if c["tipo"] == "entrada":
            try:
                import saude_componentes
                import teclado_mouse
                caixa.pack_start(teclado_mouse.QuadroEntrada(
                    self, saude_componentes.dispositivos_entrada(), ler_config().get("formato_teclado", "completo"),
                    lambda f: gravar_config(formato_teclado=f)), False, False, 0)
            except ImportError:       # cópia incompleta: o cartão segue sem o desenho
                pass

        # ---- testes
        botoes = []
        if c["tipo"] == "cpu":
            b = Gtk.Button(label="Teste de carga (1 minuto)")
            b.set_tooltip_text("Põe todos os núcleos a 100 % por 1 minuto e mede a temperatura e o clock. Mostra se o "
                               "cooler dá conta e se o processador freia. O PC fica mais lento durante o teste.")
            b.connect("clicked", lambda *_: self._sc_teste_cpu(c["id"]))
            botoes.append(b)
        if c["tipo"] == "ram":
            b = Gtk.Button(label="Teste completo da memória")
            b.set_tooltip_text("O memtest86+ testa cada pedaço da RAM antes do sistema abrir, no próximo boot. É o "
                               "jeito certo de achar um pente com defeito. Leva de 20 minutos a 1 hora.")
            b.connect("clicked", lambda *_: self._sc_memtest(c["id"]))
            botoes.append(b)
        temps = ("Histórico de temperaturas", "Gráfico das últimas horas e aviso quando esquentar demais",
                 self._ferr_temps)
        extras = {"cpu": [temps, ("Benchmark rápido", "Mede o processador, a memória e a placa de vídeo e compara "
                                  "com as vezes anteriores", self._ferr_bench)],
                  "gpu": [temps],
                  "entrada": [("Teste de teclado (antighosting)", "Aperte várias teclas juntas e veja quantas o "
                               "teclado registra ao mesmo tempo", self._teste_teclado),
                              ("Teste de clique", "Conta os cliques de cada botão e acusa clique duplo sem querer",
                               self._teste_clique),
                              ("Teste de controle de jogo", "Botões, gatilhos, analógicos e o drift deles",
                               self._ferr_controle)],
                  "telas": [("Brilho e contraste", "Muda o brilho do próprio monitor pelo cabo (DDC/CI), com os "
                             "modos Dia, Noite e Jogo", self._ferr_brilho),
                            ("Teste de tela (pixels)", "Tela cheia em cores puras para achar pixel morto ou preso",
                             self._teste_tela)],
                  "audio": [("Testar esquerda e direita", "Toca um tom em cada caixa de som", self._teste_som),
                            ("Testar o microfone", "Mostra o volume que chega e grava 5 segundos para você ouvir",
                             self._ferr_microfone)],
                  "bateria": [("Autonomia da bateria", "Mede o consumo com o uso de agora e estima quanto ela dura",
                               self._ferr_bateria)]}
        if c["tipo"] == "outros" and ferramentas_gui.fe and ferramentas_gui.fe.cameras():
            extras["outros"] = [("Testar a webcam", "Mostra a imagem, a resolução e o FPS real", self._ferr_webcam)]
        for rot, dica, acao in extras.get(c["tipo"], []):
            b = Gtk.Button(label=rot)
            b.set_tooltip_text(dica)
            b.connect("clicked", acao)
            botoes.append(b)
        w["botoes"] = botoes
        if botoes:
            linha = Gtk.Box(spacing=8)
            for b in botoes:
                linha.pack_start(b, False, False, 0)
            w["status"] = rotulo("", "status", xalign=1, wrap=True, chars=40)
            w["status"].set_valign(Gtk.Align.CENTER)
            linha.pack_end(w["status"], False, False, 0)
            caixa.pack_start(linha, False, False, 0)
        w["progresso"] = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        w["resultado"] = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        if botoes:       # só quem tem teste ganha a área de progresso e de resultado (senão sobra espaço vazio)
            caixa.pack_start(w["progresso"], False, False, 0)
            caixa.pack_start(w["resultado"], False, False, 0)
        pc = Gtk.Box(spacing=10)
        cp = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        w["p_texto"] = rotulo("", "linha-sub")
        w["p_barra"] = Gtk.ProgressBar()
        cp.pack_start(w["p_texto"], False, False, 0)
        cp.pack_start(w["p_barra"], False, False, 0)
        pc.pack_start(cp, True, True, 0)
        w["b_cancelar"] = Gtk.Button(label="Parar")
        w["b_cancelar"].set_valign(Gtk.Align.CENTER)
        w["b_cancelar"].connect("clicked", lambda *_: w.update(parar=True))
        pc.pack_end(w["b_cancelar"], False, False, 0)
        w["progresso"].add(pc)
        self.sc_w[c["id"]] = w
        if c["tipo"] == "cpu":
            import saude_componentes
            r = saude_componentes.ultimo_teste_cpu()
            if r:
                self._sc_mostrar_teste(c["id"], r)

        exp = Gtk.Expander(label="Tudo o que o componente informa, explicado")
        lista = nova_lista()
        lista.set_margin_top(8)
        for i in c["itens"]:
            lista.add(self._linha_saude(i))
        exp.add(lista)
        caixa.pack_start(exp, False, False, 0)
        if c.get("erros"):
            exp2 = Gtk.Expander(label=f"Mensagens de erro do sistema sobre este componente ({len(c['erros'])})")
            txt = rotulo("\n".join(c["erros"][-15:]), "terminal", wrap=True)
            txt.set_selectable(True)
            txt.set_margin_top(6)
            exp2.add(txt)
            caixa.pack_start(exp2, False, False, 0)
        return caixa

    # ---- números ao vivo (a cada 2 s, só com a página aberta)
    def _sc_tick(self):
        if not self.sc_comps or self.sc_vivo or not self._ao_vivo("saude"):
            return True
        self.sc_vivo = True
        comps = list(self.sc_comps)

        def trabalho():
            try:
                import saude_componentes
                r = saude_componentes.ao_vivo(comps)
            except Exception:          # noqa: BLE001 - tenta de novo no próximo tique
                r = {}
            GLib.idle_add(self._sc_vivo_pronto, r)
        threading.Thread(target=trabalho, daemon=True).start()
        return True

    def _sc_vivo_pronto(self, r):
        self.sc_vivo = False
        for ident, metricas in r.items():
            w = self.sc_w.get(ident)
            if w and metricas:
                self._sc_grade(w["grade"], metricas)
        return False

    # ---- teste de carga do processador
    def _sc_teste_cpu(self, ident):
        w = self.sc_w.get(ident)
        if not w or w["ocupado"]:
            return
        if SIMULAR:
            w["status"].set_text("Simulação: o teste de carga não foi iniciado")
            return
        w.update(ocupado=True, parar=False)
        for b in w["botoes"]:
            b.set_sensitive(False)
        w["b_cancelar"].show()
        w["p_barra"].set_fraction(0)
        w["p_texto"].set_text("Colocando todos os núcleos a 100 %…")
        w["progresso"].set_reveal_child(True)
        segundos = 60

        def avisar(seg, temp, mhz):
            import saude_componentes as sc
            texto = (f"{seg:.0f} de {segundos} s · " + (f"{temp:.0f} °C · " if temp is not None else "")
                     + (sc.ghz(mhz) if mhz else "") + " · o PC fica mais lento até o fim")
            GLib.idle_add(lambda: (w["p_texto"].set_text(texto), w["p_barra"].set_fraction(min(seg / segundos, 1)),
                                   False)[-1])

        def trabalho():
            import saude_componentes
            try:
                r, erro = saude_componentes.teste_cpu(segundos, avisar, lambda: w.get("parar")), ""
            except Exception as e:     # noqa: BLE001
                r, erro = None, str(e)
            GLib.idle_add(self._sc_teste_pronto, ident, r, erro)
        threading.Thread(target=trabalho, daemon=True).start()

    def _sc_teste_pronto(self, ident, r, erro):
        w = self.sc_w.get(ident)
        if not w:
            return False
        w["ocupado"] = False
        w["progresso"].set_reveal_child(False)
        for b in w["botoes"]:
            b.set_sensitive(True)
        if erro:
            w["status"].set_text(f"Teste de carga: {erro}")
        elif r is None:
            w["status"].set_text("Teste de carga parado antes do fim")
        else:
            w["status"].set_text("")
            self._sc_mostrar_teste(ident, r)
        return False

    def _sc_mostrar_teste(self, ident, r):
        import saude_componentes as sc
        w = self.sc_w[ident]
        for x in w["resultado"].get_children():
            w["resultado"].remove(x)
        topo = Gtk.Box(spacing=8)
        topo.pack_start(rotulo("Teste de carga", "linha-titulo"), False, False, 0)
        topo.pack_start(rotulo(f"em {r['data']} · {r['segundos']} s com {r['threads']} threads a 100 %", "status"),
                        False, False, 0)
        w["resultado"].pack_start(topo, False, False, 0)
        grade = Gtk.Grid(column_spacing=12, column_homogeneous=True)
        lim = r.get("limite") or 95
        nt = "critico" if r["temp_max"] >= lim - 2 else "atencao" if r["temp_max"] >= lim - 10 else "ok"
        cards = [("Temperatura máxima", f"{r['temp_max']:.0f} °C", f"freia em {lim:.0f} °C", r["temp_max"] / lim, nt),
                 ("Começou em", f"{r['temp_ini']:.0f} °C" if r.get("temp_ini") else "—", "antes da carga", None, "ok"),
                 ("Clock com carga", sc.ghz(r["mhz_carga"]),
                  f"no início {sc.ghz(r['mhz_inicio'])}", r["mhz_carga"] / r["mhz_max"] if r.get("mhz_max") else None,
                  "atencao" if r["queda"] > 0.12 else "ok"),
                 ("Queda do clock", f"{max(r['queda'], 0):.0%}".replace("%", " %"), "do início ao fim do teste",
                  None, "atencao" if r["queda"] > 0.12 else "ok")]
        for i, (t, v, s, f, n) in enumerate(cards):
            grade.attach(self._metrica(t, v, s, f, n), i, 0, 1, 1)
        w["resultado"].pack_start(grade, False, False, 0)
        linha = Gtk.Box(spacing=8)
        linha.pack_start(classe(Gtk.Image.new_from_icon_name(self.SD_ICONE_NIVEL[r["nivel"]], Gtk.IconSize.BUTTON),
                                f"cor-{r['nivel']}"), False, False, 0)
        linha.pack_start(rotulo(r["texto"], "linha-sub", wrap=True, chars=80), True, True, 0)
        w["resultado"].pack_start(linha, False, False, 0)
        w["resultado"].show_all()

    # ---- teste completo da memória (memtest86+ no próximo boot)
    def _sc_memtest(self, ident):
        import saude_componentes as sc
        w = self.sc_w.get(ident)
        if not w or w["ocupado"]:
            return
        como = ("Para rodar: reinicie o PC e, logo depois do logo da placa-mãe, aperte Esc algumas vezes (ou segure "
                "Shift, em PC antigo) para abrir o menu de boot. Escolha \"Memory test (memtest86+)\". O teste roda "
                "sozinho e fica repetindo; uma passada completa sem nada vermelho (\"Pass: 1\", \"Errors: 0\") "
                "quer dizer que a memória está boa. Aperte Esc para sair e o PC reinicia.")
        if sc.secure_boot():
            como += ("\n\nO Secure Boot está ligado: talvez o memtest86+ não abra. Se não aparecer ou der erro, "
                     "desligue o Secure Boot no BIOS só para o teste.")
        if sc.memtest_instalado():
            self._avisar("Teste completo da memória", "O memtest86+ já está instalado. " + como)
            return
        if not self._confirmar("Instalar o teste completo da memória?",
                               "O memtest86+ (uns 500 KB, do repositório do Mint) vai ser instalado e entra no menu "
                               "de boot. Ele testa a RAM antes do sistema abrir, que é o único jeito de testar cada "
                               "pedaço dela. Pede a senha de administrador.\n\n" + como):
            return
        if SIMULAR:
            w["status"].set_text("Simulação: o memtest86+ não foi instalado")
            return
        w["ocupado"] = True
        for b in w["botoes"]:
            b.set_sensitive(False)
        w["b_cancelar"].hide()
        w["p_texto"].set_text("Instalando o memtest86+…")
        w["progresso"].set_reveal_child(True)

        def pulsar():
            if not w["ocupado"]:
                return False
            w["p_barra"].pulse()
            return True
        GLib.timeout_add(150, pulsar)

        def trabalho():
            liberado = liberar_sudo()
            r = None
            if liberado:
                r = subprocess.run(["sudo", "-n", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install",
                                    "-y", "-q", "memtest86+"], capture_output=True, text=True)
            GLib.idle_add(self._sc_memtest_pronto, ident, liberado, r, como)
        threading.Thread(target=trabalho, daemon=True).start()

    def _sc_memtest_pronto(self, ident, liberado, r, como):
        import saude_componentes as sc
        w = self.sc_w.get(ident)
        if not w:
            return False
        w["ocupado"] = False
        w["progresso"].set_reveal_child(False)
        w["b_cancelar"].show()
        for b in w["botoes"]:
            b.set_sensitive(True)
        if not liberado:
            w["status"].set_text("Não instalado: senha não informada")
        elif r is None or r.returncode != 0 or not sc.memtest_instalado():
            erro = (r.stderr.strip().splitlines() or ["erro"])[-1] if r else "erro"
            w["status"].set_text(f"Não deu para instalar: {erro}")
        else:
            w["status"].set_text("memtest86+ instalado: está no menu de boot")
            self._avisar("Pronto: o teste está no menu de boot", como)
        return False

    def _metrica(self, titulo, valor, sub, frac=None, nivel="ok"):
        c = classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4), "metrica")
        c.pack_start(rotulo(titulo.upper(), "cartao-titulo"), False, False, 0)
        v = rotulo(valor, "metrica-valor")
        v.set_ellipsize(3)
        c.pack_start(v, False, False, 0)
        if frac is not None:
            b = Gtk.LevelBar(min_value=0, max_value=1)
            for o in ("low", "high", "full"):
                b.remove_offset_value(o)
            b.set_value(min(max(frac, 0), 1))
            classe(b, f"barra-{nivel}")
            c.pack_start(b, False, False, 2)
        c.pack_start(rotulo(sub, "cartao-sub", wrap=True, chars=22), False, False, 0)
        return c

    def _cartao_disco(self, d, est, vel, sd):
        nivel = d["nivel"]
        c = classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14), "cartao", f"borda-{nivel}")
        # ---- cabeçalho
        topo = Gtk.Box(spacing=14)
        icone = {"HD": "drive-harddisk-symbolic", "USB": "drive-removable-media-symbolic",
                 "SD": "media-flash-symbolic", "eMMC": "media-flash-symbolic"}.get(
            d["tipo"], "drive-harddisk-solidstate-symbolic")
        if not Gtk.IconTheme.get_default().has_icon(icone):
            icone = "drive-harddisk-symbolic"
        img = classe(Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.DIALOG), f"cor-{nivel}")
        topo.pack_start(img, False, False, 0)
        textos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        textos.pack_start(rotulo(d["modelo"], "linha-titulo-grande"), False, False, 0)
        tipo = {"NVMe": "SSD NVMe", "SSD": "SSD SATA", "HD": "HD (disco mecânico)", "eMMC": "eMMC (SSD soldado na placa)",
                "SD": "Cartão de memória", "USB": "Pendrive ou SSD USB", "Virtual": "Disco virtual"}.get(d["tipo"],
                                                                                                  d["tipo"])
        if d["externo"] and d["tipo"] == "HD":
            tipo = "HD"
        partes = [tipo + (" externo" if d["externo"] else ""), sd.humano(d["tamanho"]), "/dev/" + d["dev"]]
        if d["rpm"]:
            partes.append(f"{sd.milhar(d['rpm'])} rpm")
        if d["conexao"]:
            partes.append(d["conexao"].split(" · ")[0])
        textos.pack_start(rotulo(" · ".join(partes), "cartao-sub"), False, False, 0)
        ident = [f"firmware {d['firmware']}" if d["firmware"] else "", f"nº de série {d['serial']}" if d["serial"] else ""]
        textos.pack_start(rotulo("  ·  ".join(x for x in ident if x), "status", wrap=True), False, False, 0)
        topo.pack_start(textos, True, True, 0)
        direita = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        direita.set_valign(Gtk.Align.CENTER)
        estado = classe(rotulo(sd.NOME_NIVEL[nivel], "estado", f"estado-{nivel}", xalign=0.5), "estado")
        direita.pack_start(estado, False, False, 0)
        if d["nota"] is not None:
            direita.pack_start(rotulo(f"nota {d['nota']} de 100", "status", xalign=0.5), False, False, 0)
        topo.pack_end(direita, False, False, 0)
        c.pack_start(topo, False, False, 0)
        c.pack_start(rotulo(d["resumo"], "intro", wrap=True), False, False, 0)

        # ---- números principais
        grade = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        cards = []
        if d["tipo"] == "HD":
            itens = {i["chave"]: i for i in d["itens"]}
            ruins = sum(int(itens[k]["valor"].replace(".", "")) for k in ("realocados", "pendentes", "incorrigiveis")
                        if k in itens)
            cards.append(self._metrica("Setores ruins", sd.milhar(ruins),
                                       "nenhum: a superfície do disco está boa" if not ruins else
                                       "pedaços estragados do disco: faça backup", None,
                                       "ok" if not ruins else "critico"))
        elif d["vida"] is not None:
            v = d["vida"]
            sub = f"{d['usado']}% já gasto"
            if d.get("reserva") is not None:
                sub += f" · reserva {d['reserva']}%"
            cards.append(self._metrica("Vida útil", f"{v}%", sub, v / 100,
                                       "ok" if v >= 30 else "atencao" if v >= 10 else "critico"))
        else:
            cards.append(self._metrica("Vida útil", "—", "precisa do UDisks2 (veja abaixo)" if d.get("sem_udisks")
                                       and d["tipo"] in ("NVMe", "SSD") else "este modelo não informa o desgaste"))
        if d["temp"] is not None:
            t, al, cr = d["temp"], d["temp_alerta"] or 70, d["temp_critica"] or 80
            nt = "critico" if t >= cr else "atencao" if t >= al else "ok"
            cards.append(self._metrica("Temperatura", f"{t} °C", f"alerta em {al} °C · limite {cr} °C", t / cr, nt))
        else:
            cards.append(self._metrica("Temperatura", "—", "o disco não informa"))
        if d["escrito"]:
            cards.append(self._metrica("Já gravou", sd.humano(d["escrito"]),
                                       f"e leu {sd.humano(d['lido'])}" if d["lido"] else "na vida toda do disco"))
        else:
            cards.append(self._metrica("Já gravou", "—", "precisa do UDisks2" if d.get("sem_udisks")
                                       and d["tipo"] in ("NVMe", "SSD", "HD") else "o disco não informa"))
        if d["horas"]:
            dias = d["horas"] / 24
            tempo = f"{dias:.0f} dias" if dias < 730 else f"{dias / 365:.1f} anos".replace(".", ",")
            cards.append(self._metrica("Tempo ligado", f"{sd.milhar(d['horas'])} h",
                                       f"{tempo} no total" + (f" · ligado {sd.milhar(d['ciclos'])} vezes"
                                                               if d["ciclos"] is not None else "")))
        else:
            cards.append(self._metrica("Tempo ligado", "—", "precisa do UDisks2" if d.get("sem_udisks")
                                       and d["tipo"] in ("NVMe", "SSD", "HD") else "o disco não informa"))
        for i, w in enumerate(cards):
            grade.attach(w, i, 0, 1, 1)
        c.pack_start(grade, False, False, 0)

        # ---- quanto ainda deve durar
        if est and est.get("anos") is not None:
            anos = est["anos"]
            dur = "mais de 20 anos" if anos > 20 else f"cerca de {anos:.0f} anos" if anos >= 2 else \
                f"cerca de {anos * 12:.0f} meses"
            ritmo = f"{est['gb_dia_usado']:.0f} GB por dia".replace(".", ",")
            base = ("supondo 8 h ligado por dia; fica mais preciso depois de alguns dias de uso"
                    if est.get("suposto") else f"medido nos últimos {est['dias']:.0f} dias")
            texto = (f"No seu ritmo ({ritmo}, {base}), a vida útil deve durar {dur}. "
                     f"Ainda cabem uns {sd.humano(est['tb_restante'] * 1e12)} de gravação antes do desgaste "
                     "chegar a 100%.")
            c.pack_start(self._faixa("alarm-symbolic", "Quanto ainda deve durar", texto), False, False, 0)
        elif d["tipo"] != "HD" and d["vida"] is not None and (d["usado"] or 0) < 1:
            c.pack_start(self._faixa("alarm-symbolic", "Quanto ainda deve durar",
                                     "O desgaste ainda está em 0%: é cedo para estimar. O SSD está praticamente novo."),
                         False, False, 0)
        elif d["tipo"] == "HD" and d["horas"]:
            anos = d["horas"] / 24 / 365
            c.pack_start(self._faixa("alarm-symbolic", "Idade do HD",
                                     f"Equivale a {anos:.1f} anos ligado direto. ".replace(".", ",", 1)
                                     + "HDs costumam durar de 3 a 6 anos de uso; mais que isso funciona, mas o "
                                       "backup precisa estar em dia."), False, False, 0)

        # ---- testes
        w = {"disco": d}
        caixa_testes = Gtk.Box(spacing=8)
        podem = d["smart"] and d["iface_teste"]
        w["b_rapido"] = Gtk.Button(label="Teste rápido do disco")
        w["b_rapido"].set_tooltip_text("O próprio disco confere as partes principais. Leva uns 2 minutos e dá para "
                                       "continuar usando o PC. Pede a senha de administrador.")
        w["b_completo"] = Gtk.Button(label="Teste completo")
        w["b_completo"].set_tooltip_text("O disco lê a superfície inteira procurando setores ruins. Num SSD leva "
                                         "minutos; num HD grande, horas. Dá para usar o PC enquanto isso.")
        w["b_vel"] = Gtk.Button(label="Teste de velocidade")
        w["b_vel"].set_tooltip_text("Grava e lê um arquivo de 512 MB direto no disco, sem passar pela RAM, e apaga "
                                    "no fim. Leva uns 10 segundos. Sem senha.")
        w["b_rapido"].connect("clicked", lambda *_: self._autoteste(d["id"], "short"))
        w["b_completo"].connect("clicked", lambda *_: self._autoteste(d["id"], "extended"))
        w["b_vel"].connect("clicked", lambda *_: self._sd_teste_vel(d["id"]))
        for b in (w["b_rapido"], w["b_completo"]):
            b.set_sensitive(bool(podem))
            caixa_testes.pack_start(b, False, False, 0)
        w["b_vel"].set_sensitive(sd.pasta_de_teste(d) is not None)
        caixa_testes.pack_start(w["b_vel"], False, False, 0)
        st = sd.NOME_TESTE.get(d["teste_status"], d["teste_status"])
        w["ultimo"] = rotulo(f"Último autoteste: {st}" if podem else "Este disco não aceita autoteste", "status",
                             xalign=1, wrap=True, chars=34)
        w["ultimo"].set_valign(Gtk.Align.CENTER)
        caixa_testes.pack_end(w["ultimo"], False, False, 0)
        c.pack_start(caixa_testes, False, False, 0)

        w["progresso"] = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        pc = Gtk.Box(spacing=10)
        caixa_p = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        w["p_texto"] = rotulo("", "linha-sub")
        w["p_barra"] = Gtk.ProgressBar()
        caixa_p.pack_start(w["p_texto"], False, False, 0)
        caixa_p.pack_start(w["p_barra"], False, False, 0)
        pc.pack_start(caixa_p, True, True, 0)
        w["b_cancelar"] = Gtk.Button(label="Cancelar")
        w["b_cancelar"].set_valign(Gtk.Align.CENTER)
        w["b_cancelar"].connect("clicked", lambda *_: self._autoteste(d["id"], "cancelar"))
        pc.pack_end(w["b_cancelar"], False, False, 0)
        w["progresso"].add(pc)
        c.pack_start(w["progresso"], False, False, 0)

        w["vel"] = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        c.pack_start(w["vel"], False, False, 0)
        self.sd_w[d["id"]] = w
        if vel:
            self._sd_mostrar_vel(d["id"], vel)

        # ---- detalhes
        exp = Gtk.Expander(label="Tudo o que o disco informa, explicado")
        lista = nova_lista()
        lista.set_margin_top(8)
        for i in d["itens"]:
            lista.add(self._linha_saude(i))
        exp.add(lista)
        c.pack_start(exp, False, False, 0)
        if d.get("erros_kernel"):
            exp2 = Gtk.Expander(label=f"Mensagens de erro do sistema sobre este disco ({len(d['erros_kernel'])})")
            txt = rotulo("\n".join(d["erros_kernel"][-15:]), "terminal", wrap=True)
            txt.set_selectable(True)
            txt.set_margin_top(6)
            exp2.add(txt)
            c.pack_start(exp2, False, False, 0)
        return c

    def _faixa(self, icone, titulo, texto):
        caixa = classe(Gtk.Box(spacing=12), "metrica")
        img = classe(Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.LARGE_TOOLBAR), "icone-redondo")
        img.set_valign(Gtk.Align.START)
        caixa.pack_start(img, False, False, 0)
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t.pack_start(rotulo(titulo, "linha-titulo"), False, False, 0)
        t.pack_start(rotulo(texto, "linha-sub", wrap=True, chars=60), False, False, 0)
        caixa.pack_start(t, True, True, 0)
        return caixa

    def _linha_saude(self, i):
        caixa = Gtk.Box(spacing=12)
        img = classe(Gtk.Image.new_from_icon_name(self.SD_ICONE_NIVEL[i["nivel"]], Gtk.IconSize.BUTTON),
                     f"cor-{i['nivel']}")
        img.set_valign(Gtk.Align.START)
        caixa.pack_start(img, False, False, 0)
        textos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        linha = Gtk.Box(spacing=8)
        linha.pack_start(rotulo(i["titulo"], "linha-titulo"), False, False, 0)
        if i["nivel"] in self.SD_TAG_NIVEL:
            linha.pack_start(tag(self.SD_TAG_NIVEL[i["nivel"]]), False, False, 0)
        valor = rotulo(i["valor"], "linha-titulo", xalign=1)
        valor.set_selectable(True)
        linha.pack_end(valor, False, False, 0)
        textos.pack_start(linha, False, False, 0)
        textos.pack_start(rotulo(i["explicacao"], "linha-sub", wrap=True, chars=70), False, False, 0)
        caixa.pack_start(textos, True, True, 0)
        row = Gtk.ListBoxRow(activatable=False)
        row.add(caixa)
        return row

    def _dicas_discos(self, discos, comps=()):
        for row in self.sd_dicas.get_children():
            self.sd_dicas.remove(row)
        tipos = {d["tipo"] for d in discos}
        ctipos = {c["tipo"] for c in comps}
        dicas = [("document-save-symbolic", "Tenha backup dos seus arquivos",
                  "Todo disco um dia falha, às vezes sem aviso. Copie Documentos, Imagens e o que importa para um "
                  "disco externo ou para a nuvem. O Timeshift guarda o sistema, não os seus arquivos pessoais."),
                 ("weather-windy-symbolic", "Tire a poeira a cada 6 meses a 1 ano",
                  "Poeira no cooler, na placa de vídeo e nos filtros do gabinete é o que mais esquenta um PC. Com o "
                  "PC desligado da tomada, use ar comprimido segurando as ventoinhas paradas.")]
        if "cpu" in ctipos:
            dicas.append(("power-profile-performance-symbolic", "Troque a pasta térmica a cada 3 a 5 anos",
                          "Ela seca com o tempo e o processador passa a esquentar mais. O teste de carga mostra se o "
                          "cooler ainda dá conta."))
        if "gpu" in ctipos:
            dicas.append(("video-display-symbolic", "Placa de vídeo: deixe o ar circular",
                          "Ela solta o ar quente dentro do gabinete. Uma ventoinha puxando ar pela frente e outra "
                          "tirando por trás baixam a temperatura de tudo."))
        if "bateria" in ctipos:
            dicas.append(("battery-good-symbolic", "Bateria: evite 0 % e 100 % o tempo todo",
                          "Quem fica sempre na tomada deve limitar a carga a 80 % (página Energia). Calor também "
                          "gasta a bateria: não use o notebook em cima da cama ou do colo."))
        if tipos & {"SSD", "NVMe", "eMMC"}:
            dicas += [("media-flash-symbolic", "SSD: deixe 10 a 20% livre",
                       "Com espaço sobrando o SSD espalha as gravações pelas células e continua rápido. Cheio, ele "
                       "grava sempre nos mesmos lugares e desacelera."),
                      ("edit-clear-symbolic", "SSD: nunca desfragmente",
                       "Não deixa mais rápido e gasta vida útil. O TRIM semanal (página Disco) é o que mantém a "
                       "velocidade."),
                      ("document-edit-symbolic", "SSD: grave menos",
                       "lazytime, /tmp e cache na RAM e logs limitados (páginas Disco, Memória e Limpeza) cortam "
                       "boa parte das gravações do dia a dia.")]
        if "NVMe" in tipos:
            dicas.append(("weather-clear-symbolic", "NVMe: cuide do calor",
                          "NVMe esquenta muito em cópias grandes e reduz a velocidade acima de uns 70 °C. Um "
                          "dissipador (muitas placas-mãe já vêm com um) resolve."))
        if "HD" in tipos:
            dicas += [("drive-harddisk-symbolic", "HD: sem pancadas com ele ligado",
                       "A cabeça de leitura fica a uma fração de milímetro do disco. Um tranco com o notebook "
                       "ligado pode riscar a superfície."),
                      ("view-sort-ascending-symbolic", "HD: desfragmente quando passar de 55",
                       "A página Disco mede a fragmentação e desfragmenta com prioridade mínima.")]
        dicas.append(("system-shutdown-symbolic", "Desligue pelo menu",
                      "Desligar no botão ou faltar luz no meio de uma gravação pode corromper arquivos. Um nobreak "
                      "protege contra quedas de energia."))
        dicas.append(("alarm-symbolic", "O Control Center avisa sozinho",
                      "Um minuto depois do login o app confere os discos e os componentes e mostra uma notificação "
                      "se aparecer um problema novo (setores ruins, desgaste alto, erros de hardware do processador, "
                      "da placa de vídeo ou da memória, bateria gasta)."))
        for icone, titulo, texto in dicas:
            self.sd_dicas.add(linha_lista(icone, titulo, texto)[0])
        self.sd_dicas.show_all()

    # ---- autoteste do próprio disco (SMART self-test)
    def _autoteste(self, ident, tipo):
        import saude_discos
        w = self.sd_w.get(ident)
        if not w:
            return
        d = w["disco"]
        if tipo == "extended" and not self._confirmar(
                "Rodar o teste completo?",
                "O disco vai ler a superfície inteira procurando pedaços estragados. Num SSD leva alguns minutos; "
                "num HD grande pode levar várias horas. Dá para usar o PC normalmente, só fica um pouco mais lento "
                "para abrir arquivos. Se você desligar o PC, o teste é interrompido."):
            return
        if SIMULAR:
            w["ultimo"].set_text("Simulação: o autoteste não foi iniciado")
            return
        w["p_texto"].set_text("Aguardando a senha de administrador…" if tipo != "cancelar" else "Cancelando…")
        w["p_barra"].set_fraction(0)
        w["progresso"].set_reveal_child(True)
        for b in ("b_rapido", "b_completo"):
            w[b].set_sensitive(False)

        def trabalho():
            liberado = liberar_sudo()
            r = None
            if liberado:
                r = subprocess.run(["sudo", "-n"] + saude_discos.comando_teste(d["caminho"], d["iface_teste"], tipo),
                                   capture_output=True, text=True)
            GLib.idle_add(self._autoteste_iniciado, ident, tipo, liberado, r)
        threading.Thread(target=trabalho, daemon=True).start()

    def _autoteste_iniciado(self, ident, tipo, liberado, r):
        w = self.sd_w.get(ident)
        if not w:
            return False
        if r is not None and r.returncode != 0 and tipo != "cancelar" and "already" in r.stderr:
            # já tem um autoteste rodando (aberto antes, por aqui ou pelo app Discos): acompanha esse
            w["inicio_teste"] = 0
            self._acompanhar_teste(w["disco"])
            return False
        if not liberado or r is None or r.returncode != 0:
            w["progresso"].set_reveal_child(False)
            for b in ("b_rapido", "b_completo"):
                w[b].set_sensitive(True)
            erro = "senha não informada" if not liberado else (r.stderr.strip().splitlines() or ["erro"])[-1]
            w["ultimo"].set_text(f"Não deu para {'cancelar' if tipo == 'cancelar' else 'iniciar'} o teste: {erro}")
            return False
        if tipo == "cancelar":
            w["progresso"].set_reveal_child(False)
            for b in ("b_rapido", "b_completo"):
                w[b].set_sensitive(True)
            w["ultimo"].set_text("Último autoteste: cancelado")
            return False
        w["inicio_teste"] = time.time()
        self._acompanhar_teste(w["disco"])
        return False

    def _acompanhar_teste(self, d):
        w = self.sd_w.get(d["id"])
        if not w or d["id"] in self.sd_ocupado:
            return
        self.sd_ocupado.add(d["id"])
        w["progresso"].set_reveal_child(True)
        w["b_cancelar"].show()
        for b in ("b_rapido", "b_completo"):
            w[b].set_sensitive(False)
        w["p_texto"].set_text("O disco está se testando… dá para continuar usando o PC")

        def ler():
            import saude_discos
            st, rest = saude_discos.estado_teste(d["caminho"], d["iface_teste"])
            GLib.idle_add(self._teste_andamento, d["id"], st, rest)
            return False

        def tick():
            if d["id"] not in self.sd_ocupado:
                return False
            threading.Thread(target=ler, daemon=True).start()
            return True
        tick()
        GLib.timeout_add_seconds(5, tick)

    def _teste_andamento(self, ident, st, rest):
        import saude_discos
        w = self.sd_w.get(ident)
        if not w or ident not in self.sd_ocupado:
            return False
        if st == "inprogress":
            feito = (100 - rest) / 100 if rest is not None and rest >= 0 else 0
            w["p_barra"].set_fraction(feito)
            passou = time.time() - w.get("inicio_teste", time.time())
            extra = f" · {passou / 60:.0f} min até agora" if passou >= 60 else ""
            w["p_texto"].set_text(f"O disco está se testando: {feito:.0%} feito{extra}. Dá para continuar usando o PC.")
            return False
        if time.time() - w.get("inicio_teste", 0) < 15:
            return False       # o status ainda é o do teste anterior; espera o disco começar
        self.sd_ocupado.discard(ident)
        w["progresso"].set_reveal_child(False)
        for b in ("b_rapido", "b_completo"):
            w[b].set_sensitive(True)
        nome = saude_discos.NOME_TESTE.get(st, st)
        w["ultimo"].set_text(f"Último autoteste: {nome}")
        if st != "success" and st not in ("aborted", "interrupted", ""):
            self._confirmar("O autoteste do disco encontrou um problema",
                            f"Resultado: {nome}. Copie seus arquivos importantes para outro disco o quanto antes "
                            "e pense em trocar este.")
        self._ler_saude_completa(forcar=True)
        return False

    # ---- teste de velocidade
    def _sd_teste_vel(self, ident):
        import saude_discos
        w = self.sd_w.get(ident)
        if not w or ident in self.sd_ocupado:
            return
        d = w["disco"]
        if SIMULAR:
            w["ultimo"].set_text("Simulação: o teste de velocidade não grava nada")
            return
        self.sd_ocupado.add(ident)
        w["b_cancelar"].hide()
        w["b_vel"].set_sensitive(False)
        w["p_barra"].set_fraction(0)
        w["p_texto"].set_text("Preparando…")
        w["progresso"].set_reveal_child(True)

        def avisar(etapa, frac):
            GLib.idle_add(lambda: (w["p_texto"].set_text(etapa), w["p_barra"].set_fraction(frac), False)[-1])

        def trabalho():
            try:
                r, erro = saude_discos.teste_velocidade(d, avisar), ""
            except Exception as e:     # noqa: BLE001
                r, erro = None, str(e)
            GLib.idle_add(self._sd_vel_pronta, ident, r, erro)
        threading.Thread(target=trabalho, daemon=True).start()

    def _sd_vel_pronta(self, ident, r, erro):
        w = self.sd_w.get(ident)
        self.sd_ocupado.discard(ident)
        if not w:
            return False
        w["progresso"].set_reveal_child(False)
        w["b_cancelar"].show()
        w["b_vel"].set_sensitive(True)
        if erro:
            w["ultimo"].set_text(f"Teste de velocidade: {erro}")
            return False
        self._sd_mostrar_vel(ident, r)
        return False

    def _sd_mostrar_vel(self, ident, r):
        import saude_discos
        w = self.sd_w[ident]
        for x in w["vel"].get_children():
            w["vel"].remove(x)
        d = w["disco"]
        quando = time.strftime("%d/%m às %H:%M", time.localtime(r.get("t", 0)))
        topo = Gtk.Box(spacing=8)
        topo.pack_start(rotulo("Velocidade medida", "linha-titulo"), False, False, 0)
        topo.pack_start(rotulo(f"em {quando}", "status"), False, False, 0)
        w["vel"].pack_start(topo, False, False, 0)
        grade = Gtk.Grid(column_spacing=12, column_homogeneous=True)

        def mbs(v):
            return f"{v:,.0f} MB/s".replace(",", ".") if v >= 10 else f"{v:.1f} MB/s".replace(".", ",")
        maximo = max(r.get("leit_seq", 0), r.get("grav_seq", 0), 1)
        for i, (titulo, chave, sub, frac) in enumerate((
                ("Leitura", "leit_seq", "arquivos grandes", r.get("leit_seq", 0) / maximo),
                ("Gravação", "grav_seq", "arquivos grandes", r.get("grav_seq", 0) / maximo),
                ("Leitura 4 KB", "leit_4k", f"{saude_discos.milhar(r.get('iops_leit', 0))} por segundo · abrir programas",
                 None),
                ("Gravação 4 KB", "grav_4k", f"{saude_discos.milhar(r.get('iops_grav', 0))} por segundo", None))):
            grade.attach(self._metrica(titulo, mbs(r.get(chave, 0)), sub, frac), i, 0, 1, 1)
        w["vel"].pack_start(grade, False, False, 0)
        texto, nivel = saude_discos.veredito_velocidade(d, r)
        if d["conexao"] and d["tipo"] == "NVMe" and "aceita" in d["conexao"]:
            texto += f" A conexão ({d['conexao']}) limita o máximo."
        linha = Gtk.Box(spacing=8)
        linha.pack_start(classe(Gtk.Image.new_from_icon_name(self.SD_ICONE_NIVEL[nivel], Gtk.IconSize.BUTTON),
                                f"cor-{nivel}"), False, False, 0)
        linha.pack_start(rotulo(texto, "linha-sub", wrap=True, chars=80), True, True, 0)
        w["vel"].pack_start(linha, False, False, 0)
        w["vel"].show_all()

    # ================================================ VENTOINHAS E RGB
    def _pagina_ventoinhas(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=22, margin_top=14)
        conteudo.pack_start(rotulo(
            "Escolha um perfil ou monte a curva de cada ventoinha: quanto ela gira em cada temperatura. Quem aplica é "
            "um serviço do sistema; se ele parar, as ventoinhas voltam sozinhas para a configuração do BIOS. Em qualquer modo, "
            "com o processador a 90 °C ou a placa de vídeo perto do limite, elas vão a 100 %.", "intro", wrap=True,
            chars=80), False, False, 0)
        conteudo.pack_start(rotulo("Ventoinhas", "secao"), False, False, 0)
        self.vt_topo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        conteudo.pack_start(self.vt_topo, False, False, 0)
        linha = Gtk.Box(spacing=10)
        linha.pack_start(rotulo("Perfil", "linha-titulo"), False, False, 0)
        self.vt_perfis = {}
        grupo = classe(Gtk.Box(), "linked")
        for chave in ("auto", "silencioso", "equilibrado", "desempenho", "maximo", "personalizado"):
            b = Gtk.ToggleButton(label=ventoinhas_mod().nome_auto() if chave == "auto" else ventoinhas_mod().NOME_PERFIL[chave])
            b.connect("toggled", self._vt_perfil, chave)
            grupo.pack_start(b, False, False, 0)
            self.vt_perfis[chave] = b
        self.vt_perfis["personalizado"].set_tooltip_text("Ajuste cada ventoinha abaixo")
        self.vt_perfis["auto"].set_tooltip_text("A configuração do seu BIOS, rodando no próprio chip da placa: o app não toca nas ventoinhas. A placa "
                                                "de vídeo também fica no automático dela")
        linha.pack_start(grupo, False, False, 0)
        self.vt_status = rotulo("", "status", xalign=1, wrap=True, chars=36)
        linha.pack_end(self.vt_status, False, False, 0)
        conteudo.pack_start(linha, False, False, 0)
        self.vt_lista = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.vt_lista.pack_start(rotulo("Procurando as ventoinhas…", "intro"), False, False, 0)
        conteudo.pack_start(self.vt_lista, False, False, 0)
        botoes = Gtk.Box(spacing=8)
        self.vt_aplicar = classe(Gtk.Button(label="Aplicar"), "botao-principal")
        self.vt_aplicar.connect("clicked", self._vt_salvar)
        botoes.pack_start(self.vt_aplicar, False, False, 0)
        self.vt_msg = rotulo("", "status", wrap=True)
        botoes.pack_start(self.vt_msg, False, False, 0)
        conteudo.pack_start(botoes, False, False, 0)
        conteudo.pack_start(rotulo("RGB", "secao"), False, False, 0)
        self.rgb_caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        conteudo.pack_start(self.rgb_caixa, False, False, 0)
        self.vt_w, self.vt_lido, self.vt_vivo, self.vt_mexendo = {}, 0, False, False
        self.vt_cfg = {"perfil": "auto", "ventoinhas": {}}
        self.vt_assinatura = None
        self.rgb_lendo = False
        GLib.timeout_add_seconds(2, self._vt_tick)
        return pagina_rolavel(conteudo)

    def _vt_ler(self, forcar=False):
        if getattr(self, "vt_lendo", False) or (not forcar and time.time() - self.vt_lido < 30):
            return
        self.vt_lendo = True

        def trabalho():
            vt = ventoinhas_mod()
            try:
                dados = {"lista": vt.ventoinhas(), "fontes": vt.fontes(), "placa": vt.placa_sem_driver(),
                         "it87": vt.it87_instalado(), "it87_fixo": vt.it87_fixo(),
                         "it87_carregado": vt.it87_carregado(), "rgb": _estado_rgb(),
                         "servico": os.path.exists("/etc/systemd/system/otimizador-mint-ventoinhas.service"),
                         "cfg": vt.ler_config(), "erro": ""}
            except Exception as e:     # noqa: BLE001 - mostra na página
                dados = {"lista": [], "fontes": [], "placa": "", "it87": False, "servico": False,
                         "cfg": vt.config_padrao(), "erro": str(e)}
            GLib.idle_add(self._vt_montar, dados)
        threading.Thread(target=trabalho, daemon=True).start()
        self._rgb_ler()

    def _vt_montar(self, dados):
        self.vt_lendo = False
        self.vt_lido = time.time()
        self.vt_dados = dados
        self.vt_assinatura = (dados["servico"], (dados["it87"], dados.get("it87_fixo")),
                              tuple(v["id"] for v in dados["lista"]), dados.get("rgb"))
        self.vt_cfg = json.loads(json.dumps(dados["cfg"]))
        for w in self.vt_topo.get_children():
            self.vt_topo.remove(w)
        if dados["servico"]:
            linha = Gtk.Box(spacing=10)
            linha.pack_start(classe(Gtk.Image.new_from_icon_name("emblem-ok-symbolic", Gtk.IconSize.BUTTON),
                                    "cor-ok"), False, False, 0)
            linha.pack_start(rotulo("O controle das ventoinhas está ligado.", "linha-sub"), False, False, 0)
            b = Gtk.Button(label="Desligar o controle")
            b.set_tooltip_text("Para o serviço: todas as ventoinhas voltam para o automático do BIOS e do driver.")
            b.connect("clicked", lambda *_: self.iniciar(["ventoinhasoff"]))
            linha.pack_end(b, False, False, 0)
            self.vt_topo.pack_start(linha, False, False, 0)
        else:
            self.vt_topo.pack_start(self._faixa(
                "weather-windy-symbolic", "O controle ainda não está ligado",
                "Escolha o perfil ou a curva e clique em Aplicar: o app liga um serviço do sistema que ajusta as "
                "ventoinhas a cada 2 segundos (pede a senha de administrador uma vez)."), False, False, 0)
        if dados["placa"] == "gigabyte" and not dados["it87"]:
            caixa = self._faixa(
                "dialog-information-symbolic", "As ventoinhas da placa-mãe não aparecem",
                "O chip que controla as ventoinhas desta placa Gigabyte (IT8686E/IT8688E/IT8689E) não tem driver no "
                "kernel. Dá para instalar o it87 do projeto frankcrawford, o driver mais usado para essas placas: ele "
                "é compilado para o seu kernel e recompilado sozinho quando o kernel atualiza. Precisa de internet "
                "e da senha de administrador.")
            b = Gtk.Button(label="Instalar o driver da placa-mãe")
            b.set_valign(Gtk.Align.CENTER)
            b.connect("clicked", self._vt_instalar_it87)
            caixa.pack_end(b, False, False, 0)
            self.vt_topo.pack_start(caixa, False, False, 0)
        elif dados["it87"] and not dados.get("it87_fixo"):
            if dados.get("it87_carregado"):
                caixa = self._faixa(
                    "dialog-information-symbolic", "Driver da placa-mãe em teste até reiniciar",
                    "As ventoinhas da placa-mãe já aparecem abaixo. Por segurança o driver só fica valendo até "
                    "reiniciar: se o PC travar ou algo estranho acontecer, é só reiniciar que ele sai sozinho. Use o "
                    "PC um pouco e, se estiver tudo bem, confirme.")
            else:
                caixa = self._faixa(
                    "dialog-information-symbolic", "O driver da placa-mãe saiu ao reiniciar",
                    "Ele estava em teste e não foi confirmado. Se no teste estava tudo bem, clique em manter: ele "
                    "passa a carregar em todo boot. Se deu problema, remova.")
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            col.set_valign(Gtk.Align.CENTER)
            b = classe(Gtk.Button(label="Está funcionando, manter"), "botao-principal")
            b.connect("clicked", lambda *_: (setattr(self, "vt_lido", 0), self.iniciar(["it87manter"]
                                             if dados.get("it87_carregado") else ["it87", "it87manter"])))
            col.pack_start(b, False, False, 0)
            b = Gtk.Button(label="Remover o driver")
            b.connect("clicked", lambda *_: self._confirmar(
                "Remover o driver das ventoinhas da placa-mãe?",
                "As ventoinhas da placa-mãe voltam a ser controladas só pelo BIOS.") and self.iniciar(["it87off"]))
            col.pack_start(b, False, False, 0)
            caixa.pack_end(col, False, False, 0)
            self.vt_topo.pack_start(caixa, False, False, 0)
        elif dados["it87"]:
            linha = Gtk.Box(spacing=10)
            linha.pack_start(rotulo("Driver it87 das ventoinhas da placa-mãe instalado e carregando em todo boot.",
                                    "status"), False, False, 0)
            b = Gtk.Button(label="Remover o driver")
            b.connect("clicked", lambda *_: self._confirmar(
                "Remover o driver das ventoinhas da placa-mãe?",
                "As ventoinhas da placa-mãe voltam a ser controladas só pelo BIOS.") and self.iniciar(["it87off"]))
            linha.pack_end(b, False, False, 0)
            self.vt_topo.pack_start(linha, False, False, 0)
        elif dados["placa"] == "notebook":
            self.vt_topo.pack_start(rotulo(
                "Em notebook quem controla as ventoinhas é o firmware do fabricante; o Linux só deixa mexer em "
                "alguns modelos (Dell, ThinkPad, alguns ASUS e MSI). Se a sua aparecer abaixo, dá para ajustar.",
                "status", wrap=True), False, False, 0)
        elif dados["placa"] == "desconhecido":
            self.vt_topo.pack_start(rotulo(
                "O Linux não encontrou as ventoinhas da placa-mãe: o chip dela não tem driver ou ele não está "
                "carregado. Elas continuam funcionando pelo BIOS.", "status", wrap=True), False, False, 0)
        self.vt_topo.show_all()
        for w in self.vt_lista.get_children():
            self.vt_lista.remove(w)
        self.vt_w = {}
        if dados["erro"]:
            self.vt_lista.pack_start(rotulo(f"Não deu para ler as ventoinhas: {dados['erro']}", "intro", wrap=True),
                                     False, False, 0)
        elif not dados["lista"]:
            self.vt_lista.pack_start(rotulo("Nenhuma ventoinha que o Linux deixe controlar foi encontrada.",
                                            "intro", wrap=True), False, False, 0)
        for v in dados["lista"]:
            self.vt_lista.pack_start(self._vt_cartao(v, dados["fontes"]), False, False, 0)
        self.vt_lista.show_all()
        for w in self.vt_w.values():
            self._vt_mostrar_modo(w)
        self.vt_aplicar.set_sensitive(bool(dados["lista"]))
        self._vt_marcar_perfil()
        return False

    def _vt_marcar_perfil(self):
        self.vt_mexendo = True
        atual = self.vt_cfg.get("perfil", "auto")
        if self.vt_cfg.get("ventoinhas"):
            atual = "personalizado"
        for chave, b in self.vt_perfis.items():
            b.set_active(chave == atual)
        self.vt_mexendo = False

    def _vt_perfil(self, botao, chave):
        if self.vt_mexendo:
            return
        if not botao.get_active():
            self.vt_mexendo = True
            botao.set_active(True)          # um sempre fica marcado
            self.vt_mexendo = False
            return
        if chave == "personalizado":
            # parte do que cada ventoinha está fazendo agora
            vt = ventoinhas_mod()
            self.vt_cfg["ventoinhas"] = {i: vt.regra(self.vt_cfg, w["v"]) for i, w in self.vt_w.items()}
        else:
            self.vt_cfg = {"perfil": chave, "ventoinhas": {}}
        self._vt_marcar_perfil()
        self._vt_atualizar_cartoes()

    def _vt_atualizar_cartoes(self):
        vt = ventoinhas_mod()
        self.vt_mexendo = True
        for w in self.vt_w.values():
            r = vt.regra(self.vt_cfg, w["v"])
            w["modo"].set_active_id(r["modo"])
            w["fonte"].set_active_id(r.get("fonte") or w["v"]["fonte_padrao"])
            w["fixo"].set_value(float(r.get("fixo", 60)))
            if r.get("curva"):
                w["editor"].definir(r["curva"])
            self._vt_mostrar_modo(w)
        self.vt_mexendo = False

    def _vt_cartao(self, v, fontes):
        vt = ventoinhas_mod()
        r = vt.regra(self.vt_cfg, v)
        caixa = classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12), "cartao")
        topo = Gtk.Box(spacing=12)
        icone = "video-display-symbolic" if v["tipo"] == "nvidia" or v.get("chip") == "amdgpu" else \
            "weather-windy-symbolic"
        topo.pack_start(classe(Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.DND), "icone-redondo"), False, False, 0)
        textos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        textos.pack_start(rotulo(v["nome"], "linha-titulo"), False, False, 0)
        w = {"v": v}
        w["vivo"] = rotulo("", "linha-sub")
        textos.pack_start(w["vivo"], False, False, 0)
        topo.pack_start(textos, True, True, 0)
        w["modo"] = Gtk.ComboBoxText()
        da_placa = v["tipo"] == "pwm" and v.get("chip") != "amdgpu"
        for chave, nome in (("auto", "Placa-mãe" if da_placa else "Automático"), ("fixo", "Velocidade fixa"),
                            ("curva", "Curva")):
            w["modo"].append(chave, nome)
        w["modo"].set_active_id(r["modo"])
        w["modo"].set_valign(Gtk.Align.CENTER)
        w["modo"].connect("changed", lambda *_: self._vt_mudou(w))
        topo.pack_end(w["modo"], False, False, 0)
        caixa.pack_start(topo, False, False, 0)
        # a curva do BIOS, para saber o que a placa faz antes de mexer
        bios = vt.curva_placa(v)
        w["placa"] = rotulo("", "status", wrap=True, chars=90)
        if bios:
            pts = bios["curva"]
            w["placa"].set_text(
                f"Curva do BIOS, pelo {dict(fontes).get(bios['fonte'], 'sensor da placa').split(' (')[0].lower()}: "
                f"{pts[0][1]:.0f} % até {pts[0][0]:.0f} °C"
                + "".join(f" · {p:.0f} % a {t:.0f} °C" for t, p in pts[1:])
                + ("" if bios.get("exata") else " (aproximada)") + ". Escolha “Curva” para mexer a partir dela.")
        caixa.pack_start(w["placa"], False, False, 0)
        # fixo
        w["caixa_fixo"] = Gtk.Box(spacing=10)
        w["caixa_fixo"].pack_start(rotulo("Velocidade", "linha-sub"), False, False, 0)
        w["fixo"] = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, max(v["min"], 0), 100, 5)
        w["fixo"].set_value(float(r.get("fixo", 60)))
        w["fixo"].set_hexpand(True)
        w["fixo"].connect("format-value", lambda _s, x: f"{x:.0f} %")
        w["fixo"].connect("value-changed", lambda *_: self._vt_mudou(w))
        w["caixa_fixo"].pack_start(w["fixo"], True, True, 0)
        caixa.pack_start(w["caixa_fixo"], False, False, 0)
        # curva
        w["caixa_curva"] = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        linha = Gtk.Box(spacing=8)
        linha.pack_start(rotulo("Segue a temperatura de", "linha-sub"), False, False, 0)
        w["fonte"] = Gtk.ComboBoxText()
        for chave, nome in fontes:
            w["fonte"].append(chave, nome)
        w["fonte"].set_active_id(r.get("fonte") or v["fonte_padrao"])
        w["fonte"].connect("changed", lambda *_: self._vt_mudou(w))
        linha.pack_start(w["fonte"], False, False, 0)
        linha.pack_end(rotulo("arraste os pontos · clique duplo põe um ponto · botão direito tira", "status"),
                       False, False, 0)
        w["caixa_curva"].pack_start(linha, False, False, 0)
        nv = v["tipo"] == "nvidia" or v.get("chip") == "amdgpu"
        w["editor"] = EditorCurva(r.get("curva") or vt.PERFIS["equilibrado"][1 if nv else 0], v["min"],
                                  lambda _p: self._vt_mudou(w))
        w["caixa_curva"].pack_start(w["editor"], False, False, 0)
        base = Gtk.Box(spacing=6)
        base.pack_start(rotulo("Começar de:", "status"), False, False, 0)
        if bios:
            b = Gtk.Button(label="Placa-mãe")
            b.set_tooltip_text("Volta à cópia da curva do BIOS")
            b.connect("clicked", lambda *_: (w["editor"].definir(bios["curva"]), w["fonte"].set_active_id(bios["fonte"]),
                                             self._vt_mudou(w)))
            base.pack_start(b, False, False, 0)
        for p in ("silencioso", "equilibrado", "desempenho"):
            b = Gtk.Button(label=vt.NOME_PERFIL[p])
            b.connect("clicked", lambda _b, p=p: (w["editor"].definir(vt.PERFIS[p][1 if nv else 0]),
                                                 self._vt_mudou(w)))
            base.pack_start(b, False, False, 0)
        if v["min"]:
            base.pack_end(rotulo(f"a ventoinha não gira abaixo de {v['min']} %", "status"), False, False, 0)
        w["caixa_curva"].pack_start(base, False, False, 0)
        caixa.pack_start(w["caixa_curva"], False, False, 0)
        self.vt_w[v["id"]] = w
        return caixa

    def _vt_mostrar_modo(self, w):
        modo = w["modo"].get_active_id()
        w["placa"].set_visible(modo == "auto" and bool(w["placa"].get_text()))
        w["caixa_fixo"].set_visible(modo == "fixo")
        w["caixa_curva"].set_visible(modo == "curva")

    def _vt_mudou(self, w):
        self._vt_mostrar_modo(w)
        if self.vt_mexendo:
            return
        vt = ventoinhas_mod()
        if not self.vt_cfg.get("ventoinhas"):
            # saiu de um perfil pronto: as outras ventoinhas continuam como estavam
            self.vt_cfg["ventoinhas"] = {i: vt.regra(self.vt_cfg, x["v"]) for i, x in self.vt_w.items()}
        self.vt_cfg["perfil"] = "personalizado"
        self.vt_cfg["ventoinhas"][w["v"]["id"]] = {
            "modo": w["modo"].get_active_id(), "fonte": w["fonte"].get_active_id(),
            "fixo": round(w["fixo"].get_value()), "curva": [list(p) for p in w["editor"].pontos]}
        self._vt_marcar_perfil()
        self.vt_msg.set_text("Alterações ainda não aplicadas")

    def _vt_salvar(self, *_):
        cfg = json.loads(json.dumps(self.vt_cfg))
        baixo = [w["v"]["nome"] for i, w in self.vt_w.items()
                 if cfg.get("ventoinhas", {}).get(i, {}).get("modo") == "fixo"
                 and cfg["ventoinhas"][i].get("fixo", 100) < 40 and w["v"]["tipo"] == "pwm"]
        if baixo and not self._confirmar(
                "Velocidade fixa baixa", f"{', '.join(baixo)} vai ficar sempre devagar, mesmo com o PC esquentando "
                "(só sobe sozinha na temperatura de emergência). Para o cooler do processador, uma curva é mais "
                "segura. Aplicar assim mesmo?"):
            return
        if SIMULAR:
            self.vt_msg.set_text("Simulação: nada foi aplicado")
            return
        self.vt_aplicar.set_sensitive(False)
        self.vt_msg.set_text("Aplicando…")
        servico = self.vt_dados.get("servico")

        def trabalho():
            liberado = liberar_sudo()
            erro = "senha não informada" if not liberado else ""
            if liberado:
                tmp = os.path.join(CASA, ".cache/otimizador-mint-ventoinhas.json")
                os.makedirs(os.path.dirname(tmp), exist_ok=True)
                with open(tmp, "w") as f:
                    json.dump(cfg, f, ensure_ascii=False, indent=1)
                r = subprocess.run(["sudo", "-n", "install", "-D", "-m", "644", "-o", "root", "-g", "root", tmp,
                                    "/etc/otimizador-mint/ventoinhas.json"], capture_output=True, text=True)
                os.remove(tmp)
                if r.returncode != 0:
                    erro = (r.stderr.strip().splitlines() or ["erro"])[-1]
            GLib.idle_add(self._vt_salvo, erro, servico)
        threading.Thread(target=trabalho, daemon=True).start()

    def _vt_salvo(self, erro, servico):
        self.vt_aplicar.set_sensitive(True)
        if erro:
            self.vt_msg.set_text(f"Não aplicado: {erro}")
            return False
        self.vt_msg.set_text("Aplicado: vale em até 2 segundos" if servico else "Salvo")
        if not servico:
            self.vt_lido = 0
            self.iniciar(["ventoinhas"])      # primeira vez: liga o serviço que aplica as curvas
        return False

    def _vt_instalar_it87(self, *_):
        if not self._confirmar(
                "Instalar o driver das ventoinhas da placa-mãe?",
                "O app vai baixar o it87 do GitHub (projeto frankcrawford/it87), compilar para o seu kernel com o "
                "DKMS (instala dkms, build-essential e os headers do kernel) e carregar o driver.\n\nÉ um driver de "
                "terceiros, fora do kernel oficial. Por segurança ele entra em teste: vale só até reiniciar. Se o "
                "PC travar ou algo estranho acontecer, reinicie e ele sai sozinho. Se estiver tudo bem, você "
                "confirma nesta página e ele passa a carregar em todo boot."):
            return
        self.vt_lido = 0
        self.iniciar(["it87"])

    def _vt_tick(self):
        if self.abas.get_visible_child_name() != "ventoinhas" or not self.vt_w or self.vt_vivo:
            if self.abas.get_visible_child_name() == "ventoinhas" and not self.vt_lido:
                self._vt_ler(forcar=True)
            return True
        if not self._ao_vivo("ventoinhas"):
            return True
        self.vt_vivo = True
        ws = dict(self.vt_w)

        def trabalho():
            vt = ventoinhas_mod()
            try:
                agora = {v["id"]: v for v in vt.ventoinhas()}
                temps = {}
                for w in ws.values():
                    f = w["fonte"].get_active_id() or w["v"]["fonte_padrao"]
                    if f not in temps:
                        temps[f] = vt.temperatura(f)[0]
                estado = vt.estado_servico()
                assinatura = (os.path.exists("/etc/systemd/system/otimizador-mint-ventoinhas.service"),
                              (vt.it87_instalado(), vt.it87_fixo()), tuple(agora), _estado_rgb())
            except Exception:          # noqa: BLE001
                agora, temps, estado, assinatura = {}, {}, None, None
            GLib.idle_add(self._vt_vivo_pronto, agora, temps, estado, assinatura)
        threading.Thread(target=trabalho, daemon=True).start()
        return True

    def _vt_vivo_pronto(self, agora, temps, estado, assinatura):
        self.vt_vivo = False
        if assinatura and self.vt_assinatura and assinatura != self.vt_assinatura:
            self._vt_ler(forcar=True)     # serviço ou driver mudou (voltou de uma instalação): monta de novo
            return False
        for i, w in self.vt_w.items():
            v = agora.get(i)
            f = w["fonte"].get_active_id() or w["v"]["fonte_padrao"]
            t = temps.get(f)
            partes = []
            if v:
                if v.get("rpm") is not None:
                    partes.append("parada" if v["rpm"] == 0 else f"{v['rpm']:,} rpm".replace(",", "."))
                if v.get("pct") is not None:
                    partes.append(f"{v['pct']} %")
            if t is not None:
                curto = "processador" if f == "cpu" else "placa de vídeo" if f.startswith("gpu-") else \
                    "placa-mãe" if f == "placa" or f.startswith("sensor:") else "o mais quente"
                partes.append(f"{curto} {t:.0f} °C")
            info = (estado or {}).get("ventoinhas", {}).get(i, {})
            if info.get("aviso"):
                partes.append(info["aviso"])
            elif info.get("modo") in ("curva", "fixo") and info.get("alvo") is not None:
                partes.append(f"alvo {info['alvo']} %")
            w["vivo"].set_text(" · ".join(partes))
            w["editor"].agora = t
            w["editor"].queue_draw()
        if getattr(self, "vt_dados", None) and self.vt_dados.get("servico"):
            self.vt_status.set_text("serviço aplicando agora" if estado else "o serviço não está respondendo")
        return False

    # ---- RGB
    def _rgb_ler(self):
        if self.rgb_lendo:
            return
        self.rgb_lendo = True
        for w in self.rgb_caixa.get_children():
            self.rgb_caixa.remove(w)
        linha = Gtk.Box(spacing=8)
        linha.pack_start(girador(), False, False, 0)
        linha.pack_start(rotulo("Procurando o que tem RGB neste PC… (leva alguns segundos)", "status"), False, False, 0)
        self.rgb_caixa.pack_start(linha, False, False, 0)
        self.rgb_caixa.show_all()

        def trabalho():
            import rgb
            cmd = rgb.comando()
            if cmd:
                rgb.iniciar_servidor()       # escondido, sem janela: cada mudança leva uns 0,2 s
            ds = rgb.dispositivos() if cmd else None
            GLib.idle_add(self._rgb_montar, bool(cmd), ds or [], rgb.ler_config())
        threading.Thread(target=trabalho, daemon=True).start()

    def _rgb_montar(self, instalado, ds, cfg):
        import rgb
        self.rgb_lendo = False
        if instalado and not getattr(self, "rgb_fechar_ligado", False):
            import atexit
            self.rgb_fechar_ligado = True
            atexit.register(rgb.parar_servidor)       # o servidor escondido sai junto com o app
        for w in self.rgb_caixa.get_children():
            self.rgb_caixa.remove(w)
        if not instalado:
            caixa = self._faixa(
                "preferences-color-symbolic", "Ativar o controle do RGB",
                "O app usa por baixo o OpenRGB, o programa livre que conversa com o RGB da placa-mãe, de coolers, "
                "fitas de LED, teclados e mouses de quase todas as marcas. Ele fica embutido no Control Center: "
                f"o app baixa a versão oficial ({rgb.VERSAO}, 37 MB) para dentro da pasta dele, confere o arquivo e libera "
                "o acesso só pelo USB (pede a senha de administrador uma vez). Não aparece no menu nem abre janela.")
            b = Gtk.Button(label="Ativar o RGB")
            b.set_valign(Gtk.Align.CENTER)
            b.connect("clicked", lambda *_: self.iniciar(["openrgb"]))
            caixa.pack_end(b, False, False, 0)
            self.rgb_caixa.pack_start(caixa, False, False, 0)
            self.rgb_caixa.show_all()
            return False
        self.rgb_ds = ds
        self.rgb_cfg = dict(cfg)
        self.rgb_usar = {}
        self.rgb_pendente = None
        if not ds:
            self.rgb_caixa.pack_start(self._faixa(
                "dialog-information-symbolic", "Nenhum aparelho com RGB encontrado",
                "Se o PC tem RGB, reinicie uma vez depois de ativar: as permissões novas do USB só valem depois. "
                "Pentes e placas de vídeo sem RGB não aparecem."), False, False, 0)
        else:
            try:
                self.rgb_caixa.pack_start(self._rgb_painel(ds, cfg, rgb), False, False, 0)
            except Exception as e:     # noqa: BLE001 - um erro aqui não pode sumir com a seção inteira
                import traceback
                traceback.print_exc()
                self.rgb_caixa.pack_start(self._faixa(
                    "dialog-warning-symbolic", "Não deu para montar os controles do RGB",
                    f"{type(e).__name__}: {e}. O OpenRGB está funcionando; clique em \"Procurar de novo\". "
                    "Se continuar, apague ~/.config/otimizador-mint/rgb.json (a escolha salva)."), False, False, 0)
        if ds:
            linha = classe(Gtk.Box(spacing=12), "metrica")
            img = classe(Gtk.Image.new_from_icon_name("system-shutdown-symbolic", Gtk.IconSize.LARGE_TOOLBAR),
                         "icone-redondo")
            img.set_valign(Gtk.Align.CENTER)
            linha.pack_start(img, False, False, 0)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(rotulo("Apagar as luzes ao desligar e suspender", "linha-titulo"), False, False, 0)
            t.pack_start(rotulo("A placa-mãe continua alimentando o RGB com o PC desligado. Com isto ligado, as luzes "
                                "apagam ao desligar, reiniciar ou suspender e acendem com a sua escolha logo no boot "
                                "e ao voltar da suspensão.", "linha-sub", wrap=True, chars=70), False, False, 0)
            linha.pack_start(t, True, True, 0)
            sw = Gtk.Switch(active=rgb.energia_ligada())
            sw.set_valign(Gtk.Align.CENTER)

            def trocou(chave, _p):
                if chave.get_active() != rgb.energia_ligada():
                    self.iniciar(["rgbenergia" if chave.get_active() else "rgbenergiaoff"])
            sw.connect("notify::active", trocou)
            linha.pack_end(sw, False, False, 0)
            self.rgb_caixa.pack_start(linha, False, False, 0)
        rodape = Gtk.Box(spacing=8)
        b = Gtk.Button(label="Procurar de novo")
        b.connect("clicked", lambda *_: self._rgb_ler())
        rodape.pack_start(b, False, False, 0)
        if rgb.smbus_ligado():
            b = Gtk.Button(label="Parar de procurar no SMBus")
            b.set_tooltip_text("Volta a procurar RGB só pelo USB.")
            b.connect("clicked", lambda *_: self.iniciar(["openrgbsmbusoff"]))
        else:
            b = Gtk.Button(label="Procurar RGB de memória e placa de vídeo")
            b.set_tooltip_text("Libera o SMBus, por onde passa o RGB de pentes de memória e de algumas placas "
                               "de vídeo.")
            b.connect("clicked", lambda *_: self._confirmar(
                "Procurar RGB também no SMBus?",
                "O RGB de pentes de memória e de algumas placas de vídeo passa pelo SMBus, o mesmo barramento que a "
                "placa-mãe usa para falar com a memória. Para achar esses aparelhos o OpenRGB faz uma varredura nele. "
                "Hoje ela é bem limitada, mas em casos raros já fez controladores de RGB pararem de responder. Ligue "
                "só se a sua memória ou a placa de vídeo tem luzes RGB.") and self.iniciar(["openrgbsmbus"]))
        rodape.pack_start(b, False, False, 0)
        b = Gtk.Button(label="Remover o OpenRGB")
        b.connect("clicked", lambda *_: self._confirmar(
            "Remover o OpenRGB do Control Center?",
            "O RGB fica como está até o PC ficar sem energia; depois volta ao padrão da placa.")
            and (rgb.parar_servidor(), self.iniciar(["openrgboff"])))
        rodape.pack_end(b, False, False, 0)
        self.rgb_caixa.pack_start(rodape, False, False, 0)
        self.rgb_caixa.pack_start(rotulo(
            f"OpenRGB {rgb.VERSAO} embutido · software livre (GPL-2.0) · código em {rgb.CODIGO}"
            + (" · procurando no USB e no SMBus" if rgb.smbus_ligado() else " · procurando só no USB"),
            "status", wrap=True), False, False, 0)
        self.rgb_caixa.show_all()
        self._rgb_atualizar_controles()
        return False

    PALETA = [("FF0000", "Vermelho"), ("FF4D00", "Laranja"), ("FFB000", "Âmbar"), ("FFFF00", "Amarelo"),
              ("7CFF00", "Verde-limão"), ("00FF40", "Verde"), ("00FFC8", "Turquesa"), ("00C8FF", "Ciano"),
              ("0050FF", "Azul"), ("6A00FF", "Anil"), ("C000FF", "Roxo"), ("FF00C8", "Rosa"),
              ("FF0060", "Magenta"), ("FFFFFF", "Branco")]
    ICONE_MODO = {"static": "color-select-symbolic", "breathing": "weather-fog-symbolic",
                  "flashing": "weather-storm-symbolic", "blinking": "weather-storm-symbolic",
                  "color cycle": "view-refresh-symbolic", "spectrum cycle": "view-refresh-symbolic",
                  "rainbow wave": "view-refresh-symbolic", "wave": "view-refresh-symbolic",
                  "double flash": "weather-storm-symbolic", "random": "media-playlist-shuffle-symbolic",
                  "__zonas": "view-grid-symbolic", "__off": "system-shutdown-symbolic"}

    def _rgb_painel(self, ds, cfg, rgb):
        cartao = classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16), "cartao")
        # ---- cabeçalho: prévia da cor + aparelhos
        topo = Gtk.Box(spacing=16)
        self.rgb_previa = Gtk.DrawingArea()
        self.rgb_previa.set_size_request(64, 64)
        self.rgb_previa.set_valign(Gtk.Align.START)
        self.rgb_previa.connect("draw", self._rgb_desenhar_previa)
        topo.pack_start(self.rgb_previa, False, False, 0)
        aparelhos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        escolhidos = cfg.get("dispositivos")
        for d in ds:
            linha = Gtk.Box(spacing=10)
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t.pack_start(rotulo(d["nome"], "linha-titulo-grande"), False, False, 0)
            partes = [rgb.TIPOS.get(d["tipo"], d["tipo"]), d.get("descricao", "")]
            argb = rgb.zonas_argb(d)
            if argb:
                partes.append(f"{len(argb)} conectores ARGB")
            t.pack_start(rotulo(" · ".join(x for x in partes if x), "cartao-sub", wrap=True), False, False, 0)
            linha.pack_start(t, True, True, 0)
            if len(ds) > 1:
                sw = Gtk.Switch(active=escolhidos is None or d["indice"] in escolhidos)
                sw.set_valign(Gtk.Align.CENTER)
                sw.set_tooltip_text("Usar as escolhas abaixo neste aparelho")
                sw.connect("notify::active", lambda *_: (self._rgb_atualizar_controles(), self._rgb_mudou()))
                linha.pack_end(sw, False, False, 0)
                self.rgb_usar[d["indice"]] = sw
            aparelhos.pack_start(linha, False, False, 0)
        self.rgb_estado = rotulo("", "status", wrap=True)
        aparelhos.pack_start(self.rgb_estado, False, False, 0)
        topo.pack_start(aparelhos, True, True, 0)
        cartao.pack_start(topo, False, False, 0)

        # ---- efeitos
        cartao.pack_start(rotulo("EFEITO", "cartao-titulo"), False, False, 0)
        self.rgb_efeitos = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=8,
                                       column_spacing=8, row_spacing=8, homogeneous=True)
        cartao.pack_start(self.rgb_efeitos, False, False, 0)
        self.rgb_botoes_modo = {}
        # ---- cor única
        self.rgb_caixa_cor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.rgb_caixa_cor.pack_start(rotulo("COR", "cartao-titulo"), False, False, 0)
        paleta = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=16, column_spacing=8,
                             row_spacing=8)
        self.rgb_bolinhas = {}
        for hexa, nome in self.PALETA:
            b = self._rgb_bolinha(hexa, nome, lambda h=hexa: self._rgb_escolher_cor(h))
            paleta.add(b)
            self.rgb_bolinhas[hexa] = b
        self.rgb_outra = Gtk.ColorButton()
        self.rgb_outra.set_tooltip_text("Outra cor")
        self.rgb_outra.connect("color-set", lambda b: self._rgb_escolher_cor(self._rgba_hex(b.get_rgba())))
        paleta.add(self.rgb_outra)
        self.rgb_caixa_cor.pack_start(paleta, False, False, 0)
        cartao.pack_start(self.rgb_caixa_cor, False, False, 0)
        # ---- uma cor em cada zona
        self.rgb_caixa_zonas = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.rgb_caixa_zonas.pack_start(rotulo("COR DE CADA ZONA", "cartao-titulo"), False, False, 0)
        grade = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3, column_spacing=10,
                            row_spacing=8, homogeneous=True)
        self.rgb_zona_botoes = {}
        salvas = cfg.get("zonas_cores") or {}
        for d in ds:
            for zi, z in enumerate(d["zonas"]):
                c = classe(Gtk.Box(spacing=10), "metrica")
                cb = Gtk.ColorButton()
                cor = Gdk.RGBA()
                cor.parse("#" + (salvas.get(str(d["indice"]), {}).get(str(zi)) or
                                 rgb.CORES_IDENTIFICAR[zi % len(rgb.CORES_IDENTIFICAR)]))
                cb.set_rgba(cor)
                cb.connect("color-set", lambda *_: self._rgb_mudou())
                c.pack_start(cb, False, False, 0)
                textos = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                textos.pack_start(rotulo(rgb.nome_zona(z), "linha-titulo"), False, False, 0)
                n = d.get("leds_zona", {}).get(z, 0)
                textos.pack_start(rotulo(f"{n} LED" + ("s" if n != 1 else "") + (f" · {d['nome']}" if len(ds) > 1
                                                                                 else ""), "linha-sub"),
                                  False, False, 0)
                c.pack_start(textos, True, True, 0)
                grade.add(c)
                self.rgb_zona_botoes[(d["indice"], zi)] = cb
        self.rgb_caixa_zonas.pack_start(grade, False, False, 0)
        cartao.pack_start(self.rgb_caixa_zonas, False, False, 0)
        # ---- brilho e velocidade
        sliders = Gtk.Grid(column_spacing=14, row_spacing=6, column_homogeneous=True)
        self.rgb_brilho, cb = self._rgb_slider("BRILHO", "display-brightness-symbolic", cfg.get("brilho"), 100)
        sliders.attach(cb, 0, 0, 1, 1)
        self.rgb_velocidade, self.rgb_caixa_vel = self._rgb_slider("VELOCIDADE", "media-seek-forward-symbolic",
                                                                   cfg.get("velocidade"), 50)
        sliders.attach(self.rgb_caixa_vel, 1, 0, 1, 1)
        cartao.pack_start(sliders, False, False, 0)
        # ---- identificar e LEDs dos conectores
        baixo = Gtk.Box(spacing=10)
        b = Gtk.Button()
        caixa_b = Gtk.Box(spacing=6)
        caixa_b.pack_start(Gtk.Image.new_from_icon_name("find-location-symbolic", Gtk.IconSize.BUTTON), False, False, 0)
        caixa_b.pack_start(Gtk.Label(label="Identificar os conectores"), False, False, 0)
        b.add(caixa_b)
        b.set_tooltip_text("Acende cada zona de uma cor por 20 segundos, para você ver o que está ligado em cada "
                           "conector da placa.")
        b.connect("clicked", self._rgb_identificar)
        b.set_no_show_all(True)
        self.rgb_identificar_b = b
        baixo.pack_start(b, False, False, 0)
        argb = [n for d in ds for n in rgb.zonas_argb(d).values()]
        self.rgb_leds = None
        if argb:
            baixo.pack_end(Gtk.Label(label="LEDs"), False, False, 0)
            self.rgb_leds = Gtk.SpinButton.new_with_range(1, 1024, 1)
            self.rgb_leds.set_value(float(cfg.get("leds_argb") or max(argb) or rgb.LEDS_PADRAO))
            self.rgb_leds.set_tooltip_text("LEDs em cada conector ARGB (D_LED): some tudo o que está encadeado nele "
                                           "(cada ventoinha costuma ter de 8 a 18). Se o fim da fileira não acender, "
                                           "aumente. Número maior que o real não faz mal.")
            self.rgb_leds.connect("value-changed", lambda *_: self._rgb_mudou())
            baixo.pack_end(self.rgb_leds, False, False, 0)
            baixo.pack_end(rotulo("Em cada conector ARGB:", "linha-sub"), False, False, 0)
        cartao.pack_start(baixo, False, False, 0)
        self.rgb_legenda = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.rgb_legenda_caixa = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3,
                                             column_spacing=10, row_spacing=8, homogeneous=True)
        self.rgb_legenda.add(self.rgb_legenda_caixa)
        cartao.pack_start(self.rgb_legenda, False, False, 0)

        # estado inicial
        self.rgb_modo_atual = "__off" if cfg.get("desligado") else \
            "__zonas" if cfg.get("zonas_cores") else (cfg.get("modo") or "Static")
        self.rgb_cor_atual = (cfg.get("cor") or "0050FF").upper()
        self.rgb_mexendo = False
        return cartao

    def _rgb_slider(self, titulo, icone, valor, padrao):
        caixa = classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4), "metrica")
        t = Gtk.Box(spacing=6)
        t.pack_start(Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.MENU), False, False, 0)
        t.pack_start(rotulo(titulo, "cartao-titulo"), False, False, 0)
        caixa.pack_start(t, False, False, 0)
        s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        try:                     # a escolha salva pode não ter este valor (efeito sem velocidade grava vazio)
            s.set_value(float(valor if valor is not None else padrao))
        except (TypeError, ValueError):
            s.set_value(float(padrao))
        s.connect("format-value", lambda _s, x: f"{x:.0f} %")
        s.connect("value-changed", lambda *_: self._rgb_mudou())
        caixa.pack_start(s, False, False, 0)
        return s, caixa

    def _rgb_bolinha(self, hexa, nome, acao):
        b = classe(Gtk.Button(), "cor-paleta")
        b.set_tooltip_text(nome)
        prov = Gtk.CssProvider()
        prov.load_from_data(f".cor-paleta {{ background-image: none; background-color: #{hexa}; }}".encode())
        b.get_style_context().add_provider(prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        b.connect("clicked", lambda *_: acao())
        return b

    @staticmethod
    def _rgba_hex(c):
        return f"{round(c.red * 255):02X}{round(c.green * 255):02X}{round(c.blue * 255):02X}"

    def _rgb_desenhar_previa(self, w, cr):
        import math
        a = w.get_allocation()
        r = min(a.width, a.height) / 2 - 2
        cx, cy = a.width / 2, a.height / 2
        modo = getattr(self, "rgb_modo_atual", "Static").lower()
        if modo in ("__off",):
            cr.set_source_rgb(0.15, 0.15, 0.16)
            cr.arc(cx, cy, r, 0, 2 * math.pi)
            cr.fill()
            return False
        if modo in ("color cycle", "spectrum cycle", "random", "rainbow wave", "wave", "__zonas"):
            if modo == "__zonas":
                cores = [self._rgba_hex(b.get_rgba()) for b in self.rgb_zona_botoes.values()] or ["FFFFFF"]
            else:
                cores = ["FF0000", "FFFF00", "00FF00", "00FFFF", "0000FF", "FF00FF"]
            passo = 2 * math.pi / len(cores)
            for i, h in enumerate(cores):
                cr.set_source_rgb(int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255)
                cr.move_to(cx, cy)
                cr.arc(cx, cy, r, i * passo - math.pi / 2, (i + 1) * passo - math.pi / 2)
                cr.close_path()
                cr.fill()
        else:
            h = self.rgb_cor_atual
            luz = (self.rgb_brilho.get_value() / 100) if getattr(self, "rgb_brilho", None) else 1
            g = __import__("cairo").RadialGradient(cx - r / 3, cy - r / 3, r / 6, cx, cy, r)
            rr, gg, bb = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
            g.add_color_stop_rgb(0, min(1, rr * luz + 0.25), min(1, gg * luz + 0.25), min(1, bb * luz + 0.25))
            g.add_color_stop_rgb(1, rr * luz * 0.7, gg * luz * 0.7, bb * luz * 0.7)
            cr.set_source(g)
            cr.arc(cx, cy, r, 0, 2 * math.pi)
            cr.fill()
        cr.set_source_rgba(1, 1, 1, 0.25)
        cr.set_line_width(2)
        cr.arc(cx, cy, r, 0, 2 * math.pi)
        cr.stroke()
        return False

    def _rgb_escolhidos(self):
        if not self.rgb_usar:
            return [d["indice"] for d in self.rgb_ds]
        return [i for i, sw in self.rgb_usar.items() if sw.get_active()]

    def _rgb_atualizar_controles(self):
        """Mostra os efeitos que todos os aparelhos escolhidos têm e o que cada efeito permite."""
        import rgb
        if not getattr(self, "rgb_ds", None) or not hasattr(self, "rgb_efeitos"):
            return
        sel = [d for d in self.rgb_ds if d["indice"] in self._rgb_escolhidos()]
        comuns = None
        self.rgb_caps = {}
        for d in sel:
            caps = rgb.capacidades(d)
            ms = {m.lower(): m for m in rgb.modos_visiveis(d)}
            comuns = ms if comuns is None else {k: v for k, v in comuns.items() if k in ms}
            for k, v in caps.items():
                atual = self.rgb_caps.get(k, {"velocidade": True, "brilho": True, "cor": True})
                self.rgb_caps[k] = {x: atual[x] and v[x] for x in atual}
        for w in self.rgb_efeitos.get_children():
            self.rgb_efeitos.remove(w)
        self.rgb_botoes_modo = {}
        opcoes = [(m, rgb.nome_modo(m)) for _k, m in (comuns or {}).items()]
        if sel and all(rgb.por_zona_funciona(d) for d in sel):
            opcoes.append(("__zonas", "Cor por zona"))
        if hasattr(self, "rgb_identificar_b"):
            self.rgb_identificar_b.set_visible(bool(sel) and all(rgb.por_zona_funciona(d) for d in sel))
        opcoes.append(("__off", "Desligado"))
        for chave, nome in opcoes:
            b = classe(Gtk.ToggleButton(), "efeito")
            caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            caixa.pack_start(Gtk.Image.new_from_icon_name(self.ICONE_MODO.get(chave.lower(), "starred-symbolic"),
                                                          Gtk.IconSize.LARGE_TOOLBAR), False, False, 0)
            caixa.pack_start(Gtk.Label(label=nome), False, False, 0)
            b.add(caixa)
            b.connect("toggled", self._rgb_modo_clicado, chave)
            self.rgb_efeitos.add(b)
            self.rgb_botoes_modo[chave] = b
        if self.rgb_modo_atual not in self.rgb_botoes_modo:
            achado = next((c for c in self.rgb_botoes_modo if c.lower() == str(self.rgb_modo_atual).lower()), None)
            self.rgb_modo_atual = achado or next((c for c in self.rgb_botoes_modo if c.lower() == "static"),
                                                 next(iter(self.rgb_botoes_modo)))
        self.rgb_efeitos.show_all()
        self._rgb_marcar()

    def _rgb_marcar(self):
        self.rgb_mexendo = True
        for chave, b in self.rgb_botoes_modo.items():
            b.set_active(chave == self.rgb_modo_atual)
        for hexa, b in self.rgb_bolinhas.items():
            ctx = b.get_style_context()
            (ctx.add_class if hexa == self.rgb_cor_atual.upper() else ctx.remove_class)("cor-escolhida")
        self.rgb_mexendo = False
        modo = self.rgb_modo_atual
        cap = self.rgb_caps.get(modo.lower(), {"velocidade": False, "brilho": True, "cor": False})
        self.rgb_caixa_cor.set_visible(not modo.startswith("__") and cap["cor"])
        self.rgb_caixa_zonas.set_visible(modo == "__zonas")
        self.rgb_caixa_vel.set_sensitive(not modo.startswith("__") and cap["velocidade"])
        self.rgb_brilho.get_parent().set_sensitive(modo != "__off" and (modo == "__zonas" or cap["brilho"]))
        self.rgb_previa.queue_draw()

    def _rgb_modo_clicado(self, botao, chave):
        if self.rgb_mexendo:
            return
        if not botao.get_active():
            self.rgb_mexendo = True
            botao.set_active(True)
            self.rgb_mexendo = False
            return
        self.rgb_modo_atual = chave
        self._rgb_marcar()
        self._rgb_mudou()

    def _rgb_escolher_cor(self, hexa):
        self.rgb_cor_atual = hexa.upper()
        cap = self.rgb_caps.get(self.rgb_modo_atual.lower(), {"cor": False})
        if self.rgb_modo_atual.startswith("__") or not cap["cor"]:
            self.rgb_modo_atual = next((c for c in self.rgb_botoes_modo if c.lower() == "static"), self.rgb_modo_atual)
        self._rgb_marcar()
        self._rgb_mudou()

    def _rgb_mudou(self):
        """Aplica sozinho, 0,3 s depois da última mudança (com o servidor escondido, leva uns 0,2 s)."""
        if getattr(self, "rgb_mexendo", False) or not hasattr(self, "rgb_previa"):
            return
        self.rgb_previa.queue_draw()
        if self.rgb_pendente:
            GLib.source_remove(self.rgb_pendente)
        self.rgb_pendente = GLib.timeout_add(300, self._rgb_enviar)

    def _rgb_enviar(self):
        import rgb
        self.rgb_pendente = None
        escolhidos = self._rgb_escolhidos()
        if not escolhidos:
            self.rgb_estado.set_text("Ligue pelo menos um aparelho")
            return False
        modo = self.rgb_modo_atual
        leds = round(self.rgb_leds.get_value()) if self.rgb_leds else None
        brilho = round(self.rgb_brilho.get_value())
        cap = self.rgb_caps.get(modo.lower(), {"velocidade": False})
        vel = round(self.rgb_velocidade.get_value()) if cap.get("velocidade") else None
        zonas = None
        if modo == "__zonas":
            zonas = {}
            for (i, z), cb in self.rgb_zona_botoes.items():
                if i in escolhidos:
                    zonas.setdefault(i, {})[str(z)] = self._rgba_hex(cb.get_rgba())
        todos = len(escolhidos) == len(self.rgb_ds)
        cfg = {"dispositivos": None if todos else escolhidos, "modo": None if modo.startswith("__") else modo,
               "cor": self.rgb_cor_atual, "brilho": brilho, "velocidade": vel, "desligado": modo == "__off",
               "leds_argb": leds, "zonas_cores": {str(k): v for k, v in zonas.items()} if zonas else None}
        if SIMULAR:
            self.rgb_estado.set_text("Simulação: o RGB não foi mudado")
            return False
        self.rgb_estado.set_text("aplicando…")

        def trabalho():
            if modo == "__off":
                ok, msg = rgb.desligar(escolhidos)
            else:
                ok, msg = rgb.aplicar(escolhidos, None if zonas else modo, self.rgb_cor_atual, brilho, leds, vel,
                                      zonas)
            if ok:
                rgb.salvar_config(cfg)
            GLib.idle_add(self.rgb_estado.set_text, "✓ aplicado · volta sozinho em cada login" if ok else
                          f"Não deu: {msg}")
        threading.Thread(target=trabalho, daemon=True).start()
        return False

    def _rgb_identificar(self, *_):
        import rgb
        if SIMULAR:
            self.rgb_estado.set_text("Simulação: nada acendeu")
            return
        self.rgb_estado.set_text("acendendo cada zona de uma cor…")

        def trabalho():
            r = [(d, rgb.identificar(d["indice"])) for d in self.rgb_ds if d["indice"] in self._rgb_escolhidos()]
            GLib.idle_add(self._rgb_legenda_pronta, r)
        threading.Thread(target=trabalho, daemon=True).start()

    def _rgb_legenda_pronta(self, resultado):
        import rgb
        for w in self.rgb_legenda_caixa.get_children():
            self.rgb_legenda_caixa.remove(w)
        for _d, zonas in resultado:
            for z, cor in zonas:
                c = classe(Gtk.Box(spacing=10), "metrica")
                c.pack_start(self._rgb_bolinha(cor, rgb.NOME_COR.get(cor, cor), lambda: None), False, False, 0)
                t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                t.pack_start(rotulo(rgb.NOME_COR.get(cor, cor).capitalize(), "linha-titulo"), False, False, 0)
                t.pack_start(rotulo(rgb.nome_zona(z), "linha-sub"), False, False, 0)
                c.pack_start(t, True, True, 0)
                self.rgb_legenda_caixa.add(c)
        self.rgb_legenda_caixa.show_all()
        self.rgb_legenda.set_reveal_child(True)
        self.rgb_estado.set_text("Veja de que cor ficou cada ventoinha: a legenda mostra o conector. Volta ao que "
                                 "estava em 20 segundos.")

        def voltar():
            self.rgb_legenda.set_reveal_child(False)
            self._rgb_enviar()
            return False
        GLib.timeout_add_seconds(20, voltar)
        return False


    # ================================================ TESTES DE PERIFÉRICOS (teclado, clique, tela, som)
    def _janela_teste(self, titulo, largura=760, altura=480):
        j = Gtk.Window(title=titulo, transient_for=self, modal=True)
        j.set_default_size(largura, altura)
        j.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        return j

    def _teste_teclado(self, *_):
        """Antighosting: quantas teclas o teclado registra ao mesmo tempo, e quais nunca responderam."""
        j = self._janela_teste("Teste de teclado (antighosting)")
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=20)
        caixa.pack_start(rotulo(
            "Aperte e segure várias teclas ao mesmo tempo (por exemplo W, A, S, D, Shift e Espaço). O teste mostra "
            "quantas o teclado registrou juntas. Teclados comuns pegam 2 a 6; teclados gamer com antighosting, "
            "todas. Teste também cada tecla sozinha: as que você apertou ficam na lista de baixo.", "intro",
            wrap=True, chars=80), False, False, 0)
        agora = classe(rotulo("Nenhuma tecla apertada", "grande", wrap=True), "metrica-valor")
        agora.set_selectable(False)
        caixa.pack_start(agora, False, False, 0)
        grade = Gtk.Grid(column_spacing=12, column_homogeneous=True)
        caixa.pack_start(grade, False, False, 0)
        est = {"apertadas": {}, "maximo": 0, "vistas": set()}
        rot_max = self._metrica("Máximo ao mesmo tempo", "0", "aperte várias juntas")
        rot_tot = self._metrica("Teclas testadas", "0", "teclas diferentes que responderam")
        grade.attach(rot_max, 0, 0, 1, 1)
        grade.attach(rot_tot, 1, 0, 1, 1)
        veredito = rotulo("", "linha-sub", wrap=True, chars=90)
        caixa.pack_start(veredito, False, False, 0)
        vistas = rotulo("", "status", wrap=True, chars=100)
        caixa.pack_start(vistas, False, False, 0)
        baixo = Gtk.Box(spacing=8)
        b = Gtk.Button(label="Recomeçar")
        b.connect("clicked", lambda *_: (est.update(apertadas={}, maximo=0, vistas=set()), atualizar()))
        baixo.pack_start(b, False, False, 0)
        fechar = Gtk.Button(label="Fechar")
        fechar.connect("clicked", lambda *_: j.destroy())
        baixo.pack_end(fechar, False, False, 0)
        caixa.pack_end(baixo, False, False, 0)
        caixa.pack_end(rotulo("Atalhos do sistema (como Alt+Tab ou a tecla Windows) podem ser pegos pela área de "
                              "trabalho antes do teste. Esc não fecha esta janela: use o botão Fechar.", "status",
                              wrap=True, chars=100), False, False, 0)

        def valor(metrica, texto, sub=None):
            filhos = metrica.get_children()
            filhos[1].set_text(texto)
            if sub is not None:
                filhos[-1].set_text(sub)

        def nome(ev):
            n = Gdk.keyval_name(Gdk.keyval_to_upper(ev.keyval)) or f"tecla {ev.hardware_keycode}"
            return {"space": "Espaço", "Shift_L": "Shift esq.", "Shift_R": "Shift dir.", "Control_L": "Ctrl esq.",
                    "Control_R": "Ctrl dir.", "Alt_L": "Alt", "ISO_Level3_Shift": "AltGr", "Return": "Enter",
                    "BackSpace": "Backspace", "Tab": "Tab", "Caps_Lock": "Caps Lock", "Super_L": "Windows",
                    "Escape": "Esc"}.get(n, n)

        def atualizar():
            ap = list(est["apertadas"].values())
            agora.set_text(" + ".join(ap) if ap else "Nenhuma tecla apertada")
            valor(rot_max, str(est["maximo"]))
            valor(rot_tot, str(len(est["vistas"])))
            m = est["maximo"]
            veredito.set_text("" if m < 2 else
                              f"Seu teclado registrou {m} teclas juntas: " + (
                                  "antighosting completo (pega todas as que você aperta)." if m >= 10 else
                                  "bom para jogos (6 ou mais ao mesmo tempo)." if m >= 6 else
                                  "o comum de teclados de escritório. Em jogos, algumas combinações podem "
                                  "não registrar (ghosting)."))
            vistas.set_text("Já responderam: " + ", ".join(sorted(est["vistas"])) if est["vistas"] else "")

        def apertou(_w, ev):
            if ev.keyval == Gdk.KEY_Escape:
                return True
            est["apertadas"][ev.hardware_keycode] = nome(ev)
            est["vistas"].add(nome(ev))
            est["maximo"] = max(est["maximo"], len(est["apertadas"]))
            atualizar()
            return True

        def soltou(_w, ev):
            est["apertadas"].pop(ev.hardware_keycode, None)
            atualizar()
            return True
        j.connect("key-press-event", apertou)
        j.connect("key-release-event", soltou)
        j.add(caixa)
        j.show_all()

    def _teste_clique(self, *_):
        """Cliques por botão e clique duplo involuntário (chattering, o defeito do botão gasto)."""
        j = self._janela_teste("Teste de clique do mouse", 760, 520)
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=20)
        caixa.pack_start(rotulo(
            "Clique na área abaixo com cada botão, um clique por vez, devagar (umas 20 vezes cada). Se um clique "
            "seu virar dois, o botão está com defeito (chattering, comum em mouses gastos). Role a rodinha para "
            "cima e para baixo também.", "intro", wrap=True, chars=80), False, False, 0)
        area = classe(Gtk.EventBox(), "metrica")
        area.set_size_request(-1, 170)
        alvo = rotulo("Clique aqui", "grande", xalign=0.5)
        alvo.set_valign(Gtk.Align.CENTER)
        alvo.set_halign(Gtk.Align.CENTER)
        area.add(alvo)
        area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.SCROLL_MASK |
                        Gdk.EventMask.SMOOTH_SCROLL_MASK)
        caixa.pack_start(area, False, False, 0)
        grade = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        caixa.pack_start(grade, False, False, 0)
        NOMES_BT = {1: "Esquerdo", 2: "Meio (rodinha)", 3: "Direito", 8: "Lateral de trás", 9: "Lateral da frente"}
        est = {"cont": {}, "duplos": {}, "ultimo": {}, "rapido": {}, "rolar": [0, 0]}
        cartoes = {}
        for i, (b, n) in enumerate(((1, "Esquerdo"), (3, "Direito"), (2, "Meio (rodinha)"))):
            cartoes[b] = self._metrica(n, "0", "cliques")
            grade.attach(cartoes[b], i, 0, 1, 1)
        rolar = self._metrica("Rodinha", "0 / 0", "para cima / para baixo")
        grade.attach(rolar, 3, 0, 1, 1)
        laterais = rotulo("", "status")
        caixa.pack_start(laterais, False, False, 0)
        veredito = rotulo("", "linha-sub", wrap=True, chars=90)
        caixa.pack_start(veredito, False, False, 0)
        baixo = Gtk.Box(spacing=8)
        b = Gtk.Button(label="Recomeçar")
        b.connect("clicked", lambda *_: (est.update(cont={}, duplos={}, ultimo={}, rapido={}, rolar=[0, 0]),
                                         atualizar()))
        baixo.pack_start(b, False, False, 0)
        fechar = Gtk.Button(label="Fechar")
        fechar.connect("clicked", lambda *_: j.destroy())
        baixo.pack_end(fechar, False, False, 0)
        caixa.pack_end(baixo, False, False, 0)
        LIMITE_MS = 60      # dois cliques em menos de 60 ms não são de uma pessoa: é o botão quicando

        def valor(metrica, texto, sub):
            filhos = metrica.get_children()
            filhos[1].set_text(texto)
            filhos[-1].set_text(sub)

        def atualizar():
            for bt, cart in cartoes.items():
                n, d = est["cont"].get(bt, 0), est["duplos"].get(bt, 0)
                valor(cart, str(n), f"{d} duplo(s) sem querer" if d else "cliques · nenhum duplo sem querer")
            valor(rolar, f"{est['rolar'][0]} / {est['rolar'][1]}", "para cima / para baixo")
            lat = [f"{NOMES_BT[b]}: {est['cont'][b]}" for b in (8, 9) if est["cont"].get(b)]
            laterais.set_text("Botões laterais: " + ", ".join(lat) if lat else "")
            ruins = [NOMES_BT.get(b, f"botão {b}") for b, d in est["duplos"].items() if d]
            total = sum(est["cont"].values())
            if ruins:
                veredito.set_markup(f'<span foreground="{AMARELO}">⚠ Clique duplo sem querer no botão '
                                    f'{", ".join(ruins).lower()}: o botão está quicando (chattering). Costuma ser '
                                    'o micro-switch gasto; dá para trocar a peça ou acionar a garantia.</span>')
            elif total >= 20:
                veredito.set_text(f"{total} cliques sem nenhum duplo involuntário: os botões estão bons.")
            else:
                veredito.set_text("")

        def clicou(_w, ev):
            if ev.type != Gdk.EventType.BUTTON_PRESS:
                return True             # o GTK manda também o "2BUTTON": conta só cada aperto de verdade
            bt, t = ev.button, ev.time
            est["cont"][bt] = est["cont"].get(bt, 0) + 1
            ant = est["ultimo"].get(bt)
            if ant is not None and 0 <= t - ant < LIMITE_MS:
                est["duplos"][bt] = est["duplos"].get(bt, 0) + 1
            est["ultimo"][bt] = t
            atualizar()
            return True

        def rolou(_w, ev):
            d = ev.direction
            if d == Gdk.ScrollDirection.SMOOTH:
                _ok, _dx, dy = ev.get_scroll_deltas()
                d = Gdk.ScrollDirection.UP if dy < 0 else Gdk.ScrollDirection.DOWN if dy > 0 else None
            if d == Gdk.ScrollDirection.UP:
                est["rolar"][0] += 1
            elif d == Gdk.ScrollDirection.DOWN:
                est["rolar"][1] += 1
            atualizar()
            return True
        area.connect("button-press-event", clicou)
        area.connect("scroll-event", rolou)
        j.add(caixa)
        j.show_all()
        atualizar()

    def _teste_tela(self, *_):
        """Tela cheia com cores puras: pixel morto (fica preto), preso (fica colorido) e vazamento de luz."""
        if not self._confirmar("Teste de tela",
                               "A tela vai ficar inteira de uma cor só. Clique ou aperte qualquer tecla para a "
                               "próxima cor (preto, branco, vermelho, verde, azul e cinza) e Esc para sair. "
                               "Procure pontinhos de outra cor: no branco, um ponto preto é pixel morto; no preto, "
                               "um ponto aceso é pixel preso. No preto, com o quarto escuro, manchas claras nas "
                               "bordas são vazamento de luz. Começar?"):
            return
        cores = [((0, 0, 0), "preto"), ((1, 1, 1), "branco"), ((1, 0, 0), "vermelho"), ((0, 1, 0), "verde"),
                 ((0, 0, 1), "azul"), ((0.5, 0.5, 0.5), "cinza")]
        est = {"i": 0, "dica": True}
        j = Gtk.Window(title="Teste de tela")
        area = Gtk.DrawingArea()

        def desenhar(_w, cr):
            (r, g, b), nome = cores[est["i"]]
            cr.set_source_rgb(r, g, b)
            cr.paint()
            if est["dica"]:
                cr.set_source_rgb(0.5, 0.5, 0.5) if (r, g, b) != (0.5, 0.5, 0.5) else cr.set_source_rgb(1, 1, 1)
                cr.select_font_face("Sans")
                cr.set_font_size(20)
                cr.move_to(30, 50)
                cr.show_text(f"{nome} ({est['i'] + 1} de {len(cores)}) · clique ou tecla: próxima · Esc: sair")
            return False

        def proxima(*_a):
            est["i"] += 1
            est["dica"] = False
            if est["i"] >= len(cores):
                j.destroy()
            else:
                area.queue_draw()
            return True

        def tecla(_w, ev):
            if ev.keyval == Gdk.KEY_Escape:
                j.destroy()
                return True
            return proxima()
        area.connect("draw", desenhar)
        j.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        j.connect("button-press-event", proxima)
        j.connect("key-press-event", tecla)
        j.add(area)
        j.fullscreen()
        j.show_all()
        GLib.timeout_add_seconds(3, lambda: (est.update(dica=False), area.queue_draw(), False)[-1])

    def _teste_som(self, *_):
        """Tom de 1 segundo só na esquerda, só na direita e nos dois: confere se as caixas estão certas."""
        j = self._janela_teste("Teste das caixas de som", 560, 260)
        caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=20)
        caixa.pack_start(rotulo(
            "Toca um tom curto (1 segundo, volume médio) pela saída de som em uso. O da esquerda tem que sair só na "
            "caixa da esquerda, e o da direita só na da direita. Se sair trocado, inverta os fios ou as caixas; se "
            "não sair em uma delas, confira o cabo.", "intro", wrap=True, chars=70), False, False, 0)
        linha = Gtk.Box(spacing=8, homogeneous=True)
        estado = rotulo("", "status")
        for rot, canal in (("Esquerda", "esq"), ("Os dois", "ambos"), ("Direita", "dir")):
            b = Gtk.Button(label=rot)
            b.connect("clicked", lambda _b, c=canal: self._tocar_tom(c, estado))
            linha.pack_start(b, True, True, 0)
        caixa.pack_start(linha, False, False, 0)
        caixa.pack_start(estado, False, False, 0)
        fechar = Gtk.Button(label="Fechar")
        fechar.connect("clicked", lambda *_: j.destroy())
        caixa.pack_end(fechar, False, False, 0)
        j.add(caixa)
        j.show_all()

    def _tocar_tom(self, canal, estado):
        import math
        import struct
        import wave
        arq = os.path.join(CASA, ".cache", f"ccfh-tom-{canal}.wav")
        if not os.path.exists(arq):
            os.makedirs(os.path.dirname(arq), exist_ok=True)
            taxa, seg, freq = 48000, 1.0, 660
            with wave.open(arq, "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(taxa)
                quadros = bytearray()
                for i in range(int(taxa * seg)):
                    env = min(1, i / 2400, (taxa * seg - i) / 2400)          # sem estalo no começo e no fim
                    v = int(9000 * env * math.sin(2 * math.pi * freq * i / taxa))
                    quadros += struct.pack("<hh", v if canal != "dir" else 0, v if canal != "esq" else 0)
                w.writeframes(bytes(quadros))
        tocador = next((t for t in ("paplay", "pw-play", "aplay") if shutil.which(t)), None)
        if not tocador:
            estado.set_text("Não achei um programa para tocar som (paplay, pw-play ou aplay).")
            return
        estado.set_text({"esq": "Tocando na esquerda…", "dir": "Tocando na direita…",
                         "ambos": "Tocando nos dois…"}[canal])
        subprocess.Popen([tocador, arq], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        GLib.timeout_add(1300, lambda: (estado.set_text(""), False)[1])

    # ================================================ DESINSTALAR PROGRAMAS
    AP_TIPOS = {"deb": "", "flatpak": "Flatpak", "snap": "Snap", "manual": "instalado à mão", "web": "app da web"}
    AP_PLANO = os.path.join(LOG_DIR, "plano-desinstalar.json")

    def _pagina_programas(self):
        self.ap_lidos, self.ap_marcados, self.ap_apps, self.ap_plano = False, set(), {}, None
        self.ap_pilha = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        # ---- passo 1: escolher
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        topo = Gtk.Box(spacing=10)
        self.ap_busca = Gtk.SearchEntry(placeholder_text="Procurar programa")
        self.ap_busca.connect("search-changed", lambda *_: self.ap_lista.invalidate_filter())
        topo.pack_start(self.ap_busca, True, True, 0)
        self.ap_spinner = Gtk.Spinner()
        topo.pack_start(self.ap_spinner, False, False, 0)
        raiz.pack_start(topo, False, False, 0)
        self.ap_lista = nova_lista()
        self.ap_lista.set_filter_func(lambda r: self.ap_busca.get_text().strip().casefold() in r.texto_busca)
        raiz.pack_start(pagina_rolavel(self.ap_lista), True, True, 0)
        rodape = Gtk.Box(spacing=10)
        self.ap_resumo = rotulo("", "intro", wrap=True)
        rodape.pack_start(self.ap_resumo, True, True, 0)
        self.ap_analisar = classe(Gtk.Button(label="Analisar"), "botao-principal")
        self.ap_analisar.connect("clicked", self._analisar_programas)
        rodape.pack_end(self.ap_analisar, False, False, 0)
        raiz.pack_end(rodape, False, False, 0)
        self.ap_pilha.add_named(raiz, "escolher")
        # ---- passo 2: revisar
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        self.ap_revisao = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        raiz.pack_start(pagina_rolavel(self.ap_revisao), True, True, 0)
        rodape = Gtk.Box(spacing=10)
        self.ap_total = rotulo("", "intro", wrap=True)
        rodape.pack_start(self.ap_total, True, True, 0)
        b = classe(Gtk.Button(label="Desinstalar tudo"), "destructive-action")
        b.connect("clicked", self._desinstalar_programas)
        rodape.pack_end(b, False, False, 0)
        b = classe(Gtk.Button(label="Voltar"), "botao-secundario")
        b.connect("clicked", lambda *_: self.ap_pilha.set_visible_child_name("escolher"))
        rodape.pack_end(b, False, False, 0)
        raiz.pack_end(rodape, False, False, 0)
        self.ap_pilha.add_named(raiz, "revisar")
        self._resumir_programas()
        return self.ap_pilha

    def _ler_programas(self):
        self.ap_lidos = True
        self.ap_pilha.set_visible_child_name("escolher")
        self.ap_spinner.start()

        def trabalho():
            try:
                import desinstalador
                apps, erro = desinstalador.listar(), ""
            except Exception as e:                       # noqa: BLE001 (mostra na tela em vez de sumir)
                apps, erro = [], str(e)
            GLib.idle_add(self._mostrar_programas, apps, erro)
        threading.Thread(target=trabalho, daemon=True).start()

    @staticmethod
    def _icone_app(nome):
        img = Gtk.Image()
        try:
            if nome.startswith("/"):
                from gi.repository import GdkPixbuf
                img.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_size(nome, 32, 32))
            else:
                tema = Gtk.IconTheme.get_default()
                img.set_from_icon_name(nome if tema.has_icon(nome) else "application-x-executable", Gtk.IconSize.DND)
        except GLib.Error:
            img.set_from_icon_name("application-x-executable", Gtk.IconSize.DND)
        img.set_pixel_size(32)
        return img

    def _mostrar_programas(self, apps, erro):
        self.ap_spinner.stop()
        for row in self.ap_lista.get_children():
            self.ap_lista.remove(row)
        self.ap_apps = {a["id"]: a for a in apps}
        self.ap_marcados &= set(self.ap_apps)
        if not apps:
            row = linha_lista(None, "Não consegui ler os programas", erro)[0]
            row.texto_busca = ""
            self.ap_lista.add(row)
        for a in apps:
            marca = Gtk.CheckButton(active=a["id"] in self.ap_marcados)
            marca.connect("toggled", self._marcou_programa, a["id"])
            row, _d = linha_lista(None, a["nome"], a["desc"], rotulo(humano(a["tam"]) if a["tam"] else "", "linha-sub"),
                                  (self.AP_TIPOS[a["tipo"]],))
            caixa = row.get_child()
            for w in (self._icone_app(a["icone"]), marca):
                caixa.pack_start(w, False, False, 0)
                caixa.reorder_child(w, 0)
            row.texto_busca = f"{a['nome']} {a['desc']} {a['id']}".casefold()
            self.ap_lista.add(row)
        self.ap_lista.show_all()
        self._resumir_programas()
        return False

    def _marcou_programa(self, marca, iid):
        (self.ap_marcados.add if marca.get_active() else self.ap_marcados.discard)(iid)
        self._resumir_programas()

    def _resumir_programas(self):
        n = len(self.ap_marcados)
        nomes = ", ".join(sorted(self.ap_apps[i]["nome"] for i in self.ap_marcados))
        self.ap_resumo.set_text(f"{n} selecionado{'s' if n > 1 else ''}: {nomes}" if n else
                                "Marque um ou mais programas. Nada é apagado antes de você revisar.")
        self.ap_analisar.set_sensitive(bool(n))

    def _analisar_programas(self, *_):
        ids = sorted(self.ap_marcados)
        self.ap_analisar.set_sensitive(False)
        self.ap_spinner.start()
        self.ap_resumo.set_text("Procurando dependências, configurações, cache e registros…")

        def trabalho():
            try:
                import desinstalador
                plano = desinstalador.analisar(ids)
            except Exception as e:                       # noqa: BLE001
                plano = {"erro": f"A análise falhou: {e}"}
            GLib.idle_add(self._revisar_programas, plano)
        threading.Thread(target=trabalho, daemon=True).start()

    def _avisar(self, titulo, texto):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.WARNING,
                              buttons=Gtk.ButtonsType.OK, text=titulo)
        d.format_secondary_text(texto)
        d.run()
        d.destroy()

    def _revisar_programas(self, p):
        self.ap_spinner.stop()
        self._resumir_programas()
        if p.get("erro"):
            self._avisar("Não dá para remover assim", p["erro"])
            return False
        self.ap_plano = p
        for w in self.ap_revisao.get_children():
            self.ap_revisao.remove(w)
        nomes = {a["id"]: a["nome"] for a in p["apps"]}

        def grupo(titulo, intro, itens):
            """itens: [(título, detalhe, tamanho, marcado ou None)] -> caixinhas criadas"""
            if not itens:
                return []
            self.ap_revisao.pack_start(rotulo(titulo, "secao"), False, False, 0)
            if intro:
                self.ap_revisao.pack_start(rotulo(intro, "intro", wrap=True), False, False, 0)
            lista, marcas = nova_lista(), []
            for t, det, tam, marcado in itens:
                row, _d = linha_lista(None, t, det, rotulo(humano(tam) if tam else "", "linha-sub"))
                m = None
                if marcado is not None:
                    m = Gtk.CheckButton(active=marcado)
                    m.connect("toggled", lambda *_: self._somar_programas())
                    row.get_child().pack_start(m, False, False, 0)
                    row.get_child().reorder_child(m, 0)
                marcas.append(m)
                lista.add(row)
            self.ap_revisao.pack_start(lista, False, False, 0)
            return marcas

        curto = lambda c: c.replace(CASA, "~", 1)  # noqa: E731
        avisos = list(p["avisos"])
        if p["abertos"]:
            avisos.insert(0, "Estão abertos e serão fechados: " + ", ".join(p["abertos"]) + ". Salve o que precisar.")
        if p["entram"]:
            avisos.append("O apt vai instalar no lugar: " + ", ".join(p["entram"]))
        grupo("Atenção", None, [(a, "", 0, None) for a in avisos])
        grupo("Programas", None, [(a["nome"], a["id"].split(":", 1)[1], a["tam"], None) for a in p["apps"]])
        grupo("Saem junto, porque não funcionam sem eles", "Se você usa algum destes, volte e desmarque o programa.",
              [(f["nome"], f["desc"], f["tam"], None) for f in p["forcados"]])
        self.ap_m_deps = grupo("Dependências que ninguém mais usa", None,
                               [(d["nome"], d["desc"], d["tam"], True) for d in p["deps"]])
        self.ap_m_manuais = grupo(
            "Dependências em dúvida", "Nenhum outro pacote usa, mas constam como instaladas de propósito. "
            "O Mint marca assim quase tudo que vem com ele. Na dúvida, deixe.",
            [(d["nome"], d["desc"], d["tam"], False) for d in p["deps_manuais"]])
        certos = [r for r in p["restos"] if r["certo"]]
        duvida = [r for r in p["restos"] if not r["certo"]]
        varios = len(nomes) > 1
        def det(r):
            return r["motivo"] + (f" · {nomes.get(r['app'], r['app'].split(':', 1)[-1])}" if varios else "")
        self.ap_m_certos = grupo("Configurações, dados e cache", "Inclui senhas, favoritos e histórico guardados pelo "
                                 "programa. Desmarque o que quiser manter.",
                                 [(curto(r["caminho"]), det(r), r["tam"], True) for r in certos])
        self.ap_m_duvida = grupo("Talvez sejam deste programa", "O nome é parecido. Marque só o que você reconhecer.",
                                 [(curto(r["caminho"]), det(r), r["tam"], False) for r in duvida])
        self.ap_certos, self.ap_duvida = certos, duvida
        self.ap_m_regs = grupo("Registros", None, [(r["texto"], "", 0, True) for r in p["registros"]])
        # uma dependência só pode sair junto com as outras que precisam dela
        for lista, marcas in ((p["deps"], self.ap_m_deps), (p["deps_manuais"], self.ap_m_manuais)):
            por_nome = {d["nome"]: m for d, m in zip(lista, marcas)}
            for d, m in zip(lista, marcas):
                for u in d["usado_por"]:
                    dono = por_nome[u]
                    m.connect("toggled", lambda b, o=dono: b.get_active() and o.set_active(True))
                    dono.connect("toggled", lambda b, o=m: b.get_active() or o.set_active(False))
        self.ap_revisao.pack_start(rotulo("Segurança", "secao"), False, False, 0)
        self.ap_lixeira = Gtk.CheckButton(label="Mandar os arquivos da sua pasta para a lixeira em vez de apagar")
        self.ap_ponto = Gtk.CheckButton(label="Criar um ponto de restauração antes (Timeshift; não inclui a sua pasta)")
        self.ap_revisao.pack_start(self.ap_lixeira, False, False, 0)
        if shutil.which("timeshift"):
            self.ap_revisao.pack_start(self.ap_ponto, False, False, 0)
        self.ap_revisao.pack_start(rotulo(
            "Documentos, Imagens e outras pastas pessoais nunca são tocadas. O registro de instalações do próprio "
            "Linux (/var/log/apt e /var/log/dpkg.log) também fica: é compartilhado por todo o sistema.", "intro",
            wrap=True),
            False, False, 0)
        self.ap_revisao.show_all()
        self._somar_programas()
        self.ap_pilha.set_visible_child_name("revisar")
        return False

    def _plano_escolhido(self):
        """O plano só com o que está marcado na revisão."""
        def so(itens, marcas):
            return [i for i, m in zip(itens, marcas) if m.get_active()]
        p = dict(self.ap_plano)
        p["deps"] = so(p["deps"], self.ap_m_deps)
        p["deps_manuais"] = so(p["deps_manuais"], self.ap_m_manuais)
        p["restos"] = so(self.ap_certos, self.ap_m_certos) + so(self.ap_duvida, self.ap_m_duvida)
        p["registros"] = so(p["registros"], self.ap_m_regs)
        p["lixeira"], p["timeshift"] = self.ap_lixeira.get_active(), self.ap_ponto.get_active()
        return p

    def _somar_programas(self):
        if not self.ap_plano:
            return
        p = self._plano_escolhido()
        tam = sum(i["tam"] for i in p["apps"] + p["forcados"] + p["deps"] + p["deps_manuais"] + p["restos"])
        partes = [f"{len(p['apps'])} programa(s)"]
        if p["deps"] or p["deps_manuais"]:
            partes.append(f"{len(p['deps']) + len(p['deps_manuais'])} dependência(s)")
        if p["restos"]:
            partes.append(f"{len(p['restos'])} pasta(s) e arquivo(s)")
        self.ap_total.set_text(", ".join(partes) + f": cerca de {humano(tam)}")

    def _desinstalar_programas(self, *_):
        p = self._plano_escolhido()
        nomes = ", ".join(a["nome"] for a in p["apps"])
        junto = [f["nome"] for f in p["forcados"]]
        texto = f"{self.ap_total.get_text()}."
        if junto:
            texto += "\nSaem junto: " + ", ".join(junto) + "."
        texto += "\n\nOs arquivos da sua pasta vão para a lixeira." if p["lixeira"] else \
            "\n\nNão dá para desfazer: configurações, senhas e dados guardados por eles são apagados de vez."
        if not self._confirmar(f"Desinstalar {nomes}?", texto):
            return
        import desinstalador
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(os.open(self.AP_PLANO, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(p, f)
        if not SIMULAR:
            self.ap_marcados.clear()
        self.iniciar(desinstalador.Executor(p).etapas(), modo="apps", extra=self.AP_PLANO)

    def _apagar_plano(self):
        try:
            os.remove(self.AP_PLANO)
        except OSError:
            pass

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
        if extras_gui:
            b3 = classe(Gtk.Button(label="Arquivos duplicados"), "botao-secundario")
            b3.connect("clicked", self._janela_duplicados)
            topo.pack_end(b3, False, False, 0)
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
    def _secao_aparencia(self, conteudo):
        conteudo.pack_start(rotulo("Aparência", "secao"), False, False, 0)
        lista = nova_lista()
        cores = Gtk.Box(spacing=8)
        self.ap_cores = {}
        atual = tema.destaque()
        for hexa, nome in tema.OPCOES:
            b = Gtk.Button()
            b.set_tooltip_text(nome)
            classe(b, "cor-paleta")
            prov = Gtk.CssProvider()
            prov.load_from_data(f".cor-paleta {{ background-image: none; background-color: {hexa}; }}".encode())
            b.get_style_context().add_provider(prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
            b.connect("clicked", lambda _b, c=hexa: self._trocar_destaque(c))
            cores.pack_start(b, False, False, 0)
            self.ap_cores[hexa] = b
        outra = Gtk.ColorButton()
        outra.set_tooltip_text("Outra cor")
        rgba = Gdk.RGBA()
        rgba.parse(atual)
        outra.set_rgba(rgba)
        outra.connect("color-set", lambda w: self._trocar_destaque("#" + "".join(
            f"{round(x * 255):02x}" for x in (w.get_rgba().red, w.get_rgba().green, w.get_rgba().blue))))
        cores.pack_start(outra, False, False, 0)
        self.ap_outra = outra
        row, self.ap_desc = linha_lista("preferences-desktop-theme-symbolic", "Cor de destaque",
                                        "Botões, interruptores, barras, curvas e o ícone do app. Muda na hora.", cores)
        lista.add(row)
        conteudo.pack_start(lista, False, False, 0)
        self._marcar_destaque(atual)

    def _marcar_destaque(self, cor):
        for hexa, b in self.ap_cores.items():
            (b.get_style_context().add_class if hexa == cor else b.get_style_context().remove_class)("cor-escolhida")
        nome = dict(tema.OPCOES).get(cor, cor)
        self.ap_desc.set_text(f"{nome}. Botões, interruptores, barras, curvas e o ícone do app usam ela; o monitor de "
                              "jogo e a bandeja também.")

    def _trocar_destaque(self, cor):
        tema.gravar(cor)
        aplicar_tema(cor)
        self._marcar_destaque(cor)
        rgba = Gdk.RGBA()
        rgba.parse(cor)
        self.ap_outra.set_rgba(rgba)
        self.queue_draw()
        # a bandeja desenha o ícone com a cor: reabre ela, se estiver aberta
        if not SIMULAR and sh("pgrep", "-f", "app/bandeja.py").strip():
            subprocess.run(["pkill", "-f", "app/bandeja.py"])
            subprocess.Popen([sys.executable, os.path.join(AQUI, "bandeja.py")], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _pagina_sistema(self):
        """Configurações do próprio Control Center (o que é do sistema fica nas páginas dele)."""
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        self._secao_atualizacao(conteudo)
        self._secao_aparencia(conteudo)
        if extras_gui:
            self._secao_arquivo(conteudo)
        self._secao_ajustes(conteudo, "Controle rápido", ["bandeja", "headset", "atalhojogo"])
        if hasattr(self, "_secao_servicos_fundo"):
            self._secao_servicos_fundo(conteudo)
        self._secao_ajustes(conteudo, "Conferência automática", ["guardiao"])

        conteudo.pack_start(rotulo("Histórico de otimizações", "secao"), False, False, 0)
        self.hist_lista = nova_lista()
        conteudo.pack_start(self.hist_lista, False, False, 0)

        self._secao_ferramentas_sistema(conteudo)

        conteudo.pack_start(rotulo("Desinstalar", "secao"), False, False, 0)
        desin = nova_lista()
        b_desin = classe(Gtk.Button(label="Desinstalar"), "destructive-action")
        b_desin.connect("clicked", self._desinstalar)
        row, _d = linha_lista("user-trash-symbolic", "Remover o Control Center",
                              "Tira o programa do computador. Você escolhe se as otimizações ficam ou são desfeitas.",
                              b_desin)
        desin.add(row)
        conteudo.pack_start(desin, False, False, 0)
        return pagina_rolavel(conteudo)

    def _secao_ferramentas_sistema(self, conteudo):
        conteudo.pack_start(rotulo("Ferramentas do sistema", "secao"), False, False, 0)
        conteudo.pack_start(rotulo("Atalhos para os programas do Mint que cuidam do que o Control Center não mexe.",
                                   "intro", wrap=True), False, False, 0)
        lista = nova_lista()
        b = classe(Gtk.Button(label="Instalar"), "flat")
        b.connect("clicked", lambda *_: self.iniciar(["apps"]))
        row, d = linha_lista("utilities-system-monitor-symbolic", "Ferramentas extras",
                             descricao("apps", self.perfil, self.sis), b)
        self._status_label("apps", d)
        lista.add(row)
        conteudo.pack_start(lista, False, False, 0)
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

    # ---------------------------------------------------------------- limpeza profunda
    # o que o script faz além das pastas do limpeza_profunda.py (sem tamanho fácil de medir antes)
    PROFUNDA_EXTRAS = [
        ("apt", "Pacotes do APT", "Downloads de pacotes, programas órfãos e configurações que sobraram."),
        ("journal", "Logs do sistema (journal)", "Fica só o dos últimos 3 dias."),
        ("kernels", "Kernels antigos", "Fica o atual e o anterior, como reserva."),
        ("flatpak", "Runtimes Flatpak sem uso", "Os que nenhum app usa mais."),
        ("temp", "Temporários do sistema", "Arquivos de /var/tmp com mais de 7 dias."),
        ("compactar", "Compactar os bancos dos navegadores", "Histórico e favoritos ficam menores e mais rápidos."),
    ]

    def _secao_limpeza_profunda(self, conteudo):
        conteudo.pack_start(rotulo("Limpeza profunda", "secao"), False, False, 0)
        card = classe(Gtk.Box(spacing=14), "cartao")
        card.pack_start(classe(Gtk.Image.new_from_icon_name("edit-clear-all-symbolic", Gtk.IconSize.DIALOG),
                               "icone-redondo"), False, False, 0)
        tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tx.pack_start(rotulo("Todo o lixo, de qualquer idade", "linha-titulo"), False, False, 0)
        tx.pack_start(rotulo(
            "Cache de todos os programas e navegadores, miniaturas, caches de programação, restos da Steam, "
            "relatórios de travamento, logs antigos, lixeiras, pacotes e kernels velhos. Ficam os shaders dos "
            "jogos (senão eles voltam a travar), fontes, senhas, histórico, cookies e os seus arquivos. Programa "
            "aberto é pulado.", "linha-sub", wrap=True, chars=70), False, False, 0)
        card.pack_start(tx, True, True, 0)
        self.prof_b = classe(Gtk.Button(label="Ver o que sai"), "suggested-action")
        self.prof_b.set_valign(Gtk.Align.CENTER)
        self.prof_b.connect("clicked", self._profunda_medir)
        card.pack_end(self.prof_b, False, False, 0)
        conteudo.pack_start(card, False, False, 0)

    def _profunda_medir(self, *_):
        self.prof_b.set_sensitive(False)
        self.prof_b.set_label("Medindo…")

        def medir():
            import limpeza_profunda as lp
            cats = lp.medir(False)
            r = subprocess.run(["sudo", "-n", sys.executable, "-I", lp.__file__, "--medir", "--sistema"],
                               capture_output=True, text=True, timeout=120)
            try:
                cats += json.loads(r.stdout)
            except ValueError:
                cats += lp.medir(True)       # sem senha guardada: mede o que dá para ver sem administrador
            apt = sum(os.path.getsize(f) for f in glob.glob("/var/cache/apt/archives/*.deb"))
            jor = re.search(r"take up ([\d.]+)([KMGT])", sh("journalctl", "--disk-usage"))
            extras = {"apt": apt}
            if jor:
                extras["journal"] = int(float(jor.group(1)) * {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30,
                                                              "T": 1 << 40}[jor.group(2)])
            GLib.idle_add(self._profunda_dialogo, cats, extras)
        threading.Thread(target=medir, daemon=True).start()

    def _profunda_dialogo(self, cats, extras):
        import limpeza_profunda as lp
        self.prof_b.set_sensitive(True)
        self.prof_b.set_label("Ver o que sai")
        d = Gtk.Dialog(title="Limpeza profunda", transient_for=self, modal=True)
        d.set_default_size(620, 560)
        area = d.get_content_area()
        area.set_spacing(10)
        area.set_border_width(16)
        total_lbl = rotulo("", "linha-titulo-grande")
        area.pack_start(total_lbl, False, False, 0)
        area.pack_start(rotulo("Desmarque o que quiser manter. A lixeira e os relatórios de travamento não dá "
                               "para recuperar depois.", "intro", wrap=True), False, False, 0)
        lista = nova_lista()
        checks = {}

        def linha(chave, nome, expl, tam, pulados=()):
            ck = Gtk.CheckButton(active=True)
            sub = expl + (f" Em uso agora, fica para depois: {', '.join(pulados)}." if pulados else "")
            row, _d = linha_lista(None, nome, sub, ck, (lp.fmt(tam),) if tam else ())
            if tam == 0 and chave in lp.NOMES:
                ck.set_active(False)
                row.set_sensitive(False)
            lista.add(row)
            checks[chave] = (ck, tam or 0)
            ck.connect("toggled", lambda *_: atualizar())

        for c in sorted(cats, key=lambda c: -c["bytes"]):
            if c["bytes"] or c["pulados"]:          # o que está vazio nem aparece
                linha(c["chave"], c["nome"], c["explica"], c["bytes"], c["pulados"])
        for chave, nome, expl in self.PROFUNDA_EXTRAS:
            if chave == "journal" and extras.get("journal"):
                # o vacuum só tira o que passa de 3 dias: o total de hoje não entra na conta
                expl = f"Hoje ocupa {lp.fmt(extras['journal'])}. {expl}"
                linha(chave, nome, expl, 0)
            else:
                linha(chave, nome, expl, extras.get(chave, 0))
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        rol.add(lista)
        area.pack_start(rol, True, True, 0)
        d.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        b_ok = d.add_button("Limpar", Gtk.ResponseType.OK)
        b_ok.get_style_context().add_class("destructive-action")

        def atualizar():
            soma = sum(t for ck, t in checks.values() if ck.get_active())
            total_lbl.set_text(f"Libera cerca de {lp.fmt(soma)}" if soma else "Nada marcado com tamanho conhecido")
            b_ok.set_label(f"Limpar {lp.fmt(soma)}" if soma else "Limpar")
            b_ok.set_sensitive(any(ck.get_active() for ck, _t in checks.values()))
        atualizar()
        d.show_all()
        resp = d.run()
        escolha = [k for k, (ck, _t) in checks.items() if ck.get_active()]
        d.destroy()
        if resp == Gtk.ResponseType.OK and escolha:
            self.iniciar(["profunda=" + ",".join(escolha)])

    def _secao_limpeza_auto(self, conteudo):
        conteudo.pack_start(rotulo("Limpeza automática", "secao"), False, False, 0)
        auto = nova_lista()
        self.auto_sw = Gtk.Switch(active=os.path.exists(os.path.join(TIMER_DIR, TIMER)))
        row, self.auto_desc = linha_lista("alarm-symbolic", "Limpeza automática toda semana",
                                          "", self.auto_sw)
        auto.add(row)
        self.auto_sw.connect("notify::active", self._alternar_auto)
        conteudo.pack_start(auto, False, False, 0)
        self._descrever_auto()

    def _secao_boot_lento(self, conteudo):
        topo = Gtk.Box(spacing=12)
        topo.pack_start(rotulo("O que mais atrasa o seu boot", "secao"), False, False, 0)
        self.sis_boot_total = rotulo("…", "cartao-valor")
        topo.pack_end(self.sis_boot_total, False, False, 0)
        topo.pack_end(rotulo("Último boot:", "intro"), False, False, 0)
        conteudo.pack_start(topo, False, False, 0)
        self.sis_boot_lista = nova_lista()
        conteudo.pack_start(self.sis_boot_lista, False, False, 0)

    def _secao_chaveiro(self, conteudo):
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

    def _secao_video_aparencia(self, conteudo):
        lista = self._secao_ajustes(conteudo, "Vídeo e efeitos da tela", ["videogpu", "animacoes", "compositor"],
                                    "A placa de vídeo tem um circuito só para vídeo: decodificar por ele gasta uma "
                                    "fração do processador. Ela não acelera o resto do computador.")
        if lista is not None:
            b = classe(Gtk.Button(label="Abrir a extensão"), "flat")
            b.connect("clicked", lambda *_: abrir(
                "https://chromewebstore.google.com/detail/enhanced-h264ify/omkfmpieigblcllmkgbflkikinpkodlk"))
            lista.add(linha_lista("dialog-information-symbolic", "Vídeos em AV1 no YouTube",
                                  "GPUs Intel anteriores a 2020 não decodificam AV1, e o YouTube manda muito vídeo "
                                  "nesse formato: aí o processador faz tudo. A extensão “enhanced-h264ify” pede "
                                  "o vídeo em VP9/H.264, que a GPU decodifica.", b)[0])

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
                f.write("[Unit]\nDescription=Control Center - limpeza semanal do cache velho\n\n"
                        f"[Service]\nType=oneshot\nNice=10\nIOSchedulingClass=idle\n"
                        f'ExecStart="{script}" --executar "cache navegadores" --automatico\n')
            with open(os.path.join(TIMER_DIR, TIMER), "w") as f:
                f.write("[Unit]\nDescription=Control Center - limpeza semanal\n\n"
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
    # ================================================ JOGOS
    def _pagina_jogos(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        if inicio_gui:
            self._secao_xray(conteudo)
        conteudo.pack_start(rotulo("Seu hardware", "secao"), False, False, 0)
        self.jg_hw = nova_lista()
        conteudo.pack_start(self.jg_hw, False, False, 0)
        self.jg_avisos = nova_lista()
        self.jg_avisos.set_no_show_all(True)
        conteudo.pack_start(self.jg_avisos, False, False, 0)
        self._secao_ajustes(conteudo, "Ajustes para jogos", ["gamemode", "shadercache", "ntsync", "jogosgpu", "mangohud"],
                            "Nenhum ajuste de sistema multiplica o FPS: o que dá para ganhar é frametime estável "
                            "(menos travadinhas) e ter certeza de que o jogo roda na placa certa. Cada opção abaixo "
                            "já vem ajustada para as placas deste PC.")
        lista = nova_lista()
        caixa = Gtk.Box(spacing=6)
        opcao = "gamemoderun %command%"
        b = classe(Gtk.Button(label="Copiar"), "botao-secundario")
        b.connect("clicked", lambda *_: self._copiar_texto(opcao, b))
        caixa.pack_start(b, False, False, 0)
        lista.add(linha_lista("dialog-information-symbolic", "Ligar o GameMode num jogo da Steam",
                              "Clique com o botão direito no jogo > Propriedades > Opções de inicialização e cole: "
                              f"{opcao}. Se já houver algo lá, ponha gamemoderun antes do %command% e mantenha o resto. Para ver o "
                              "MangoHud por cima do jogo, mangohud vem antes de gamemoderun. No Lutris e no Heroic, as duas "
                              "opções ficam nas configurações do jogo.", caixa)[0])
        if shutil.which("mangohud"):
            estilos = Gtk.Box(spacing=6)
            for rot, modo in (("Só o FPS", "minimo"), ("Completo", "completo")):
                bm = classe(Gtk.Button(label=rot), "botao-secundario")
                bm.connect("clicked", lambda _b, m=modo: self.iniciar([f"mangohud={m}"]))
                estilos.pack_start(bm, False, False, 0)
            lista.add(linha_lista("utilities-system-monitor-symbolic", "Estilo do MangoHud",
                                  "Só o FPS (discreto, no canto) ou completo (FPS, frametime, processador, placa "
                                  "de vídeo e memória).", estilos)[0])
        conteudo.pack_start(lista, False, False, 0)
        conteudo.pack_start(rotulo(
            "Também ajudam nos jogos, em outras páginas: Memória sem travadinhas e Proteger o que você está usando "
            "(Memória), Resposta com o processador cheio (Processador e energia) e NVMe sem economia de energia "
            "(Disco). O cache de shaders nunca é apagado pela Limpeza.", "intro", wrap=True), False, False, 0)
        threading.Thread(target=self._ler_hardware_jogos, daemon=True).start()
        return pagina_rolavel(conteudo)

    def _secao_xray(self, conteudo):
        """O XRay e o modo jogo, em destaque no topo da página."""
        card = classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12), "cartao", "destaque")
        topo = Gtk.Box(spacing=14)
        topo.pack_start(classe(Gtk.Image.new_from_icon_name("applications-games-symbolic", Gtk.IconSize.DIALOG),
                               "icone-redondo"), False, False, 0)
        tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tx.pack_start(rotulo("XRay", "linha-titulo-grande"), False, False, 0)
        tx.pack_start(rotulo("A tela do modo de jogo, em tela cheia no segundo monitor: FPS, uso, temperaturas e ventoinhas "
                             "ao vivo, e o navegador numa telinha. Enquanto está aberto, ele grava a sessão; quando o jogo "
                             "fecha, mostra o resumo e o que dá para melhorar.", "linha-sub", wrap=True, chars=70),
                      False, False, 0)
        topo.pack_start(tx, True, True, 0)
        for nome, args, estilo in (("Abrir o XRay", (), "botao-principal"), ("Relatórios", ("--relatorio",), "botao-secundario")):
            b = classe(Gtk.Button(label=nome, valign=Gtk.Align.CENTER), estilo)
            b.connect("clicked", lambda _b, a=args: self._abrir_xray(*a))
            topo.pack_start(b, False, False, 0)
        card.pack_start(topo, False, False, 0)
        conteudo.pack_start(card, False, False, 0)
        lista = nova_lista()
        b_modo = classe(Gtk.Button(), "botao-secundario")

        def mostrar():
            b_modo.set_label("Desligar" if _ct.modo_jogo_ativo() else "Ligar")
        import controle as _ct
        mostrar()
        b_modo.connect("clicked", lambda b: self._alternar_modo_jogo(b, mostrar))
        botoes = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        b_pers = classe(Gtk.Button(label="Personalizar"), "botao-secundario")
        botoes.pack_start(b_pers, False, False, 0)
        botoes.pack_start(b_modo, False, False, 0)
        row, d_modo = linha_lista("power-profile-performance-symbolic", "Modo jogo", "", botoes)

        def descrever(msg=""):
            mostrar()
            d_modo.set_text(f"{_ct.modo_jogo_resumo()}. Ao desligar, tudo volta como estava." + (f" {msg}" if msg else ""))
        descrever()

        def abrir_escolha(*_):
            import modo_jogo_gui
            modo_jogo_gui.personalizar(self, descrever, SIMULAR)
        b_pers.connect("clicked", abrir_escolha)
        lista.add(row)
        sw_painel = Gtk.Switch(active=ler_config().get("painel_auto", False), valign=Gtk.Align.CENTER)
        sw_painel.connect("notify::active", lambda sw, _p: gravar_config(painel_auto=sw.get_active()))
        lista.add(linha_lista("applications-games-symbolic", "Abrir o XRay sozinho",
                              "Quando um jogo abre (Steam, Proton ou Wine), o XRay aparece no segundo monitor sem tirar o "
                              "foco do jogo. Precisa do ícone na bandeja ligado: é ele que percebe o jogo.", sw_painel)[0])
        sw_rel = Gtk.Switch(active=_ct.relatorio_auto(), valign=Gtk.Align.CENTER)
        sw_rel.connect("notify::active", lambda sw, _p: gravar_config(relatorio_auto=sw.get_active()))
        lista.add(linha_lista("x-office-document-symbolic", "Relatório quando o jogo fechar",
                              "O XRay aparece sozinho com o relatório quando você fecha o jogo ou desliga o modo jogo, mesmo "
                              "que estivesse fechado: ele grava escondido. Começa a gravar quando você liga o modo jogo ou "
                              "abre o XRay; com o ícone na bandeja ligado, começa em qualquer jogo. Sessões com menos de 1 "
                              "minuto não têm relatório.", sw_rel)[0])
        lista.insert(self._linha_ajuste("priojogo"), 1)
        lista.add(self._linha_ajuste("atalhoxray")) if self.sis["xfce"] else None
        conteudo.pack_start(lista, False, False, 0)

    def _copiar_texto(self, texto, botao):
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(texto, -1)
        botao.set_label("Copiado")
        GLib.timeout_add_seconds(2, lambda: (botao.set_label("Copiar"), False)[1])

    def _ler_hardware_jogos(self):
        """Em segundo plano: nomes das placas (lspci) e quem desenha a tela agora (glxinfo)."""
        nomes = {}
        for p in self.sis.get("placas", []):
            linha = sh("lspci", "-s", p["pci"]).strip()
            nome = linha.split(": ", 1)[1] if ": " in linha else p["fab"]
            nome = re.sub(r"\s*\(rev \w+\)$", "", nome)
            m = re.search(r"\[([^\]]+)\][^\[]*$", nome)       # "NVIDIA Corporation GB206 [GeForce RTX 5060]"
            nomes[p["card"]] = m.group(1) if m else nome
        render = re.search(r"OpenGL renderer string: (.+)", sh("glxinfo", "-B"))
        nv = ""
        if shutil.which("nvidia-smi"):
            nv = sh("nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader").strip()
        for p in self.sis.get("placas", []):    # lspci antigo não conhece placas novas ("Device 2d05")
            if p["fab"] == "NVIDIA" and nv and ("Device" in nomes[p["card"]] or "[" not in nomes[p["card"]]):
                nomes[p["card"]] = nv.split(", ")[0]
        GLib.idle_add(self._mostrar_hardware_jogos, nomes, render.group(1).strip() if render else "", nv)

    def _mostrar_hardware_jogos(self, nomes, render, nv):
        sis = self.sis
        for lista in (self.jg_hw, self.jg_avisos):
            for row in lista.get_children():
                lista.remove(row)
        cpu = cpu_estado()
        self.jg_hw.add(linha_lista("utilities-system-monitor-symbolic",
                                   f"{cpu['modelo'] or 'Processador'} · {cpu['nucleos']} núcleos, "
                                   f"{cpu.get('threads', cpu['nucleos'])} threads",
                                   f"{gb(sis['mem_total'])} GB de RAM · disco do sistema: {sis.get('tipo_disco', '?')}"
                                   + (" · notebook" if sis["bateria"] else " · PC de mesa"))[0])
        placas = sis.get("placas", [])
        jogo = sis.get("jg_placa")
        for p in placas:
            papel = []
            if jogo and p["card"] == jogo["card"]:
                papel.append("placa dos jogos")
            if p["principal"] and len(placas) > 1:
                papel.append("desenha a área de trabalho")
            mon = ", ".join(p["monitores"]) if p["monitores"] else "nenhum"
            drv = p["drv"] + (f" {nv.split(', ')[-1]}" if p["fab"] == "NVIDIA" and nv else "")
            self.jg_hw.add(linha_lista("video-display-symbolic", nomes.get(p["card"], p["fab"]),
                                       f"{p['card']} · driver {drv} · monitores ligados nela: {mon}",
                                       tags=tuple(papel))[0])
        if render:
            self.jg_hw.add(linha_lista("preferences-desktop-display-symbolic", "Quem desenha a tela agora", render)[0])
        avisos = []
        integradas = [p for p in placas if jogo and p["card"] != jogo["card"]]
        mon_integrada = [m for p in integradas for m in p["monitores"]]
        if "llvmpipe" in render.lower():
            avisos.append(("dialog-warning-symbolic", "A tela está sendo desenhada pelo processador",
                           "Sem driver de vídeo funcionando (llvmpipe): os jogos ficam muito lentos. Abra o "
                           "Gerenciador de drivers do Mint e instale o recomendado."))
        if jogo and jogo["fab"] == "NVIDIA" and jogo["drv"] != "nvidia":
            avisos.append(("dialog-warning-symbolic", "A NVIDIA está com o driver aberto (nouveau)",
                           "Para jogar, o driver proprietário é várias vezes mais rápido. Instale pelo Gerenciador "
                           "de drivers do Mint."))
        if jogo and mon_integrada and not sis["bateria"]:
            if jogo["monitores"]:
                avisos.append(("dialog-information-symbolic",
                               f"Jogue no monitor ligado na placa de vídeo ({', '.join(jogo['monitores'])})",
                               f"O monitor da placa-mãe ({', '.join(mon_integrada)}) também é desenhado pela "
                               f"{jogo['fab']}, mas cada quadro é copiado para a placa integrada antes de aparecer: "
                               "um pouco mais de atraso e de frametime irregular nele."))
            else:
                avisos.append(("dialog-warning-symbolic", "O monitor está ligado na placa-mãe",
                               f"Ligue o cabo no conector da placa de vídeo ({jogo['fab']}): pela placa-mãe a "
                               "imagem passa pela integrada e o jogo perde desempenho."))
        if sis.get("tipo_disco") == "HD":
            avisos.append(("drive-harddisk-symbolic", "Sistema num HD",
                           "Jogos instalados num HD travam ao carregar texturas e áreas novas. Se tiver um SSD, "
                           "instale os jogos nele (a Steam deixa mover em Armazenamento)."))
        if sis["mem_total"] < 7 * 2**20:
            avisos.append(("media-flash-symbolic", "Pouca RAM para jogos atuais",
                           "Feche o navegador antes de jogar: cada aba aberta tira memória do jogo."))
        if not sis.get("jg_lancadores"):
            avisos.append(("applications-games-symbolic", "Nenhum lançador de jogos encontrado",
                           "Steam, Lutris e Heroic não estão instalados. Os ajustes valem para eles e para "
                           "qualquer jogo aberto com “gamemoderun”."))
        for icone, titulo, texto in avisos:
            self.jg_avisos.add(linha_lista(icone, titulo, texto)[0])
        self.jg_hw.show_all()
        self.jg_avisos.set_no_show_all(not avisos)
        if avisos:
            self.jg_avisos.show_all()
        else:
            self.jg_avisos.hide()
        return False

    def _pagina_navegador(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        conteudo.pack_start(rotulo("Seus navegadores", "secao"), False, False, 0)
        self.nav_lista = nova_lista()
        conteudo.pack_start(self.nav_lista, False, False, 0)

        conteudo.pack_start(rotulo("Ajustes", "secao"), False, False, 0)
        ajustes = nova_lista()
        self.nav_psd = Gtk.Switch()
        row, self.nav_psd_desc = linha_lista("media-flash-symbolic", "Perfil dos navegadores na RAM", "", self.nav_psd,
                                             ("maior ganho no HD",) if self.sis.get("hd") else ())
        ajustes.add(row)
        self.nav_psd_row = row
        if any(i[0] == "harpyram" and i[6](self.sis) for i in ITENS):
            self.nav_harpy_row = self._linha_ajuste("harpyram")
        self.nav_psd_status = rotulo("", "linha-sub")
        self.nav_psd_desc.get_parent().pack_start(self.nav_psd_status, False, False, 0)
        # quais navegadores vão para a RAM (o espaço é limitado: o usuário escolhe)
        self.nav_psd_escolha = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4,
                                           column_spacing=12, row_spacing=4)
        self.nav_psd_desc.get_parent().pack_start(self.nav_psd_escolha, False, False, 2)
        linha_ap = Gtk.Box(spacing=8)
        self.nav_psd_aplicar = Gtk.Button(label="Aplicar a escolha")
        self.nav_psd_aplicar.set_no_show_all(True)
        self.nav_psd_aplicar.connect("clicked", self._aplicar_escolha_psd)
        linha_ap.pack_start(self.nav_psd_aplicar, False, False, 0)
        self.nav_psd_desc.get_parent().pack_start(linha_ap, False, False, 0)
        self.nav_psd_checks = {}
        if getattr(self, "nav_harpy_row", None):
            ajustes.add(self.nav_harpy_row)
        self.nav_ff = Gtk.Switch()
        row, ff_desc = linha_lista("firefox-symbolic", "Firefox: menos gravações no disco",
                             "Salva a sessão a cada 1 minuto em vez de 15 segundos e guarda o cache na RAM. "
                             "Vale na próxima vez que o Firefox abrir.", self.nav_ff)
        ajustes.add(row)
        self.nav_ff_row = row
        self.nav_ff_status = rotulo("", "linha-sub")
        ff_desc.get_parent().pack_start(self.nav_ff_status, False, False, 0)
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
        self._secao_chaveiro(conteudo)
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
                    if not url:
                        continue
                    b = classe(Gtk.Button(label=rot), "flat")
                    b.connect("clicked", lambda _b, c=n["cmd"], u=url: lancar([c, u]))
                    botoes.pack_start(b, False, False, 0)
            aberto = n["ram"] > 0
            sub = (f"Usando cerca de {humano(n['ram'])} de RAM agora" if aberto else "Fechado") + \
                f" · perfil {humano(n['perfil'])} · cache {humano(n['cache'])}"
            if n["id"] in ("chrome", "chromium", "brave") and n["instalado"]:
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
        self.nav_lendo = True
        self.nav_psd.set_active(psd_on)
        self.nav_ff.set_active(ff_on)
        self.nav_lendo = False
        self.nav_psd_row.set_sensitive(bool(compat))
        if compat:
            self.nav_psd_desc.set_text(
                "Os dados dos navegadores marcados abaixo (histórico, abas abertas, cookies e cache) ficam na "
                "memória enquanto o PC está ligado: abrir sites e trocar de aba fica mais rápido, principalmente "
                "num HD. É salvo no disco a cada hora e ao desligar; numa queda de energia perde no máximo a última "
                "hora de histórico. Não é o programa do navegador: para o Harpy abrir na hora, use “Programa do "
                "Harpy na RAM”, abaixo. Para mudar a escolha, feche os navegadores (inclusive o Harpy).")
        else:
            self.nav_psd_desc.set_text("Nenhum navegador compatível (Chrome, Chromium, Brave, Firefox ou Harpy).")
        status = texto_status("psd", (psd_on, psd_on, ""), self.ativados)
        if psd_on:
            na_ram = [PSD_NOMES.get(x, x) for x in psd_configurados()]
            status += f" · na RAM agora: {', '.join(na_ram) if na_ram else 'nenhum'}"
        self.nav_psd_status.set_markup(status)
        # caixinhas: quais navegadores vão para a RAM
        for w in self.nav_psd_escolha.get_children():
            self.nav_psd_escolha.remove(w)
        self.nav_psd_checks = {}
        configurados = psd_configurados()
        for n in navs:
            pid = PSD_ID.get(n["id"])
            if not n["psd"] or not pid:
                continue
            ck = Gtk.CheckButton(label=f"{n['nome']} ({humano(n['perfil'])})")
            ck.set_active(pid in configurados if psd_on else True)
            ck.connect("toggled", lambda *_: self._escolha_psd_mudou())
            self.nav_psd_checks[pid] = ck
            self.nav_psd_escolha.add(ck)
        self.nav_psd_escolha.show_all()
        self._escolha_psd_mudou()
        self.nav_ff_status.set_markup(texto_status("firefox", (ff_on, ff_on, ""), self.ativados))
        self.nav_lista.show_all()
        self.nav_ext.show_all()
        self.nav_ff_row.set_visible(bool(firefox_perfis()))
        return False

    def _precisa_fechar(self, sw, quero):
        if SIMULAR or not navegador_aberto():
            return False
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO,
                              buttons=Gtk.ButtonsType.OK, text="Feche o navegador primeiro")
        d.format_secondary_text("O perfil não pode ser movido com um navegador aberto (inclusive o Harpy). "
                                "Feche todas as janelas deles e tente de novo.")
        d.run()
        d.destroy()
        self.nav_lendo = True
        sw.set_active(not quero)
        self.nav_lendo = False
        return True

    def _escolha_psd(self):
        return [pid for pid, ck in self.nav_psd_checks.items() if ck.get_active()]

    def _escolha_psd_mudou(self):
        mudou = self.nav_psd.get_active() and sorted(self._escolha_psd()) != sorted(psd_configurados())
        self.nav_psd_aplicar.set_visible(bool(mudou) and bool(self._escolha_psd()))

    def _aplicar_escolha_psd(self, *_):
        if not SIMULAR and navegador_aberto():
            self._avisar("Feche os navegadores primeiro", "O perfil não pode ser movido com um navegador aberto "
                         "(inclusive o Harpy). Feche todas as janelas deles e clique de novo.")
            return
        self.iniciar([f"psd={','.join(self._escolha_psd())}"])

    def _alternar_psd(self, sw, _p):
        if self.nav_lendo:
            return
        quero = sw.get_active()
        if self._precisa_fechar(sw, quero):
            return
        escolha = self._escolha_psd()
        self.iniciar([f"psd={','.join(escolha)}" if quero and escolha else "psd" if quero else "psdoff"])

    def _alternar_ff(self, sw, _p):
        if self.nav_lendo:
            return
        self.iniciar(["firefox" if sw.get_active() else "firefoxoff"])

    # ================================================ ABA DISCO
    def _pagina_disco(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        self._secao_ajustes(conteudo, "Desempenho do disco", ["disco", "lazytime", "nvmeapst"])
        conteudo.pack_start(rotulo("Seus discos", "secao"), False, False, 0)
        self.dsk_lista = nova_lista()
        conteudo.pack_start(self.dsk_lista, False, False, 0)

        topo_saude = Gtk.Box(spacing=10)
        topo_saude.pack_start(rotulo("Saúde e vida útil", "secao"), False, False, 0)
        b = classe(Gtk.Button(label="Ver tudo e testar o disco"), "flat")
        b.connect("clicked", lambda *_: self._ir("saude"))
        topo_saude.pack_end(b, False, False, 0)
        conteudo.pack_start(topo_saude, False, False, 0)
        conteudo.pack_start(rotulo(
            "Lido do SMART do próprio disco. Num SSD, a vida útil cai conforme ele grava: cada célula aguenta um "
            "número de gravações. Por isso as opções que gravam menos (lazytime, /tmp e cache na RAM, logs "
            "limitados) fazem o SSD durar mais. Num HD, o que importa são os setores ruins.", "intro", wrap=True),
            False, False, 0)
        self.dsk_saude = nova_lista()
        self.dsk_saude.add(linha_lista(None, "Lendo…", "")[0])
        conteudo.pack_start(self.dsk_saude, False, False, 0)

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
        conteudo.pack_start(rotulo("TRIM (SSD e NVMe)", "secao"), False, False, 0)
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
        self.dsk_trim_sw = self._sw_ajuste("trimauto", "trimauto", "trimautooff")
        row, self.dsk_trim_desc = linha_lista("alarm-symbolic", "TRIM automático toda semana", "",
                                              self.dsk_trim_sw, ("recomendado",))
        self._status_label("trimauto", self.dsk_trim_desc)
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
            GLib.idle_add(self._mostrar_saude_discos, saude_disco())
        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_saude_discos(self, discos):
        for row in self.dsk_saude.get_children():
            self.dsk_saude.remove(row)
        if not discos:
            self.dsk_saude.add(linha_lista(None, "Nenhum disco informou a saúde (SMART)", "")[0])
        for d in discos:
            partes, tags = [], [d.get("tipo", "")]
            if d["vida"] is not None:
                partes.append(f"vida útil restante {d['vida']}%")
                tags.append("ótimo" if d["vida"] >= 80 else "atenção" if d["vida"] >= 30 else "desgastado")
            if d["escrito"]:
                import saude_discos     # em TB como os fabricantes contam a vida útil (1 TB = 1000 GB)
                partes.append(f"{saude_discos.humano(d['escrito'])} gravados até hoje")
            if d["horas"]:
                partes.append(f"{d['horas']:,} h ligado".replace(",", "."))
            if d["temp"] is not None:
                partes.append(f"{d['temp']:.0f} °C")
            if d.get("tipo") == "HD":
                partes.append(f"{d['ruins']} setores ruins")
            ruim = d["falhando"] or d["ruins"] > 0 or d["atributos"] > 0 or (d["vida"] is not None and d["vida"] < 10)
            texto = " · ".join(partes)
            if d.get("alerta"):
                texto += f"\nAviso crítico do SSD: {d['alerta']}"
            if ruim:
                texto += "\nFaça backup agora e pense em trocar este disco."
            elif d.get("tipo") in ("SSD", "NVMe") and d["vida"] is None:
                texto += "\nEste modelo não informa o desgaste."
            icone = "drive-harddisk-solidstate-symbolic" if d.get("tipo") in ("SSD", "NVMe") else "drive-harddisk-symbolic"
            if not Gtk.IconTheme.get_default().has_icon(icone):
                icone = "drive-harddisk-symbolic"
            self.dsk_saude.add(linha_lista(icone, f"{d['modelo']}: {'atenção!' if ruim else 'saudável'}", texto,
                                           None, [t for t in tags if t])[0])
        self.dsk_saude.show_all()
        return False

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

    # ================================================ status dos ajustes (todas as abas)
    def _status_label(self, chave, desc):
        """Põe uma linha de status embaixo da descrição de um ajuste."""
        st = rotulo("", "linha-sub", wrap=True, chars=60)
        st.set_no_show_all(True)
        desc.get_parent().pack_start(st, False, False, 0)
        self.status_lbl.setdefault(chave, []).append(st)
        return st

    def _atualizar_status(self):
        def trabalho():
            est = estado_ajustes(self.perfil, detectar())
            GLib.idle_add(self._mostrar_status, est, ler_ativados())
        threading.Thread(target=trabalho, daemon=True).start()

    def _confirmar_resultado(self):
        itens = list(self.itens_rodando)

        def trabalho():
            est = estado_ajustes(self.perfil, detectar())
            cpu = cpu_estado()
            res = [(i, *r) for i in itens for r in [conferir_item(i, est, cpu)] if r]
            GLib.idle_add(self._mostrar_confirmacao, res)
        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_confirmacao(self, res):
        if not res:
            return False
        buf = self.p_texto.get_buffer()
        buf.insert(buf.get_end_iter(), "\n==> Confirmação (lido de novo no sistema)\n")
        simbolo = {"ok": "✔", "reinicio": "↻", "falha": "✘"}
        icones = {"reinicio": "view-refresh-symbolic", "falha": "dialog-warning-symbolic"}
        for item, sit, texto in res:
            buf.insert(buf.get_end_iter(), f"  {simbolo[sit]} {nome_item(item)}: {texto}\n")
            pilha = self.passos.get(item)
            if pilha and sit in icones:
                nome = "conf-" + sit
                if not pilha.get_child_by_name(nome):
                    img = Gtk.Image.new_from_icon_name(icones[sit], Gtk.IconSize.BUTTON)
                    img.show()
                    pilha.add_named(img, nome)
                pilha.set_visible_child_name(nome)
        ok = sum(1 for _i, s, _t in res if s == "ok")
        reinicio = sum(1 for _i, s, _t in res if s == "reinicio")
        falha = [nome_item(i) for i, s, _t in res if s == "falha"]
        resumo = f"Confirmado no sistema: {ok} de {len(res)}."
        if reinicio:
            resumo += f" {reinicio} vale{'m' if reinicio > 1 else ''} depois de reiniciar."
        if falha:
            resumo += " Não confirmado: " + ", ".join(falha) + " (veja os detalhes)."
            self.p_titulo.set_text("Pronto, mas nem tudo ficou valendo")
            self.p_atual.set_text(self.p_atual.get_text().replace("Tudo certo. ", ""))
        self.p_confirma.set_text(resumo)
        self._atualizar_status()
        self.p_confirma.show()
        return False

    # ================================================ ABA CPU/RAM
    def _ler_cpuram(self):
        def trabalho():
            cpu = cpu_estado()
            apps = [(n, i, p, *residencia(p)) for n, i, p in listar_apps_ram()]
            GLib.idle_add(self._mostrar_cpuram, cpu, apps, apps_ram_escolhidos(), ler_meminfo())
        threading.Thread(target=trabalho, daemon=True).start()

    def _somar_apps(self):
        total = sum(t for ck, t in self.apps_checks.values() if ck.get_active())
        if hasattr(self, "ram_teto"):
            self.ram_teto.set_text(self._teto_ram(total))
        pct = total / self.mem_total if getattr(self, "mem_total", 0) else 0
        self.apps_total.set_text(f"Selecionado: {humano(total)} ({pct:.0%} da RAM)"
                                 + ("  ·  muito para a sua RAM: escolha menos" if pct > 0.25 else ""))

    def _aplicar_apps_ram(self, *_):
        pastas = [p for p, (ck, _t) in self.apps_checks.items() if ck.get_active()]
        if not pastas:
            return
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(APPS_RAM_LISTA, "w") as f:
            f.write("\n".join(pastas) + "\n")
        self.iniciar(["appsram"])

    # ================================================ ABA REDE
    def _pagina_rede(self):
        conteudo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=22, margin_top=14)
        conteudo.pack_start(rotulo("Sua conexão", "secao"), False, False, 0)
        self.rede_placas = nova_lista()
        conteudo.pack_start(self.rede_placas, False, False, 0)

        topo = Gtk.Box(spacing=10)
        topo.pack_start(rotulo("Análise", "secao"), False, False, 0)
        self.rede_spin = Gtk.Spinner()
        topo.pack_start(self.rede_spin, False, False, 0)
        b = classe(Gtk.Button(label="Analisar agora"), "botao-secundario")
        b.connect("clicked", self._analisar_rede)
        self.rede_b_analisar = b
        topo.pack_end(b, False, False, 0)
        conteudo.pack_start(topo, False, False, 0)
        conteudo.pack_start(rotulo(
            "Mede o tempo de resposta (latência), a variação (jitter) e a perda de pacotes até o roteador e até a "
            "internet, o maior pacote que passa sem ser quebrado (MTU) e testa 5 servidores de DNS mais o do "
            "roteador, para achar o que responde mais rápido daqui.", "intro", wrap=True), False, False, 0)
        self.rede_analise = nova_lista()
        conteudo.pack_start(self.rede_analise, False, False, 0)

        conteudo.pack_start(rotulo("DNS mais rápido", "secao"), False, False, 0)
        conteudo.pack_start(rotulo(
            "O DNS traduz nomes como google.com em endereços. Cada site novo que você abre espera essa resposta, "
            "então um DNS lento atrasa o começo de toda página. O resultado é a mediana de 8 sites consultados.",
            "intro", wrap=True), False, False, 0)
        self.rede_dns = nova_lista()
        self.rede_dns.add(linha_lista(None, "Clique em “Analisar agora” para testar", "")[0])
        conteudo.pack_start(self.rede_dns, False, False, 0)

        if extras_gui:
            self._secao_velocidade(conteudo)

        conteudo.pack_start(rotulo("Pacotes e fila", "secao"), False, False, 0)
        ajustes = nova_lista()
        for chave, liga, desliga, icone, nome, texto in (
                ("rede", "rede", "redeoff", "network-transmit-receive-symbolic", "Internet mais estável (BBR)",
                 "Decide quantos pacotes mandar sem esperar confirmação. O BBR mede a banda real em vez de esperar "
                 "perder pacote: menos atraso em Wi-Fi e conexões ruins. Junto vai a fila fq, que reparte a banda "
                 "entre as conexões."),
                ("redeplus", "redeplus", "redeplusoff", "network-server-symbolic", "Ajustes de pacotes TCP",
                 "Fast Open (reconexão manda dados já no 1º pacote), MTU automático (evita travadas em VPN e "
                 "PPPoE), sem “partida lenta” depois de pausas e buffers de 16 MB para downloads rápidos."),
                ("wifi", "wifi", "wifioff", "network-wireless-signal-excellent-symbolic", "Wi-Fi sem economia de energia",
                 "O adaptador para de cochilar entre pacotes: some aquele pico de 100-200 ms no ping. "
                 "Gasta um pouco mais de bateria.")):
            if chave == "wifi" and not self.sis["wifi"]:
                continue
            sw = self._sw_ajuste(chave, liga, desliga)
            row, d = linha_lista(icone, nome, texto, sw)
            self._status_label(chave, d)
            ajustes.add(row)
        conteudo.pack_start(ajustes, False, False, 0)

        conteudo.pack_start(rotulo("Placa cabeada: velocidade e duplex", "secao"), False, False, 0)
        conteudo.pack_start(rotulo(
            "Full duplex envia e recebe ao mesmo tempo; half duplex reveza (só hubs muito antigos precisam disso). "
            "A negociação automática combina com o roteador a maior velocidade e o full duplex que os dois "
            "aguentam, e é o certo em quase todo caso. Fixar só ajuda quando um cabo ou switch ruim fica "
            "renegociando e derrubando a conexão. Se fixar diferente do outro lado, a rede fica lenta. "
            "Gigabit (1000 Mb/s) sempre usa negociação, por norma.\n"
            "O Wi-Fi é sempre half duplex, porque o ar é compartilhado, então lá não tem o que configurar: o que "
            "ajuda é usar 5 GHz, ficar perto do roteador e desligar a economia de energia.", "intro", wrap=True),
            False, False, 0)
        self.rede_eth = nova_lista()
        conteudo.pack_start(self.rede_eth, False, False, 0)
        self.dns_resultados = None
        return pagina_rolavel(conteudo)

    def _ler_rede(self):
        def trabalho():
            GLib.idle_add(self._mostrar_placas, placas_rede(), gateway_padrao(), dns_em_uso())
        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_placas(self, placas, gw, dns):
        for lista in (self.rede_placas, self.rede_eth):
            for row in lista.get_children():
                lista.remove(row)
        tem_eth = False
        for p in placas:
            usados = ", ".join(s for s in dns.get(p["nome"], []) if ":" not in s)
            ip = (f"IP {p['ip']}" if p["ip"] else "sem IP") + f" · MTU {p['mtu']}" + \
                (f" · gateway {gw[0]}" if gw[1] == p["nome"] else "") + (f" · DNS {usados}" if usados else "")
            if p["wifi"]:
                if p["estado"] != "up":
                    sub = "Desconectado"
                else:
                    banda = ""
                    if p.get("freq"):
                        banda = "5 GHz" if int(p["freq"]) > 4900 else "2,4 GHz"
                        banda = ("6 GHz" if int(p["freq"]) > 5900 else banda) + " · "
                    sub = (f"{banda}sinal {p['sinal']} dBm ({sinal_texto(p['sinal'])}) · "
                           f"{p['taxa'].replace('.', ',')} Mb/s · "
                           f"economia de energia {'desligada' if p.get('economia') == 'off' else 'ligada'}\n{ip}")
                titulo = f"Wi-Fi {p['nome']}" + (f" · {p['conexao']}" if p["conexao"] and p["estado"] == "up" else "")
                self.rede_placas.add(linha_lista("network-wireless-symbolic", titulo, sub)[0])
                continue
            tem_eth = True
            if p.get("cabo"):
                sub = (f"{p['velocidade']} Mb/s · {p['duplex']} duplex · negociação automática "
                       f"{'ligada' if p['autoneg'] == 'on' else 'desligada'}\n{ip}")
            else:
                sub = "Sem cabo conectado. Negociação automática " + \
                    ("ligada" if p.get("autoneg") == "on" else "desligada" if p.get("autoneg") else "?")
            self.rede_placas.add(linha_lista("network-wired-symbolic", f"Cabo {p['nome']}", sub)[0])

            combo = Gtk.ComboBoxText()
            combo.append("auto", "Automático (recomendado)")
            vistos = set()
            for vel, dup in sorted(p.get("modos", []), key=lambda m: (-int(m[0]), m[1] != "Full")):
                if vel == "1000" or (vel, dup) in vistos:
                    continue
                vistos.add((vel, dup))
                combo.append(f"{vel}:{dup.lower()}", f"{vel} Mb/s, {'full' if dup == 'Full' else 'half'} duplex")
            atual = f"{p.get('velocidade')}:{p.get('duplex')}"
            if p.get("autoneg") == "off" and p.get("velocidade") and atual not in [f"{v}:{d.lower()}" for v, d in vistos]:
                combo.append(atual, f"{p['velocidade']} Mb/s, {p.get('duplex') or '?'} duplex (fixo agora)")
            combo.set_active_id("auto" if p.get("autoneg") != "off" else atual)
            if combo.get_active_id() is None:
                combo.set_active_id("auto")
            b = classe(Gtk.Button(label="Aplicar"), "flat")
            b.connect("clicked", lambda _b, c=combo, n=p["nome"]: self._aplicar_eth(n, c.get_active_id()))
            caixa = Gtk.Box(spacing=6)
            caixa.pack_start(combo, False, False, 0)
            caixa.pack_start(b, False, False, 0)
            modos = ", ".join(f"{v} {d.lower()}" for v, d in p.get("modos", [])) or "?"
            aviso = ""
            if p.get("autoneg") == "off" and p.get("velocidade") == "1000":
                aviso = (" A negociação automática está desligada nesta conexão, com 1000 Mb/s fixo. Em gigabit o "
                         "certo é o automático (a norma exige): escolha “Automático (recomendado)” e aplique.")
            elif p.get("autoneg") == "off":
                aviso = " A negociação automática está desligada nesta conexão (velocidade fixa)."
            self.rede_eth.add(linha_lista("network-wired-symbolic", f"{p['nome']}: negociação",
                                          f"A placa aceita: {modos}." + aviso, caixa)[0])
        if not tem_eth:
            self.rede_eth.add(linha_lista(None, "Este computador não tem placa de rede cabeada", "")[0])
        self.rede_placas.show_all()
        self.rede_eth.show_all()
        return False

    def _aplicar_eth(self, ifc, modo):
        if modo != "auto" and not self._confirmar(
                "Fixar a velocidade da placa?",
                "Só faça isso se a conexão cabeada fica caindo ou renegociando. Se o roteador estiver em "
                "automático e a placa fixa, a rede pode ficar lenta ou parar: aí é só voltar para Automático."):
            return
        self.iniciar([f"eth={ifc}:{modo}"])

    def _analisar_rede(self, *_):
        self.rede_b_analisar.set_sensitive(False)
        self.rede_spin.start()
        for lista in (self.rede_analise, self.rede_dns):
            for row in lista.get_children():
                lista.remove(row)
        self.rede_analise.add(linha_lista(None, "Medindo… (uns 15 segundos)", "")[0])
        self.rede_analise.show_all()

        def trabalho():
            from concurrent.futures import ThreadPoolExecutor
            gw, dev = gateway_padrao()
            roteador_dns = dns_roteador(dev) if dev else ""
            candidatos = list(DNS_CANDIDATOS)
            if roteador_dns:
                candidatos.append(("Roteador / provedor", roteador_dns))
            with ThreadPoolExecutor(max_workers=8) as ex:
                f_gw = ex.submit(ping_stats, gw) if gw else None
                f_net = ex.submit(ping_stats, "1.1.1.1")
                f_net2 = ex.submit(ping_stats, "8.8.8.8")
                f_mtu = ex.submit(mtu_caminho)
                f_dns = {ip: ex.submit(dns_tempo, ip) for _n, ip in candidatos}
                res = {"gw": (gw, f_gw.result() if f_gw else None), "net": f_net.result(),
                       "net2": f_net2.result(), "mtu": f_mtu.result(),
                       "dns": [(n, ip, *f_dns[ip].result()) for n, ip in candidatos],
                       "roteador_dns": roteador_dns, "em_uso": dns_em_uso().get(dev, [])}
            GLib.idle_add(self._mostrar_analise, res)
        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_analise(self, res):
        self.rede_spin.stop()
        self.rede_b_analisar.set_sensitive(True)
        for lista in (self.rede_analise, self.rede_dns):
            for row in lista.get_children():
                lista.remove(row)

        def linha_ping(titulo, st, icone):
            if not st or st["media"] is None:
                return linha_lista(icone, titulo, "Sem resposta", None, ("sem resposta",))[0]
            tags = []
            if st["perda"] > 0:
                tags.append(f"{st['perda']:.0f}% de perda")
            if st["variacao"] and st["variacao"] > 20:
                tags.append("instável")
            return linha_lista(icone, titulo, f"{st['media']:.0f} ms de média · variação {st['variacao']:.0f} ms"
                               f" · {st['perda']:.0f}% de pacotes perdidos", None, tags)[0]
        gw, st = res["gw"]
        if gw:
            self.rede_analise.add(linha_ping(f"Até o roteador ({gw})", st, "network-workgroup-symbolic"))
        self.rede_analise.add(linha_ping("Até a internet (Cloudflare 1.1.1.1)", res["net"], "network-server-symbolic"))
        self.rede_analise.add(linha_ping("Até a internet (Google 8.8.8.8)", res["net2"], "network-server-symbolic"))
        mtu = res["mtu"]
        self.rede_analise.add(linha_lista(
            "network-transmit-symbolic", f"MTU do caminho: {mtu or '?'}",
            "Pacotes de tamanho cheio passam sem ser quebrados: ótimo." if mtu == 1500 else
            "Pacotes grandes são quebrados no caminho (comum em PPPoE e VPN). O ajuste “MTU automático” abaixo "
            "evita travadas por isso." if mtu else "Não deu para medir (ping bloqueado?).")[0])
        dicas = []
        if st and st["media"] is not None and st["media"] > 15:
            dicas.append("O roteador demora para responder: no Wi-Fi isso costuma ser sinal fraco ou canal "
                         "congestionado. Chegue mais perto ou use 5 GHz.")
        if st and st["variacao"] and st["variacao"] > 10:
            dicas.append("A latência varia muito até o roteador: desligar a economia de energia do Wi-Fi costuma "
                         "resolver.")
        if res["net"]["perda"] > 0 or res["net2"]["perda"] > 0:
            dicas.append("Há perda de pacotes até a internet: pode ser o Wi-Fi ou a operadora.")
        if dicas:
            self.rede_analise.add(linha_lista("dialog-information-symbolic", "O que dá para melhorar",
                                              "\n".join(dicas))[0])

        validos = sorted([d for d in res["dns"] if d[2] is not None], key=lambda d: d[2])
        melhor = validos[0][1] if validos else None
        guardar_teste_dns(validos, res["em_uso"])
        em_uso = set(res["em_uso"])
        for nome, ip, ms, falhas in validos + [d for d in res["dns"] if d[2] is None]:
            tags = []
            if ip == melhor:
                tags.append("mais rápido")
            if ip in em_uso:
                tags.append("em uso")
            if ms is None:
                sub = "Não respondeu"
            else:
                sub = f"{ms} ms (mediana de {len(DOMINIOS_TESTE) - falhas} sites)" + \
                    (f" · {falhas} sem resposta" if falhas else "")
            b = classe(Gtk.Button(label="Usar"), "flat")
            alvo = "roteador" if nome.startswith("Roteador") else ip
            b.connect("clicked", lambda _b, a=alvo: self.iniciar([f"dnsusar={a}"]))
            b.set_sensitive(ms is not None and ip not in em_uso)
            self.rede_dns.add(linha_lista("network-server-symbolic", f"{nome} · {ip}", sub, b, tags)[0])
        self.rede_analise.show_all()
        self.rede_dns.show_all()
        return False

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
        partes.append(f"{d['ruins']} setores ruins" if d["ruins"] else "sem setores ruins")
        self.m_hd_s.set_text(" · ".join(partes) + ("\nFaça backup e pense em trocar o disco" if ruim else ""))
        return False

    def _tick_monitor(self, forcar=False):
        if not forcar and not self._ao_vivo("monitor", self.m_lista):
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
                acao = rotulo("essencial", "status", xalign=0.5)
            elif g["meus"]:
                acao = classe(Gtk.Button(label="Fechar"), "flat")
                acao.connect("clicked", self._fechar, nome, list(g["pids"]))
            else:
                acao = rotulo("sistema", "status", xalign=0.5)
            acao.set_size_request(78, -1)
            caixa.pack_start(acao, False, False, 0)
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
        aplicar_tema()
        if not SIMULAR and not CAPTURA:
            renomear_atalhos_antigos()
        jan = Janela(self)
        jan.show_all()
        if "--pagina" in sys.argv:
            jan._ir(sys.argv[sys.argv.index("--pagina") + 1])
        if CAPTURA:
            roteiro = [n for _g, ps in PAGINAS for n, *_r in ps]

            def passo(i=0):
                if i > 0:
                    jan.capturar(f"{CAPTURA}-{i}-{roteiro[i - 1]}.png")
                if i < len(roteiro):
                    jan._ir(roteiro[i])
                    GLib.timeout_add(9000 if roteiro[i] == "espaco" else 2500, passo, i + 1)
                else:
                    self.quit()
                return False
            GLib.timeout_add(3000, passo)


def comando_corrigir(chave, estados, ativados):
    """Comando que aplica de novo um ajuste do jeito que ele foi ligado."""
    if chave == "cpufixo":
        modo = modo_cpu_fixo(estados, ativados)
        return f"cpufixo={modo}" if modo != "padrao" else "cpufixooff"
    if chave == "desfragauto":
        return "desfragmensal" if ativados.get("desfragauto", (0, ""))[1] == "mensal" else "desfragsemanal"
    if chave == "dns":
        usados = re.findall(r"\d+\.\d+\.\d+\.\d+", estados.get("dns", (0, 0, ""))[2])
        ip = next((u for u in usados if any(u == c for _n, c in DNS_CANDIDATOS)), None)
        return f"dnsusar={ip}" if ip else "dns"
    return chave


# o guardião (root) só reaplica o que é do sistema; o que é do usuário o login reaplica sem senha
GUARDIAO_REAPLICA = {"zram", "zswap", "memoria", "earlyoom", "preload", "disco", "tlp", "cpu", "cpubat", "bateria80", "cpufixo",
                     "wifi", "rede", "redeplus", "dns", "bootlimpo", "manutencao", "hwpboost", "mglru", "memfluida",
                     "trimauto", "desfragauto", "aptrapido", "nvmeapst", "gamemode", "ntsync"}
USUARIO_REAPLICA = {"animacoes", "videogpu", "firefox", "compositor", "harpyram", "jogosgpu"}
GUARDIAO_ESTADO = "/var/lib/otimizador-mint/guardiao.json"
# ajustes que saíram do app: o guardião desfaz em quem ainda tem o arquivo deles
RETIRADOS = {"ksmoff": "/etc/tmpfiles.d/otimizador-ksm.conf"}
GUARDIAO_TIMER = "/etc/systemd/system/otimizador-mint-guardiao.timer"


def ler_guardiao():
    try:
        return json.load(open(GUARDIAO_ESTADO))
    except (OSError, ValueError):
        return {}


def rodar_guardiao():
    """Root, pelo timer: reaplica uma vez por boot cada ajuste do sistema que parou de valer."""
    os.makedirs(os.path.dirname(GUARDIAO_ESTADO), exist_ok=True)
    boot = ler_arq("/proc/sys/kernel/random/boot_id").strip()
    estado = ler_guardiao()
    if estado.get("boot") != boot:
        estado = {"boot": boot, "tentados": [], "historico": estado.get("historico", [])[-20:]}
    sis = detectar()
    ativados = ler_ativados()
    perfil = perfil_aplicado(ativados, sis["mem_total"])
    est = estado_ajustes(perfil, sis)
    alvo = [k for k, v in est.items() if k in GUARDIAO_REAPLICA and precisa_corrigir(k, v)
            and not espera_boot(k, v) and k not in estado["tentados"]]
    estado["ultima"] = int(time.time())
    retirar = [c for c, arq in RETIRADOS.items() if os.path.exists(arq)]
    if retirar:
        subprocess.run([SCRIPT, "--perfil", perfil, "--guardiao", "--executar", " ".join(retirar)],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    if alvo:
        cmds = [comando_corrigir(k, est, ativados) for k in alvo]
        r = subprocess.run([SCRIPT, "--perfil", perfil, "--guardiao", "--executar", " ".join(cmds)],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1800)
        falhas = [l.split(" ", 1)[1] for l in r.stdout.splitlines() if l.startswith("@@FALHA")]
        estado["tentados"] += alvo
        estado["historico"].append({"quando": int(time.time()), "itens": alvo, "ok": not falhas,
                                    "falhas": falhas[:5]})
        print("Reaplicado:", ", ".join(nome_ajuste(k) for k in alvo), "(com falhas)" if falhas else "")
    else:
        print("Nada novo para reaplicar.")
    with open(GUARDIAO_ESTADO, "w") as f:
        json.dump(estado, f)
    os.chmod(GUARDIAO_ESTADO, 0o644)


def avisar_discos():
    """Notificação quando um disco ou outro componente mostra um problema novo (cada um é avisado uma vez só)."""
    novos = []
    try:
        import saude_discos
        novos += [("disco",) + n for n in saude_discos.alertas_novos()]
    except Exception as e:     # noqa: BLE001 - o aviso nunca pode travar a verificação do login
        print("Saúde dos discos: não deu para ler:", e)
    try:
        import saude_componentes
        novos += [("comp",) + n for n in saude_componentes.alertas_novos()]
    except Exception as e:     # noqa: BLE001
        print("Saúde dos componentes: não deu para ler:", e)
    if not novos:
        print("Discos e componentes: nada novo.")
        return
    critico = any(n == "critico" for _t, _m, n, _x in novos)
    so_disco = all(t == "disco" for t, *_ in novos)
    modelos = sorted({m for _t, m, _n, _x in novos})
    if so_disco:
        titulo = "Disco com problema: faça backup agora" if critico else "Um disco precisa de atenção"
    else:
        titulo = "Componente com problema" if critico else "Um componente precisa de atenção"
    titulo += f" ({', '.join(modelos)})"
    texto = "\n".join(x for _t, _m, _n, x in novos[:4])
    print(titulo, "|", texto)
    if SIMULAR:
        return
    base = ["notify-send", "-i", "drive-harddisk" if so_disco else "computer", "-a", "Control Center",
            "-u", "critical" if critico else "normal", titulo, texto]
    try:
        r = subprocess.run(base + ["-A", "abrir=Ver a saúde do PC", "--wait"], capture_output=True, text=True,
                           timeout=1800)
        if r.returncode != 0:
            subprocess.run(base)
        elif r.stdout.strip() == "abrir":
            subprocess.Popen([sys.executable, os.path.realpath(__file__), "--pagina", "saude"],
                             start_new_session=True)
    except (OSError, subprocess.TimeoutExpired):
        pass


def renomear_atalhos_antigos():
    """Os atalhos de login criados antes das trocas de nome ainda diziam "Otimizador Mint" ou "Control Center FH"."""
    pasta = os.path.join(CASA, ".config/autostart")
    for f in glob.glob(os.path.join(pasta, "otimizador-*.desktop")) + glob.glob(os.path.join(pasta, "control-center-*.desktop")):
        try:
            t = open(f).read()
            if "Name=Otimizador Mint" in t or "Name=Control Center FH" in t:
                open(f, "w").write(t.replace("Name=Otimizador Mint", "Name=Control Center")
                                   .replace("Name=Control Center FH", "Name=Control Center"))
        except OSError:
            pass


def verificar_no_login():
    """Roda sem janela, 1 minuto depois do login: reaplica o que é do usuário e avisa do resto."""
    if not SIMULAR:
        renomear_atalhos_antigos()
    sis = detectar()
    ativados = ler_ativados()
    perfil = perfil_aplicado(ativados, sis["mem_total"])
    est = estado_ajustes(perfil, sis)
    problemas = [k for k, v in est.items() if precisa_corrigir(k, v)]
    meus = [k for k in problemas if k in USUARIO_REAPLICA]
    if meus:       # sem senha: reaplica na hora
        subprocess.run([SCRIPT, "--perfil", perfil] + (["--simular"] if SIMULAR else []) + ["--executar",
                        " ".join(comando_corrigir(k, est, ativados) for k in meus)],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
        est = estado_ajustes(perfil, sis)
        problemas = [k for k, v in est.items() if precisa_corrigir(k, v)]
    if os.path.exists(GUARDIAO_TIMER):
        # o guardião cuida do resto; só avisa do que ele já tentou neste boot e não conseguiu
        tentados = ler_guardiao().get("tentados", [])
        problemas = [k for k in problemas if k not in GUARDIAO_REAPLICA or k in tentados]
    avisar_discos()
    try:                       # o RGB volta ao padrão da placa quando o PC fica sem energia: aplica de novo
        import rgb
        r = None if SIMULAR else rgb.reaplicar()
        if r is not None:
            print("RGB:", "aplicado de novo" if r[0] else f"não deu ({r[1]})")
    except Exception as e:     # noqa: BLE001
        print("RGB: não deu para aplicar:", e)
    if not problemas:
        print("Tudo valendo.")
        return
    nomes = ", ".join(nome_ajuste(k) for k in problemas)
    print("Não está valendo:", nomes)
    if SIMULAR:
        return
    texto = f"{nomes}. Abra o app para aplicar de novo."
    base = ["notify-send", "-i", "otimizador-mint", "-a", "Control Center",
            "Um ajuste parou de valer" if len(problemas) == 1 else f"{len(problemas)} ajustes pararam de valer", texto]
    try:
        r = subprocess.run(base + ["-A", "abrir=Abrir e corrigir", "--wait"], capture_output=True, text=True,
                           timeout=1800)
        if r.returncode != 0:          # notify-send antigo, sem botões
            subprocess.run(base)
        elif r.stdout.strip() == "abrir":
            os.execv(sys.executable, [sys.executable, os.path.realpath(__file__), "--pagina", "inicio"])
    except (OSError, subprocess.TimeoutExpired):
        pass


if __name__ == "__main__":
    if not os.path.exists(SCRIPT):
        print("Não achei o otimizador-mint.sh ao lado deste arquivo.")
        sys.exit(1)
    if "--guardiao" in sys.argv or "--verificar" in sys.argv:
        try:
            import ferramentas as _fe
            import controle as _ct
            jogo = _fe.pausa_ativa() or (_ct.jogo_aberto() if _fe.pausar_nos_jogos() else "")
        except Exception:      # noqa: BLE001 - sem os módulos, confere normalmente
            jogo = ""
        if jogo:
            print(f"Jogo aberto ({jogo}): a conferência fica para depois.")
            sys.exit(0)
    if "--guardiao" in sys.argv:
        rodar_guardiao()
        sys.exit(0)
    if "--verificar" in sys.argv:
        verificar_no_login()
        sys.exit(0)
    App().run([sys.argv[0]])
