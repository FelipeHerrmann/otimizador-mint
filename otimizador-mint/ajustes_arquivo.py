"""Control Center: leva os seus ajustes para um arquivo e traz de volta, neste PC ou em outro.

Vão as preferências do app e a lista dos ajustes ligados. Não vão senhas, sessões de jogo, nomes de rede, nem o que é de
cada máquina (curvas das ventoinhas, RGB, limite da placa de vídeo). Do arquivo só se aceita o que está nas listas daqui.
"""
import json
import os
import re
import shutil

CONFIG = os.path.join(os.path.expanduser("~"), ".config", "otimizador-mint.json")
FORMATO = 1
PREFERENCIAS = {"destaque": str, "formato_teclado": str, "painel_auto": bool, "relatorio_auto": bool, "pausar_jogos": bool,
                "procurar_ao_abrir": bool, "mostrar_novidades": bool, "atalhos": list, "modo_jogo": dict,
                "modo_jogo_jogos": dict, "xray_clipes": bool, "xray_fps_grafico": str, "xray_modo_auto": bool,
                "xray_navegador": str, "xray_tela": dict, "xray_notificar": bool, "painel_intervalo": (int, float), "plano_internet": int}
# ajustes que levam um parâmetro, e os valores que ele pode ter
COM_VALOR = {"cpufixo": ("desempenho", "equilibrado", "economia"), "mangohud": ("minimo", "completo")}


def _config():
    try:
        with open(CONFIG) as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def _so_o_que_vale(p):
    r = {k: v for k, v in p.items() if k in PREFERENCIAS and isinstance(v, PREFERENCIAS[k])
         and (isinstance(v, bool) == (PREFERENCIAS[k] is bool))} if isinstance(p, dict) else {}
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", r.get("destaque", "#000000")):
        r.pop("destaque")
    if "atalhos" in r and not all(isinstance(x, str) for x in r["atalhos"]):
        r.pop("atalhos")
    if not all(isinstance(l, list) and all(isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) for x in l)
               for l in r.get("xray_tela", {}).values()):
        r.pop("xray_tela")
    if "modo_jogo_jogos" in r:
        r["modo_jogo_jogos"] = {k: v for k, v in r["modo_jogo_jogos"].items() if isinstance(v, dict)}
    return r


def exportar(arq, versao, ativados, ligados, conhecidos):
    """ativados: {chave: (data, detalhe)}; ligados: as chaves que estão valendo; conhecidos: as que o app sabe ligar."""
    itens = []
    for k in sorted(set(ligados) & set(conhecidos)):
        det = ativados.get(k, (0, ""))[1]
        if k in COM_VALOR:
            if det in COM_VALOR[k]:
                itens.append(f"{k}={det}")
        else:
            itens.append(k)
    d = {"control_center": FORMATO, "versao": versao, "preferencias": _so_o_que_vale(_config()), "ajustes": itens}
    with open(arq, "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    return d


def ler(arq, conhecidos):
    """{preferencias, ajustes, ignorados} do arquivo, já filtrado. ValueError com a explicação se não servir."""
    try:
        if os.path.getsize(arq) > 1 << 20:
            raise ValueError
        with open(arq) as f:
            d = json.load(f)
    except OSError as e:
        raise ValueError(f"Não deu para ler o arquivo: {e.strerror}.") from None
    except ValueError:
        raise ValueError("Este arquivo não é uma exportação do Control Center.") from None
    if not isinstance(d, dict) or not isinstance(d.get("control_center"), int) or not isinstance(d.get("ajustes"), list):
        raise ValueError("Este arquivo não é uma exportação do Control Center.")
    if d["control_center"] > FORMATO:
        raise ValueError("O arquivo é de uma versão mais nova do Control Center: atualize o app primeiro.")
    bons, fora = [], 0
    for i in d["ajustes"]:
        base, _, val = i.partition("=") if isinstance(i, str) else ("", "", "")
        if base in conhecidos and (val in COM_VALOR[base] if base in COM_VALOR else not val and "=" not in i):
            bons.append(i)
        else:
            fora += 1
    return {"preferencias": _so_o_que_vale(d.get("preferencias")), "ajustes": list(dict.fromkeys(bons)), "ignorados": fora}


def aplicar_preferencias(p):
    """Junta as preferências às de agora. As de antes ficam guardadas ao lado. Devolve o caminho da cópia (ou None)."""
    copia = None
    if os.path.exists(CONFIG):
        copia = CONFIG + ".antes-de-importar"
        shutil.copy2(CONFIG, copia)
    c = {**_config(), **p}
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG + ".tmp", "w") as f:
        json.dump(c, f)
    os.replace(CONFIG + ".tmp", CONFIG)
    return copia
