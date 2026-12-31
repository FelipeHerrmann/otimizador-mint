#!/usr/bin/env python3
"""Controle das ventoinhas: velocidade fixa ou curva (temperatura -> %), com travas de segurança.

Fontes de ventoinha:
  * hwmon com pwmN e pwmN_enable: placa-mãe (it87, nct6775 e outros) e placas AMD (amdgpu)
  * NVIDIA pelo NVML (libnvidia-ml), sem Coolbits e sem X

Ler funciona como usuário. Mudar a velocidade precisa de root: quem aplica é o serviço
otimizador-mint-ventoinhas (este arquivo com --servico), que lê /etc/otimizador-mint/ventoinhas.json
a cada 2 segundos. Ao parar (ou se cair), cada ventoinha volta ao controle automático do BIOS/driver.

Travas:
  * nunca abaixo do mínimo da ventoinha (20 % nas da placa-mãe, o mínimo do driver nas NVIDIA);
  * processador a 90 °C ou placa de vídeo a 3 °C do limite: 100 % na hora, em qualquer modo;
  * temperatura que não dá para ler por 3 leituras seguidas: a ventoinha volta para o automático;
  * para baixar, espera a temperatura cair 3 °C (histerese) e desce no máximo 8 % por leitura.
"""
import ctypes
import glob
import json
import os
import re
import signal
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import saude_componentes as sc     # noqa: E402

CONFIG = "/etc/otimizador-mint/ventoinhas.json"
ESTADO = "/run/otimizador-mint-ventoinhas.json"      # o que o serviço está fazendo agora (a janela lê)
PLACA = "/etc/otimizador-mint/ventoinhas-placa.json"  # as curvas do BIOS, copiadas do chip antes de o app mexer
ORIGINAL = "/run/otimizador-mint-ventoinhas-orig.json"
MIN_PWM = 20
CPU_EMERGENCIA = 90

PERFIS = {
    # nome: (pontos da curva da placa-mãe/processador, pontos da placa de vídeo)
    "silencioso": ([[30, 20], [50, 25], [65, 40], [75, 65], [85, 100]],
                   [[30, 30], [55, 30], [68, 45], [78, 70], [85, 100]]),
    "equilibrado": ([[30, 25], [45, 30], [60, 50], [72, 75], [82, 100]],
                    [[30, 30], [50, 35], [63, 55], [74, 80], [82, 100]]),
    "desempenho": ([[30, 35], [45, 45], [58, 65], [68, 85], [78, 100]],
                   [[30, 35], [45, 45], [58, 70], [68, 90], [76, 100]]),
    "maximo": ([[0, 100], [100, 100]], [[0, 100], [100, 100]]),
}
NOME_PERFIL = {"silencioso": "Silencioso", "equilibrado": "Equilibrado", "desempenho": "Desempenho",
               "maximo": "Máximo", "personalizado": "Personalizado"}


def _ler(caminho, padrao=""):
    try:
        with open(caminho) as f:
            return f.read().strip()
    except OSError:
        return padrao


def _int(caminho):
    try:
        return int(_ler(caminho))
    except ValueError:
        return None


def _gravar(caminho, valor):
    with open(caminho, "w") as f:
        f.write(str(valor))


