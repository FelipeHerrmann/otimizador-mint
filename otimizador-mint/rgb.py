#!/usr/bin/env python3
"""RGB pelo OpenRGB (Flatpak org.openrgb.OpenRGB, ou o openrgb instalado no sistema), pela linha de comando.

O app guarda a escolha em ~/.config/otimizador-mint/rgb.json e aplica de novo no login (o RGB volta ao
padrão da placa quando o PC desliga da tomada).
"""
import json
import os
import re
import shutil
import subprocess
import sys

CASA = os.path.expanduser("~")
CONFIG = os.path.join(CASA, ".config/otimizador-mint/rgb.json")
FLATPAK_ID = "org.openrgb.OpenRGB"

# nomes dos modos do OpenRGB -> português (os que não estão aqui aparecem com o nome original)
MODOS = {"static": "Cor fixa", "breathing": "Respirando", "blinking": "Piscando", "flashing": "Piscando",
         "color cycle": "Ciclo de cores", "spectrum cycle": "Ciclo de cores", "colorcycle": "Ciclo de cores",
         "wave": "Onda", "rainbow wave": "Onda arco-íris", "rainbow": "Arco-íris", "off": "Desligado",
         "double flash": "Piscada dupla", "random": "Aleatório", "music": "Ritmo da música", "direct": "Direto",
         "reactive": "Reage ao toque", "comet": "Cometa", "spark": "Faíscas", "marquee": "Letreiro"}
OCULTOS = {"direct", "custom"}     # precisam de um programa rodando o tempo todo


def comando():
    """Como chamar o OpenRGB, ou None se ele não está instalado."""
    if shutil.which("openrgb"):
        return ["openrgb"]
    if shutil.which("flatpak"):
        r = subprocess.run(["flatpak", "info", FLATPAK_ID], capture_output=True)
        if r.returncode == 0:
            return ["flatpak", "run", "--command=openrgb", FLATPAK_ID]
    return None


def _rodar(args, tempo=60):
    cmd = comando()
    if not cmd:
        return None
    try:
        return subprocess.run(cmd + ["--noautoconnect"] + args, capture_output=True, text=True, timeout=tempo)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _nomes(texto):
    """"[Direct] Static 'Color Cycle' Wave" -> ['Direct', 'Static', 'Color Cycle', 'Wave']"""
    return [a or b for a, b in re.findall(r"'([^']+)'|(\S+)", texto.replace("[", "").replace("]", ""))]


def dispositivos():
    """[{indice, nome, tipo, modos: [nomes do OpenRGB], zonas, leds}] (vazio se nada tem RGB ou falta permissão)."""
    r = _rodar(["--list-devices"])
    if r is None:
        return None
    lista, atual = [], None
    for linha in r.stdout.splitlines():
        m = re.match(r"^(\d+): (.+)$", linha)
        if m:
            atual = {"indice": int(m.group(1)), "nome": m.group(2).strip(), "tipo": "", "modos": [], "zonas": [],
                     "leds": 0}
            lista.append(atual)
            continue
        if atual is None:
            continue
        chave, _, valor = linha.strip().partition(":")
        valor = valor.strip()
        if chave == "Type":
            atual["tipo"] = valor
        elif chave == "Modes":
            atual["modos"] = _nomes(valor)
        elif chave == "Zones":
            atual["zonas"] = _nomes(valor)
        elif chave == "LEDs":
            atual["leds"] = len(_nomes(valor))
    return lista


TIPOS = {"Motherboard": "Placa-mãe", "DRAM": "Memória RAM", "GPU": "Placa de vídeo", "Cooler": "Cooler",
         "LED Strip": "Fita de LED", "Keyboard": "Teclado", "Mouse": "Mouse", "Mousemat": "Mousepad",
         "Headset": "Fone", "Headset Stand": "Suporte de fone", "Gamepad": "Controle", "Light": "Luz",
         "Speaker": "Caixa de som", "Case": "Gabinete", "Microphone": "Microfone", "Unknown": "Outro"}


def nome_modo(m):
    return MODOS.get(m.lower(), m)


def modos_visiveis(d):
    return [m for m in d["modos"] if m.lower() not in OCULTOS]


def aplicar(indices, modo, cor, brilho=None):
    """indices: lista de dispositivos ou None (todos). cor: 'RRGGBB'. Devolve (ok, mensagem)."""
    args = []
    alvos = indices if indices else [None]
    for i in alvos:
        if i is not None:
            args += ["--device", str(i)]
        if modo:
            args += ["--mode", modo]
        if cor and modo.lower() not in ("off", "color cycle", "spectrum cycle", "rainbow wave", "rainbow", "random"):
            args += ["--color", cor.upper()]
        if brilho is not None:
            args += ["--brightness", str(int(brilho))]
    r = _rodar(args)
    if r is None:
        return False, "o OpenRGB não está instalado"
    if r.returncode != 0:
        erro = (r.stderr.strip() or r.stdout.strip()).splitlines()
        return False, erro[-1] if erro else f"o OpenRGB terminou com erro {r.returncode}"
    return True, ""


def desligar(indices=None):
    """Apaga as luzes: modo Off quando o aparelho tem, senão cor preta fixa."""
    ds = dispositivos() or []
    alvo = [d for d in ds if indices is None or d["indice"] in indices]
    falhas = []
    for d in alvo:
        modo = next((m for m in d["modos"] if m.lower() == "off"), None)
        ok, msg = aplicar([d["indice"]], modo or next((m for m in d["modos"] if m.lower() in ("static", "direct")),
                                                         "Static"), "000000")
        if not ok:
            falhas.append(f"{d['nome']}: {msg}")
    return (not falhas), "; ".join(falhas)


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
    """No login: aplica de novo a última escolha (sem janela)."""
    c = ler_config()
    if not c or not comando():
        return None
    if c.get("desligado"):
        return desligar(c.get("dispositivos"))
    return aplicar(c.get("dispositivos"), c.get("modo", "Static"), c.get("cor", "FFFFFF"), c.get("brilho"))


if __name__ == "__main__":
    if "--reaplicar" in sys.argv:
        print(reaplicar())
        sys.exit(0)
    print("OpenRGB:", comando())
    for d in dispositivos() or []:
        print(f"{d['indice']}: {d['nome']} [{TIPOS.get(d['tipo'], d['tipo'])}] modos: "
              f"{', '.join(nome_modo(m) for m in modos_visiveis(d))} · {d['leds']} LEDs")
