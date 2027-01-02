#!/usr/bin/python3
"""Control Center: o som vai para o headset sem fio quando ele liga e volta para a saída de antes quando desliga.

O receptor USB fica sempre conectado, então o sistema não percebe o headset ligar. Mas ele responde quando perguntado: é
uma leitura pelo hidraw, sem usar o microfone e sem mandar comando nenhum ao headset.

    python3 headset.py            diz se há um receptor conhecido e como está o headset
    python3 headset.py --vigiar   o serviço (otimizador-mint-headset.service, do usuário)
"""
import fcntl
import glob
import os
import re
import subprocess
import sys
import time

PASSO = 2
# {(fabricante, produto): (relatório, tamanho, byte, valor ligado, valor desligado)}, conferido ligando e desligando o aparelho
CONHECIDOS = {(0x0e6a, 0x0110): (0xbc, 32, 19, 0x03, 0x0f)}          # THI/Megawin HG9076W


def receptor():
    """(caminho do hidraw, (fabricante, produto)) do primeiro receptor conhecido, ou None."""
    for d in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(d + "/device/uevent") as f:
                m = re.search(r"HID_ID=\w+:(\w+):(\w+)", f.read())
        except OSError:
            continue
        ident = (int(m.group(1), 16), int(m.group(2), 16)) if m else None
        if ident in CONHECIDOS:
            return "/dev/" + os.path.basename(d), ident
    return None


def ligado(r):
    """True, False, ou None se o receptor não respondeu algo que a gente conheça."""
    rel, tam, byte, sim, nao = CONHECIDOS[r[1]]
    b = bytearray([rel] + [0] * (tam - 1))
    fd = os.open(r[0], os.O_RDWR | os.O_NONBLOCK)
    try:
        fcntl.ioctl(fd, (3 << 30) | (tam << 16) | (ord("H") << 8) | 0x0A, b)         # HIDIOCGINPUT: só pergunta
    finally:
        os.close(fd)
    return {sim: True, nao: False}.get(b[byte])


def _pactl(*a):
    r = subprocess.run(["pactl", *a], capture_output=True, text=True, timeout=10, env={**os.environ, "LC_ALL": "C"})
    return r.stdout.strip() if r.returncode == 0 else None


def saidas():
    return [x.split("\t")[1] for x in (_pactl("list", "short", "sinks") or "").splitlines() if "\t" in x]


def saida_do_headset(ident):
    """O nome da saída de som que é este aparelho USB."""
    for bloco in re.split(r"\n(?=Sink #)", _pactl("list", "sinks") or ""):
        v, p = (re.search(rf'device\.{x}\.id = "0x(\w+)"', bloco) for x in ("vendor", "product"))
        nome = re.search(r"^\s*Name: (\S+)", bloco, re.M)
        if v and p and nome and (int(v.group(1), 16), int(p.group(1), 16)) == ident:
            return nome.group(1)
    return None


def usar(saida):
    """Torna a saída a padrão e leva para ela o que já está tocando."""
    if _pactl("set-default-sink", saida) is None:
        return False
    for x in (_pactl("list", "short", "sink-inputs") or "").splitlines():
        _pactl("move-sink-input", x.split("\t")[0], saida)
    return True


class Troca:
    """Só age quando o headset muda de estado: no meio, quem manda é a pessoa."""
    def __init__(self):
        self.estado, self.antes, self.desligados = None, None, 0

    def ver(self, lig, ident):
        if lig is None:
            return
        self.desligados = 0 if lig else self.desligados + 1
        if lig == self.estado or (not lig and self.desligados < 2):       # uma falha de sinal não conta como desligar
            return
        fone, agora = saida_do_headset(ident), _pactl("get-default-sink")
        if not fone or not agora:
            return                                      # o som do sistema ainda não subiu: tenta na próxima
        if lig:
            if agora != fone:
                self.antes = agora
                if not usar(fone):
                    return
        elif self.estado and agora == fone:             # se a pessoa já trocou na mão, fica o que ela escolheu
            todas = [s for s in saidas() if s != fone]
            volta = self.antes if self.antes in todas else next((s for s in todas if "analog" in s), todas[0] if todas else None)
            if volta and not usar(volta):
                return
        self.estado = lig


def vigiar():
    t, r = Troca(), None
    while True:
        try:
            r = r or receptor()
            if r:
                t.ver(ligado(r), r[1])
        except (OSError, subprocess.SubprocessError):
            r = None                                    # receptor tirado, ou som reiniciando
        time.sleep(PASSO if r else 15)


if __name__ == "__main__":
    if "--vigiar" in sys.argv:
        vigiar()
    rec = receptor()
    if not rec:
        sys.exit("nenhum receptor conhecido")
    try:
        print(rec[0], {True: "headset ligado", False: "headset desligado", None: "resposta desconhecida"}[ligado(rec)])
    except PermissionError:
        sys.exit("sem permissão para ler o receptor: ligue a opção no Control Center")
