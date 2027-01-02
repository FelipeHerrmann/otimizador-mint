#!/usr/bin/env python3
"""Control Center: placa de vídeo (energia e clock), processos e regras, firewall e conexões, atualizações,
relatório do PC e o modo jogo. Só a parte que lê e mede; as páginas ficam em controle_gui.py.

    python3 controle.py --gpu-aplicar      (root) aplica /etc/otimizador-mint/gpu.json (o serviço do boot roda isto)
    python3 controle.py --gpu-padrao       (root) volta a placa de vídeo ao padrão de fábrica
    python3 controle.py --gpu-testar W C M (root) aplica só agora, sem gravar: energia W, clock +C e memória +M MHz
    python3 controle.py --regras           (root) o serviço das regras de prioridade
    python3 controle.py --relatorio ARQ    gera o relatório do PC em HTML
    python3 controle.py --fechar-jogo      fecha à força o jogo travado, na segunda vez em 3 s (Ctrl+Alt+K)
"""
import ctypes as C
import fcntl
import glob
import gzip
import html
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ETC = "/etc/otimizador-mint"
GPU_CONF = os.path.join(ETC, "gpu.json")
REGRAS_CONF = os.path.join(ETC, "regras.json")
PRIO_LIGADA = os.path.join(ETC, "prioridade-jogo")       # existe = prioridade máxima para o jogo
PRIO_ESTADO = "/run/otimizador-mint-prioridade.json"
REGRAS_ESTADO = "/run/otimizador-mint-regras.json"
CASA = os.path.expanduser("~")
DADOS = os.path.join(CASA, ".local", "share", "otimizador-mint")
MODO_JOGO = os.path.join(DADOS, "modo-jogo.json")
# limites do overclock leve: o driver aceita mais, mas daqui para cima já é overclock de verdade
OC_CLOCK_MAX = 150
OC_MEM_MAX = 1000


def _ler(caminho, padrao=""):
    try:
        with open(caminho, errors="replace") as f:
            return f.read().strip()
    except OSError:
        return padrao


def _sh(*cmd, tempo=20, root=False, entrada=None):
    """Saída de um comando ('' se faltar ou der erro)."""
    if root and os.geteuid() != 0:
        cmd = ("sudo", "-n") + cmd
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=tempo, input=entrada).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ================================================================ placa de vídeo: energia e clock
class _NVML:
    def __init__(self):
        self.l = C.CDLL("libnvidia-ml.so.1")
        if self.l.nvmlInit_v2() != 0:
            raise OSError("nvml")

    def placas(self):
        n = C.c_uint()
        self.l.nvmlDeviceGetCount_v2(C.byref(n))
        r = []
        for i in range(n.value):
            h = C.c_void_p()
            if self.l.nvmlDeviceGetHandleByIndex_v2(i, C.byref(h)) == 0:
                b = C.create_string_buffer(96)
                self.l.nvmlDeviceGetName(h, b, 96)
                r.append((i, b.value.decode(), h))
        return r

    def _uint(self, f, h, *args):
        v = C.c_uint()
        return v.value if getattr(self.l, f)(h, *args, C.byref(v)) == 0 else None

    def info(self, h):
        mn, mx = C.c_uint(), C.c_uint()
        ok = self.l.nvmlDeviceGetPowerManagementLimitConstraints(h, C.byref(mn), C.byref(mx)) == 0
        d = {"potencia_w": (self._uint("nvmlDeviceGetPowerUsage", h) or 0) / 1000,
             "limite_w": (self._uint("nvmlDeviceGetEnforcedPowerLimit", h) or 0) / 1000,
             "padrao_w": (self._uint("nvmlDeviceGetPowerManagementDefaultLimit", h) or 0) / 1000,
             "min_w": mn.value / 1000 if ok else None, "max_w": mx.value / 1000 if ok else None,
             "clock": self._uint("nvmlDeviceGetClockInfo", h, 0), "clock_max": self._uint("nvmlDeviceGetMaxClockInfo", h, 0),
             "mem": self._uint("nvmlDeviceGetClockInfo", h, 2), "temp": self._uint("nvmlDeviceGetTemperature", h, 0)}
        for nome, f, fmm in (("oc_clock", "nvmlDeviceGetGpcClkVfOffset", "nvmlDeviceGetGpcClkMinMaxVfOffset"),
                             ("oc_mem", "nvmlDeviceGetMemClkVfOffset", "nvmlDeviceGetMemClkMinMaxVfOffset")):
            v, a, b = C.c_int(), C.c_int(), C.c_int()
            d[nome] = v.value if getattr(self.l, f)(h, C.byref(v)) == 0 else None
            d[nome + "_faixa"] = (a.value, b.value) if getattr(self.l, fmm)(h, C.byref(a), C.byref(b)) == 0 else None
        return d

    def definir(self, h, watts=None, clock=None, mem=None):
        """Precisa de root. Devolve [(o que, código do NVML)] dos que falharam."""
        erros = []
        if watts is not None:
            r = self.l.nvmlDeviceSetPowerManagementLimit(h, C.c_uint(int(watts * 1000)))
            if r:
                erros.append(("energia", r))
        if clock is not None:
            r = self.l.nvmlDeviceSetGpcClkVfOffset(h, C.c_int(int(clock)))
            if r:
                erros.append(("clock", r))
        if mem is not None:
            r = self.l.nvmlDeviceSetMemClkVfOffset(h, C.c_int(int(mem)))
            if r:
                erros.append(("memória", r))
        return erros


def _nvml():
    try:
        return _NVML()
    except OSError:
        return None


def _amd_placas():
    """[(hwmon, nome)] das placas AMD com limite de energia ajustável (power1_cap)."""
    r = []
    for h in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        if _ler(h + "/name") == "amdgpu" and os.path.exists(h + "/power1_cap") and os.path.exists(h + "/power1_cap_max"):
            r.append((h, "Placa AMD"))
    return r


def gpus():
    """[{id, nome, fab, potencia_w, limite_w, padrao_w, min_w, max_w, oc_clock, oc_mem, ...}]"""
    r = []
    n = _nvml()
    if n:
        for i, nome, h in n.placas():
            d = n.info(h)
            d.update(id=f"nvidia:{i}", nome=nome.replace("NVIDIA GeForce ", "GeForce "), fab="NVIDIA")
            r.append(d)
    for h, nome in _amd_placas():
        cap = lambda f: (int(_ler(f"{h}/{f}") or 0) / 1e6) or None   # noqa: E731
        r.append({"id": "amd:" + os.path.basename(os.path.realpath(h + "/device")), "nome": nome, "fab": "AMD",
                  "hwmon": h, "potencia_w": cap("power1_average") or cap("power1_input") or 0,
                  "limite_w": cap("power1_cap"), "padrao_w": cap("power1_cap_default") or cap("power1_cap_max"),
                  "min_w": cap("power1_cap_min") or 0, "max_w": cap("power1_cap_max"),
                  "oc_clock": None, "oc_mem": None, "oc_clock_faixa": None, "oc_mem_faixa": None})
    return r


def gpu_aplicar(cfg):
    """(root) cfg = {id: {watts, clock, mem}}. Devolve a lista de erros (texto)."""
    erros = []
    n = _nvml()
    for ident, v in cfg.items():
        if ident.startswith("nvidia:") and n:
            idx = int(ident.split(":")[1])
            h = next((h for i, _n, h in n.placas() if i == idx), None)
            if h is None:
                continue
            for o, cod in n.definir(h, v.get("watts"), v.get("clock"), v.get("mem")):
                erros.append(f"{ident}: {o} (NVML {cod})")
        elif ident.startswith("amd:") and v.get("watts"):
            for h, _nome in _amd_placas():
                if os.path.basename(os.path.realpath(h + "/device")) == ident[4:]:
                    try:
                        with open(h + "/power1_cap", "w") as f:
                            f.write(str(int(v["watts"] * 1e6)))
                    except OSError as e:
                        erros.append(f"{ident}: energia ({e.strerror})")
    return erros


def gpu_padrao():
    """(root) cada placa de volta ao padrão de fábrica: limite padrão e sem overclock."""
    cfg = {}
    for g in gpus():
        cfg[g["id"]] = {"watts": g["padrao_w"] or g["max_w"],
                        "clock": 0 if g.get("oc_clock") is not None else None,
                        "mem": 0 if g.get("oc_mem") is not None else None}
    return gpu_aplicar(cfg)


