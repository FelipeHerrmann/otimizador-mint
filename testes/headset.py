"""A troca de som do headset.py, com um pactl de mentira. uso: python3 testes/headset.py"""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "otimizador-mint"))
import headset as h  # noqa: E402

ID = (0x0e6a, 0x0110)
som = {"padrao": "caixa.analog", "no_ar": True, "saidas": ["hdmi", "caixa.analog", "fone"], "movidos": []}


def pactl(*a):
    if not som["no_ar"]:
        return None
    if a[0] == "get-default-sink":
        return som["padrao"]
    if a[0] == "set-default-sink":
        som["padrao"] = a[1]
    if a[0] == "move-sink-input":
        som["movidos"].append(a[1:])
    return {"sinks": "\n".join(f"{i}\t{s}\tx" for i, s in enumerate(som["saidas"])), "sink-inputs": "7\t1\tx"}.get(a[-1], "")


h._pactl = pactl
h.saida_do_headset = lambda _i: "fone" if som["no_ar"] else None
erros = 0


def confere(nome, quer):
    global erros
    erros += som["padrao"] != quer
    print("ok   " if som["padrao"] == quer else "FALHOU", nome, "->", som["padrao"])


def passa(t, *estados):
    for e in estados:
        t.ver(e, ID)


t = h.Troca()
passa(t, False, False); confere("desligado no começo não mexe", "caixa.analog")
passa(t, True); confere("ligou", "fone")
assert ("7", "fone") in som["movidos"], "não levou o que tocava"
passa(t, False, True, None, True); confere("falha curta de sinal não troca", "fone")
passa(t, False, False); confere("desligou", "caixa.analog")
passa(t, True); som["padrao"] = "hdmi"
passa(t, True, True); confere("trocou na mão com ele ligado", "hdmi")
passa(t, False, False); confere("e continua ao desligar", "hdmi")
passa(t, True); som["saidas"].remove("hdmi"); passa(t, False, False); confere("a saída de antes sumiu", "caixa.analog")
t, som["no_ar"] = h.Troca(), False
passa(t, True); som["no_ar"] = True; passa(t, True); confere("login antes do som subir", "fone")
sys.exit(bool(erros))
