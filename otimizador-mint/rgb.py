#!/usr/bin/env python3
"""RGB pelo OpenRGB embutido no Control Center FH.

O OpenRGB (software livre, GPL-2.0, https://codeberg.org/OpenRGB/OpenRGB) fica dentro da pasta do app,
em ~/.local/share/otimizador-mint/openrgb (o script baixa a versão oficial e confere o sha256), com a
configuração dele na mesma pasta. Ele não aparece no menu: a página Ventoinhas e RGB usa por baixo.

Enquanto a página está aberta, um servidor do OpenRGB roda escondido (sem janela) e cada mudança leva
uns 0,2 s. Sem o servidor, cada comando procura os aparelhos de novo (meio segundo ou mais).

A escolha fica em ~/.config/otimizador-mint/rgb.json e é aplicada de novo no login (o RGB volta ao
padrão da placa quando o PC fica sem energia).
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

CASA = os.path.expanduser("~")
# o serviço do sistema (apagar ao desligar, acender ao ligar) usa uma cópia do root em outra pasta
PASTA = os.environ.get("CCFH_RGB_PASTA") or os.path.join(CASA, ".local/share/otimizador-mint/openrgb")
APPIMAGE = os.path.join(PASTA, "OpenRGB.AppImage")
EXTRAIDO = os.path.join(PASTA, "squashfs-root/AppRun")
CONFIG_OPENRGB = os.path.join(PASTA, "config")
PID = os.path.join(PASTA, "servidor.pid")
CONFIG = os.environ.get("CCFH_RGB_ESCOLHA") or os.path.join(CASA, ".config/otimizador-mint/rgb.json")
PORTA = 6742
SMBUS_REGRA = "/etc/udev/rules.d/61-otimizador-openrgb-smbus.rules"
USB_REGRA = "/etc/udev/rules.d/60-otimizador-openrgb.rules"
VERSAO = "1.1"
CODIGO = "https://codeberg.org/OpenRGB/OpenRGB"

# nomes dos modos do OpenRGB -> português (os que não estão aqui aparecem com o nome original)
MODOS = {"static": "Cor fixa", "breathing": "Respirando", "blinking": "Piscando", "flashing": "Piscando",
         "color cycle": "Ciclo de cores", "spectrum cycle": "Ciclo de cores", "colorcycle": "Ciclo de cores",
         "wave": "Onda", "rainbow wave": "Onda arco-íris", "rainbow": "Arco-íris", "off": "Desligado",
         "double flash": "Piscada dupla", "random": "Aleatório", "music": "Ritmo da música", "direct": "Direto",
         "reactive": "Reage ao toque", "comet": "Cometa", "spark": "Faíscas", "marquee": "Letreiro"}
OCULTOS = {"direct", "custom"}     # precisam de um programa mandando as cores o tempo todo
SEM_COR = {"off", "color cycle", "spectrum cycle", "rainbow wave", "rainbow", "random"}
TIPOS = {"Motherboard": "Placa-mãe", "DRAM": "Memória RAM", "GPU": "Placa de vídeo", "Cooler": "Cooler",
         "LED Strip": "Fita de LED", "Keyboard": "Teclado", "Mouse": "Mouse", "Mousemat": "Mousepad",
         "Headset": "Fone", "Headset Stand": "Suporte de fone", "Gamepad": "Controle", "Light": "Luz",
         "Speaker": "Caixa de som", "Case": "Gabinete", "Microphone": "Microfone", "Unknown": "Outro"}


def programa():
    """O OpenRGB embutido (ou, se não tiver, um instalado no sistema)."""
    if os.access(EXTRAIDO, os.X_OK):
        return EXTRAIDO
    if os.access(APPIMAGE, os.X_OK):
        return APPIMAGE
    return shutil.which("openrgb")


def embutido():
    return programa() in (EXTRAIDO, APPIMAGE)


def comando():
    p = programa()
    return [p] if p else None


def _ambiente():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")     # nunca abre janela
    return env


RE_SMBUS = re.compile(r"SMBus|I2C|DRAM|\bRAM\b|Super ?IO|SuperIO|ENE|Aura Core|Trident|Vengeance|Fury|"
                      r"Spectrix|Dominator|Polychrome V\d|Crucial|Kingston|G\.Skill|Patriot|TeamGroup|XPG", re.I)


def _detectores():
    """Sem o SMBus liberado, desliga na configuração do OpenRGB todo detector que procura no SMBus
    (memória, placas de vídeo e placas-mãe antigas): segunda trava, além da falta de permissão."""
    arq = os.path.join(CONFIG_OPENRGB, "OpenRGB.json")
    try:
        with open(arq) as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return
    dets = cfg.get("Detectors", {}).get("detectors")
    if not isinstance(dets, dict):
        return
    ligar = smbus_ligado()
    mudou = False
    for nome in dets:
        if RE_SMBUS.search(nome) and not re.search(r"USB|HID", nome, re.I) and dets[nome] != ligar:
            dets[nome] = ligar
            mudou = True
    if mudou:
        tmp = arq + ".tmp"
        with open(tmp, "w") as f:
            json.dump(cfg, f, indent=4)
        os.replace(tmp, arq)


def _base():
    p = programa()
    if not p:
        return None
    os.makedirs(CONFIG_OPENRGB, exist_ok=True)
    if not servidor_ativo():
        _detectores()
    return [p, "--config", CONFIG_OPENRGB]


# ================================================================ servidor escondido
def servidor_ativo():
    try:
        with socket.create_connection(("127.0.0.1", PORTA), timeout=0.3):
            return True
    except OSError:
        return False


def iniciar_servidor(espera=15):
    """Sobe o servidor do OpenRGB sem janela. True se ele está respondendo."""
    if servidor_ativo():
        return True
    base = _base()
    if not base:
        return False
    log = open(os.path.join(PASTA, "servidor.log"), "w")
    p = subprocess.Popen(base + ["--noautoconnect", "--server", "--server-port", str(PORTA)], env=_ambiente(),
                         stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    fim = time.time() + espera
    while time.time() < fim:
        if servidor_ativo():
            break
        if p.poll() is not None and not servidor_ativo():
            time.sleep(0.3)        # o AppImage pode ter passado o serviço para outro processo
        time.sleep(0.3)
    ok = servidor_ativo()
    if ok:
        with open(PID, "w") as f:
            f.write(str(_pid_servidor() or p.pid))
    return ok


def _pid_servidor():
    """PID do OpenRGB que está ouvindo na porta (o AppImage roda o programa num processo filho)."""
    r = subprocess.run(["pgrep", "-f", "--", f"--config {CONFIG_OPENRGB} --noautoconnect --server"],
                       capture_output=True, text=True)
    pids = [int(x) for x in r.stdout.split()]
    return max(pids) if pids else None


def parar_servidor():
    """Para só o servidor que o app abriu (nunca um OpenRGB que você abriu por fora)."""
    r = subprocess.run(["pgrep", "-f", "--", f"--config {CONFIG_OPENRGB} --noautoconnect --server"],
                       capture_output=True, text=True)
    for x in r.stdout.split():
        try:
            os.kill(int(x), 15)
        except (OSError, ValueError):
            pass
    try:
        os.remove(PID)
    except OSError:
        pass


def _rodar(args, tempo=60):
    base = _base()
    if not base:
        return None
    if servidor_ativo():
        cmd = base + ["--nodetect", "--client", f"127.0.0.1:{PORTA}"] + args
    else:
        cmd = base + ["--noautoconnect"] + args
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=tempo, env=_ambiente(),
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None


# ================================================================ aparelhos e comandos
def _nomes(texto):
    """"[Direct] Static 'Color Cycle' Wave" -> ['Direct', 'Static', 'Color Cycle', 'Wave']"""
    return [a or b for a, b in re.findall(r"'([^']+)'|(\S+)", texto.replace("[", "").replace("]", ""))]


def dispositivos():
    """[{indice, nome, tipo, descricao, modos, zonas, leds}] (vazio se nada tem RGB ou falta permissão)."""
    r = _rodar(["--list-detailed"])
    if r is None:
        return None
    lista, atual = [], None
    for linha in r.stdout.splitlines():
        m = re.match(r"^(\d+): (.+)$", linha)
        if m:
            atual = {"indice": int(m.group(1)), "nome": m.group(2).strip(), "tipo": "", "descricao": "",
                     "modos": [], "zonas": [], "leds": 0}
            lista.append(atual)
            continue
        if atual is None:
            continue
        chave, _, valor = linha.strip().partition(":")
        valor = valor.strip()
        if chave == "Type":
            atual["tipo"] = valor
        elif chave == "Description":
            atual["descricao"] = valor
        elif chave == "Modes":
            atual["modos"] = _nomes(valor)
        elif chave == "Zones":
            atual["zonas"] = _nomes(valor)
        elif chave == "LEDs":
            nomes = _nomes(valor)
            atual["leds"] = len(nomes)
            for n in nomes:          # "D_LED1, LED 7" -> zona D_LED1
                z = n.split(", LED")[0] if ", LED" in n else n
                atual.setdefault("leds_zona", {})[z] = atual.setdefault("leds_zona", {}).get(z, 0) + 1
        elif chave == "Location":
            atual["local"] = valor
    # o servidor do OpenRGB 1.1 às vezes lista o mesmo aparelho duas vezes: fica o primeiro
    vistos, unicos = set(), []
    for d in lista:
        chave = d.get("local") or f"{d['nome']}#{d['indice']}"
        if chave not in vistos:
            vistos.add(chave)
            unicos.append(d)
    return unicos


RE_ARGB = re.compile(r"D_LED|ARGB|Addressable|ADD_?HEADER|JRAINBOW|5V", re.I)
LEDS_PADRAO = 60


def zonas_argb(d):
    """{índice da zona: LEDs configurados} dos conectores endereçáveis (ARGB de 5 V), onde ficam as ventoinhas
    e fitas de LED. Eles começam com 0 LED no OpenRGB e ficam apagados até receberem um tamanho."""
    contagem = d.get("leds_zona", {})
    return {i: contagem.get(z, 0) for i, z in enumerate(d["zonas"]) if RE_ARGB.search(z)}


# bits de "flags" de cada modo no OpenRGB (RGBController.h)
TEM_VELOCIDADE, TEM_BRILHO, TEM_COR_POR_LED, TEM_COR_DO_MODO = 1 << 0, 1 << 4, 1 << 5, 1 << 6


def capacidades(d):
    """{nome do modo em minúsculas: {velocidade, brilho, cor}} pelo que o OpenRGB salvou do aparelho.
    Sem esse arquivo, supõe o comum: cor nos modos fixo/respirando/piscando, velocidade nos animados."""
    try:
        with open(os.path.join(CONFIG_OPENRGB, "Configuration.json")) as f:
            ctrls = json.load(f).get("controllers", [])
    except (OSError, ValueError):
        ctrls = []
    loc = d.get("local", "").replace("HID: ", "")
    c = next((c for c in ctrls if loc and loc in str(c.get("location", ""))), None) or \
        next((c for c in ctrls if c.get("name") == d["nome"]), None)
    r = {}
    for m in d["modos"]:
        k = m.lower()
        info = next((x for x in (c or {}).get("modes", []) if str(x.get("name", "")).lower() == k), None)
        if info is not None:
            fl = int(info.get("flags", 0))
            r[k] = {"velocidade": bool(fl & TEM_VELOCIDADE), "brilho": bool(fl & TEM_BRILHO),
                    "cor": bool(fl & (TEM_COR_DO_MODO | TEM_COR_POR_LED))}
        else:
            r[k] = {"velocidade": k not in ("static", "direct", "off"), "brilho": True,
                    "cor": k in ("static", "breathing", "flashing", "blinking", "double flash", "direct")}
    return r


NOMES_ZONA = {"D_LED1": "Conector ARGB 1 (D_LED1)", "D_LED2": "Conector ARGB 2 (D_LED2)",
              "LED_C1": "Conector RGB 12 V 1 (LED_C1)", "LED_C2": "Conector RGB 12 V 2 (LED_C2)",
              "LED_CPU": "Luzes da placa (LED_CPU)"}
CORES_IDENTIFICAR = ["FF0000", "00FF00", "0060FF", "FFD000", "C000FF", "00FFFF", "FF6000", "FFFFFF"]
NOME_COR = {"FF0000": "vermelho", "00FF00": "verde", "0060FF": "azul", "FFD000": "amarelo", "C000FF": "roxo",
            "00FFFF": "ciano", "FF6000": "laranja", "FFFFFF": "branco"}


def por_zona_funciona(d):
    """Cor por zona usa o modo Direct (cor LED por LED). Na Gigabyte RGB Fusion 2 (IT5702) com ventoinhas
    encadeadas num conector D_LED, esse modo só acende a primeira ventoinha da corrente (testado na B550M
    DS3H AC); os efeitos da própria placa acendem todas. Ali o app não oferece a cor por zona."""
    texto = f"{d.get('nome', '')} {d.get('descricao', '')}"
    if re.search(r"IT5702|IT5711|Fusion 2", texto, re.I):
        return False
    return "direct" in [m.lower() for m in d.get("modos", [])]


def nome_zona(z):
    return NOMES_ZONA.get(z, z.replace("_", " "))


def nome_modo(m):
    return MODOS.get(m.lower(), m)


def modos_visiveis(d):
    return [m for m in d["modos"] if m.lower() not in OCULTOS]


def aplicar(indices, modo, cor, brilho=None, leds_argb=None, velocidade=None, zonas_cores=None):
    """indices: lista de aparelhos ou None (todos). cor: 'RRGGBB'. leds_argb: LEDs em cada conector ARGB
    (None = só dá tamanho aos que estão em 0). velocidade: 0-100. zonas_cores: {aparelho: {zona: 'RRGGBB'}}
    para uma cor em cada zona (modo Direct). Devolve (ok, mensagem)."""
    args = []
    ds = {d["indice"]: d for d in (dispositivos() or [])}
    alvos = indices if indices else (sorted(ds) or [None])
    for i in alvos:
        if i is not None:
            args += ["--device", str(i)]
            for z, n in zonas_argb(ds.get(i, {"zonas": []})).items():
                quero = leds_argb or (n or LEDS_PADRAO)
                if n != quero:
                    args += ["--zone", str(z), "--size", str(int(quero))]
        if i is not None and (zonas_cores or {}).get(i):
            continue           # cor por zona: vai pelo servidor, logo abaixo
        if modo:
            args += ["--mode", modo]
        if cor and (modo or "").lower() not in SEM_COR:
            args += ["--color", cor.upper()]
        if brilho is not None:
            args += ["--brightness", str(int(brilho))]
        if velocidade is not None:
            args += ["--speed", str(int(velocidade))]
    if [a for a in args if a != "--device" and not a.isdigit()]:
        r = _rodar(args)
        if r is None:
            return False, "o OpenRGB não está instalado"
        if r.returncode != 0:
            erro = (r.stderr.strip() or r.stdout.strip()).splitlines()
            return False, erro[-1] if erro else f"o OpenRGB terminou com erro {r.returncode}"
    for i, cores in (zonas_cores or {}).items():
        if i not in alvos:
            continue
        d = {x["indice"]: x for x in (dispositivos() or [])}.get(i)
        if not d:
            return False, "aparelho não encontrado"
        contagem = {zi: d.get("leds_zona", {}).get(z, 1) for zi, z in enumerate(d["zonas"])}
        ok, msg = cores_por_zona(i, cores, contagem)
        if not ok:
            return False, msg
    return True, ""


# ================================================================ protocolo do servidor (SDK do OpenRGB)
PKT_NOME_CLIENTE, PKT_MODO_DIRETO, PKT_LEDS_DA_ZONA, PKT_VERSAO = 50, 1100, 1051, 40


def _pacote(dispositivo, pid, dados=b""):
    import struct
    return b"ORGB" + struct.pack("<III", dispositivo, pid, len(dados)) + dados


def cores_por_zona(indice, cores, contagem):
    """Manda uma cor para cada zona pelo servidor (modo Direct), esperando a entrega.

    O OpenRGB de linha de comando troca o modo e sai antes de mandar as cores: as zonas ficavam com a cor
    antiga. cores: {zona: 'RRGGBB'}; contagem: {zona: LEDs da zona}."""
    import struct
    if not servidor_ativo() and not iniciar_servidor():
        return False, "o servidor do OpenRGB não abriu"
    try:
        with socket.create_connection(("127.0.0.1", PORTA), timeout=3) as c:
            c.sendall(_pacote(0, PKT_NOME_CLIENTE, b"Control Center FH\0"))
            c.sendall(_pacote(indice, PKT_MODO_DIRETO))
            for z, hexa in sorted(cores.items(), key=lambda x: int(x[0])):
                n = max(1, int(contagem.get(int(z), 1)))
                r, g, b = (int(hexa[i:i + 2], 16) for i in (0, 2, 4))
                cor = struct.pack("<I", r | (g << 8) | (b << 16))
                corpo = struct.pack("<IH", int(z), n) + cor * n
                c.sendall(_pacote(indice, PKT_LEDS_DA_ZONA, struct.pack("<I", 4 + len(corpo)) + corpo))
            time.sleep(0.15)          # o servidor processa antes de a conexão fechar
        return True, ""
    except OSError as e:
        return False, f"o servidor do OpenRGB não respondeu ({e})"


def identificar(indice):
    """Acende cada zona do aparelho de uma cor (para ver o que está ligado onde). Devolve [(zona, cor)]."""
    ds = {d["indice"]: d for d in (dispositivos() or [])}
    d = ds.get(indice)
    if not d:
        return []
    cores = {str(z): CORES_IDENTIFICAR[z % len(CORES_IDENTIFICAR)] for z in range(len(d["zonas"]))}
    ok, _msg = aplicar([indice], None, None, zonas_cores={indice: cores})
    return [(d["zonas"][int(z)], c) for z, c in cores.items()] if ok else []


def desligar(indices=None):
    """Apaga as luzes: modo Off quando o aparelho tem, senão cor preta fixa."""
    ds = dispositivos() or []
    falhas = []
    for d in [d for d in ds if indices is None or d["indice"] in indices]:
        modo = next((m for m in d["modos"] if m.lower() == "off"), None) or \
            next((m for m in d["modos"] if m.lower() == "static"), "Static")
        ok, msg = aplicar([d["indice"]], modo, "000000")
        if not ok:
            falhas.append(f"{d['nome']}: {msg}")
    return (not falhas), "; ".join(falhas)


def smbus_ligado():
    return os.path.exists(SMBUS_REGRA)


def energia_ligada():
    """O serviço que apaga as luzes ao desligar/suspender e acende ao ligar está instalado."""
    return os.path.exists("/etc/systemd/system/otimizador-mint-rgb.service")


def usb_liberado():
    return os.path.exists(USB_REGRA)


# ================================================================ escolha salva
def ler_config():
    try:
        with open(CONFIG) as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def salvar_config(c):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    tmp = CONFIG + ".tmp"
    with open(tmp, "w") as f:
        json.dump(c, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CONFIG)


def reaplicar():
    """No login: aplica de novo a última escolha (sem janela e sem servidor)."""
    c = ler_config()
    if not c or not programa():
        return None
    if c.get("desligado"):
        return desligar(c.get("dispositivos"))
    zonas = {int(k): v for k, v in (c.get("zonas_cores") or {}).items()} or None
    return aplicar(c.get("dispositivos"), c.get("modo", "Static"), c.get("cor", "FFFFFF"), c.get("brilho"),
                   c.get("leds_argb"), c.get("velocidade"), zonas)


def apagar_tudo():
    """Para o desligar e o suspender: apaga as luzes de todos os aparelhos (a escolha salva não muda)."""
    if not programa():
        return None
    return desligar(None)


if __name__ == "__main__":
    if "--reaplicar" in sys.argv:
        r = reaplicar()
        print("acender:", r)
        sys.exit(0 if r is None or r[0] else 1)
    if "--apagar" in sys.argv:
        r = apagar_tudo()
        print("apagar:", r)
        sys.exit(0 if r is None or r[0] else 1)
    print("OpenRGB:", programa(), "(embutido)" if embutido() else "")
    print("servidor:", servidor_ativo())
    for d in dispositivos() or []:
        print(f"{d['indice']}: {d['nome']} [{TIPOS.get(d['tipo'], d['tipo'])}] {d['descricao']} · modos: "
              f"{', '.join(nome_modo(m) for m in modos_visiveis(d))} · zonas: {', '.join(d['zonas'])}")