# ================================================================ NVIDIA (NVML)
class NVML:
    def __init__(self):
        self.ok = False
        try:
            self.l = ctypes.CDLL("libnvidia-ml.so.1")
            self.ok = self.l.nvmlInit_v2() == 0
        except OSError:
            self.l = None
        self._placas = []

    def placas(self):
        if not self.ok:
            return []
        if self._placas:            # a lista não muda com o PC ligado, e montá-la custa 2 ms
            return self._placas
        n = ctypes.c_uint()
        if self.l.nvmlDeviceGetCount_v2(ctypes.byref(n)):
            return []
        r = []
        for i in range(n.value):
            h = ctypes.c_void_p()
            if self.l.nvmlDeviceGetHandleByIndex_v2(i, ctypes.byref(h)):
                continue
            nome = ctypes.create_string_buffer(96)
            self.l.nvmlDeviceGetName(h, nome, 96)
            fans = ctypes.c_uint()
            self.l.nvmlDeviceGetNumFans(h, ctypes.byref(fans))
            mn, mx = ctypes.c_uint(), ctypes.c_uint()
            if self.l.nvmlDeviceGetMinMaxFanSpeed(h, ctypes.byref(mn), ctypes.byref(mx)):
                mn.value, mx.value = 30, 100
            r.append({"indice": i, "h": h, "nome": nome.value.decode(errors="replace"), "fans": fans.value,
                      "min": mn.value or 30, "max": mx.value or 100})
        self._placas = r
        return r

    def temp(self, h):
        t = ctypes.c_uint()
        return t.value if self.l.nvmlDeviceGetTemperature(h, 0, ctypes.byref(t)) == 0 else None

    def limite(self, h):
        """Temperatura em que a placa começa a frear (slowdown)."""
        t = ctypes.c_uint()
        if self.l.nvmlDeviceGetTemperatureThreshold(h, 1, ctypes.byref(t)) == 0 and t.value:
            return t.value
        return 87

    def velocidade(self, h, fan):
        s = ctypes.c_uint()
        return s.value if self.l.nvmlDeviceGetFanSpeed_v2(h, fan, ctypes.byref(s)) == 0 else None

    def rpm(self, h, fan):
        # nvmlFanSpeedInfo_t {version, fan, speed}; versão 1 = sizeof | (1 << 24)
        class Info(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint), ("fan", ctypes.c_uint), ("speed", ctypes.c_uint)]
        i = Info(ctypes.sizeof(Info) | (1 << 24), fan, 0)
        f = getattr(self.l, "nvmlDeviceGetFanSpeedRPM", None)
        return i.speed if f and f(h, ctypes.byref(i)) == 0 else None

    def definir(self, h, fan, pct):
        return self.l.nvmlDeviceSetFanSpeed_v2(h, fan, int(pct)) == 0

    def automatico(self, h, fan):
        return self.l.nvmlDeviceSetDefaultFanSpeed_v2(h, fan) == 0


_NV = None


def nvml():
    global _NV
    if _NV is None:
        _NV = NVML()
    return _NV


# ================================================================ descobrir ventoinhas e temperaturas
CHIP_NOME = {"amdgpu": "placa de vídeo AMD", "it87": "placa-mãe", "it8688": "placa-mãe", "it8686": "placa-mãe",
             "it8689": "placa-mãe", "it8792": "placa-mãe (2º chip)", "nct6775": "placa-mãe", "nct6779": "placa-mãe",
             "nct6798": "placa-mãe", "nct6687": "placa-mãe", "nct6683": "placa-mãe", "dell_smm": "notebook",
             "thinkpad": "notebook", "asus": "notebook"}


def _id_hwmon(h):
    """Identificador estável de um chip hwmon (o número hwmonN muda de um boot para outro)."""
    dev = os.path.realpath(h + "/device") if os.path.exists(h + "/device") else h
    return f"{_ler(h + '/name')}@{os.path.basename(dev)}"


def _hwmon_por_id(ident):
    for h in glob.glob("/sys/class/hwmon/hwmon*"):
        if _id_hwmon(h) == ident:
            return h
    return None