def xid_desde(inicio):
    """Erros do driver da NVIDIA (Xid) ou da AMD (ring timeout, GPU reset) no registro do kernel desde `inicio`."""
    txt = _sh("journalctl", "-k", "--no-pager", "-q", "-o", "cat", "--since", f"@{int(inicio)}", tempo=10)
    if not txt and os.geteuid() == 0:
        txt = _sh("dmesg")
    return [l for l in txt.splitlines() if re.search(r"NVRM: Xid|amdgpu.*(ring .* timeout|GPU reset)", l)]


# ================================================================ processos
EXPLICACOES = {
    "Xorg": "O servidor gráfico: desenha tudo na tela. Usa mais quando há muita coisa se mexendo.",
    "xfwm4": "O gerenciador de janelas do XFCE (bordas, arrastar, compositor).",
    "xfce4-panel": "O painel do XFCE (barra de tarefas, relógio, menu).",
    "xfdesktop": "A área de trabalho do XFCE (papel de parede e ícones).",
    "pipewire": "O som do sistema. Uso alto só com muitos programas tocando ao mesmo tempo.",
    "wireplumber": "Gerencia as saídas e entradas de som do PipeWire.",
    "pulseaudio": "O som do sistema.",
    "firefox": "Navegador Firefox. Cada aba pesada (vídeo, jogo no navegador) soma aqui.",
    "chrome": "Navegador Google Chrome. Cada aba e extensão é um processo; o total aparece somado.",
    "chromium": "Navegador Chromium.",
    "brave": "Navegador Brave.",
    "harpy": "Navegador Harpy.",
    "steam": "A Steam. Baixando ou atualizando jogos, usa disco e rede.",
    "steamwebhelper": "A parte da Steam que desenha a loja e a biblioteca (é um navegador por dentro).",
    "wineserver": "O Wine/Proton: roda os jogos e programas do Windows.",
    "gamemoded": "O GameMode: deixa o PC em modo jogo enquanto um jogo está aberto.",
    "discord": "O Discord. Chamada de vídeo e compartilhar a tela pesam bastante.",
    "Discord": "O Discord. Chamada de vídeo e compartilhar a tela pesam bastante.",
    "code": "O VS Code (editor de código). Extensões e projetos grandes somam aqui.",
    "java": "Um programa em Java (Minecraft, por exemplo).",
    "python3": "Um programa em Python (pode ser o próprio Control Center).",
    "earlyoom": "Anti-travamento: fecha o programa mais pesado se a memória acabar.",
    "preload": "Pré-carrega na memória os programas que você mais usa.",
    "tracker-miner-fs-3": "Indexa os arquivos para a busca. Pesa logo depois de copiar muitos arquivos.",
    "snapd": "O serviço dos pacotes Snap.",
    "packagekitd": "Procura e instala atualizações em segundo plano.",
    "mintUpdate": "O Gerenciador de atualizações do Mint.",
    "apt": "Instalando ou atualizando programas.",
    "dpkg": "Instalando ou atualizando programas.",
    "systemd": "O sistema que liga e desliga os serviços.",
    "kworker": "Trabalho do próprio kernel (disco, rede, dispositivos).",
    "obs": "O OBS (gravação e transmissão). Gravando, pesa no processador ou na placa de vídeo.",
    "spotify": "O Spotify.",
    "thunar": "O gerenciador de arquivos.",
    "nautilus": "O gerenciador de arquivos.",
    "OpenRGB.AppImage": "O OpenRGB do Control Center, que controla as luzes RGB.",
}


def _desktop_nomes():
    """{executável: (nome, comentário)} dos atalhos instalados, para explicar programas comuns."""
    r = {}
    for d in ("/usr/share/applications", os.path.join(CASA, ".local/share/applications"),
              "/var/lib/flatpak/exports/share/applications"):
        for f in glob.glob(d + "/*.desktop"):
            t = _ler(f)
            ex = re.search(r"^Exec=(\S+)", t, re.M)
            nome = re.search(r"^Name(?:\[pt_BR\])?=(.+)", t, re.M)
            com = re.search(r"^Comment\[pt_BR\]=(.+)", t, re.M) or re.search(r"^Comment=(.+)", t, re.M)
            if ex and nome:
                r.setdefault(os.path.basename(ex.group(1).strip('"')), (nome.group(1), com.group(1) if com else ""))
    return r


_DESKTOP = {}


def explicar(nome, exe=""):
    if nome in EXPLICACOES:
        return EXPLICACOES[nome]
    base = re.sub(r"[-:/].*", "", nome)
    if base in EXPLICACOES:
        return EXPLICACOES[base]
    if not _DESKTOP:
        _DESKTOP.update(_desktop_nomes())
    for chave in (nome, os.path.basename(exe or "")):
        if chave in _DESKTOP:
            n, c = _DESKTOP[chave]
            return f"{n}" + (f": {c}" if c else "")
    if nome.endswith(".exe"):
        return "Um programa ou jogo do Windows (pelo Wine ou Proton)."
    return ""


def _ler_processos():
    """{pid: (nome, ticks de processador, RAM em bytes, prioridade, uid)}, com uma leitura por processo."""
    r, pagina = {}, os.sysconf("SC_PAGE_SIZE")
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            fd = os.open(f"/proc/{d}/stat", os.O_RDONLY)
            try:
                linha, uid = os.read(fd, 1024).decode(errors="replace"), os.fstat(fd).st_uid
            finally:
                os.close(fd)
            fim = linha.rindex(")")
            c = linha[fim + 2:].split()
            r[int(d)] = (linha[linha.index("(") + 1:fim], int(c[11]) + int(c[12]), int(c[21]) * pagina, int(c[16]), uid)
        except (OSError, ValueError, IndexError):
            pass
    return r


def processos(amostra=1.0, quantos=30):
    """Os programas que mais pesam agora, agrupados por nome: [{nome, pids, cpu, mem, usuario, nice, exe, explicacao}]."""
    import pwd
    antes, t0 = _ler_processos(), time.monotonic()
    time.sleep(amostra)
    depois, dt = _ler_processos(), time.monotonic() - t0
    por_tick = 100 / os.sysconf("SC_CLK_TCK") / dt / (os.cpu_count() or 1)
    grupos, eu = {}, os.getpid()
    for pid, (nome, ticks, mem, nice, uid) in depois.items():
        if pid == eu or not mem:          # sem memória são as threads do kernel: não interessam
            continue
        base = nome
        if len(nome) == 15:                # o kernel corta o nome em 15 letras: o resto vem da linha de comando
            inteiro = os.path.basename(_ler(f"/proc/{pid}/cmdline").split("\0")[0])
            nome = inteiro if inteiro.startswith(nome) else nome
        if uid == 0:                       # o /proc de um processo protegido aparece como do root: confere o dono de verdade
            m = re.search(r"^Uid:\s+(\d+)", _ler(f"/proc/{pid}/status"), re.M)
            uid = int(m.group(1)) if m else 0
        g = grupos.setdefault((nome, uid), {"nome": nome, "pids": [], "cpu": 0.0, "mem": 0, "nice": nice})
        g["pids"].append(pid)
        g["mem"] += mem
        if pid in antes and antes[pid][0] == base:
            g["cpu"] += max(0, ticks - antes[pid][1]) * por_tick
    # quem usa pouco processador fica ordenado pela memória
    ordem = sorted(grupos.items(), key=lambda kv: (round(kv[1]["cpu"]) if kv[1]["cpu"] >= 1 else 0, kv[1]["mem"]),
                   reverse=True)[:quantos]
    r = []
    for (nome, uid), g in ordem:
        try:
            g["usuario"] = pwd.getpwuid(uid).pw_name
        except KeyError:
            g["usuario"] = str(uid)
        try:
            g["exe"] = os.readlink(f"/proc/{g['pids'][0]}/exe")
        except OSError:
            g["exe"] = ""
        g["jogo"] = ""
        if do_jogo(0, g["exe"]) and nome != "wineserver":
            # o Wine dá ao processo o nome da linha principal do jogo ("GameThread"): mostra o do jogo
            arg0 = _ler(f"/proc/{g['pids'][0]}/cmdline").split("\0")[0]
            if not _AJUDANTES.search(arg0):
                m = re.search(r"/steamapps/common/([^/]+)/", g["exe"])
                g["jogo"] = m.group(1) if m and not _NAO_E_JOGO.match(m.group(1)) else nome_do_jogo(g["pids"][0], arg0)
        g["explicacao"] = "É o jogo: normal ser o que mais usa." if g["jogo"] else explicar(nome, g["exe"])
        r.append(g)
    return r


def jogo_aberto():
    """Nome do jogo aberto, ou ''."""
    return jogo_processo()[0]


_JOGO = ("", 0, "")          # (nome, pid, executável) do último jogo visto


