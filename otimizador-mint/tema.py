"""Control Center: a cor de destaque do tema, escolhida pelo usuário (Configurações > Aparência).

Todas as janelas (a principal, o monitor de jogo, as ferramentas e a bandeja) leem a cor daqui, e o ícone do app é
redesenhado com ela.
"""
import json
import os
import re
import subprocess

CONFIG = os.path.join(os.path.expanduser("~"), ".config", "otimizador-mint.json")
PADRAO = "#5b8def"
OPCOES = [("#5b8def", "Azul"), ("#3fb5a5", "Verde-água"), ("#4caf6e", "Verde"), ("#d6a23a", "Âmbar"),
          ("#e0704a", "Cobre"), ("#e05d6f", "Rosa"), ("#9b7be8", "Lavanda"), ("#b0b4bd", "Grafite")]


def destaque():
    """A cor de destaque escolhida, em #rrggbb."""
    try:
        with open(CONFIG) as f:
            c = json.load(f).get("destaque", PADRAO)
        return c if re.fullmatch(r"#[0-9a-fA-F]{6}", c or "") else PADRAO
    except (OSError, ValueError):
        return PADRAO


def rgb(cor=None):
    """(r, g, b) de 0 a 1."""
    c = (cor or destaque()).lstrip("#")
    return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))


def misturar(cor, alvo, fator):
    """A cor puxada `fator` (0 a 1) na direção de `alvo` (ex.: para o branco, para clarear)."""
    a, b = rgb(cor), rgb(alvo)
    return "#" + "".join(f"{round((x + (y - x) * fator) * 255):02x}" for x, y in zip(a, b))


def claro(cor=None):
    """Versão clara do destaque, para texto e ícones sobre o fundo escuro."""
    return misturar(cor or destaque(), "#ffffff", 0.38)


def hover(cor=None):
    return misturar(cor or destaque(), "#ffffff", 0.12)


def css_cores(cor=None):
    """As @define-color do destaque, para pôr no começo do CSS."""
    c = cor or destaque()
    return (f"@define-color destaque {c};\n@define-color destaque_claro {claro(c)};\n"
            f"@define-color destaque_hover {hover(c)};\n").encode()


def gravar(cor):
    try:
        with open(CONFIG) as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    cfg["destaque"] = cor
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w") as f:
        json.dump(cfg, f)
    redesenhar_icone(cor)


def redesenhar_icone(cor=None, pasta_app=os.path.dirname(os.path.abspath(__file__))):
    """O ícone instalado (menu, painel, janelas) passa a usar o destaque: troca a cor do modelo e atualiza o cache."""
    modelo = os.path.join(pasta_app, "otimizador-mint.svg")
    destino = os.path.join(os.path.expanduser("~"), ".local/share/icons/hicolor/scalable/apps/otimizador-mint.svg")
    try:
        svg = open(modelo).read()
    except OSError:
        return False
    svg = svg.replace(PADRAO, cor or destaque()).replace(claro(PADRAO), claro(cor or destaque()))
    try:
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino, "w") as f:
            f.write(svg)
        subprocess.run(["gtk-update-icon-cache", "-f", "-t", os.path.join(os.path.expanduser("~"), ".local/share/icons/hicolor")],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    return True


if __name__ == "__main__":
    redesenhar_icone()      # o instalar.sh roda isto: o ícone instalado já sai com a cor escolhida