def ventoinhas():
    """Todas as ventoinhas que dá para controlar: [{id, nome, tipo, ...}]."""
    r = []
    for h in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        chip = _ler(h + "/name")
        for p in sorted(glob.glob(h + "/pwm[0-9]")):
            n = re.sub(r"\D", "", os.path.basename(p))
            if not os.path.exists(p + "_enable"):
                continue
            if chip != "amdgpu" and not os.path.exists(f"{h}/fan{n}_input"):
                continue          # canal sem sensor de rotação: não dá para conferir o que ele faz
            rpm = _int(f"{h}/fan{n}_input")
            amd = chip == "amdgpu"
            rotulo = _ler(f"{h}/fan{n}_label")
            if amd:
                nome = "Ventoinhas da placa de vídeo AMD"
            else:
                tipo_chip = "placa-mãe" if chip.startswith("it8") else CHIP_NOME.get(chip, chip)
                nome = rotulo or f"Ventoinha {n} da {tipo_chip}"
                if not rotulo and n == "1" and not amd:
                    nome = "Ventoinha 1 (normalmente o cooler do processador)"
            r.append({"id": f"pwm:{_id_hwmon(h)}:{n}", "tipo": "pwm", "chip": chip, "hwmon": h, "n": n,
                      "nome": nome, "rpm": rpm, "pct": round((_int(p) or 0) * 100 / 255),
                      "modo_chip": _int(p + "_enable"), "min": 0 if amd else MIN_PWM,
                      "fonte_padrao": f"gpu-amd:{_id_hwmon(h)}" if amd else "cpu"})
            if not amd and r[-1]["modo_chip"] == 2:
                # com o BIOS no comando, o pwm do chip fica parado no valor inicial: a velocidade sai da curva dele
                c = curva_placa(r[-1])
                t = temperatura(c["fonte"])[0] if c else None
                if t is not None:
                    r[-1]["pct"] = round(na_curva(c["curva"], t))
    nv = nvml()
    for g in nv.placas():
        for f in range(g["fans"]):
            r.append({"id": f"nvidia:{g['indice']}:{f}", "tipo": "nvidia", "gpu": g["indice"], "fan": f,
                      "nome": f"{g['nome']}" + (f", ventoinha {f + 1}" if g["fans"] > 1 else ""),
                      "rpm": nv.rpm(g["h"], f), "pct": nv.velocidade(g["h"], f), "min": g["min"],
                      "fonte_padrao": f"gpu-nvidia:{g['indice']}"})
    return r


# ================================================================ a curva do BIOS
def nome_auto():
    """Como chamar o modo em que o app não manda: com ventoinhas de placa-mãe, é a configuração do BIOS."""
    tem = any(_ler(os.path.dirname(p) + "/name") != "amdgpu" for p in glob.glob("/sys/class/hwmon/hwmon*/pwm[0-9]_enable"))
    return "Placa-mãe" if tem else "Automático"