def memoria_processo(pid):
    """Páginas de RAM que o processo ocupa, ou 0 se ele já fechou."""
    try:
        os.readlink(f"/proc/{pid}/exe")              # um processo morto que ninguém recolheu ainda não tem mais isto
        return int(_ler(f"/proc/{pid}/statm").split()[1])
    except (OSError, ValueError, IndexError):
        return 0


class VigiaJogo:
    """Segue o processo do jogo em si. Quando ele fecha, o que sobra do mesmo jogo (launcher, relatório de erros) não conta
    como jogo aberto: ocupa bem menos memória do que o jogo ocupava."""
    def __init__(self):
        self.nome, self.pid, self.pico, self.t = "", 0, 0, 0

    def ver(self):
        agora = time.monotonic()
        mem = memoria_processo(self.pid) if self.pid else 0
        if mem and agora - self.t < 10:
            self.pico = max(self.pico, mem)
            return self.nome, self.pid
        self.t = agora
        nome, pid = jogo_processo(procurar=True)     # de tempos em tempos também: o launcher pode ter aberto o jogo
        mem = memoria_processo(pid) if pid else 0
        if not mem or (pid != self.pid and nome == self.nome and mem < self.pico * .4):
            if not mem:
                self.nome, self.pico = "", 0
            self.pid = 0
            return "", 0
        self.pico = max(self.pico, mem) if nome == self.nome else mem
        self.nome, self.pid = nome, pid
        return nome, pid


def jogo_processo(procurar=False):
    """(nome, pid) do jogo aberto, ou ('', 0). Enquanto o processo for o mesmo, a resposta é imediata."""
    global _JOGO
    nome, pid, exe = _JOGO
    if pid and not procurar:
        try:
            if os.readlink(f"/proc/{pid}/exe") == exe:
                return nome, pid
        except OSError:
            pass
    nome, pid = _procurar_jogo()
    try:
        _JOGO = (nome, pid, os.readlink(f"/proc/{pid}/exe") if pid else "")
    except OSError:
        _JOGO = ("", 0, "")
    return nome, pid


# programas do próprio Wine/Proton que ficam abertos junto com o jogo (o xalia é o controle de janelas pelo gamepad)
_AJUDANTES = re.compile(r"(wineserver|services|explorer|winedevice|plugplay|rpcss|svchost|steam|conhost|tabtip|start"
                        r"|winemenubuilder|steamwebhelper|xalia|wineboot|winedbg|iexplore|rundll32|regsvr32|msiexec|dxsetup"
                        r"|\w*crash\w*|\w*redist\w*)\.exe$", re.I)
_NAO_E_JOGO = re.compile(r"(Proton|Steamworks|SteamLinuxRuntime|Steam Linux Runtime)", re.I)


def do_jogo(pid, exe=None):
    """Este processo faz parte de um jogo (o próprio, ou o Wine/Proton que o roda)?"""
    if exe is None:
        try:
            exe = os.readlink(f"/proc/{pid}/exe")
        except OSError:
            return False
    return "/steamapps/common/" in exe or re.match(r"wine(server|64)?(-preloader)?$", os.path.basename(exe)) is not None


def nome_do_jogo(pid, arg0=""):
    """O nome da pasta do jogo na Steam, que o Proton recebe; sem ele, o do executável."""
    amb = _ler(f"/proc/{pid}/environ")
    m = re.search(r"(?:^|\0)STEAM_COMPAT_INSTALL_PATH=[^\0]*?/([^/\0]+)/?(?:\0|$)", amb) \
        or re.search(r"steamapps[\\/]common[\\/]([^\\/]+)[\\/]", arg0)
    if m and not _NAO_E_JOGO.match(m.group(1)):
        return m.group(1)
    return re.split(r"[\\/]", arg0)[-1]


def _procurar_jogo():
    """Conta só o que é jogo de verdade: um executável dentro de steamapps/common (jogos nativos da Steam) ou um .exe
    rodando pelo Wine/Proton (o processo é o wine-preloader). Texto de comando com ".exe" no meio (um editor, um
    terminal) não conta. Entre vários (lançador, anticheat, jogo), vale o que ocupa mais memória."""
    achados = []
    for d in glob.glob("/proc/[0-9]*"):
        try:
            exe = os.readlink(d + "/exe")
            if not do_jogo(0, exe):
                continue
            argv = open(d + "/cmdline", "rb").read().split(b"\0")
            mem = int(open(d + "/statm").read().split()[1])
        except (OSError, ValueError, IndexError):
            continue
        pid, arg0 = int(d[6:]), argv[0].decode(errors="replace") if argv and argv[0] else ""
        m = re.search(r"/steamapps/common/([^/]+)/", exe)
        if m and not _NAO_E_JOGO.match(m.group(1)):
            achados.append((mem, pid, m.group(1)))
        elif re.search(r"wine(64)?(-preloader)?$", os.path.basename(exe)) and arg0.lower().endswith(".exe") \
                and not _AJUDANTES.search(arg0):
            achados.append((mem, pid, nome_do_jogo(pid, arg0)))
    if not achados:
        return "", 0
    _mem, pid, nome = max(achados)
    return nome, pid


# ---------------------------------------------------------------- fechar o jogo travado (Ctrl+Alt+K, duas vezes)
SEGUNDA_VEZ = 3.0           # segundos para apertar de novo


def _familia(pid):
    """(pasta do jogo na Steam, pasta do Wine/Proton dele): o que reconhece os processos deste jogo, e só deste."""
    try:
        exe = os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return None
    m = re.search(r"/steamapps/common/([^/]+)/", exe)
    amb = dict(x.split("=", 1) for x in _ler(f"/proc/{pid}/environ").split("\0") if "=" in x)
    return (m.group(1) if m and not _NAO_E_JOGO.match(m.group(1)) else "",
            amb.get("STEAM_COMPAT_DATA_PATH") or amb.get("WINEPREFIX") or "")


def _da_familia(pasta, prefixo):
    """Os processos vivos do jogo: o próprio, o anticheat, o lançador, o wineserver... Nunca a Steam nem outro jogo."""
    achados = []
    for d in glob.glob("/proc/[0-9]*"):
        pid = int(d[6:])
        try:
            if os.stat(d).st_uid != os.getuid() or not do_jogo(pid) \
                    or open(d + "/stat").read().rsplit(")", 1)[1].split()[0] in "ZX":
                continue
        except (OSError, IndexError):
            continue
        f = _familia(pid)
        if f and ((pasta and f[0] == pasta) or (prefixo and f[1] == prefixo)
                  or (not pasta and not f[0] and f[1] == prefixo)):
            achados.append(pid)
    return achados


def fechar_jogo(pid):
    """Pede para fechar e, em 2,5 s, encerra à força o que sobrou. Devolve os processos que nem assim saíram."""
    f = _familia(pid)
    if not f:
        return []
    for sinal, espera in ((signal.SIGTERM, 2.5), (signal.SIGKILL, 3.0)):
        fim = time.monotonic() + espera
        avisados = set()
        while True:
            vivos = _da_familia(*f)
            if not vivos:
                return []
            for p in vivos:
                if p not in avisados:       # também os que o jogo abriu enquanto fechava
                    avisados.add(p)
                    try:
                        os.kill(p, sinal)
                    except OSError:
                        pass
            if time.monotonic() > fim:
                break
            time.sleep(.1)
    return _da_familia(*f)


