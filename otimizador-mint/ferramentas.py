#!/usr/bin/env python3
"""Control Center FH: ferramentas extras da Saúde dos componentes.

Histórico de temperaturas (com alerta), brilho do monitor pelo DDC/CI, benchmark rápido, controle de jogo,
autonomia da bateria e câmeras. Só a parte que lê e mede; as janelas ficam em ferramentas_gui.py.

    python3 ferramentas.py --gravar        grava as temperaturas a cada 30 s (o serviço do usuário roda isto)
    python3 ferramentas.py --bench         roda o benchmark do processador e da memória no terminal
"""
import array
import fcntl
import glob
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import saude_componentes as sc   # noqa: E402

DADOS = os.path.join(os.path.expanduser("~"), ".local", "share", "otimizador-mint")
HIST = os.path.join(DADOS, "temperaturas.csv")
BENCH = os.path.join(DADOS, "benchmarks.json")
CONFIG = os.path.join(os.path.expanduser("~"), ".config", "otimizador-mint")
BRILHO = os.path.join(CONFIG, "brilho.json")
INTERVALO = 30            # segundos entre duas leituras do histórico
GUARDAR_H = 48            # horas que o histórico guarda
ALERTA_PAUSA = 15 * 60    # o mesmo alerta não repete antes disso
UNIDADE = "otimizador-mint-temperaturas.service"
APP_CONFIG = os.path.join(os.path.expanduser("~"), ".config", "otimizador-mint.json")


def _pasta_pausa():
    run = f"/run/user/{os.getuid()}"
    return run if os.path.isdir(run) else os.path.join(os.path.expanduser("~"), ".cache")


PAUSA = os.path.join(_pasta_pausa(), "ccfh-pausa-jogo")    # existe enquanto um jogo está aberto: os serviços param


def pausar_nos_jogos():
    """A opção "pausar os serviços durante os jogos" (ligada por padrão)."""
    try:
        with open(APP_CONFIG) as f:
            return json.load(f).get("pausar_jogos", True)
    except (OSError, ValueError):
        return True


def pausa_ativa():
    """Nome do jogo que pausou os serviços, ou '' (vale para qualquer usuário: o guardião roda como root)."""
    for f in [PAUSA] + glob.glob("/run/user/*/ccfh-pausa-jogo"):
        try:
            with open(f) as x:
                return x.read().strip() or "jogo"
        except OSError:
            pass
    return ""


def marcar_pausa(jogo):
    """Liga ou desliga o sinal de pausa conforme há jogo aberto. Devolve o jogo (ou '')."""
    if jogo and pausar_nos_jogos():
        if pausa_ativa() != jogo:
            with open(PAUSA, "w") as f:
                f.write(jogo)
        return jogo
    try:
        os.remove(PAUSA)
    except OSError:
        pass
    return ""


# ================================================================ temperaturas
_PLACAS = []


def _placas():
    if not _PLACAS:
        try:
            _PLACAS.extend(sc.placas())
        except Exception:     # noqa: BLE001
            pass
    return _PLACAS


def _gpus():
    """[(nome curto, °C, limite °C)] das placas de vídeo com sensor."""
    r = []
    try:
        import ventoinhas as v
        n = v.nvml()
        for g in n.placas():
            t = n.temp(g["h"])
            if t is not None:
                r.append((g["nome"].replace("NVIDIA GeForce ", ""), float(t), float(n.limite(g["h"]))))
    except Exception:      # noqa: BLE001 - sem NVIDIA ou sem o driver dela
        pass
    for h in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        if sc._ler(h + "/name") not in ("amdgpu", "nouveau", "i915", "xe"):
            continue
        ts = {l: (v, c) for l, v, c in sc._temps(h)}
        t, lim = None, None
        for rot in ("junction", "edge", ""):
            if rot in ts:
                t, lim = ts[rot][0], ts[rot][1] or (105.0 if rot == "junction" else 95.0)
                break
        if t is None and ts:
            t, lim = next(iter(ts.values()))[0], 95.0
        if t is not None:
            nome = {"amdgpu": "Placa AMD", "nouveau": "NVIDIA", "i915": "Intel", "xe": "Intel"}[sc._ler(h + "/name")]
            pci = os.path.basename(os.path.realpath(h + "/device"))
            if any(pl.get("integrada") and pl["pci"] == pci for pl in _placas()):
                nome = {"amdgpu": "Integrada AMD", "i915": "Integrada Intel", "xe": "Integrada Intel"}.get(
                    sc._ler(h + "/name"), nome)
            r.append((nome, float(t), float(lim or 95.0)))
    return r