def _registros_placa(v):
    """[temperatura inicial, temperatura de 100 %, pwm inicial, pwm por grau] do chip ITE, ou None."""
    p = f"{v['hwmon']}/pwm{v['n']}_auto_"
    t0, t1, ini, passo = (_int(p + x) for x in ("point2_temp", "point3_temp", "start", "slope"))
    if None in (t0, t1, ini, passo) or not 0 <= t0 < t1 <= 127000 or passo <= 0:
        return None
    return [t0 // 1000, t1 // 1000, ini, passo]


def _fonte_placa(v):
    """O sensor que o BIOS escolheu para a ventoinha, na nossa língua."""
    n = _int(f"{v['hwmon']}/pwm{v['n']}_auto_channels_temp")
    t = _int(f"{v['hwmon']}/temp{n}_input") if n else None
    if t is None:
        return None
    cpu = sc.temp_cpu()[0]
    # tipo 5 é a temperatura que o próprio processador manda para a placa
    if _int(f"{v['hwmon']}/temp{n}_type") == 5 and cpu is not None and abs(cpu - t / 1000) < 12:
        return "cpu"
    return f"sensor:{_id_hwmon(v['hwmon'])}:{n}"


def _placa_salva():
    try:
        m = os.stat(PLACA).st_mtime
        if _placa_salva.m != m:
            with open(PLACA) as f:
                _placa_salva.d, _placa_salva.m = json.load(f), m
    except (OSError, ValueError):
        _placa_salva.d, _placa_salva.m = {}, None
    return _placa_salva.d


_placa_salva.d, _placa_salva.m = {}, None


def curva_placa(v):
    """{fonte, curva, base, exata} com a curva que o BIOS deu a esta ventoinha, ou None se o chip não conta.

    O chip guarda um trecho principal, que o driver mostra, e pontos extras, que ele não mostra. Do trecho principal sai
    uma curva muito próxima; a exata, com os pontos extras, vale enquanto o BIOS não mudar (`base` igual à do chip)."""
    if v["tipo"] != "pwm" or v.get("chip") == "amdgpu":
        return None
    salva = _placa_salva().get(v["id"])
    if _int(f"{v['hwmon']}/pwm{v['n']}_enable") != 2:
        return salva                  # o app está no comando: os registros do chip não são mais os do BIOS
    base = _registros_placa(v)
    if not base:
        return None
    if salva and salva.get("base") == base:
        return salva
    fonte = _fonte_placa(v)
    if not fonte:
        return None
    t0, t1, ini, passo = base
    cheio = min(t1, t0 + (255 - ini) / passo)
    curva = [[t0, round(ini * 100 / 255)]]
    if t1 - t0 > 2 and ini + (t1 - 1 - t0) * passo < 255:
        curva.append([t1 - 1, round((ini + (t1 - 1 - t0) * passo) * 100 / 255)])
    curva.append([round(cheio), 100])
    return {"fonte": fonte, "curva": curva, "base": base, "exata": False}


def guardar_placa(lista):
    """(root) Copia as curvas do BIOS antes de o app assumir as ventoinhas."""
    salvas = dict(_placa_salva())
    for v in lista:
        if v["tipo"] == "pwm" and _int(f"{v['hwmon']}/pwm{v['n']}_enable") == 2:
            c = curva_placa(v)
            if c:
                salvas[v["id"]] = c
    if salvas != _placa_salva():
        try:
            _salvar_json(PLACA, salvas)
        except OSError:
            pass


def fontes():
    """Temperaturas que podem comandar uma curva: [(id, nome)]."""
    r = [("cpu", "Processador")]
    sensores = {c["fonte"] for c in (curva_placa(v) for v in ventoinhas()) if c and c["fonte"].startswith("sensor:")}
    r += [(s, f"Sensor {s.rsplit(':', 1)[1]} da placa-mãe (o que o BIOS usa)") for s in sorted(sensores)]
    for g in nvml().placas():
        r.append((f"gpu-nvidia:{g['indice']}", g["nome"]))
    for h in glob.glob("/sys/class/hwmon/hwmon*"):
        if _ler(h + "/name") == "amdgpu":
            r.append((f"gpu-amd:{_id_hwmon(h)}", "Placa de vídeo AMD"))
    r.append(("placa", "Placa-mãe (o sensor mais quente)"))
    r.append(("maior", "O mais quente entre processador e placa de vídeo"))
    return r


def temperatura(fonte):
    """(°C, emergência °C) da fonte, ou (None, None)."""
    if fonte == "cpu":
        t, _lim, _s = sc.temp_cpu()
        return t, CPU_EMERGENCIA
    if fonte.startswith("gpu-nvidia:"):
        idx = int(fonte.split(":")[1])
        g = next((g for g in nvml().placas() if g["indice"] == idx), None)
        if not g:
            return None, None
        return nvml().temp(g["h"]), nvml().limite(g["h"]) - 3
    if fonte.startswith("gpu-amd:"):
        h = _hwmon_por_id(fonte.split(":", 1)[1])
        ts = sc._temps(h) if h else []
        junc = next((v for l, v, _c in ts if l == "junction"), None)
        edge = next((v for l, v, _c in ts if l == "edge"), None)
        return (junc or edge), (105 if junc else 95)
    if fonte.startswith("sensor:"):
        ident, n = fonte[7:].rsplit(":", 1)
        h = _hwmon_por_id(ident)
        t = _int(f"{h}/temp{n}_input") if h else None
        return (t / 1000 if t is not None and -20000 < t < 127000 else None), 85
    if fonte == "placa":
        temps, _f, _v = sc._sensores_placa()
        return (max(v for _l, v in temps) if temps else None), 85
    if fonte == "maior":
        # a fonte mais perto da própria temperatura de emergência
        lidas = [temperatura(f) for f, _n in fontes() if f.startswith(("cpu", "gpu-"))]
        lidas = [(t, e) for t, e in lidas if t is not None]
        return max(lidas, key=lambda x: x[0] - x[1]) if lidas else (None, None)
    return None, None


def na_curva(curva, t):
    """% da curva na temperatura t (interpolação linear entre os pontos)."""
    pts = sorted((float(a), float(b)) for a, b in curva)
    if not pts:
        return 100
    if t <= pts[0][0]:
        return pts[0][1]
    for (t0, p0), (t1, p1) in zip(pts, pts[1:]):
        if t <= t1:
            return p0 + (p1 - p0) * (t - t0) / max(t1 - t0, 0.001)
    return pts[-1][1]


def config_padrao():
    return {"perfil": "auto", "ventoinhas": {}}          # sem escolha nenhuma, quem manda é a placa


def ler_config(caminho=CONFIG):
    try:
        with open(caminho) as f:
            c = json.load(f)
        return c if isinstance(c, dict) else config_padrao()
    except (OSError, ValueError):
        return config_padrao()


def regra(cfg, v):
    """{modo: auto|fixo|curva, fixo: %, fonte, curva} de uma ventoinha (com o perfil, se ela não tem regra)."""
    r = dict(cfg.get("ventoinhas", {}).get(v["id"], {}))
    perfil = cfg.get("perfil", "auto")
    if not r:
        if perfil in PERFIS:
            pts = PERFIS[perfil][1 if v["tipo"] == "nvidia" or v.get("chip") == "amdgpu" else 0]
            r = {"modo": "curva", "fonte": v["fonte_padrao"], "curva": pts}
        else:
            r = {"modo": "auto"}
    if r["modo"] == "auto":
        # a cópia da curva do BIOS: quem mexer nela parte exatamente do que a placa já faz
        c = curva_placa(v)
        if c:
            r.update(fonte=c["fonte"], curva=[list(p) for p in c["curva"]])
    r.setdefault("fonte", v["fonte_padrao"])
    return r


# ================================================================ aplicar (root)
def _aplicar_pwm(v, pct, orig):
    p = f"{v['hwmon']}/pwm{v['n']}"
    if orig.setdefault(v["id"], _int(p + "_enable")) is None:
        orig[v["id"]] = 2
    if _int(p + "_enable") != 1:
        _gravar(p + "_enable", 1)
    _gravar(p, max(0, min(255, round(pct * 255 / 100))))


def _auto_pwm(v, orig):
    p = f"{v['hwmon']}/pwm{v['n']}_enable"
    valor = orig.get(v["id"])
    for tentar in ([valor] if valor not in (None, 0, 1) else []) + [2, 5, 0]:
        try:
            _gravar(p, tentar)
            return
        except OSError:
            continue


def _gpu_handle(v):
    return next((g["h"] for g in nvml().placas() if g["indice"] == v["gpu"]), None)


def aplicar(v, pct, orig):
    if v["tipo"] == "pwm":
        _aplicar_pwm(v, pct, orig)
    else:
        h = _gpu_handle(v)
        if h is not None:
            nvml().definir(h, v["fan"], pct)


def automatico(v, orig):
    try:
        if v["tipo"] == "pwm":
            _auto_pwm(v, orig)
        else:
            h = _gpu_handle(v)
            if h is not None:
                nvml().automatico(h, v["fan"])
    except OSError:
        pass


def _salvar_json(caminho, dados):
    tmp = caminho + ".tmp"
    with open(tmp, "w") as f:
        json.dump(dados, f, ensure_ascii=False)
    os.chmod(tmp, 0o644)
    os.replace(tmp, caminho)


def servico():
    """Laço do serviço: a cada 2 s calcula e aplica a velocidade de cada ventoinha."""
    try:
        with open(ORIGINAL) as f:
            orig = json.load(f)
    except (OSError, ValueError):
        orig = {}
    lista = ventoinhas()
    guardar_placa(lista)
    alvo, sem_temp, controladas = {}, {}, set()

    def devolver(*_):
        for v in lista:
            if v["id"] in controladas:
                automatico(v, orig)
        try:
            os.remove(ESTADO)
        except OSError:
            pass
        sys.exit(0)
    signal.signal(signal.SIGTERM, devolver)
    signal.signal(signal.SIGINT, devolver)
    mtime, cfg = None, config_padrao()
    ultima_busca = time.time()
    try:
        while True:
            try:
                m = os.stat(CONFIG).st_mtime
            except OSError:
                m = 0
            if m != mtime:
                mtime, cfg = m, ler_config()
            if time.time() - ultima_busca > 60:          # ventoinha que apareceu (driver carregado depois)
                lista, ultima_busca = ventoinhas(), time.time()
                guardar_placa(lista)
            estado = {"quando": time.time(), "perfil": cfg.get("perfil", "auto"), "ventoinhas": {}}
            for v in lista:
                r = regra(cfg, v)
                info = {"modo": r["modo"], "fonte": r.get("fonte")}
                if r["modo"] == "auto":
                    if v["id"] in controladas:
                        automatico(v, orig)
                        controladas.discard(v["id"])
                        alvo.pop(v["id"], None)
                    estado["ventoinhas"][v["id"]] = info
                    continue
                t, emerg = temperatura(r["fonte"])
                if r["modo"] == "fixo":
                    quero = float(r.get("fixo", 60))
                else:
                    if t is None:
                        sem_temp[v["id"]] = sem_temp.get(v["id"], 0) + 1
                        if sem_temp[v["id"]] >= 3:
                            automatico(v, orig)
                            controladas.discard(v["id"])
                            info["aviso"] = "sem temperatura: voltou para o automático"
                            estado["ventoinhas"][v["id"]] = info
                            continue
                        quero = alvo.get(v["id"], 100)
                    else:
                        sem_temp[v["id"]] = 0
                        quero = na_curva(r.get("curva") or PERFIS["equilibrado"][0], t)
                        antes = alvo.get(v["id"])
                        if antes is not None and quero < antes:
                            # histerese: só desce se a temperatura caiu 3 °C abaixo do ponto em que subiu
                            if na_curva(r.get("curva"), t + 3) >= antes:
                                quero = antes
                            else:
                                quero = max(quero, antes - 8)
                if t is not None and emerg is not None and t >= emerg:
                    quero = 100
                    info["aviso"] = "temperatura de emergência: 100 %"
                quero = max(v["min"], min(100, quero))
                try:
                    aplicar(v, quero, orig)
                    controladas.add(v["id"])
                    alvo[v["id"]] = quero
                except OSError as e:
                    info["aviso"] = f"não deu para aplicar: {e}"
                info.update(alvo=round(quero), temp=t)
                estado["ventoinhas"][v["id"]] = info
            try:
                _salvar_json(ESTADO, estado)
                _salvar_json(ORIGINAL, orig)
            except OSError:
                pass
            time.sleep(2)
    finally:
        for v in lista:
            if v["id"] in controladas:
                automatico(v, orig)


def estado_servico():
    try:
        with open(ESTADO) as f:
            e = json.load(f)
        return e if time.time() - e.get("quando", 0) < 10 else None
    except (OSError, ValueError):
        return None


# ================================================================ placa-mãe sem driver
CHIP_PLACA_GIGABYTE = "IT8688E/IT8689E/IT8792E (ITE)"


def placa_sem_driver():
    """Texto explicando por que as ventoinhas da placa-mãe não aparecem, ou '' se aparecem."""
    if any(v["tipo"] == "pwm" and v["chip"] != "amdgpu" for v in ventoinhas()):
        return ""
    fab = _ler("/sys/class/dmi/id/board_vendor")
    if "Gigabyte" in fab or "GIGA-BYTE" in fab.upper():
        return "gigabyte"
    if glob.glob("/sys/class/power_supply/BAT*"):
        return "notebook"
    return "desconhecido"


def it87_instalado():
    return bool(glob.glob("/var/lib/dkms/it87*")) or os.path.exists("/etc/modprobe.d/otimizador-it87.conf")


def it87_fixo():
    """O driver carrega sozinho em todo boot (já foi confirmado depois do teste)."""
    return os.path.exists("/etc/modules-load.d/otimizador-it87.conf")


def it87_carregado():
    return os.path.isdir("/sys/module/it87")


if __name__ == "__main__":
    if "--servico" in sys.argv:
        servico()
    for v in ventoinhas():
        print(f"{v['id']:40} {v['nome']:45} {v.get('pct')}% {v.get('rpm')} rpm (mín {v['min']} %)")
    for f, n in fontes():
        print(f"  fonte {f:28} {n:40} {temperatura(f)[0]}")
    print("placa-mãe:", placa_sem_driver() or "ventoinhas encontradas")
    print("serviço:", estado_servico())