def _esperar_soltar(tecla=b"k", limite=3.0):
    """Segurar a tecla repete o atalho: só conta quando ela é solta, para isso não valer como "duas vezes"."""
    try:
        x = C.CDLL("libX11.so.6")
        x.XOpenDisplay.restype = C.c_void_p
        x.XStringToKeysym.restype = C.c_ulong
        tela = x.XOpenDisplay(None)
        if not tela:
            return
        cod = x.XKeysymToKeycode(C.c_void_p(tela), C.c_ulong(x.XStringToKeysym(tecla))) & 0xff
        mapa, fim = (C.c_ubyte * 32)(), time.monotonic() + limite
        while time.monotonic() < fim:
            x.XQueryKeymap(C.c_void_p(tela), mapa)
            if not mapa[cod // 8] >> (cod % 8) & 1:
                break
            time.sleep(.02)
        x.XCloseDisplay(C.c_void_p(tela))
    except (OSError, AttributeError):
        pass


def atalho_fechar_jogo():
    def avisar(titulo, texto, icone="applications-games"):
        try:
            subprocess.run(["notify-send", "-a", "Control Center", "-i", icone, "-t", "4000", titulo, texto],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            pass

    os.makedirs(DADOS, exist_ok=True)
    with open(os.path.join(os.environ.get("XDG_RUNTIME_DIR") or DADOS, "otimizador-mint-fechar-jogo"), "a+") as marca:
        try:
            fcntl.flock(marca, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return "repetido"           # a tecla segurada, ou o jogo já está sendo fechado
        _esperar_soltar()
        nome, pid = jogo_processo()
        if not pid:
            avisar("Nenhum jogo aberto", "Não há o que fechar.")
            return "sem jogo"
        marca.seek(0)
        antes = marca.read().split()
        agora = time.monotonic()
        segunda = len(antes) == 2 and antes[0] == str(pid) and 0 <= agora - float(antes[1]) <= SEGUNDA_VEZ
        marca.seek(0)
        marca.truncate()
        if segunda:
            marca.flush()
            restou = fechar_jogo(pid)
        else:
            marca.write(f"{pid} {agora}")
    if not segunda:
        avisar(f"Fechar {nome}?", "Aperte Ctrl+Alt+K de novo em 3 segundos. O que não foi salvo no jogo se perde.")
        return "primeira"
    if restou:
        avisar(f"{nome} não fechou", "Ele está preso no sistema. Salve o que der e reinicie o PC pelo menu.",
               "dialog-warning")
        return "preso"
    avisar(f"{nome} foi fechado", "Ele foi encerrado à força, junto com o que o Proton abriu.")
    return "fechado"


def ler_regras(caminho=REGRAS_CONF):
    try:
        with open(caminho) as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _tarefas(pid):
    return [int(t) for t in os.listdir(f"/proc/{pid}/task")] if os.path.isdir(f"/proc/{pid}/task") else []


def _io(tid, classe, nivel=4):
    """Prioridade no disco de uma thread (0 = a do sistema, 2 = normal, 3 = só com o disco livre), sem abrir o ionice."""
    import ctypes
    import platform
    num = {"x86_64": 251, "aarch64": 30}.get(platform.machine())
    if num:
        ctypes.CDLL(None, use_errno=True).syscall(num, 1, tid, (classe << 13) | (nivel if classe == 2 else 0))


def _prioridade(pid, nice, io_idle):
    """Põe todas as threads do processo nesta prioridade; as que já estão nela não são tocadas."""
    for t in _tarefas(pid) or [pid]:
        try:
            if os.getpriority(os.PRIO_PROCESS, t) != nice:
                os.setpriority(os.PRIO_PROCESS, t, nice)
                _io(t, 3 if io_idle else 0)
        except OSError:
            pass


# ---- prioridade máxima para o jogo
# nice -10 dá ao jogo nove vezes a fatia de um programa comum. Mais que isso (-20) deixaria o som, o mouse e a tela sem
# vez quando o processador enche, e o jogo travaria junto.
NICE_JOGO = 10
PESO_GRUPO, PESO_TOPO = 1000, 300       # o padrão de todo grupo do systemd é 100
CGROUP = "/sys/fs/cgroup"


class PrioridadeJogo:
    """(root) Sobe o jogo e tudo que o Wine/Proton roda para ele, e devolve quando o jogo fecha.

    O nice só vale entre programas do mesmo grupo do systemd; contra os dos outros grupos quem manda é o cpu.weight.
    Por isso sobem os dois. O peso de antes fica em /run, para voltar mesmo se o serviço cair no meio."""

    def __init__(self):
        self.pesos = {}
        try:
            with open(PRIO_ESTADO) as f:
                self.pesos = json.load(f)
        except (OSError, ValueError):
            pass
        self.devolver()

    def subir(self, pid_jogo):
        n = 0
        for d in glob.glob("/proc/[0-9]*"):
            pid = int(d[6:])
            if not do_jogo(pid):
                continue
            for t in _tarefas(pid):
                try:
                    atual = os.getpriority(os.PRIO_PROCESS, t)
                    # thread nova herda a prioridade de quem a criou; a que o jogo deixou mais leve continua mais leve
                    if atual > -NICE_JOGO // 2:
                        os.setpriority(os.PRIO_PROCESS, t, max(-20, atual - NICE_JOGO))
                        _io(t, 2, 0)
                    n += 1
                except OSError:
                    pass
        self._grupos(pid_jogo)
        return n

    def _grupos(self, pid):
        m = re.search(r"^0::(/.+)$", _ler(f"/proc/{pid}/cgroup"), re.M)
        if not m:
            return
        partes, caminho = m.group(1).strip("/").split("/"), CGROUP
        for i, p in enumerate(partes):
            caminho += "/" + p
            arq, peso = caminho + "/cpu.weight", PESO_TOPO if i == 0 else PESO_GRUPO
            atual = _ler(arq)
            if atual.isdigit() and int(atual) < peso:
                if arq not in self.pesos:
                    self.pesos[arq] = int(atual)
                    with open(PRIO_ESTADO, "w") as f:
                        json.dump(self.pesos, f)
                self._gravar(arq, peso)

    @staticmethod
    def _gravar(arq, valor):
        try:
            with open(arq, "w") as f:
                f.write(str(valor))
        except OSError:
            pass

    def devolver(self, com_threads=False):
        """O peso dos grupos volta ao de antes. com_threads: o jogo ainda está aberto e a opção foi desligada."""
        if com_threads:
            for d in glob.glob("/proc/[0-9]*"):
                if do_jogo(int(d[6:])):
                    for t in _tarefas(int(d[6:])):
                        try:
                            atual = os.getpriority(os.PRIO_PROCESS, t)
                            if atual <= -NICE_JOGO // 2:
                                os.setpriority(os.PRIO_PROCESS, t, atual + NICE_JOGO)
                                _io(t, 0)
                        except OSError:
                            pass
        for arq, valor in self.pesos.items():
            self._gravar(arq, valor)
        self.pesos = {}
        try:
            os.remove(PRIO_ESTADO)
        except OSError:
            pass


# o nome que a pessoa conhece -> o nome do processo, quando são diferentes
APELIDOS = {"harpy": "navegador-leve", "google chrome": "chrome", "vs code": "code", "vscode": "code",
            "obs studio": "obs", "discord": "discord", "microsoft edge": "msedge"}


def servico_regras():
    """(root) A cada 5 s: com um jogo aberto, ele sobe de prioridade (se ligado) e os programas das regras descem; quando
    fecha, tudo volta."""
    mexidos = {}       # pid -> nice de antes
    prio, subiu = PrioridadeJogo(), False

    def devolver(*_):
        for pid, nice in mexidos.items():
            _prioridade(pid, nice, False)
        if subiu:
            prio.devolver(com_threads=True)
        try:
            os.remove(REGRAS_ESTADO)
        except OSError:
            pass
        sys.exit(0)
    signal.signal(signal.SIGTERM, devolver)
    while True:
        regras = [r for r in ler_regras() if r.get("ativa", True)]
        maxima = os.path.exists(PRIO_LIGADA)
        jogo, pid_jogo = jogo_processo() if regras or maxima else ("", 0)
        alvos, threads = {}, 0
        if jogo and maxima:
            threads, subiu = prio.subir(pid_jogo), True
        elif subiu:
            prio.devolver(com_threads=bool(jogo))
            subiu = False
        if jogo and regras:
            nomes = {r["programa"].lower() for r in regras}
            nomes |= {APELIDOS[n] for n in nomes if n in APELIDOS}
            for d in glob.glob("/proc/[0-9]*"):
                nome = _ler(d + "/comm").lower()
                if nome and any(nome == n or nome.startswith(n) for n in nomes) and not do_jogo(int(d[6:])):
                    alvos[int(d[6:])] = nome
        for pid in list(mexidos):
            if pid not in alvos:
                if os.path.isdir(f"/proc/{pid}"):
                    _prioridade(pid, mexidos[pid], False)
                del mexidos[pid]
        for pid in alvos:
            if pid not in mexidos:
                try:
                    mexidos[pid] = os.getpriority(os.PRIO_PROCESS, pid)
                except OSError:
                    continue
            _prioridade(pid, 15, True)          # de novo a cada volta: pega as threads novas
        try:
            with open(REGRAS_ESTADO + ".tmp", "w") as f:
                json.dump({"jogo": jogo, "baixados": sorted(set(alvos.values())), "threads": threads, "t": int(time.time())}, f)
            os.replace(REGRAS_ESTADO + ".tmp", REGRAS_ESTADO)
        except OSError:
            pass
        time.sleep(5)


def estado_regras():
    try:
        with open(REGRAS_ESTADO) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# ================================================================ serviços do app em segundo plano
SERVICOS_FUNDO = [
    # chave, nome, o que faz, como achar o processo (texto do comando), unidade, item que desliga, pausa no jogo?
    ("ventoinhas", "Controle das ventoinhas", "Segue a curva das ventoinhas a cada 2 segundos. Não pausa nos jogos: "
     "é ele que esfria o PC. Desligado, as ventoinhas voltam ao controle do BIOS e da placa de vídeo.",
     "ventoinhas.py --servico", "otimizador-mint-ventoinhas.service", "ventoinhasoff", False),
    ("temphist", "Histórico de temperaturas", "Grava as temperaturas a cada 30 segundos e avisa se esquentar demais. "
     "É ele que percebe o jogo abrir e pausa os outros.",
     "ferramentas.py --gravar", "otimizador-mint-temperaturas.service", "temphistoff", True),
    ("bandeja", "Ícone na bandeja", "Lê as temperaturas a cada 5 segundos para o ícone perto do relógio.",
     "bandeja.py", "", "bandejaoff", True),
    ("headset", "Som no headset sem fio", "Pergunta ao receptor a cada 2 segundos se o headset ligou e troca a saída de som.",
     "headset.py --vigiar", "otimizador-mint-headset.service", "headsetoff", False),
    ("guardiao", "Guardião dos ajustes", "Confere os ajustes a cada 20 minutos e reaplica o que parou de valer. Roda "
     "uns segundos e para.", "", "otimizador-mint-guardiao.timer", "guardiaooff", True),
    ("regras", "Prioridades durante os jogos", "Sobe a prioridade do jogo e baixa a dos programas das suas regras "
     "enquanto ele está aberto (confere a cada 5 segundos).", "controle.py --regras", "otimizador-mint-regras.service", "regrasoff", False),
    ("wifi", "Wi-Fi sem economia de energia", "Confere a cada 15 segundos se o Wi-Fi voltou a economizar energia "
     "(o que deixa a conexão lenta) e desliga a economia.", "/sys/class/net/*/wireless", "otimizador-wifi.service",
     "wifioff", False),
    ("psd", "Perfil dos navegadores na RAM", "Guarda o perfil dos navegadores na RAM e copia para o disco a cada "
     "hora.", "", "psd.service", "psdoff", False),
]


def _ativo(unidade):
    if not unidade:
        return None
    usuario = unidade.startswith("psd") or "temperaturas" in unidade or "headset" in unidade
    cmd = ["systemctl"] + (["--user"] if usuario else []) + ["is-active", unidade]
    return subprocess.run(cmd, capture_output=True, text=True).stdout.strip() == "active"


def servicos_fundo():
    """[{chave, nome, texto, ligado, ram, cpu_pct, desligar, pausa}] dos serviços do app que estão instalados."""
    import psutil
    procs = []
    for p in psutil.process_iter(["pid", "name", "cmdline", "memory_info", "cpu_times", "create_time"]):
        try:
            if (p.info["name"] or "").startswith(("python", "sh")):    # o serviço é python ou sh, não um terminal
                procs.append((" ".join(p.info["cmdline"] or []), p.info))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    r = []
    for chave, nome, texto, busca, unidade, desligar, pausa in SERVICOS_FUNDO:
        meus = [i for c, i in procs if busca and busca in c] if busca else []
        ligado = _ativo(unidade)
        if chave == "bandeja":
            ligado = bool(meus) or os.path.exists(os.path.join(CASA, ".config/autostart/control-center-fh-bandeja.desktop"))
        if ligado is False and not meus:
            if not (unidade and os.path.exists(f"/etc/systemd/system/{unidade}") or
                    os.path.exists(os.path.join(CASA, ".config/systemd/user", unidade or "-"))):
                continue                      # não instalado: nem aparece
        ram = sum(i["memory_info"].rss for i in meus if i.get("memory_info"))
        cpu = 0.0
        for i in meus:
            t = i.get("cpu_times")
            vida = time.time() - (i.get("create_time") or time.time())
            if t and vida > 0:
                cpu += (t.user + t.system) / vida * 100
        r.append({"chave": chave, "nome": nome, "texto": texto, "ligado": bool(ligado or meus), "ram": ram,
                  "cpu_pct": cpu, "desligar": desligar, "pausa": pausa})
    return r


# ================================================================ firewall e conexões
def firewall():
    """{instalado, ativo, entrada, regras: [texto]} pelo ufw (precisa de sudo sem senha; senão ativo=None)."""
    if not shutil.which("ufw"):
        return {"instalado": False, "ativo": False, "entrada": "", "regras": []}
    s = _sh("ufw", "status", "verbose", root=True)
    if not s:
        ativo = None
        # sem root: o arquivo de configuração diz se ele liga no boot
        if "ENABLED=yes" in _ler("/etc/ufw/ufw.conf"):
            ativo = True
        elif "ENABLED=no" in _ler("/etc/ufw/ufw.conf"):
            ativo = False
        return {"instalado": True, "ativo": ativo, "entrada": "", "regras": [], "sem_root": True}
    ativo = bool(re.search(r"Status: (active|ativo)", s))
    entrada = re.search(r"(?:Default|Padrão): (\w+) \((?:incoming|entrada)\)", s)
    regras = [l.strip() for l in s.splitlines()[s.splitlines().index("") + 1:] if l.strip() and not l.startswith(("To", "--", "Para"))] \
        if "" in s.splitlines() else []
    return {"instalado": True, "ativo": ativo, "entrada": entrada.group(1) if entrada else "", "regras": regras}


def escutando():
    """Programas que aceitam conexões vindas de fora: [{programa, porta, proto, local}] (ss -tulpn)."""
    saida = _sh("ss", "-tulpnH", root=True) or _sh("ss", "-tulpnH")
    r, vistos = [], set()
    for l in saida.splitlines():
        p = l.split()
        if len(p) < 5:
            continue
        proto, local = p[0], p[4]
        end, _, porta = local.rpartition(":")
        end = re.sub(r"%\w+$", "", end).strip("[]") or "*"
        so_aqui = end.startswith(("127.", "::1")) or end == "::1"
        prog = re.search(r'users:\(\("([^"]+)"', l)
        chave = (prog.group(1) if prog else "?", porta, proto)
        if chave in vistos:
            continue
        vistos.add(chave)
        r.append({"programa": chave[0], "porta": porta, "proto": proto, "local": so_aqui,
                  "rede_local": end.startswith(("fe80", "192.168.", "10.", "172.")), "endereco": end})
    return sorted(r, key=lambda x: (x["local"], x["programa"]))


def uso_rede(segundos=5):
    """Quanto cada programa usa de rede agora: [(programa, KB/s enviando, KB/s recebendo)] pelo nethogs (root)."""
    if not shutil.which("nethogs"):
        return None
    saida = _sh("nethogs", "-t", "-c", str(segundos + 1), "-d", "1", root=True, tempo=segundos + 15)
    ultimo = {}
    for l in saida.splitlines():
        p = l.rsplit("\t", 2)
        if len(p) == 3 and "/" in p[0]:
            try:
                ultimo[p[0]] = (float(p[1]), float(p[2]))
            except ValueError:
                pass
    r = {}
    for caminho, (env, rec) in ultimo.items():
        prog = caminho.split("/")[-3] if caminho.count("/") >= 2 else caminho
        prog = os.path.basename(caminho.rsplit("/", 2)[0]) or prog
        e, rr = r.get(prog, (0.0, 0.0))
        r[prog] = (e + env, rr + rec)
    return sorted(((k, *v) for k, v in r.items() if sum(v) > 0.05), key=lambda x: -(x[1] + x[2]))


# ================================================================ atualizações
def apt_pendentes():
    """[{pacote, de, para, tipo}] do que o apt tem para atualizar (sem baixar a lista nova)."""
    r = []
    for l in _sh("apt", "list", "--upgradable", tempo=60).splitlines():
        m = re.match(r"([^/]+)/\S+ (\S+) \S+ \[(?:atualizável de|upgradable from): ([^\]]+)\]", l)
        if m:
            pac = m.group(1)
            tipo = "driver de vídeo" if re.match(r"(nvidia|libnvidia|xserver-xorg-video-nvidia)", pac) else \
                "kernel" if re.match(r"linux-(image|headers|modules|generic)", pac) else \
                "firmware" if pac.startswith(("linux-firmware", "amd64-microcode", "intel-microcode")) else ""
            r.append({"pacote": pac, "para": m.group(2), "de": m.group(3), "tipo": tipo})
    return r


def flatpak_pendentes():
    if not shutil.which("flatpak"):
        return []
    r = []
    for l in _sh("flatpak", "remote-ls", "--updates", "--columns=name,application,version", tempo=60).splitlines():
        p = l.split("\t")
        if len(p) >= 2 and p[1]:
            r.append({"nome": p[0], "app": p[1], "versao": p[2] if len(p) > 2 else ""})
    return r


def firmware_pendentes():
    """[{aparelho, de, para, resumo}] pelo fwupd, ou None se o fwupd não estiver instalado."""
    if not shutil.which("fwupdmgr"):
        return None
    try:
        d = json.loads(_sh("fwupdmgr", "get-updates", "--json", tempo=60) or "{}")
    except ValueError:
        return []
    r = []
    for dev in d.get("Devices", []):
        for rel in dev.get("Releases", [])[:1]:
            r.append({"aparelho": dev.get("Name", "?"), "de": dev.get("Version", ""), "para": rel.get("Version", ""),
                      "resumo": re.sub(r"<[^>]+>", "", rel.get("Summary", ""))})
    return r


def driver_nvidia():
    """{versao instalada, pacote, candidata, series mais novas} do driver da NVIDIA, ou None."""
    if not shutil.which("nvidia-smi"):
        return None
    ver = _sh("nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader").strip().splitlines()
    pac = next((l.split()[1] for l in _sh("dpkg", "-l", "nvidia-driver-*").splitlines()
                if l.startswith("ii") and re.match(r"nvidia-driver-\d+", l.split()[1])), "")
    cand = ""
    if pac:
        m = re.search(r"(?:Candidato|Candidate): (\S+)", _sh("apt-cache", "policy", pac))
        cand = m.group(1) if m else ""
    atual_serie = int(re.search(r"\d+", pac).group(0)) if pac else 0
    novas = sorted({int(m) for m in re.findall(r"^nvidia-driver-(\d+)(?:-open)?\s", _sh("apt-cache", "search", "--names-only",
                                                                                         "^nvidia-driver-[0-9]+"), re.M)
                    if int(m) > atual_serie})
    return {"versao": ver[0] if ver else "", "pacote": pac, "candidata": cand, "series_novas": novas}


def timeshift():
    """{instalado, configurado, ultimo} do Timeshift. Configurado = alguém escolheu o disco dos pontos no próprio
    Timeshift. Não roda "timeshift --list" sem isso: na primeira vez ele cria a configuração sozinho."""
    if not shutil.which("timeshift"):
        return {"instalado": False, "configurado": False, "ultimo": ""}
    conf = _ler("/etc/timeshift/timeshift.json")
    disco = re.search(r'"backup_device_uuid"\s*:\s*"([^"]+)"', conf)
    configurado = bool(disco) and '"do_first_run" : "true"' not in conf
    ultimo = ""
    if configurado:
        s = _sh("timeshift", "--list", root=True, tempo=60)
        datas = re.findall(r"\d+\s+>\s+(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})", s)
        if datas:
            ultimo = datas[-1]
    return {"instalado": True, "configurado": configurado, "ultimo": ultimo}


def historico_apt(maximo=40):
    """[{quando, acao, pacotes: [..], comando}] do /var/log/apt/history.log (e dos antigos .gz), o mais novo primeiro."""
    textos = []
    for f in sorted(glob.glob("/var/log/apt/history.log*"), key=lambda x: (len(x), x)):
        try:
            textos.append(gzip.open(f, "rt", errors="replace").read() if f.endswith(".gz") else
                          open(f, errors="replace").read())
        except OSError:
            pass
    r = []
    for t in textos:
        for bloco in t.split("\n\n"):
            data = re.search(r"Start-Date: (\S+)\s+(\S+)", bloco)
            if not data:
                continue
            cmd = re.search(r"Commandline: (.+)", bloco)
            for acao, nome in (("Upgrade", "atualizou"), ("Install", "instalou"), ("Remove", "removeu"),
                               ("Purge", "removeu"), ("Downgrade", "voltou")):
                m = re.search(rf"^{acao}: (.+)$", bloco, re.M)
                if m:
                    pacs = [(p, v.replace(", automatic", "")) for p, v in
                            re.findall(r"([^\s,(]+):\S+ \(([^)]*)\)", m.group(1))]
                    r.append({"quando": f"{data.group(1)} {data.group(2)[:5]}", "acao": nome,
                              "pacotes": [p for p, _v in pacs], "versoes": pacs,
                              "comando": (cmd.group(1) if cmd else "")[:120]})
    r.sort(key=lambda x: x["quando"], reverse=True)
    return r[:maximo]


def historico_flatpak(maximo=20):
    if not shutil.which("flatpak"):
        return []
    r = []
    try:
        saida = subprocess.run(["flatpak", "history", "--columns=time,change,application,version"], capture_output=True,
                               text=True, timeout=30, env=dict(os.environ, LC_ALL="C")).stdout
    except (OSError, subprocess.TimeoutExpired):
        saida = ""
    agora = time.localtime()
    for l in saida.splitlines()[::-1]:
        p = l.split("\t")
        if len(p) >= 3 and p[1] in ("deploy install", "deploy update", "uninstall", "install", "update"):
            try:          # "Dec 28 15:20:38" (sem o ano): o ano é o atual, ou o anterior se a data ficasse no futuro
                t = time.strptime(f"{agora.tm_year} {p[0]}", "%Y %b %d %H:%M:%S")
                if time.mktime(t) > time.time() + 86400:
                    t = time.strptime(f"{agora.tm_year - 1} {p[0]}", "%Y %b %d %H:%M:%S")
                quando = time.strftime("%Y-%m-%d %H:%M", t)
            except ValueError:
                quando = p[0][:16]
            r.append({"quando": quando, "acao": {"uninstall": "removeu", "deploy install": "instalou",
                                                     "install": "instalou"}.get(p[1], "atualizou"),
                      "pacotes": [p[2]], "versoes": [(p[2], p[3] if len(p) > 3 else "")]})
        if len(r) >= maximo:
            break
    return r


# ================================================================ modo jogo
def modo_jogo_ativo():
    return os.path.exists(MODO_JOGO)


def _ativados():
    try:
        with open(os.path.join(DADOS, "ativados.txt")) as f:
            return {l.split("|")[0]: l.rstrip("\n").split("|") for l in f if "|" in l}
    except OSError:
        return {}


def modo_cpu():
    """O modo do processador que o app deixou: 'padrao', 'automatico' ou um fixo (desempenho, equilibrado, economia)."""
    fixo_tlp, fixo_serv = "/etc/tlp.d/99-zz-otimizador-governor.conf", "/etc/systemd/system/otimizador-governor.service"
    if os.path.exists(fixo_tlp) or os.path.exists(fixo_serv):
        m = re.search(r"^CPU_ENERGY_PERF_POLICY_ON_AC=(\S+)", _ler(fixo_tlp), re.M)
        epp = m.group(1) if m else ""
        if not epp:
            m = re.search(r"echo (performance|balance_performance|power) ", _ler(fixo_serv))
            epp = m.group(1) if m else ""
        return {"performance": "desempenho", "power": "economia"}.get(epp, "equilibrado")
    if os.path.exists("/etc/systemd/system/otimizador-cpu.service") or os.path.exists("/etc/tlp.d/99-otimizador-cpu.conf"):
        return "automatico"
    return "padrao"


def itens_modo_cpu(modo):
    """Os itens do script que deixam o processador no modo pedido (os mesmos que a página Processador usa)."""
    if modo == "padrao":
        return ["cpufixooff", "cpuoff"]
    if modo == "automatico":
        return ["cpufixooff", "cpu"]
    return [f"cpufixo={modo}"]


# (chave, nome, o que faz, ligada de fábrica?)
MODO_PARTES = [
    ("cpu", "Processador no máximo", "O clock fica alto o tempo todo, sem descansar entre uma cena e outra.", True),
    ("ventoinhas", "Ventoinhas em outro perfil", "Troca o perfil enquanto você joga; as suas curvas voltam depois.", True),
    ("gpu", "Placa de vídeo sem limite de energia", "Tira o limite que você tiver posto na página Placa de vídeo.", True),
    ("notificacoes", "Silenciar as notificações", "Nenhum aviso aparece por cima do jogo.", False),
    ("brilho", "Brilho do monitor no ajuste Jogo", "O ajuste é o de Saúde dos componentes > Monitores. Leva alguns "
     "segundos.", False),
    ("tarefas", "Segurar as tarefas de fundo", "Atualizações automáticas, índice de arquivos, TRIM e manutenção esperam o "
     "jogo fechar. O que já começou termina.", False),
    ("fps", "Limitar o FPS", "Jogo mais constante, com menos calor e barulho. Só vale em jogo aberto com o MangoHud "
     "(mangohud %command% na Steam).", False),
    ("xray", "Abrir o XRay", "No segundo monitor, sem tirar o foco do jogo.", False),
]
CONFIG_APP = os.path.join(os.path.expanduser("~"), ".config", "otimizador-mint.json")


def _config_app():
    try:
        with open(CONFIG_APP) as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def relatorio_auto():
    """A opção "mostrar o relatório quando o jogo fechar" (página Jogos), ligada de fábrica."""
    return bool(_config_app().get("relatorio_auto", True))


def perfis_jogos():
    """{nome do jogo: escolha do modo jogo só para ele}."""
    p = _config_app().get("modo_jogo_jogos")
    return {k: v for k, v in p.items() if isinstance(v, dict)} if isinstance(p, dict) else {}


def tem_perfil(jogo):
    return bool(jogo) and jogo in perfis_jogos()


def jogos_conhecidos():
    """Os jogos que podem ter perfil: os que o XRay já viu, os instalados na Steam e o aberto agora."""
    import sessao
    nomes = {j for j, _s in sessao.tempo_jogado()["jogos"]} | set(perfis_jogos()) | {jogo_aberto()}
    casa = os.path.expanduser("~")
    for base in (".steam/steam", ".local/share/Steam", ".var/app/com.valvesoftware.Steam/.local/share/Steam"):
        vdf = _ler(os.path.join(casa, base, "steamapps", "libraryfolders.vdf"))
        for pasta in {os.path.join(casa, base)} | set(re.findall(r'"path"\s+"([^"]+)"', vdf)):
            nomes |= {os.path.basename(d) for d in glob.glob(os.path.join(glob.escape(pasta), "steamapps", "common", "*"))
                      if os.path.isdir(d)}
    return sorted((n for n in nomes if n and not _NAO_E_JOGO.match(n)), key=str.lower)


def modo_jogo_config(jogo=""):
    """O que a pessoa escolheu: {parte: ligada?, "perfil": das ventoinhas, "fps_max"}. Com um jogo que tem perfil
    próprio, a escolha é a dele."""
    salvo = perfis_jogos().get(jogo) if jogo else None
    if salvo is None:
        salvo = _config_app().get("modo_jogo")
    salvo = salvo if isinstance(salvo, dict) else {}
    c = {k: bool(salvo.get(k, padrao)) for k, _n, _d, padrao in MODO_PARTES}
    c["perfil"] = salvo.get("perfil") if salvo.get("perfil") in ("silencioso", "equilibrado", "desempenho", "maximo") \
        else "desempenho"
    try:
        c["fps_max"] = max(20, min(500, int(salvo.get("fps_max", 60))))
    except (TypeError, ValueError):
        c["fps_max"] = 60
    return c


def modo_jogo_salvar(c, jogos=None):
    """Grava a escolha geral e, se vier, a de cada jogo."""
    cfg = _config_app()
    cfg["modo_jogo"] = c
    if jogos is not None:
        cfg["modo_jogo_jogos"] = jogos
    with open(CONFIG_APP, "w") as f:
        json.dump(cfg, f)


MANGOHUD_CONF = os.path.join(os.path.expanduser("~"), ".config", "MangoHud", "MangoHud.conf")
MARCA_FPS = "# limite de FPS do modo jogo do Control Center: sai sozinho quando ele desliga"


def limite_fps(valor):
    """Põe (ou, com None, tira) o limite no MangoHud, que relê o arquivo com o jogo aberto. Só mexe nas linhas que são
    daqui; sem configuração nenhuma, cria uma que limita sem mostrar nada na tela. Devolve False sem o MangoHud."""
    try:
        with open(MANGOHUD_CONF) as f:
            texto = f.read()
    except OSError:
        texto = ""
    linhas = texto.splitlines()
    if MARCA_FPS in linhas:
        i = linhas.index(MARCA_FPS)
        fim = i + 1
        while fim < len(linhas) and re.match(r"(no_display|fps_limit=\d+)$", linhas[fim]):
            fim += 1
        del linhas[i:fim]
    if valor is not None:
        if not shutil.which("mangohud"):
            return False
        linhas += [MARCA_FPS] + ([] if any(x.strip() for x in linhas) else ["no_display"]) + [f"fps_limit={int(valor)}"]
    novo = "\n".join(linhas) + ("\n" if linhas else "")
    try:
        if novo.strip():
            if novo != texto:
                os.makedirs(os.path.dirname(MANGOHUD_CONF), exist_ok=True)
                with open(MANGOHUD_CONF, "w") as f:       # no mesmo arquivo: é ele que o MangoHud vigia
                    f.write(novo)
        elif os.path.exists(MANGOHUD_CONF):
            os.remove(MANGOHUD_CONF)
    except OSError:
        return False
    return True


def servico_ventoinhas():
    return os.path.exists("/etc/systemd/system/otimizador-mint-ventoinhas.service")


def modo_jogo_resumo(c=None):
    """O que o modo jogo faz com a escolha de agora, numa frase curta."""
    c = c or modo_jogo_config()
    perfil = {"silencioso": "Silencioso", "equilibrado": "Equilibrado", "desempenho": "Desempenho",
              "maximo": "Máximo"}[c["perfil"]]
    textos = {"cpu": "processador no máximo", "ventoinhas": f"ventoinhas em {perfil}",
              "gpu": "placa sem limite de energia", "notificacoes": "sem notificações", "brilho": "brilho de jogo", "tarefas": "tarefas de fundo esperando",
              "fps": f"FPS em até {c['fps_max']}",
              "xray": "XRay aberto"}
    partes = [textos[k] for k, *_ in MODO_PARTES if c[k]]
    if not partes:
        return "Nada escolhido: clique em Personalizar"
    t = ", ".join(partes[:-1]) + (" e " if len(partes) > 1 else "") + partes[-1]
    return t[0].upper() + t[1:]


def modo_jogo_situacao(chave):
    """Por que uma parte não mudaria nada neste PC agora, ou ''."""
    if chave == "ventoinhas" and not servico_ventoinhas():
        return "Hoje não muda nada: o controle das ventoinhas está desligado (ligue na página Ventoinhas e RGB)."
    if chave == "gpu":
        ps = [g for g in gpus() if g.get("max_w")]
        if not ps:
            return "Hoje não muda nada: nenhuma placa com limite ajustável."
        if all(g["limite_w"] >= g["max_w"] - 0.5 for g in ps):
            return f"Hoje não muda nada: a sua placa já está no máximo ({ps[0]['max_w']:.0f} W)."
    if chave == "cpu" and modo_cpu() == "desempenho":
        return "Hoje não muda nada: o processador já está em Desempenho máximo."
    if chave == "brilho" and not shutil.which("ddcutil"):
        return "Precisa do ddcutil: abra o Brilho e contraste uma vez, no cartão dos monitores."
    if chave == "fps" and not shutil.which("mangohud"):
        return "Precisa do MangoHud: ligue em Ajustes para jogos, na página Jogos."
    if chave == "notificacoes" and not shutil.which("xfconf-query"):
        return "Só funciona no XFCE."
    return ""


def modo_jogo_antes():
    """O estado guardado quando o modo jogo foi ligado."""
    try:
        with open(MODO_JOGO) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"cpu": "automatico"}


# ================================================================ relatório do PC
def _esc(x):
    return html.escape(str(x if x is not None else ""))


def relatorio(arquivo, esconder_serie=True, avisar=lambda etapa: None):
    """Gera o relatório do PC (HTML, uma página só, pronto para imprimir em PDF). Devolve o caminho."""
    import saude_componentes as sc
    import saude_discos as sd
    import ferramentas as fe
    avisar("Lendo os componentes")
    comps = sc.ler()
    avisar("Lendo os discos")
    discos = sd.ler()
    hist = fe.historico(48)
    bench = fe.bench_historico()
    dmi = lambda f: _ler(f"/sys/class/dmi/id/{f}")                       # noqa: E731
    so = re.search(r'PRETTY_NAME="([^"]+)"', _ler("/etc/os-release"))
    fab = re.sub(r",? (Technology Co\., Ltd\.|Co\., Ltd\.|Inc\.|Corporation)$", "", dmi("board_vendor"))
    produto = dmi("product_name")
    genericos = ("To be filled by O.E.M.", "System Product Name", "Default string", "")
    computador = (f"placa-mãe {fab} {dmi('board_name')}" if produto in genericos or produto == dmi("board_name")
                  else f"{dmi('sys_vendor')} {produto} · placa-mãe {fab} {dmi('board_name')}")
    serie_re = re.compile(r"(n[ºo°]\s*de\s*série|serial|S/N)[\s:]*\S+", re.I)

    def limpo(t):
        t = str(t or "")
        return serie_re.sub(r"\1 (escondido)", t) if esconder_serie else t
    cor = {"ok": "#16a34a", "info": "#0891b2", "atencao": "#d97706", "critico": "#dc2626"}
    nome_nivel = {"ok": "Saudável", "info": "Saudável", "atencao": "Atenção", "critico": "Crítico"}
    partes = []
    partes.append(f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<title>Relatório do PC: {_esc(computador)}</title>
<style>
body {{ font-family: 'Inter', 'Ubuntu', 'DejaVu Sans', sans-serif; color: #0f172a; margin: 32px auto; max-width: 960px;
       line-height: 1.45; font-size: 14px; }}
h1 {{ font-size: 26px; margin: 0 0 4px; }} h2 {{ font-size: 18px; margin: 28px 0 10px; border-bottom: 2px solid #22c8f0;
       padding-bottom: 4px; }}
.sub {{ color: #475569; }} .cartao {{ border: 1px solid #e2e8f0; border-radius: 12px; padding: 14px 16px; margin: 10px 0;
       page-break-inside: avoid; }}
.cab {{ display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }}
.titulo {{ font-weight: 700; font-size: 15px; }} .selo {{ font-weight: 700; font-size: 12px; padding: 2px 10px;
       border-radius: 999px; color: white; white-space: nowrap; }}
table {{ border-collapse: collapse; width: 100%; margin-top: 8px; }} td, th {{ padding: 4px 8px; border-bottom: 1px solid #f1f5f9;
       text-align: left; vertical-align: top; }} th {{ color: #475569; font-weight: 600; }}
.metricas {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }}
.m {{ background: #f8fafc; border-radius: 8px; padding: 6px 10px; min-width: 120px; }}
.m b {{ display: block; font-size: 15px; }} .m span {{ color: #64748b; font-size: 11px; }}
.rodape {{ margin-top: 30px; color: #64748b; font-size: 12px; }}
@media print {{ body {{ margin: 12mm; }} }}
</style></head><body>
<h1>Relatório do PC</h1>
<div class="sub">{_esc(computador)} · {_esc(so.group(1) if so else 'Linux')} · kernel {_esc(os.uname().release)}<br>
Gerado em {time.strftime('%d/%m/%Y às %H:%M')} pelo Control Center</div>""")
    partes.append("<h2>Resumo</h2><table><tr><th>Componente</th><th>Estado</th><th></th></tr>")
    for c in comps:
        partes.append(f"<tr><td>{_esc(limpo(c['titulo']))}</td><td style='color:{cor.get(c['nivel'], '#333')};"
                      f"font-weight:700'>{nome_nivel.get(c['nivel'], c['nivel'])}</td><td>{_esc(limpo(c['resumo']))}</td></tr>")
    for d in discos:
        partes.append(f"<tr><td>{_esc(d['modelo'])}</td><td style='color:{cor.get(d['nivel'], '#333')};"
                      f"font-weight:700'>{nome_nivel.get(d['nivel'], d['nivel'])}</td><td>{_esc(d.get('resumo', ''))}</td></tr>")
    partes.append("</table><h2>Componentes</h2>")
    for c in comps:
        partes.append(f"<div class='cartao'><div class='cab'><span class='titulo'>{_esc(limpo(c['titulo']))}</span>"
                      f"<span class='selo' style='background:{cor.get(c['nivel'], '#333')}'>"
                      f"{nome_nivel.get(c['nivel'], '')}</span></div><div class='sub'>{_esc(limpo(c['sub']))}"
                      + (f" · {_esc(limpo(c['ident']))}" if c.get("ident") and not esconder_serie else "")
                      + "</div><div class='metricas'>")
        for m in c["metricas"]:
            partes.append(f"<div class='m'><span>{_esc(m['titulo'])}</span><b>{_esc(m['valor'])}</b>"
                          f"<span>{_esc(m['sub'])}</span></div>")
        partes.append("</div>")
        if c.get("itens"):
            partes.append("<table>")
            for it in c["itens"]:
                partes.append(f"<tr><td style='width:34%'>{_esc(limpo(it['titulo']))}</td><td><b>{_esc(limpo(it['valor']))}"
                              f"</b></td></tr>")
            partes.append("</table>")
        partes.append("</div>")
    partes.append("<h2>Discos</h2>")
    for d in discos:
        partes.append(f"<div class='cartao'><div class='cab'><span class='titulo'>{_esc(d['modelo'])}</span>"
                      f"<span class='selo' style='background:{cor.get(d['nivel'], '#333')}'>"
                      f"{nome_nivel.get(d['nivel'], '')}</span></div><div class='sub'>{_esc(d.get('tipo', ''))}"
                      f"{'' if esconder_serie else ' · nº de série ' + _esc(d.get('serial', ''))}</div><table>")
        for it in d.get("itens", [])[:18]:
            partes.append(f"<tr><td style='width:34%'>{_esc(it.get('titulo', ''))}</td><td><b>{_esc(it.get('valor', ''))}</b>"
                          "</td></tr>")
        partes.append("</table></div>")
    if hist:
        cpu = [v for _t, v, _g, _b in hist if v is not None]
        gpus_h = {}
        for _t, _v, g, _b in hist:
            for n, v in g.items():
                gpus_h.setdefault(n, []).append(v)
        partes.append("<h2>Temperaturas (últimas 48 horas)</h2><table><tr><th>Peça</th><th>Máxima</th><th>Média</th></tr>")
        if cpu:
            partes.append(f"<tr><td>Processador</td><td>{max(cpu):.0f} °C</td><td>{sum(cpu) / len(cpu):.0f} °C</td></tr>")
        for n, vs in gpus_h.items():
            partes.append(f"<tr><td>{_esc(n)}</td><td>{max(vs):.0f} °C</td><td>{sum(vs) / len(vs):.0f} °C</td></tr>")
        partes.append("</table>")
    if bench:
        partes.append("<h2>Benchmarks</h2><table><tr><th>Quando</th><th>1 núcleo</th><th>Todos os núcleos</th>"
                      "<th>Memória</th><th>Placa de vídeo</th></tr>")
        for b in reversed(bench[-8:]):
            partes.append(f"<tr><td>{time.strftime('%d/%m/%Y %H:%M', time.localtime(b['t']))}</td>"
                          f"<td>{b.get('um', 0):.0f} MB/s</td><td>{b.get('todos', 0):.0f} MB/s</td>"
                          f"<td>{b.get('ram', 0):.1f} GB/s</td><td>{_esc(b.get('gpu', '—'))} "
                          f"{_esc(b.get('gpu_nome', ''))}</td></tr>")
        partes.append("</table>")
    ativos = sorted(_ativados())
    if ativos:
        partes.append(f"<h2>Ajustes do Control Center ligados</h2><p>{_esc(', '.join(ativos))}</p>")
    partes.append("<div class='rodape'>Control Center · By Felipe Herrmann · "
                  + ("números de série escondidos" if esconder_serie else "com números de série") + "</div></body></html>")
    os.makedirs(os.path.dirname(arquivo) or ".", exist_ok=True)
    with open(arquivo, "w") as f:
        f.write("\n".join(partes))
    return arquivo


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--gpu-aplicar"]:
        try:
            cfg = json.load(open(GPU_CONF))
        except (OSError, ValueError):
            cfg = {}
        erros = gpu_aplicar(cfg)
        print("\n".join(erros) or "ok")
        sys.exit(1 if erros else 0)
    elif a[:1] == ["--gpu-padrao"]:
        erros = gpu_padrao()
        print("\n".join(erros) or "ok")
        sys.exit(1 if erros else 0)
    elif a[:1] == ["--gpu-testar"] and len(a) >= 5:
        cfg = {a[1]: {"watts": float(a[2]) if a[2] != "-" else None, "clock": int(a[3]) if a[3] != "-" else None,
                      "mem": int(a[4]) if a[4] != "-" else None}}
        erros = gpu_aplicar(cfg)
        print("\n".join(erros) or "ok")
        sys.exit(1 if erros else 0)
    elif a[:1] == ["--regras"]:
        servico_regras()
    elif a[:1] == ["--fechar-jogo"]:
        print(atalho_fechar_jogo())
    elif a[:1] == ["--relatorio"] and len(a) >= 2:
        print(relatorio(a[1], esconder_serie="--com-serie" not in a))
    else:
        for g in gpus():
            print(g)
        print("jogo aberto:", jogo_aberto() or "nenhum")
        print("firewall:", firewall())