def _bateria_w():
    """Consumo da bateria em W, só quando está descarregando (None na tomada ou em PC de mesa)."""
    for b in sorted(glob.glob("/sys/class/power_supply/*")):
        if sc._ler(b + "/type") != "Battery" or sc._ler(b + "/scope") == "Device":
            continue
        if sc._ler(b + "/status") != "Discharging":
            return None
        w = sc._num(b + "/power_now")
        if w:
            return w / 1e6
        i, v = sc._num(b + "/current_now"), sc._num(b + "/voltage_now")
        if i and v:
            return i * v / 1e12
    return None


def leitura():
    """Uma linha do histórico: {t, cpu, cpu_lim, gpus: [(nome, °C, limite)], bat_w}."""
    t, lim, _s = sc.temp_cpu()
    return {"t": int(time.time()), "cpu": t, "cpu_lim": lim, "gpus": _gpus(), "bat_w": _bateria_w()}


def _linha_csv(l):
    gp = ";".join(f"{n.replace(';', ' ').replace(',', ' ')}={v:.1f}" for n, v, _lim in l["gpus"])
    cpu = "" if l["cpu"] is None else round(l["cpu"], 1)
    bat = "" if l["bat_w"] is None else round(l["bat_w"], 2)
    return f"{l['t']},{cpu},{gp},{bat}\n"


def historico(horas=6):
    """[(t, cpu, {gpu: °C}, bat_w)] das últimas horas."""
    limite = time.time() - horas * 3600
    r = []
    try:
        with open(HIST) as f:
            for linha in f:
                p = linha.rstrip("\n").split(",")
                if len(p) < 4 or not p[0].isdigit() or int(p[0]) < limite:
                    continue
                gpus = {}
                for par in filter(None, p[2].split(";")):
                    n, _, v = par.rpartition("=")
                    try:
                        gpus[n] = float(v)
                    except ValueError:
                        pass
                r.append((int(p[0]), float(p[1]) if p[1] else None, gpus, float(p[3]) if p[3] else None))
    except OSError:
        pass
    return r


def _aparar():
    """Mantém só as últimas GUARDAR_H horas no arquivo."""
    try:
        with open(HIST) as f:
            linhas = f.readlines()
    except OSError:
        return
    limite = time.time() - GUARDAR_H * 3600
    novas = [l for l in linhas if l.split(",", 1)[0].isdigit() and int(l.split(",", 1)[0]) >= limite]
    if len(novas) != len(linhas):
        tmp = HIST + ".tmp"
        with open(tmp, "w") as f:
            f.writelines(novas)
        os.replace(tmp, HIST)


def avisos(l):
    """[(chave, título, texto)] das temperaturas que passaram do ponto nesta leitura."""
    r = []
    if l["cpu"] is not None and l["cpu"] >= min(90.0, (l["cpu_lim"] or 95.0) - 5):
        r.append(("cpu", "Processador muito quente",
                  f"{l['cpu']:.0f} °C. Ele vai frear para não passar do limite. Confira o cooler e a pasta térmica."))
    for nome, t, lim in l["gpus"]:
        if t >= lim - 5:
            r.append((f"gpu:{nome}", f"{nome} muito quente",
                      f"{t:.0f} °C, perto do limite de {lim:.0f} °C. Ela vai baixar o clock (e o FPS). Confira a "
                      "ventilação do gabinete e a poeira nas ventoinhas da placa."))
    return r


def _notificar(titulo, texto):
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-u", "critical", "-i", "dialog-warning", "-a", "Control Center FH",
                        titulo, texto], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def gravar():
    """O serviço: uma leitura a cada INTERVALO, alerta de calor e arquivo aparado a cada hora."""
    os.makedirs(DADOS, exist_ok=True)
    ultimo_alerta = {}
    aparado = 0
    import controle
    while True:
        # com um jogo aberto, o histórico para de gravar (e avisa os outros serviços pelo arquivo de pausa):
        # só confere a cada 30 s se o jogo ainda está aberto
        if marcar_pausa(controle.jogo_aberto() if pausar_nos_jogos() else ""):
            time.sleep(INTERVALO)
            continue
        l = leitura()
        with open(HIST, "a") as f:
            f.write(_linha_csv(l))
        for chave, titulo, texto in avisos(l):
            if time.time() - ultimo_alerta.get(chave, 0) > ALERTA_PAUSA:
                ultimo_alerta[chave] = time.time()
                _notificar(titulo, texto)
        if time.time() - aparado > 3600:
            _aparar()
            aparado = time.time()
        time.sleep(INTERVALO)


