#!/usr/bin/env python3
"""Saúde dos componentes: processador, placa(s) de vídeo, memória RAM, placa-mãe e bateria.

Tudo é lido sem senha: sysfs (/sys/class/hwmon, /sys/class/drm, /sys/class/power_supply), /proc, o DMI pelo
udev (módulos de RAM), o nvidia-smi e o registro do sistema (journalctl -k, o usuário está no grupo adm).
Os discos ficam em saude_discos.py; a página da interface junta os dois.

Cada componente é um dicionário:
    {id, tipo, icone, titulo, sub, ident, nivel, resumo, metricas: [{titulo, valor, sub, frac, nivel}],
     itens: [{chave, titulo, valor, nivel, explicacao, alerta}], erros: [linhas do registro], faixas: [...]}
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

import saude_discos as sd

OK, INFO, ATENCAO, CRITICO = sd.OK, sd.INFO, sd.ATENCAO, sd.CRITICO
ORDEM = sd.ORDEM
NOME_NIVEL = sd.NOME_NIVEL
HIST = os.path.join(sd.CASA, ".local/share/otimizador-mint/saude-componentes.json")
FAB_GPU = {"0x8086": "Intel", "0x1002": "AMD", "0x10de": "NVIDIA"}


def _ler(caminho, padrao=""):
    try:
        with open(caminho, errors="replace") as f:
            return f.read().strip()
    except OSError:
        return padrao


def _num(caminho, padrao=None):
    v = _ler(caminho)
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return padrao


def _item(chave, titulo, valor, nivel, explicacao, alerta=False):
    i = sd._item(chave, titulo, valor, nivel, explicacao)
    i["alerta"] = alerta          # só erros que ficam (não temperatura do momento) viram notificação
    return i


def _metrica(titulo, valor, sub, frac=None, nivel=OK):
    return {"titulo": titulo, "valor": valor, "sub": sub, "frac": frac, "nivel": nivel}


def _virgula(x, casas=1):
    return f"{x:.{casas}f}".replace(".", ",")


def ghz(mhz):
    return _virgula(mhz / 1000, 2) + " GHz"


def gb(b, casas=1):
    """Memória em GiB, como o sistema mostra (8 GB = 8 GiB nos pentes)."""
    if b < 1024 ** 3:
        return f"{b / 1024 ** 2:.0f} MB"
    v = b / 1024 ** 3
    return (f"{v:.0f}" if abs(v - round(v)) < 0.05 else _virgula(v, casas)) + " GB"


def data_bios(d):
    """'03/22/2024' (formato do DMI) -> '22/03/2024'."""
    m = re.fullmatch(r"(\d\d)/(\d\d)/(\d{4})", d or "")
    return f"{m.group(2)}/{m.group(1)}/{m.group(3)}" if m else d


def _sh(*cmd, tempo=5):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=tempo).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ================================================================ sensores (hwmon)
def hwmons():
    """{nome_do_chip: [caminho, ...]} de /sys/class/hwmon."""
    r = {}
    for h in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        r.setdefault(_ler(h + "/name"), []).append(h)
    return r


def _temps(h):
    """[(rótulo, °C, crítico °C ou None)] de um chip."""
    r = []
    for f in sorted(glob.glob(h + "/temp*_input"), key=lambda x: int(re.sub(r"\D", "", os.path.basename(x)) or 0)):
        b = f[:-len("_input")]
        v = _num(f)
        if v is None:
            continue
        crit = _num(b + "_crit") or _num(b + "_max")
        r.append((_ler(b + "_label"), v / 1000, crit / 1000 if crit else None))
    return r


# ================================================================ registro do sistema (30 dias)
_REG = {}


def registro_kernel():
    """Mensagens de aviso/erro do kernel nos últimos 30 dias (uma leitura por minuto, no máximo)."""
    if _REG.get("quando", 0) > time.time() - 60:
        return _REG["linhas"]
    out = _sh("journalctl", "-k", "-p", "warning", "--since", "-30d", "-q", "--no-pager", "-o", "short", tempo=20)
    _REG.update(quando=time.time(), linhas=out.splitlines())
    return _REG["linhas"]


def _procurar(regex):
    r = re.compile(regex, re.I)
    return [l for l in registro_kernel() if r.search(l)]


# ================================================================ processador
_CPU_ANT = {}


def _uso_cpu():
    """Uso de 0 a 1 desde a última chamada (na primeira, mede por 0,25 s)."""
    def amostra():
        p = _ler("/proc/stat").splitlines()[0].split()[1:]
        v = [int(x) for x in p]
        return sum(v), v[3] + (v[4] if len(v) > 4 else 0)
    if "t" not in _CPU_ANT:
        _CPU_ANT["t"], _CPU_ANT["o"] = amostra()
        time.sleep(0.25)
    t, o = amostra()
    dt = max(t - _CPU_ANT["t"], 1)
    uso = 1 - (o - _CPU_ANT["o"]) / dt
    _CPU_ANT["t"], _CPU_ANT["o"] = t, o
    return min(max(uso, 0), 1)


def temp_cpu():
    """(°C, limite °C, nome do sensor) do processador, ou (None, None, '')."""
    hm = hwmons()
    for chip in ("k10temp", "zenpower"):
        for h in hm.get(chip, []):
            t = {l: v for l, v, _c in _temps(h)}
            for rot in ("Tctl", "Tdie", ""):
                if rot in t:
                    return t[rot], 95.0, chip
    for h in hm.get("coretemp", []):
        ts = _temps(h)
        pacote = next(((v, c) for l, v, c in ts if l.startswith("Package")), None) or \
            max(((v, c) for _l, v, c in ts), default=None)
        if pacote:
            return pacote[0], pacote[1] or 100.0, "coretemp"
    for chip in ("cpu_thermal", "soc_thermal"):
        for h in hm.get(chip, []):
            ts = _temps(h)
            if ts:
                return ts[0][1], ts[0][2] or 85.0, chip
    return None, None, ""


def clocks_cpu():
    """(média MHz, maior MHz agora, máximo MHz com boost)."""
    atuais = [_num(f) for f in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq")]
    atuais = [a / 1000 for a in atuais if a]
    maximo = _num("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
    if not atuais:
        return None, None, (maximo or 0) / 1000 or None
    return sum(atuais) / len(atuais), max(atuais), (maximo or 0) / 1000 or None


def _topologia():
    nucleos = set()
    for d in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/topology"):
        nucleos.add((_ler(d + "/physical_package_id"), _ler(d + "/die_id"), _ler(d + "/core_id")))
    return len(nucleos) or os.cpu_count(), os.cpu_count()


def _cpuinfo():
    info = {}
    for l in _ler("/proc/cpuinfo").splitlines():
        if ":" in l:
            k, v = l.split(":", 1)
            info.setdefault(k.strip(), v.strip())
        elif info:
            break
    return info


def _psi(recurso):
    """{'some': avg60 %, 'some300': avg300 %, 'full300': ...} de /proc/pressure."""
    r = {}
    for l in _ler(f"/proc/pressure/{recurso}").splitlines():
        p = dict(x.split("=") for x in l.split()[1:])
        tipo = l.split()[0]
        r[tipo] = float(p.get("avg60", 0))
        r[tipo + "300"] = float(p.get("avg300", 0))
    return r


def _nivel_temp(t, limite):
    if t is None:
        return OK
    return CRITICO if t >= limite - 2 else ATENCAO if t >= limite - 12 else OK


def metricas_cpu():
    m = []
    t, lim, _s = temp_cpu()
    if t is not None:
        m.append(_metrica("Temperatura", f"{t:.0f} °C", f"o processador freia em {lim:.0f} °C", t / lim,
                          _nivel_temp(t, lim)))
    else:
        m.append(_metrica("Temperatura", "—", "o processador não informa"))
    uso = _uso_cpu()
    carga = os.getloadavg()[0]
    m.append(_metrica("Uso", f"{uso:.0%}".replace("%", " %"),
                      f"carga {_virgula(carga)} para {os.cpu_count()} threads", uso,
                      ATENCAO if uso > 0.9 else OK))
    media, maior, maximo = clocks_cpu()
    if media:
        m.append(_metrica("Clock", ghz(media), f"o mais rápido em {ghz(maior)} · máximo {ghz(maximo)}"
                          if maximo else f"o mais rápido em {ghz(maior)}", media / maximo if maximo else None))
    else:
        m.append(_metrica("Clock", "—", "o sistema não informa"))
    n, th = _topologia()
    l3 = _ler("/sys/devices/system/cpu/cpu0/cache/index3/size")
    m.append(_metrica("Núcleos", f"{n} / {th}", f"núcleos / threads" + (f" · cache L3 {l3.replace('K', ' KB')}"
                                                                           .replace("16384 KB", "16 MB")
                                                                           .replace("32768 KB", "32 MB")
                                                                           .replace("8192 KB", "8 MB")
                                                                           .replace("4096 KB", "4 MB")
                                                                           if l3 else "")))
    return m


def ler_cpu():
    info = _cpuinfo()
    modelo = re.sub(r"\s+", " ", info.get("model name") or info.get("Model") or "Processador").strip()
    modelo = re.sub(r"\s*(\d+-Core|with Radeon.*Graphics|CPU @.*|Processor)\s*$", "", modelo).strip() or modelo
    fab = "AMD" if "AMD" in info.get("vendor_id", "") else "Intel" if "Intel" in info.get("vendor_id", "") else ""
    c = {"id": "cpu", "tipo": "cpu", "icone": "cpu-symbolic", "titulo": modelo, "erros": [], "faixas": []}
    n, th = _topologia()
    _m, _M, maximo = clocks_cpu()
    driver = _ler("/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver")
    gov = _ler("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    epp = _ler("/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference")
    c["sub"] = " · ".join(x for x in (f"Processador {fab}".strip(), f"{n} núcleos, {th} threads",
                                      f"até {ghz(maximo)}" if maximo else "") if x)
    mc = info.get("microcode", "")
    c["ident"] = "  ·  ".join(x for x in (f"microcódigo {mc}" if mc else "", f"driver {driver}" if driver else "") if x)
    c["metricas"] = metricas_cpu()
    itens = []
    t, lim, sensor = temp_cpu()
    if t is not None:
        nt = _nivel_temp(t, lim)
        itens.append(_item("temp", "Temperatura agora", f"{t:.0f} °C", nt,
                           f"Lida do sensor {sensor}. Parado, o normal é 30 a 55 °C; em jogos e programas pesados, "
                           f"60 a 85 °C. Em {lim:.0f} °C o processador reduz o clock sozinho para não esquentar mais."
                           + (" Está quente demais: confira se o cooler gira, tire a poeira e, se o PC tem uns "
                              "anos, troque a pasta térmica." if nt != OK else "")))
    else:
        itens.append(_item("temp", "Temperatura", "não informada", INFO,
                           "O Linux não achou o sensor de temperatura deste processador."))
    boost = _ler("/sys/devices/system/cpu/cpufreq/boost")
    no_turbo = _ler("/sys/devices/system/cpu/intel_pstate/no_turbo")
    if boost or no_turbo:
        ligado = boost == "1" or no_turbo == "0"
        itens.append(_item("boost", "Turbo (boost)", "ligado" if ligado else "desligado", OK if ligado else INFO,
                           "O turbo deixa o processador passar do clock base quando há folga de temperatura e "
                           "energia." + ("" if ligado else " Desligado, o PC fica mais frio e silencioso, mas mais "
                                         "lento em tarefas pesadas.")))
    if driver:
        itens.append(_item("driver", "Controle de frequência", " · ".join(x for x in (driver, gov, epp) if x), OK,
                           "Quem decide o clock a cada instante. amd-pstate e intel_pstate são os mais modernos "
                           "(o próprio processador escolhe, muito rápido). A página Processador ajusta isso."))
    # Intel: quantas vezes freou por calor
    freios = [_num(f, 0) for f in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/thermal_throttle/core_throttle_count")]
    if freios:
        tot = sum(freios)
        itens.append(_item("freio", "Vezes que freou por calor", sd.milhar(tot), OK if tot == 0 else ATENCAO,
                           "Contado desde que o PC ligou. Se sobe sempre, o cooler não está dando conta.",
                           alerta=tot > 0))
    psi = _psi("cpu")
    if psi:
        p = psi.get("some300", 0)
        itens.append(_item("psi", "Programas esperando o processador", f"{_virgula(p)} % do tempo",
                           ATENCAO if p >= 25 else OK,
                           "Média dos últimos 5 minutos. Acima de 25 % o processador está no limite: travadinhas "
                           "e lentidão vêm daqui."))
    mce = _procurar(r"mce: \[Hardware Error\]|Machine check|Hardware Error|MCE: .*(error|threshold)|"
                    r"CPU\d+: (Core|Package) temperature above threshold")
    calor = [l for l in mce if "temperature above threshold" in l]
    hw = [l for l in mce if l not in calor]
    itens.append(_item("mce", "Erros de hardware do processador (30 dias)", sd.milhar(len(hw)),
                       OK if not hw else ATENCAO if len(hw) < 10 else CRITICO,
                       "O próprio processador avisa o sistema (Machine Check) quando detecta um erro interno, na "
                       "memória cache ou no barramento. Zero é o normal. Erros que se repetem costumam vir de "
                       "overclock ou undervolt instável, memória com problema ou fonte fraca.", alerta=bool(hw)))
    if calor:
        itens.append(_item("calor", "Avisos de temperatura alta (30 dias)", sd.milhar(len(calor)), ATENCAO,
                           "O processador chegou ao limite de temperatura e reduziu o clock. Limpe a poeira e "
                           "confira o cooler.", alerta=True))
    c["erros"] = [l for l in mce][-30:]
    teste = ultimo_teste_cpu()
    if teste:
        itens.append(_item("teste", "Último teste de carga", teste["veredito"], teste["nivel"],
                           f"Feito em {teste['data']}: chegou a {teste['temp_max']:.0f} °C e manteve em média "
                           f"{ghz(teste['mhz_carga'])} com todos os núcleos no máximo."))
    c["itens"] = itens
    return _avaliar(c, {"ok": "Tudo certo: temperatura boa e nenhum erro de hardware.",
                        "info": "Tudo certo: temperatura boa e nenhum erro de hardware."})


# ================================================================ placas de vídeo
def placas():
    r = []
    for card in sorted(glob.glob("/sys/class/drm/card[0-9]*"), key=lambda c: int(re.sub(r"\D", "", c) or 0)):
        nome = os.path.basename(card)
        if not re.fullmatch(r"card\d+", nome):
            continue
        dev = os.path.realpath(card + "/device")
        fab = FAB_GPU.get(_ler(dev + "/vendor"))
        if not fab:
            continue
        monitores = [os.path.basename(o).split("-", 1)[1] for o in glob.glob(card + "-*")
                     if _ler(o + "/status") == "connected"]
        vram = _num(dev + "/mem_info_vram_total", 0) or 0
        integrada = fab == "Intel" or (fab == "AMD" and 0 < vram <= 2 * 1024 ** 3)
        r.append({"card": nome, "dev": dev, "pci": os.path.basename(dev), "fab": fab,
                  "drv": os.path.basename(os.path.realpath(dev + "/driver")), "monitores": monitores,
                  "principal": _ler(dev + "/boot_vga") == "1", "integrada": integrada, "vram": vram})
    return r


def _codinome(pci):
    """'Cezanne' de 'Cezanne [Radeon Vega Series / ...]' (o nome do chip, quando o lspci mostra)."""
    p = re.findall(r'"([^"]*)"', _sh("lspci", "-mm", "-s", pci))
    m = re.match(r"([A-Z][\w ]+?)\s*\[", p[2]) if len(p) >= 3 else None
    return m.group(1).strip() if m and not m.group(1).startswith(("Device", "Navi", "Radeon")) else ""


def _nome_lspci(pci):
    out = _sh("lspci", "-mm", "-s", pci)
    p = re.findall(r'"([^"]*)"', out)
    if len(p) >= 3:
        nome = re.sub(r"\s*\[(Radeon[^\]]*)\]", r" \1", p[2]).strip()
        m = re.search(r"\[([^\]]+)\]", p[2])
        return (m.group(1) if m and not p[2].startswith("Device") else p[2]).split(" / ")[0], p[3] if len(p) > 3 else ""
    return "", ""


NV_CAMPOS = ["name", "driver_version", "temperature.gpu", "temperature.gpu.tlimit", "fan.speed", "power.draw",
             "power.limit", "clocks.gr", "clocks.max.gr", "clocks.mem", "clocks.max.mem", "utilization.gpu",
             "memory.used", "memory.total", "pstate", "pcie.link.gen.current", "pcie.link.gen.gpumax",
             "pcie.link.gen.hostmax", "pcie.link.width.current", "pcie.link.width.max", "pci.bus_id"]


def _nvidia():
    """{bus_id curto: {campo: valor}} pelo nvidia-smi (sem ele, vazio)."""
    if not shutil.which("nvidia-smi"):
        return {}
    out = _sh("nvidia-smi", "--query-gpu=" + ",".join(NV_CAMPOS), "--format=csv,noheader,nounits")
    r = {}
    for l in out.splitlines():
        v = [x.strip() for x in l.split(",")]
        if len(v) != len(NV_CAMPOS):
            continue
        d = dict(zip(NV_CAMPOS, v))
        r[d["pci.bus_id"].lower()[-12:]] = d
    return r


def _nvidia_q(bus):
    """Contadores que só o 'nvidia-smi -q' mostra: freios por calor/energia e o tempo de uso total."""
    out = _sh("nvidia-smi", "-q", "-i", bus, tempo=8)
    r = {}
    for chave, rx in (("freio_hw_calor", r"HW Thermal Slowdown\s*:\s*(\d+) us"),
                      ("freio_sw_calor", r"SW Thermal Slowdown\s*:\s*(\d+) us"),
                      ("freio_fonte", r"HW Power Braking\s*:\s*(\d+) us"),
                      ("limite_energia", r"SW Power Capping\s*:\s*(\d+) us"),
                      ("tempo_uso", r"Time Run\s*:\s*(\d+) seconds"),
                      ("vbios", r"VBIOS Version\s*:\s*(\S+)"),
                      ("arquitetura", r"Product Architecture\s*:\s*(.+)")):
        m = re.search(rx, out)
        if m:
            r[chave] = m.group(1).strip() if chave in ("vbios", "arquitetura") else int(m.group(1))
    return r


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _minutos(us):
    s = us / 1e6
    return f"{s:.0f} s" if s < 90 else f"{s / 60:.0f} min" if s < 5400 else f"{_virgula(s / 3600)} h"


def metricas_gpu(p, nv=None):
    m = []
    if p["fab"] == "NVIDIA":
        d = (nv if nv is not None else _nvidia()).get(p["pci"].lower()[-12:])
        if not d:
            return [_metrica("Driver", "—", "o nvidia-smi não respondeu")]
        t, folga = _f(d["temperature.gpu"]), _f(d["temperature.gpu.tlimit"])
        if t is not None:
            lim = t + folga if folga is not None else 90
            m.append(_metrica("Temperatura", f"{t:.0f} °C", f"a placa freia em {lim:.0f} °C", t / lim,
                              _nivel_temp(t, lim)))
        uso = _f(d["utilization.gpu"])
        mu, mt = _f(d["memory.used"]), _f(d["memory.total"])
        m.append(_metrica("Uso", f"{uso:.0f} %" if uso is not None else "—",
                          f"memória de vídeo: {gb(mu * 2 ** 20)} de {gb(mt * 2 ** 20)}" if mu and mt else "",
                          (uso or 0) / 100))
        gr, grmax = _f(d["clocks.gr"]), _f(d["clocks.max.gr"])
        mem = _f(d["clocks.mem"])
        m.append(_metrica("Clock", f"{gr:.0f} MHz" if gr else "—",
                          f"máximo {grmax:.0f} MHz · memória {mem:.0f} MHz" if grmax and mem else "",
                          gr / grmax if gr and grmax else None))
        w, wl, fan = _f(d["power.draw"]), _f(d["power.limit"]), _f(d["fan.speed"])
        m.append(_metrica("Energia", f"{w:.0f} W" if w is not None else "—",
                          (f"de {wl:.0f} W" if wl else "") + (f" · ventoinha {fan:.0f} %" if fan is not None else ""),
                          w / wl if w is not None and wl else None))
        return m
    hw = next(iter(glob.glob(p["dev"] + "/hwmon/hwmon*")), None)
    ts = _temps(hw) if hw else []
    if ts:
        junc = next(((v, c) for l, v, c in ts if l == "junction"), None)
        edge = next(((v, c) for l, v, c in ts if l == "edge"), None) or (ts[0][1], ts[0][2])
        t, crit = junc or edge
        lim = crit or (110 if junc else 100)
        m.append(_metrica("Temperatura", f"{t:.0f} °C", f"a placa freia em {lim:.0f} °C"
                          + (" (ponto mais quente)" if junc else ""), t / lim, _nivel_temp(t, lim)))
    elif p["fab"] != "Intel":
        m.append(_metrica("Temperatura", "—", "a placa não informa"))
    busy = _num(p["dev"] + "/gpu_busy_percent")
    usada = _num(p["dev"] + "/mem_info_vram_used")
    vram_txt = (f"memória {'reservada' if p['integrada'] else 'de vídeo'}: {gb(usada)} de {gb(p['vram'])}"
                if usada is not None and p["vram"] else "")
    m.append(_metrica("Uso", f"{busy} %" if busy is not None else "—", vram_txt or "o driver não informa o uso",
                      busy / 100 if busy is not None else None))
    clk = maxclk = None
    if hw and _num(hw + "/freq1_input"):
        clk = _num(hw + "/freq1_input") / 1e6
    niveis = re.findall(r"(\d+)\s*Mhz", _ler(p["dev"] + "/pp_dpm_sclk"), re.I)
    if niveis:
        maxclk = max(int(x) for x in niveis)
    if p["fab"] == "Intel":
        base = f"/sys/class/drm/{p['card']}"
        clk = _num(base + "/gt_act_freq_mhz") or _num(base + "/gt_cur_freq_mhz") or \
            _num(base + "/device/tile0/gt0/freq0/act_freq")
        maxclk = _num(base + "/gt_max_freq_mhz") or _num(base + "/device/tile0/gt0/freq0/max_freq")
    m.append(_metrica("Clock", f"{clk:.0f} MHz" if clk else "—", f"máximo {maxclk:.0f} MHz" if maxclk else "",
                      clk / maxclk if clk and maxclk else None))
    if hw:
        w = _num(hw + "/power1_average") or _num(hw + "/power1_input")
        cap = _num(hw + "/power1_cap")
        fan = _num(hw + "/fan1_input")
        if w:
            m.append(_metrica("Energia", f"{w / 1e6:.0f} W", (f"de {cap / 1e6:.0f} W" if cap else
                                                              "do processador inteiro" if p["integrada"] else "")
                              + (f" · ventoinha {sd.milhar(fan)} rpm" if fan else ""),
                              w / cap if cap else None))
    return m


def ler_gpus():
    nv = _nvidia()
    comps = []
    lista = placas()
    for i, p in enumerate(lista):
        c = {"id": f"gpu:{p['pci']}", "tipo": "gpu", "icone": "video-display-symbolic", "erros": [], "faixas": [],
             "placa": p}
        d = nv.get(p["pci"].lower()[-12:]) if p["fab"] == "NVIDIA" else None
        nome, fabricante = _nome_lspci(p["pci"])
        codigo = _codinome(p["pci"])
        if d:
            nome = d["name"]
        elif nome:
            nome = (p["fab"] + " " + nome if not nome.startswith((p["fab"], "Radeon")) else nome).replace(
                "AMD AMD", "AMD")
            if nome.startswith("Radeon"):
                nome = "AMD " + nome
            if codigo and codigo not in nome:
                nome += f" ({codigo})"
        m = re.search(r"\[([^\]]+)\]", fabricante)
        fabricante = m.group(1) if m else re.sub(r",?\s*(Technology|Co\.,? Ltd\.?|Inc\.?|Corporation|"
                                                  r"International)\b.*$", "", fabricante).strip()
        c["titulo"] = nome or f"Placa de vídeo {p['fab']}"
        papel = "Integrada no processador" if p["integrada"] else "Placa de vídeo dedicada"
        c["sub"] = " · ".join(x for x in (papel, gb(p["vram"]) + (" reservados da RAM" if p["integrada"] else
                                                                  " de memória") if p["vram"] else
                                          (gb(_f(d["memory.total"]) * 2 ** 20) + " de memória" if d else ""),
                                          "monitor: " + ", ".join(p["monitores"]) if p["monitores"] else
                                          "sem monitor ligado") if x)
        ident = [f"driver {p['drv']}" + (f" {d['driver_version']}" if d else "")]
        q = _nvidia_q(d["pci.bus_id"]) if d else {}
        if q.get("vbios"):
            ident.append(f"VBIOS {q['vbios']}")
        if fabricante and fabricante not in c["titulo"]:
            ident.append(f"fabricante da placa: {fabricante}")
        c["ident"] = "  ·  ".join(ident)
        c["metricas"] = metricas_gpu(p, nv)
        itens = []
        for mt in c["metricas"]:
            if mt["titulo"] == "Temperatura" and mt["valor"] != "—":
                itens.append(_item("temp", "Temperatura agora", mt["valor"], mt["nivel"],
                                   f"Parada, o normal é 30 a 50 °C; jogando, 60 a 80 °C. {mt['sub'].capitalize()}: "
                                   "ali ela reduz o clock e o FPS cai."
                                   + (" Está quente: confira se as ventoinhas giram e tire a poeira."
                                      if mt["nivel"] != OK else "")))
        if d:
            fan = _f(d["fan.speed"])
            if fan is not None:
                itens.append(_item("fan", "Ventoinha", f"{fan:.0f} %", OK,
                                   "Muitas placas param as ventoinhas quando estão frias (modo silencioso); isso é "
                                   "normal. Jogando, elas precisam girar."))
            for chave, titulo, expl, nivel in (
                    ("freio_hw_calor", "Freio por calor (hardware)",
                     "Quanto tempo a placa precisou reduzir o clock por estar quente demais, desde que o PC ligou. "
                     "Zero é o normal.", ATENCAO),
                    ("freio_sw_calor", "Freio por calor (driver)",
                     "Redução de clock que o driver fez para segurar a temperatura, desde que o PC ligou.", ATENCAO),
                    ("freio_fonte", "Freio pedido pela fonte",
                     "A placa reduziu o clock porque faltou energia no conector. Se não for zero, confira o cabo "
                     "PCIe e se a fonte dá conta da placa.", ATENCAO)):
                if chave in q:
                    v = q[chave]
                    itens.append(_item(chave, titulo, _minutos(v) if v else "nunca", OK if v == 0 else nivel, expl,
                                       alerta=v > 0))
            if "limite_energia" in q:
                itens.append(_item("limite_energia", "Tempo no limite de energia", _minutos(q["limite_energia"]) or "0",
                                   OK, "Tempo em que a placa usou toda a energia que pode (desde que o PC ligou). É "
                                       "normal em jogos pesados: é assim que ela tira o máximo."))
            ger, gmax, hmax = d["pcie.link.gen.current"], d.get("pcie.link.gen.gpumax"), d.get("pcie.link.gen.hostmax")
            larg, lmax = d["pcie.link.width.current"], d["pcie.link.width.max"]
            if ger.isdigit():
                limitada = gmax and hmax and gmax.isdigit() and hmax.isdigit() and int(hmax) < int(gmax)
                itens.append(_item("pcie", "Conexão PCIe", f"PCIe {ger}.0 x{larg}" + (f" (a placa aceita {gmax}.0)"
                                                                                   if limitada else ""),
                                   INFO if limitada else OK,
                                   "Por onde passam os dados entre a placa e o processador. "
                                   + (f"O processador ou a placa-mãe vão até PCIe {hmax}.0, então a placa roda mais "
                                      f"devagar que o máximo dela. Pesa pouco quando a memória de vídeo sobra; pesa "
                                      f"mais quando ela enche (texturas no máximo)." if limitada else
                                      "Parada, a placa baixa a velocidade para economizar energia; isso é normal.")
                                   + (f" Usa {larg} de {lmax} linhas: normal em placas que só têm 8 linhas (como "
                                      f"RTX 4060/5060 e RX 7600) ou em slot x8/x4." if larg.isdigit() and lmax.isdigit()
                                      and int(larg) < int(lmax) else "")))
            if q.get("tempo_uso"):
                h = q["tempo_uso"] / 3600
                itens.append(_item("tempo", "Tempo de uso da placa", f"{sd.milhar(int(h))} h", OK,
                                   f"Total gravado pela própria placa: {sd.duracao_horas(h)}."))
            xid = _procurar(r"NVRM: Xid")
            graves = [l for l in xid if re.search(r"Xid \([^)]*\): (48|63|64|74|79|92|94|95|119|120)\b", l)]
            itens.append(_item("xid", "Erros do driver NVIDIA (30 dias)", sd.milhar(len(xid)),
                               OK if not xid else CRITICO if graves else ATENCAO,
                               "Os 'Xid' são os erros que o driver registra quando a placa trava ou faz algo "
                               "errado. Zero é o normal. Um ou outro costuma ser bug de jogo; erro 79 (placa caiu do "
                               "barramento) ou de memória (48, 63, 64, 94, 95) apontam para defeito, fonte fraca, "
                               "cabo mal encaixado ou overclock.", alerta=bool(xid)))
            c["erros"] = xid[-30:]
        else:
            if p["fab"] == "AMD":
                erros = _procurar(rf"amdgpu {re.escape(p['pci'])}.*(ring \S+ timeout|GPU reset|GPU fault|page fault|"
                                  r"GPU hang|VM_L2_PROTECTION|\*ERROR\*)")
                nome_erro = "Erros do driver amdgpu (30 dias)"
            elif p["fab"] == "Intel":
                erros = _procurar(r"(i915|xe) .*(GPU HANG|reset|hang|fault)")
                nome_erro = "Erros do driver Intel (30 dias)"
            else:
                erros = []
                nome_erro = "Erros do driver (30 dias)"
            itens.append(_item("erros", nome_erro, sd.milhar(len(erros)), OK if not erros else ATENCAO,
                               "Travamentos e reinícios da placa que o driver registrou. Zero é o normal. Se aparecem "
                               "sempre no mesmo jogo, é bug do jogo ou do driver; em tudo, pode ser defeito ou "
                               "overclock.", alerta=bool(erros)))
            c["erros"] = erros[-30:]
            if not p["integrada"]:
                ger, gmax, larg, lmax, _mbs = sd._pcie(p["dev"])
                if ger:
                    itens.append(_item("pcie", "Conexão PCIe", f"PCIe {ger}.0 x{larg}", OK,
                                       "Por onde passam os dados entre a placa e o processador. Parada, a placa "
                                       "baixa a velocidade para economizar energia; isso é normal."))
        if p["integrada"] and any(not x["integrada"] for x in lista):
            itens.append(_item("papel", "Papel neste PC", "reserva", OK,
                               "Há uma placa dedicada no PC, então esta fica de reserva"
                               + (" (e desenha a tela do monitor ligado nela)." if p["monitores"] else ".")
                               + " Ligue o monitor na placa dedicada para jogar."))
        c["itens"] = itens
        comps.append(_avaliar(c, {"ok": "Tudo certo: temperatura boa e nenhum erro do driver.",
                                  "info": "Tudo certo: temperatura boa e nenhum erro do driver."}))
    return comps


# ================================================================ memória RAM
def meminfo():
    r = {}
    for l in _ler("/proc/meminfo").splitlines():
        k, _, v = l.partition(":")
        p = v.split()
        if p and p[0].isdigit():
            r[k] = int(p[0]) * 1024
    return r


def modulos_ram():
    """Pentes pelo DMI que o udev publica (sem senha). [] se a placa não informa."""
    out = _sh("udevadm", "info", "--query=property", "/sys/devices/virtual/dmi/id")
    props = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
    mods, slots = [], 0
    i = 0
    while f"MEMORY_DEVICE_{i}_LOCATOR" in props:
        p = lambda k: props.get(f"MEMORY_DEVICE_{i}_{k}", "")          # noqa: E731
        slots += 1
        if p("PRESENT") != "0" and p("SIZE").isdigit():
            fab = p("MANUFACTURER")
            mods.append({"slot": p("LOCATOR"), "banco": p("BANK_LOCATOR"), "tamanho": int(p("SIZE")),
                         "tipo": p("TYPE"), "nominal": int(p("SPEED_MTS") or 0),
                         "atual": int(p("CONFIGURED_SPEED_MTS") or 0),
                         "fab": "" if fab in ("Unknown", "Not Specified") else fab,
                         "modelo": p("PART_NUMBER").strip() if p("PART_NUMBER") not in ("Unknown", "Not Specified")
                         else "", "rank": p("RANK"), "formato": p("FORM_FACTOR"),
                         "volts": p("CONFIGURED_VOLTAGE")})
        i += 1
    maxcap = int(props.get("MEMORY_ARRAY_MAX_CAPACITY") or 0)
    ecc = props.get("MEMORY_ARRAY_ERROR_CORRECTION", "")
    return mods, slots, maxcap, ecc


def _canal(m):
    t = f"{m['banco']} {m['slot']}"
    r = re.search(r"CHANNEL\s*([A-H])|Channel\s*([A-H])|ChannelA|ChannelB|Controller(\d)|_([AB])\d", t, re.I)
    if r:
        return next(g for g in r.groups() if g) if any(r.groups()) else r.group(0)[-1]
    r = re.search(r"\b([AB])\d\b|DIMM_?([AB])", t)
    return next((g for g in r.groups() if g), None) if r else None


def metricas_ram():
    mi = meminfo()
    tot, disp = mi.get("MemTotal", 0), mi.get("MemAvailable", 0)
    usada = tot - disp
    m = [_metrica("Em uso", gb(usada), f"de {_virgula(tot / 1024 ** 3)} GB · {gb(disp)} livres", usada / tot if tot else None,
                  ATENCAO if tot and disp / tot < 0.1 else OK)]
    st, sf = mi.get("SwapTotal", 0), mi.get("SwapFree", 0)
    if st:
        m.append(_metrica("Swap (zram/disco)", gb(st - sf), f"de {gb(st)}", (st - sf) / st, OK))
    else:
        m.append(_metrica("Swap", "nenhum", "sem área de troca"))
    psi = _psi("memory")
    p = psi.get("some", 0)
    m.append(_metrica("Esperando a memória", f"{_virgula(p)} %", "do tempo, no último minuto", min(p / 20, 1),
                      ATENCAO if p >= 10 else OK))
    return m


def ler_ram():
    mods, slots, maxcap, ecc = modulos_ram()
    mi = meminfo()
    c = {"id": "ram", "tipo": "ram", "icone": "media-flash-symbolic", "erros": [], "faixas": []}
    tipos = sorted({m["tipo"] for m in mods if m["tipo"] and m["tipo"] != "Unknown"})
    total_mod = sum(m["tamanho"] for m in mods)
    c["titulo"] = f"Memória RAM {gb(total_mod or mi.get('MemTotal', 0))}" + (f" {tipos[0]}" if tipos else "")
    vel = max((m["atual"] for m in mods), default=0)
    canais = {_canal(m) for m in mods} - {None}
    if mods:
        c["sub"] = " · ".join(x for x in (
            f"{len(mods)} {'pente' if len(mods) == 1 else 'pentes'} de " + " + ".join(gb(m["tamanho"]) for m in mods),
            f"{sd.milhar(vel)} MT/s" if vel else "",
            "canal duplo" if len(canais) >= 2 else "canal único" if len(mods) == 1 or len(canais) == 1 else "") if x)
    else:
        c["sub"] = f"{gb(mi.get('MemTotal', 0))} no total"
    fabs = sorted({m["fab"] for m in mods if m["fab"]})
    c["ident"] = "  ·  ".join(x for x in (", ".join(fabs), ", ".join(sorted({m["modelo"] for m in mods if m["modelo"]})))
                              if x)
    metr = metricas_ram()
    if mods:
        metr.insert(1, _metrica("Pentes", f"{len(mods)} × {gb(mods[0]['tamanho'])}" if len({m['tamanho'] for m in mods})
                                == 1 else " + ".join(gb(m["tamanho"]) for m in mods),
                                f"{slots - len(mods)} de {slots} slots livres" + (f" · cabe até {gb(maxcap)}"
                                                                                   if maxcap else "")))
    c["metricas"] = metr
    itens = []
    for m in mods:
        partes = [gb(m["tamanho"]), m["tipo"] if m["tipo"] != "Unknown" else "",
                  f"{sd.milhar(m['atual'])} MT/s" if m["atual"] else "", m["fab"], m["modelo"]]
        canal = _canal(m)
        itens.append(_item(f"slot:{m['slot']}:{m['banco']}",
                           f"Slot {m['slot']}" + (f" · canal {canal}" if canal else f" ({m['banco']})" if m["banco"]
                                                  else ""),
                           " · ".join(x for x in partes if x), OK,
                           "Pente instalado neste slot." + (f" Rank {m['rank']}." if m["rank"] else "")
                           + (f" Tensão configurada: {m['volts']} V." if m["volts"] and m["volts"] != "1" else "")))
    if len(mods) == 1:
        itens.append(_item("canal", "Canal da memória", "único (1 pente)", ATENCAO if slots >= 2 else INFO,
                           "Com um pente só, a memória usa um canal e entrega metade da velocidade. O processador "
                           "perde uns 10 a 20 % em jogos, e a placa de vídeo integrada perde até 40 %. Dois pentes "
                           "iguais (por exemplo 2 × 8 GB em vez de 1 × 16 GB) resolvem."))
    elif len(mods) >= 2 and len(canais) == 1:
        itens.append(_item("canal", "Canal da memória", "os pentes estão no mesmo canal", ATENCAO,
                           "Os dois pentes estão em slots do mesmo canal, então a memória roda como canal único "
                           "(metade da velocidade). Mude um deles de slot: o manual da placa-mãe diz quais slots "
                           "formam o canal duplo (normalmente o 2º e o 4º, contando a partir do processador)."))
    elif len(canais) >= 2:
        itens.append(_item("canal", "Canal da memória", "duplo", OK,
                           "Os pentes estão em canais diferentes, então a memória trabalha com toda a velocidade."))
    abaixo = [m for m in mods if m["atual"] and m["nominal"] and m["atual"] < m["nominal"]]
    if abaixo:
        m = abaixo[0]
        itens.append(_item("velocidade", "Velocidade da memória",
                           f"{sd.milhar(m['atual'])} de {sd.milhar(m['nominal'])} MT/s", INFO,
                           "Os pentes aceitam mais do que estão rodando. Ative o perfil XMP (Intel) ou "
                           "DOCP/EXPO (AMD) no BIOS para usar a velocidade completa: costuma dar uns 5 a 15 % em "
                           "jogos. Se o PC ficar instável depois, volte ao padrão."))
    elif mods and vel:
        itens.append(_item("velocidade", "Velocidade da memória", f"{sd.milhar(vel)} MT/s", OK,
                           "Os pentes estão rodando na velocidade que informam."))
    if len({(m["tamanho"], m["modelo"], m["atual"]) for m in mods}) > 1:
        itens.append(_item("iguais", "Pentes diferentes", "sim", INFO,
                           "Os pentes não são iguais (tamanho, modelo ou velocidade). Funciona, mas todos rodam na "
                           "velocidade do mais lento, e pentes de tamanhos diferentes perdem parte do canal duplo."))
    if maxcap and slots:
        itens.append(_item("max", "Quanto a placa-mãe aceita", f"até {gb(maxcap)} em {slots} slots", OK,
                           f"Bom saber antes de comprar mais memória: {slots - len(mods)} slots estão livres."))
    # erros de memória corrigidos/não corrigidos (EDAC, só em memória ECC)
    ce = sum(_num(f, 0) for f in glob.glob("/sys/devices/system/edac/mc/mc*/ce_count"))
    ue = sum(_num(f, 0) for f in glob.glob("/sys/devices/system/edac/mc/mc*/ue_count"))
    if glob.glob("/sys/devices/system/edac/mc/mc*/ce_count"):
        itens.append(_item("edac", "Erros de memória detectados (ECC)", f"{sd.milhar(ce)} corrigidos, "
                           f"{sd.milhar(ue)} sem correção", OK if ce + ue == 0 else CRITICO if ue else ATENCAO,
                           "A memória ECC corrige erros sozinha e conta quantos aconteceram. Erros que crescem "
                           "indicam um pente com defeito.", alerta=ce + ue > 0))
    falhas = _procurar(r"Memory failure|EDAC .*(CE|UE) |Hardware Error.*(memory|DRAM)|Corrected error.*memory")
    itens.append(_item("erros", "Erros de memória no registro (30 dias)", sd.milhar(len(falhas)),
                       OK if not falhas else ATENCAO,
                       "Avisos de erro de memória que o processador ou o kernel registraram. Zero é o normal. Em PC "
                       "sem ECC um pente ruim costuma aparecer como travamentos e programas fechando: faça o teste "
                       "completo da memória abaixo.", alerta=bool(falhas)))
    oom = _procurar(r"Out of memory: Killed process")
    eo = [l for l in _sh("journalctl", "-u", "earlyoom", "--since", "-30d", "-q", "--no-pager", "-o", "cat",
                         tempo=10).splitlines() if re.search(r"sending SIG(TERM|KILL) to process", l)]
    fechados = len(oom) + len(eo)
    itens.append(_item("oom", "Programas fechados por falta de memória (30 dias)", sd.milhar(fechados),
                       OK if fechados == 0 else ATENCAO if fechados >= 3 else INFO,
                       "Quando a RAM acaba, o earlyoom (ou o próprio kernel) fecha o programa que mais gasta para o "
                       "PC não travar. Se isso acontece sempre, feche abas e programas, ligue o zram (página "
                       "Memória) ou ponha mais memória."))
    psi = _psi("memory")
    if psi:
        p = psi.get("full300", 0)
        itens.append(_item("psi", "Tempo travado esperando memória", f"{_virgula(p)} %", ATENCAO if p >= 5 else OK,
                           "Média dos últimos 5 minutos em que todos os programas ficaram parados esperando a memória "
                           "(a RAM acabou e o sistema está buscando no swap). Perto de zero é o normal."))
    c["erros"] = (falhas + oom)[-30:]
    c["itens"] = itens
    c["memtest"] = memtest_instalado()
    return _avaliar(c, {"ok": "Tudo certo: sem erros e com a memória bem montada.",
                        "info": "Funciona bem; veja abaixo uma dica para tirar mais da memória."})


def memtest_instalado():
    return bool(glob.glob("/boot/memtest86+*"))


def secure_boot():
    for f in glob.glob("/sys/firmware/efi/efivars/SecureBoot-*"):
        try:
            with open(f, "rb") as a:
                return a.read()[-1:] == b"\x01"
        except OSError:
            pass
    return False


# ================================================================ placa-mãe
CHIPS_PLACA = ("gigabyte_wmi", "nct6775", "nct6683", "nct6687", "it87", "it8686", "it8688", "asus_wmi_sensors",
               "asusec", "asus-ec-sensors", "dell_smm", "thinkpad", "hp_wmi", "f71882fg", "w83627ehf", "sch5627",
               "acpi_fan", "asus", "msi_ec", "legion_hwmon")


def _sensores_placa():
    hm = hwmons()
    temps, fans, volts = [], [], []
    for chip, hs in hm.items():
        if chip not in CHIPS_PLACA and not chip.startswith(("nct6", "it8", "asus")):
            continue
        for h in hs:
            for n, (l, v, _c) in enumerate(_temps(h), 1):
                if -5 < v < 125:
                    temps.append((l or f"sensor {n}", v))
            for f in sorted(glob.glob(h + "/fan*_input")):
                b = f[:-len("_input")]
                rpm = _num(f)
                if rpm is not None:
                    fans.append((_ler(b + "_label") or f"ventoinha {re.sub(r'\D', '', os.path.basename(b))}", rpm))
            for f in sorted(glob.glob(h + "/in*_input")):
                b = f[:-len("_input")]
                l = _ler(b + "_label")
                if l and _num(f):
                    volts.append((l, _num(f) / 1000))
    return temps, fans, volts


def _uptime():
    try:
        return float(_ler("/proc/uptime").split()[0])
    except (ValueError, IndexError):
        return 0


def metricas_placa():
    temps, fans, _v = _sensores_placa()
    m = []
    if temps:
        t = max(v for _l, v in temps)
        m.append(_metrica("Temperatura", f"{t:.0f} °C", f"o mais quente de {len(temps)} sensores", t / 90,
                          ATENCAO if t >= 75 else OK))
    else:
        m.append(_metrica("Temperatura", "—", "a placa não informa ao Linux"))
    girando = [r for _l, r in fans if r > 0]
    if fans:
        m.append(_metrica("Ventoinhas", f"{len(girando)} de {len(fans)}", "girando · " + ", ".join(
            f"{sd.milhar(r)} rpm" for r in girando[:3]) if girando else "paradas agora"))
    else:
        m.append(_metrica("Ventoinhas", "—", "a placa não informa ao Linux"))
    data = _ler("/sys/class/dmi/id/bios_date")
    m.append(_metrica("BIOS", _ler("/sys/class/dmi/id/bios_version") or "—", f"de {data_bios(data)}" if data else ""))
    up = _uptime()
    m.append(_metrica("Ligado há", sd.duracao_horas(up / 3600) if up >= 3600 else f"{up / 60:.0f} min",
                      "desde " + time.strftime("%d/%m às %H:%M", time.localtime(time.time() - up))))
    return m


def ler_placa():
    dmi = lambda k: _ler(f"/sys/class/dmi/id/{k}")              # noqa: E731
    fab, modelo = dmi("board_vendor"), dmi("board_name")
    sys_fab, produto = dmi("sys_vendor"), dmi("product_name")
    chassi = dmi("chassis_type")
    notebook = chassi in ("8", "9", "10", "14", "31", "32") or bool(glob.glob("/sys/class/power_supply/BAT*"))
    lixo = ("To be filled", "Default string", "System Product Name", "O.E.M.", "Not Applicable", "")
    if notebook and produto not in lixo:
        titulo = f"{sys_fab} {produto}".strip()
    else:
        titulo = f"{fab} {modelo}".replace("Technology Co., Ltd.", "").replace("Co., Ltd.", "").replace(
            "Computer Inc.", "").replace("COMPUTER INC.", "").replace("  ", " ").strip() or "Placa-mãe"
    c = {"id": "placa", "tipo": "placa", "icone": "computer-symbolic", "titulo": titulo, "erros": [], "faixas": []}
    c["sub"] = ("Notebook" if notebook else "Placa-mãe") + (f" · BIOS {dmi('bios_version')}" if dmi("bios_version")
                                                            else "")
    c["ident"] = "  ·  ".join(x for x in (f"BIOS de {dmi('bios_vendor')}" if dmi("bios_vendor") else "",
                                          f"placa {fab} {modelo}" if notebook and modelo else "") if x)
    c["metricas"] = metricas_placa()
    itens = []
    data = dmi("bios_date")
    try:
        anos = (time.time() - time.mktime(time.strptime(data, "%m/%d/%Y"))) / (365.25 * 86400)
    except ValueError:
        anos = None
    if anos is not None:
        itens.append(_item("bios", "Idade do BIOS", f"{dmi('bios_version')} de {data_bios(data)[3:]}", INFO if anos >= 3 else OK,
                           (f"O BIOS tem {_virgula(anos)} anos. " if anos >= 1 else "O BIOS é recente. ")
                           + "Atualizações do fabricante corrigem falhas de segurança, compatibilidade com memórias "
                             "e processadores e às vezes estabilidade. "
                           + ("Vale ver no site do fabricante se tem versão nova (atualize com o PC ligado na "
                              "tomada e sem pressa: queda de energia no meio estraga a placa)." if anos >= 3 else
                              "Não precisa mexer.")))
    temps, fans, volts = _sensores_placa()
    if temps:
        rotulados = all(not l.startswith("sensor ") for l, _v in temps)
        valor = (", ".join(f"{l} {v:.0f} °C" for l, v in temps) if rotulados else
                 ", ".join(f"{v:.0f}" for _l, v in temps) + " °C")
        quente = max(v for _l, v in temps)
        itens.append(_item("temps", f"Sensores de temperatura ({len(temps)})", valor,
                           ATENCAO if quente >= 75 else OK,
                           "Sensores da placa-mãe: chipset, reguladores de energia do processador e o ar dentro do "
                           "gabinete (a placa não diz qual é qual). Abaixo de 60 °C está ótimo; acima de 75 °C o "
                           "gabinete precisa de mais ventilação."))
    if fans:
        itens.append(_item("fans", f"Ventoinhas ({len(fans)})", ", ".join(
            f"{l} {sd.milhar(r)} rpm" if r else f"{l} parada" for l, r in fans), OK,
            "Rotação de cada ventoinha ligada na placa-mãe. Parada pode ser normal (desligada pela curva do BIOS ou "
            "conector sem nada); se ela deveria girar, confira o cabo."))
    if not fans and not notebook:
        itens.append(_item("fans", "Ventoinhas", "não informadas", INFO,
                           "O chip que controla as ventoinhas desta placa não tem driver no Linux ou ele não está "
                           "carregado. Não é defeito: as ventoinhas funcionam normalmente pelo BIOS."))
    if volts:
        itens.append(_item("volts", f"Tensões ({len(volts)})", ", ".join(f"{l} {_virgula(v, 2)} V" for l, v in volts),
                           OK, "Tensões que a placa-mãe mede (da fonte e dos reguladores). Variação de uns 5 % em "
                               "volta do valor nominal (12 V, 5 V, 3,3 V) é normal."))
    aer = 0
    for f in glob.glob("/sys/bus/pci/devices/*/aer_dev_correctable"):
        m = re.search(r"TOTAL_ERR_COR (\d+)", _ler(f))
        aer += int(m.group(1)) if m else 0
    fatal = 0
    for f in glob.glob("/sys/bus/pci/devices/*/aer_dev_fatal") + glob.glob("/sys/bus/pci/devices/*/aer_dev_nonfatal"):
        m = re.search(r"TOTAL_ERR_(FATAL|NONFATAL) (\d+)", _ler(f))
        fatal += int(m.group(2)) if m else 0
    reg = _procurar(r"PCIe Bus Error|AER: (Corrected|Uncorrected|Multiple)")
    itens.append(_item("aer", "Erros no barramento PCIe", f"{sd.milhar(aer)} corrigidos, {sd.milhar(fatal)} graves"
                       + (f" · {sd.milhar(len(reg))} no registro (30 dias)" if reg else ""),
                       OK if aer + fatal + len(reg) == 0 else ATENCAO if fatal or aer > 100 or len(reg) > 50 else INFO,
                       "O barramento PCIe liga a placa de vídeo, o NVMe e a rede ao processador. Erros corrigidos de "
                       "vez em quando não fazem mal; muitos indicam encaixe ruim, cabo extensor (riser) ou slot com "
                       "problema. Contado desde que o PC ligou.", alerta=fatal > 0))
    c["erros"] = reg[-30:]
    c["itens"] = itens
    c["notebook"] = notebook
    return _avaliar(c, {"ok": "Tudo certo com a placa-mãe.", "info": "Tudo certo com a placa-mãe."})


# ================================================================ bateria
def metricas_bateria(b):
    m = []
    cap = _num(b + "/capacity")
    st = {"Charging": "carregando", "Discharging": "na bateria", "Full": "carregada",
          "Not charging": "na tomada, sem carregar"}.get(_ler(b + "/status"), _ler(b + "/status").lower())
    m.append(_metrica("Carga", f"{cap} %" if cap is not None else "—", st, (cap or 0) / 100,
                      ATENCAO if cap is not None and cap < 15 else OK))
    cheia = _num(b + "/energy_full") or _num(b + "/charge_full")
    proj = _num(b + "/energy_full_design") or _num(b + "/charge_full_design")
    if cheia and proj:
        s = min(cheia / proj, 1.2)
        m.append(_metrica("Saúde", f"{s * 100:.0f} %", "da capacidade de quando era nova", min(s, 1),
                          OK if s >= 0.7 else ATENCAO if s >= 0.4 else CRITICO))
    ciclos = _num(b + "/cycle_count")
    if ciclos:
        m.append(_metrica("Ciclos", sd.milhar(ciclos), "cargas completas desde nova"))
    w = _num(b + "/power_now")
    if w:
        m.append(_metrica("Consumo", f"{_virgula(w / 1e6)} W", "agora"))
    return m


def ler_baterias():
    comps = []
    for b in sorted(glob.glob("/sys/class/power_supply/BAT*")):
        if _ler(b + "/type") != "Battery" or _ler(b + "/present") == "0":
            continue
        nome = " ".join(x for x in (_ler(b + "/manufacturer"), _ler(b + "/model_name")) if x) or "Bateria"
        c = {"id": "bat:" + os.path.basename(b), "tipo": "bateria", "icone": "battery-good-symbolic",
             "titulo": nome, "erros": [], "faixas": [], "caminho": b}
        c["sub"] = " · ".join(x for x in ("Bateria do notebook", _ler(b + "/technology")) if x)
        c["ident"] = f"nº de série {_ler(b + '/serial_number')}" if _ler(b + "/serial_number") else ""
        c["metricas"] = metricas_bateria(b)
        itens = []
        cheia = _num(b + "/energy_full") or _num(b + "/charge_full")
        proj = _num(b + "/energy_full_design") or _num(b + "/charge_full_design")
        un = "Wh" if _num(b + "/energy_full") else "Ah"
        if cheia and proj:
            s = cheia / proj
            itens.append(_item("saude", "Saúde da bateria", f"{s * 100:.0f} %",
                               OK if s >= 0.7 else ATENCAO if s >= 0.4 else CRITICO,
                               f"Carregada, ela guarda {_virgula(cheia / 1e6)} {un}; nova guardava "
                               f"{_virgula(proj / 1e6)} {un}. Toda bateria perde capacidade com o tempo. Abaixo de "
                               f"70 % a duração cai bastante; abaixo de 40 % vale trocar.", alerta=s < 0.4))
        ciclos = _num(b + "/cycle_count")
        if ciclos:
            itens.append(_item("ciclos", "Ciclos de carga", sd.milhar(ciclos), OK if ciclos < 500 else INFO,
                               "Baterias de notebook costumam aguentar de 300 a 1.000 ciclos antes de perder "
                               "muita capacidade."))
        lim = _ler(b + "/charge_control_end_threshold")
        if lim:
            itens.append(_item("limite", "Limite de carga", f"{lim} %", OK,
                               "Parar a carga antes dos 100 % (80 % é o ideal para quem fica na tomada) faz a "
                               "bateria durar muito mais anos."))
        c["itens"] = itens
        comps.append(_avaliar(c, {"ok": "Bateria em bom estado.", "info": "Bateria em bom estado."}))
    return comps


# ================================================================ avaliação, leitura e ao vivo
def _avaliar(c, frases):
    piores = [i for i in c["itens"] if i["nivel"] in (ATENCAO, CRITICO)]
    nivel = max((i["nivel"] for i in c["itens"]), key=lambda n: ORDEM[n], default=OK)
    c["nivel"] = nivel
    if nivel == CRITICO:
        c["resumo"] = "Precisa de cuidado agora: " + "; ".join(
            f"{i['titulo'].lower()}: {i['valor']}" for i in piores if i["nivel"] == CRITICO)
    elif nivel == ATENCAO:
        c["resumo"] = "Funciona, mas fique de olho: " + "; ".join(
            f"{i['titulo'].lower()}: {i['valor']}" for i in piores)
    else:
        c["resumo"] = frases.get(nivel, frases["ok"])
    return c


def ler():
    """Todos os componentes, menos os discos."""
    comps = []
    for f in (ler_cpu, ler_gpus, ler_ram, ler_placa, ler_baterias):
        try:
            r = f()
        except Exception as e:     # noqa: BLE001 - um componente que falha não esconde os outros
            print(f"saude_componentes: {f.__name__}: {e}", file=sys.stderr)
            continue
        comps += r if isinstance(r, list) else [r]
    return comps


def ao_vivo(comps):
    """{id: métricas} rápidas (sem registro do sistema), para atualizar a página a cada 2 segundos."""
    nv = _nvidia() if any(c["tipo"] == "gpu" and c["placa"]["fab"] == "NVIDIA" for c in comps) else {}
    r = {}
    for c in comps:
        try:
            if c["tipo"] == "cpu":
                r[c["id"]] = metricas_cpu()
            elif c["tipo"] == "gpu":
                r[c["id"]] = metricas_gpu(c["placa"], nv)
            elif c["tipo"] == "ram":
                m = metricas_ram()
                pentes = next((x for x in c["metricas"] if x["titulo"] == "Pentes"), None)
                if pentes:
                    m.insert(1, pentes)
                r[c["id"]] = m
            elif c["tipo"] == "placa":
                r[c["id"]] = metricas_placa()
            elif c["tipo"] == "bateria":
                r[c["id"]] = metricas_bateria(c["caminho"])
        except Exception:          # noqa: BLE001 - na próxima leitura tenta de novo
            pass
    return r


# ================================================================ histórico e alertas
def _historico():
    try:
        with open(HIST) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _salvar(h):
    os.makedirs(os.path.dirname(HIST), exist_ok=True)
    tmp = HIST + ".tmp"
    with open(tmp, "w") as f:
        json.dump(h, f, ensure_ascii=False, indent=1)
    os.replace(tmp, HIST)


def alertas_novos(comps=None):
    """[(componente, nível, texto)] de erros que ficam (não do momento) e ainda não foram avisados."""
    comps = comps if comps is not None else ler()
    h = _historico()
    avisados = h.setdefault("avisados", {})
    novos = []
    for c in comps:
        ja = set(avisados.get(c["id"], []))
        agora = set()
        for i in c["itens"]:
            if i.get("alerta") and i["nivel"] in (ATENCAO, CRITICO):
                chave = f"{i['chave']}={i['valor']}"
                agora.add(chave)
                if chave not in ja:
                    novos.append((c["titulo"], i["nivel"], f"{i['titulo']}: {i['valor']}"))
        avisados[c["id"]] = sorted(agora)
    try:
        _salvar(h)
    except OSError:
        pass
    return novos


# ================================================================ teste de carga do processador
def ultimo_teste_cpu():
    return _historico().get("teste_cpu")


def teste_cpu(segundos=60, avisar=lambda seg, temp, mhz: None, parar=lambda: False):
    """Põe todos os threads a 100 % por 'segundos' e mede temperatura e clock a cada segundo.

    Mostra se o cooler dá conta e se o processador mantém o clock (sem freio por calor ou energia)."""
    n = os.cpu_count() or 1
    t0, lim, _s = temp_cpu()
    lim = lim or 95
    cargas = []
    amostras = []
    try:
        for _ in range(n):
            cargas.append(subprocess.Popen(["nice", "-n", "10", sys.executable, "-I", "-S", "-c", "while 1: pass"],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        inicio = time.time()
        while time.time() - inicio < segundos:
            if parar():
                return None
            time.sleep(1)
            t, _l, _s = temp_cpu()
            media, _m, _x = clocks_cpu()
            amostras.append((time.time() - inicio, t, media))
            avisar(time.time() - inicio, t, media)
    finally:
        for p in cargas:
            p.kill()
        for p in cargas:
            p.wait()
    temps = [t for _s, t, _m in amostras if t is not None]
    mhz = [m for _s, _t, m in amostras if m]
    if not mhz:
        return None
    _a, _b, maximo = clocks_cpu()
    inicio_mhz = sum(mhz[2:7]) / max(len(mhz[2:7]), 1) if len(mhz) > 8 else mhz[0]
    fim_mhz = sum(mhz[-10:]) / len(mhz[-10:])
    tmax = max(temps) if temps else None
    queda = (inicio_mhz - fim_mhz) / inicio_mhz if inicio_mhz else 0
    if tmax is not None and tmax >= lim - 2:
        nivel, veredito = ATENCAO, "chegou ao limite de temperatura"
        texto = (f"Chegou a {tmax:.0f} °C, o limite em que o processador freia para não esquentar mais. O cooler "
                 "não está dando conta da carga máxima: tire a poeira, confira se o cooler está bem preso e, se o "
                 "PC tem uns anos, troque a pasta térmica.")
    elif queda > 0.12:
        nivel, veredito = ATENCAO, f"o clock caiu {queda:.0%}".replace("%", " %")
        texto = (f"O clock caiu de {ghz(inicio_mhz)} para {ghz(fim_mhz)} durante o teste"
                 + (f", com {tmax:.0f} °C" if tmax is not None else "") + ". O processador freou, por calor ou "
                 "pelo limite de energia da placa-mãe. Melhorar a ventilação costuma resolver.")
    else:
        nivel, veredito = OK, "estável"
        texto = (f"Estável: com todos os {n} threads no máximo, chegou a "
                 + (f"{tmax:.0f} °C " if tmax is not None else "")
                 + f"e manteve {ghz(fim_mhz)} até o fim. O cooler dá conta.")
    r = {"data": time.strftime("%d/%m/%Y às %H:%M"), "segundos": segundos, "threads": n,
         "temp_ini": t0, "temp_max": tmax or 0, "limite": lim, "mhz_carga": fim_mhz, "mhz_inicio": inicio_mhz,
         "mhz_max": maximo, "queda": queda, "nivel": nivel, "veredito": veredito, "texto": texto,
         "amostras": [(round(s, 1), t, round(m or 0)) for s, t, m in amostras]}
    h = _historico()
    h["teste_cpu"] = r
    try:
        _salvar(h)
    except OSError:
        pass
    return r


# ================================================================ linha de comando
if __name__ == "__main__":
    if "--alertas" in sys.argv:
        for comp, nivel, texto in alertas_novos():
            print(f"[{nivel}] {comp}: {texto}")
        sys.exit(0)
    if "--teste-cpu" in sys.argv:
        r = teste_cpu(20, lambda s, t, m: print(f"  {s:4.0f} s  {t or 0:5.1f} °C  {ghz(m or 0)}"))
        print(r and r["texto"])
        sys.exit(0)
    for c in ler():
        print(f"\n== {c['titulo']}  [{NOME_NIVEL[c['nivel']]}]\n   {c['sub']}\n   {c['ident']}\n   {c['resumo']}")
        for m in c["metricas"]:
            print(f"   · {m['titulo']}: {m['valor']}  ({m['sub']})")
        for i in c["itens"]:
            print(f"   - [{i['nivel']:7}] {i['titulo']}: {i['valor']}")
        for l in c["erros"][-3:]:
            print("     !", l[:140])