def gravando():
    r = subprocess.run(["systemctl", "--user", "is-active", UNIDADE], capture_output=True, text=True)
    return r.stdout.strip() == "active"


# ================================================================ brilho do monitor (DDC/CI)
def ddc_monitores():
    """[{bus, nome, conector, ok, erro}] pelo `ddcutil detect`. ok=False: o monitor ou a placa não deixam."""
    if not shutil.which("ddcutil"):
        return []
    try:
        saida = subprocess.run(["ddcutil", "detect"], capture_output=True, text=True, timeout=40).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    r = []
    for bloco in re.split(r"\n(?=\S)", saida):
        bus = re.search(r"I2C bus:\s+/dev/i2c-(\d+)", bloco)
        if not bus:
            continue
        mfg = re.search(r"Mfg id:\s+(\S+)", bloco)
        modelo = re.search(r"Model:\s+(.+)", bloco)
        mon = re.search(r"Monitor:\s+([^:\n]*):([^:\n]*):", bloco)
        con = re.search(r"DRM connector:\s+(\S+)", bloco)
        nome = (modelo.group(1).strip() if modelo else "") or (mon.group(2).strip() if mon else "") or "Monitor"
        fab = (mfg.group(1).split("-")[0] if mfg else "") or (mon.group(1) if mon else "")
        ok = not bloco.lstrip().startswith("Invalid display")
        conector = re.sub(r"^card\d+-", "", con.group(1)) if con else ""
        placa = ""
        if con:
            drv = os.path.basename(os.path.realpath(f"/sys/class/drm/{con.group(1).split('-')[0]}/device/driver"))
            placa = drv
        r.append({"bus": int(bus.group(1)), "nome": f"{fab} {nome}".strip() if fab and fab not in nome else nome,
                  "conector": conector, "ok": ok, "driver": placa,
                  "erro": "" if ok else ("a placa NVIDIA não deixa o app falar com o monitor por este cabo"
                                         if placa == "nvidia" else
                                         "o monitor não respondeu: veja se o DDC/CI está ligado no menu dele")})
    return r


def ddc_ler(bus, codigo):
    """(atual, máximo) de um controle VCP (0x10 brilho, 0x12 contraste), ou None."""
    try:
        s = subprocess.run(["ddcutil", "--bus", str(bus), "--brief", "getvcp", f"{codigo:02x}"],
                           capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"VCP \S+ C (\d+) (\d+)", s)
    return (int(m.group(1)), int(m.group(2))) if m else None


def ddc_definir(bus, codigo, valor):
    try:
        return subprocess.run(["ddcutil", "--bus", str(bus), "--noverify", "setvcp", f"{codigo:02x}", str(int(valor))],
                              capture_output=True, text=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def nvidia_ddc_ligado():
    for f in glob.glob("/etc/modprobe.d/*.conf"):
        try:
            if "RMUseSwI2c=0x01" in open(f).read():
                return True
        except OSError:
            pass
    return False


PRESETS_PADRAO = {"Dia": {"brilho": 80, "contraste": 50}, "Noite": {"brilho": 25, "contraste": 45},
                  "Jogo": {"brilho": 100, "contraste": 60}}


def ler_presets():
    try:
        with open(BRILHO) as f:
            d = json.load(f)
        if isinstance(d, dict) and d:
            return d
    except (OSError, ValueError):
        pass
    return json.loads(json.dumps(PRESETS_PADRAO))


def salvar_presets(p):
    os.makedirs(CONFIG, exist_ok=True)
    with open(BRILHO + ".tmp", "w") as f:
        json.dump(p, f, indent=1, ensure_ascii=False)
    os.replace(BRILHO + ".tmp", BRILHO)


# ================================================================ benchmark
def _hash_mbs(segundos, parar):
    """MB/s de SHA-256 numa thread (o hashlib solta o GIL em blocos grandes: as threads rodam em paralelo)."""
    bloco = os.urandom(1 << 20)
    feito, fim = 0, time.perf_counter() + segundos
    while time.perf_counter() < fim and not parar():
        hashlib.sha256(bloco).digest()
        feito += 1
    return feito / segundos


def bench_cpu(segundos=8, parar=lambda: False, avisar=lambda etapa: None):
    """{um, todos} em MB/s de SHA-256: um núcleo e todos os threads juntos."""
    avisar("Processador: 1 núcleo")
    um = _hash_mbs(segundos, parar)
    n = os.cpu_count() or 1
    avisar(f"Processador: {n} threads juntos")
    res = [0.0] * n

    def t(i):
        res[i] = _hash_mbs(segundos, parar)
    ths = [threading.Thread(target=t, args=(i,)) for i in range(n)]
    for th in ths:
        th.start()
    for th in ths:
        th.join()
    return {"um": um, "todos": sum(res)}


def bench_ram(parar=lambda: False, avisar=lambda etapa: None):
    """GB/s copiando 256 MB de memória para memória (melhor de 5)."""
    avisar("Memória: velocidade de cópia")
    tam = 256 << 20
    a = bytearray(tam)
    b = bytearray(tam)
    mv_a, mv_b = memoryview(a), memoryview(b)
    melhor = 0.0
    for _ in range(5):
        if parar():
            break
        t0 = time.perf_counter()
        mv_b[:] = mv_a
        dt = time.perf_counter() - t0
        melhor = max(melhor, tam / dt / 1e9)
    return melhor


def vkmark_instalado():
    return bool(shutil.which("vkmark"))


def bench_gpu(parar=lambda: False, avisar=lambda etapa: None):
    """(pontos do vkmark, nome da placa) ou (None, motivo). Usa a placa de vídeo mais forte."""
    if not vkmark_instalado():
        return None, "o vkmark não está instalado"
    avisar("Placa de vídeo: vkmark (cerca de 1 minuto)")
    env = dict(os.environ, __NV_PRIME_RENDER_OFFLOAD="1", __VK_LAYER_NV_optimus="NVIDIA_only",
               DRI_PRIME="1")
    disp, uuid = "", None
    try:
        lst = subprocess.run(["vkmark", "--list-devices"], capture_output=True, text=True, timeout=20, env=env).stdout
        devs = [{"ven": m[0].lower(), "dev": m[1].lower(), "nome": m[2].strip(), "uuid": m[3]} for m in re.findall(
            r"Vendor ID:\s*0x(\w+)\s*\n\s*Device ID:\s*0x(\w+)\s*\n\s*Device Name:\s*(.+)\n"
            r"(?:.*\n)*?\s*Device UUID:\s*(\w+)",
            lst)]
        devs = [d for d in devs if d["ven"] in ("10de", "1002", "8086")]          # sem o llvmpipe (processador)
        dedicadas = set()
        for pl in _placas():
            if not pl.get("integrada"):
                dedicadas.add(sc._ler(f"/sys/bus/pci/devices/{pl['pci']}/device").lower().replace("0x", ""))
        esc = next((d for d in devs if d["dev"].zfill(4) in {x.zfill(4) for x in dedicadas}), None) or \
            (devs[0] if devs else None)
        if esc:
            disp, uuid = esc["nome"], esc["uuid"]
    except (OSError, subprocess.TimeoutExpired):
        pass
    cmd = ["vkmark", "-s", "1280x720", "-p", "immediate",
           "-b", "vertex:duration=6", "-b", "texture:duration=6", "-b", "shading:duration=6",
           "-b", "cube:duration=6", "-b", "effect2d:duration=6", "-b", "desktop:duration=6",
           "-b", "clear:duration=6"]
    if uuid:
        cmd += ["--use-device", uuid]
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        saida = []
        for linha in p.stdout:
            saida.append(linha)
            if parar():
                p.terminate()
                return None, "parado"
        p.wait(timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)
    txt = "".join(saida)
    m = re.search(r"vkmark Score:\s*(\d+)", txt)
    if not m:
        return None, (txt.strip().splitlines() or ["o vkmark não deu resultado"])[-1]
    return int(m.group(1)), disp


def _contexto():
    """O que estava valendo quando o benchmark rodou: para comparar antes e depois das otimizações."""
    ativos = []
    try:
        with open(os.path.join(DADOS, "ativados.txt")) as f:
            ativos = sorted({l.split("|", 1)[0] for l in f if "|" in l})
    except OSError:
        pass
    gov = sc._ler("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    epp = sc._ler("/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference")
    return {"ajustes": ativos, "cpu": "/".join(x for x in (gov, epp) if x)}


def bench_historico():
    try:
        with open(BENCH) as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def bench_salvar(res):
    h = bench_historico()
    h.append(dict(res, t=int(time.time()), **_contexto()))
    os.makedirs(DADOS, exist_ok=True)
    with open(BENCH + ".tmp", "w") as f:
        json.dump(h[-50:], f, indent=1, ensure_ascii=False)
    os.replace(BENCH + ".tmp", BENCH)
    return h


# ================================================================ controle de jogo (evdev, sem biblioteca)
EV_KEY, EV_ABS = 0x01, 0x03
_EVENTO = struct.Struct("llHHi")       # input_event: timeval, type, code, value


def _ioc(d, t, nr, tam):
    return (d << 30) | (tam << 16) | (ord(t) << 8) | nr


def _eviocgabs(cod):
    return _ioc(2, "E", 0x40 + cod, 24)


def _eviocgbit(ev, tam):
    return _ioc(2, "E", 0x20 + ev, tam)


def _eviocgname(tam=256):
    return _ioc(2, "E", 0x06, tam)


BOTOES = {0x130: "A", 0x131: "B", 0x133: "X", 0x134: "Y", 0x136: "LB", 0x137: "RB", 0x138: "LT", 0x139: "RT",
          0x13a: "Select", 0x13b: "Start", 0x13c: "Home", 0x13d: "L3", 0x13e: "R3",
          0x220: "↑", 0x221: "↓", 0x222: "←", 0x223: "→", 0x132: "C", 0x135: "Z",
          0x120: "1", 0x121: "2", 0x122: "3", 0x123: "4", 0x124: "5", 0x125: "6", 0x126: "7", 0x127: "8",
          0x128: "9", 0x129: "10", 0x12a: "11", 0x12b: "12"}
EIXOS = {0x00: "X", 0x01: "Y", 0x02: "Z", 0x03: "RX", 0x04: "RY", 0x05: "RZ", 0x10: "HAT0X", 0x11: "HAT0Y",
         0x06: "Acelerador", 0x07: "Leme", 0x09: "Gás", 0x0a: "Freio"}


def controles():
    """[{evento, nome, conexao}] dos controles de jogo ligados (pelo /proc/bus/input/devices)."""
    r = []
    try:
        txt = open("/proc/bus/input/devices").read()
    except OSError:
        return r
    for bloco in txt.split("\n\n"):
        h = re.search(r"H: Handlers=(.+)", bloco)
        if not h or not re.search(r"\bjs\d+", h.group(1)):
            continue
        ev = re.search(r"\b(event\d+)", h.group(1))
        nome = re.search(r'N: Name="(.*)"', bloco)
        bus = re.search(r"I: Bus=(\w+)", bloco)
        if ev:
            r.append({"evento": "/dev/input/" + ev.group(1), "nome": nome.group(1) if nome else "Controle",
                      "conexao": {"0005": "Bluetooth", "0003": "USB"}.get(bus.group(1) if bus else "", "")})
    return r


class Controle:
    """Lê um controle pelo /dev/input/eventN: botões apertados, eixos (−1 a 1) e gatilhos (0 a 1)."""

    def __init__(self, caminho):
        self.fd = os.open(caminho, os.O_RDONLY | os.O_NONBLOCK)
        buf = array.array("B", [0] * 256)
        fcntl.ioctl(self.fd, _eviocgname(), buf)
        self.nome = buf.tobytes().split(b"\0", 1)[0].decode(errors="replace")
        self.botoes = self._bits(EV_KEY, 0x300)
        self.botoes = [b for b in self.botoes if b >= 0x100]
        self.eixos = {}
        for cod in self._bits(EV_ABS, 0x40):
            info = array.array("i", [0] * 6)
            fcntl.ioctl(self.fd, _eviocgabs(cod), info)
            val, mn, mx, _fuzz, flat, _res = info
            if mx > mn:
                self.eixos[cod] = {"min": mn, "max": mx, "flat": flat, "val": val}
        self.apertados = set()
        self.ja = set()

    def _bits(self, ev, maximo):
        tam = (maximo + 7) // 8
        buf = array.array("B", [0] * tam)
        try:
            fcntl.ioctl(self.fd, _eviocgbit(ev, tam), buf)
        except OSError:
            return []
        return [i for i in range(maximo) if buf[i // 8] >> (i % 8) & 1]

    def ler(self):
        """Processa os eventos pendentes. False se o controle foi desligado."""
        try:
            dados = os.read(self.fd, _EVENTO.size * 64)
        except BlockingIOError:
            return True
        except OSError:
            return False
        for i in range(0, len(dados) - _EVENTO.size + 1, _EVENTO.size):
            _s, _u, tipo, cod, val = _EVENTO.unpack_from(dados, i)
            if tipo == EV_KEY:
                if val:
                    self.apertados.add(cod)
                    self.ja.add(cod)
                else:
                    self.apertados.discard(cod)
            elif tipo == EV_ABS and cod in self.eixos:
                self.eixos[cod]["val"] = val
        return True

    def eixo(self, cod):
        """−1 a 1 (analógicos e direcional) ou 0 a 1 (gatilhos, que começam no mínimo)."""
        e = self.eixos.get(cod)
        if not e:
            return 0.0
        if self.e_gatilho(cod):
            return (e["val"] - e["min"]) / (e["max"] - e["min"])
        meio = (e["max"] + e["min"]) / 2
        return max(-1.0, min(1.0, (e["val"] - meio) / ((e["max"] - e["min"]) / 2)))

    def e_gatilho(self, cod):
        # gatilhos analógicos: Z/RZ (Xbox) ou gás/freio, que nunca ficam no meio
        return cod in (0x02, 0x05, 0x09, 0x0a) and self.eixos.get(cod, {}).get("min", -1) >= 0

    def fechar(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


def drift(amostras):
    """Do analógico parado: (maior desvio do centro em %, zona morta sugerida em %)."""
    if not amostras:
        return 0.0, 0
    d = max((x * x + y * y) ** 0.5 for x, y in amostras) * 100
    return d, int(min(30, max(3, d * 1.5 + 2)))


# ================================================================ autonomia da bateria
def bateria_info():
    """{caminho, carga %, energia Wh agora, cheia Wh, status} da bateria do notebook, ou None."""
    for b in sorted(sc._glob("/sys/class/power_supply/*")):
        if sc._ler(b + "/type") != "Battery" or sc._ler(b + "/scope") == "Device" or sc._ler(b + "/present") == "0":
            continue
        e_agora, e_cheia = sc._num(b + "/energy_now"), sc._num(b + "/energy_full")
        if e_agora is None:
            c, v = sc._num(b + "/charge_now"), sc._num(b + "/voltage_now") or sc._num(b + "/voltage_min_design")
            cf = sc._num(b + "/charge_full")
            if c and v:
                e_agora = c * v / 1e6
            if cf and v:
                e_cheia = cf * v / 1e6
        carga = sc._num(b + "/capacity")
        if not e_agora and e_cheia and carga is not None:
            e_agora = e_cheia * carga / 100            # algumas baterias só dão a % e a capacidade cheia
        return {"caminho": b, "carga": carga, "agora_wh": (e_agora or 0) / 1e6,
                "cheia_wh": (e_cheia or 0) / 1e6, "status": sc._ler(b + "/status")}
    return None


def bateria_w(b):
    """Consumo em W agora (power_now, ou corrente × tensão)."""
    w = sc._num(b + "/power_now")
    if w:
        return w / 1e6
    i, v = sc._num(b + "/current_now"), sc._num(b + "/voltage_now")
    return i * v / 1e12 if i and v else None


def horas_texto(h):
    if h is None or h <= 0 or h > 48:
        return "—"
    hh, mm = int(h), int(round((h - int(h)) * 60))
    if mm == 60:
        hh, mm = hh + 1, 0
    return f"{hh} h {mm:02d} min" if hh else f"{mm} min"


# ================================================================ câmeras
def cameras():
    """[{dev, nome}] das câmeras que capturam vídeo (cada câmera cria 2 ou mais /dev/videoN; só um filma)."""
    r = []
    for v in sorted(sc._glob("/sys/class/video4linux/video*"), key=lambda p: int(re.sub(r"\D", "", p) or 0)):
        idx = sc._ler(v + "/index")
        if idx not in ("", "0"):
            continue                    # os outros nós da mesma câmera são de metadados
        caps = sc._ler(v + "/device_caps") or ""
        r.append({"dev": "/dev/" + os.path.basename(v), "nome": sc._ler(v + "/name") or "Câmera", "caps": caps})
    return r


if __name__ == "__main__":
    if "--gravar" in sys.argv:
        gravar()
    elif "--bench" in sys.argv:
        c = bench_cpu(avisar=print)
        print(f"1 núcleo: {c['um']:.0f} MB/s · todos: {c['todos']:.0f} MB/s · memória: {bench_ram():.1f} GB/s")
    else:
        print(json.dumps(leitura(), ensure_ascii=False))
        for m in ddc_monitores():
            print(m)
        print(controles(), cameras(), bateria_info())
