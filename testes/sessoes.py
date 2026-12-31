#!/usr/bin/env python3
"""Confere as melhorias do relatório do XRay com sessões inventadas (python3 testes/sessoes.py)."""
import json
import os
import sys
import tempfile
import time

AQUI = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(AQUI), "otimizador-mint"))
import sessao  # noqa: E402

GB = 2**30
BASE = dict(cpu=40, cpu_pico=60, cpu_t=65, cpu_clk=4400, gpu=70, gpu_t=60, gpu_w=100, gpu_w_lim=145, gpu_clk=2700,
            vram=5 * GB, ram=9 * GB, swap=0, rx=0, tx=0, lido=0, gravado=0, fps=None)
META = {"cpu_lim": 95, "gpu_lim": 91, "gpu_w_max": 145, "vram_total": 8 * GB, "mem_total": 15 * GB}
# (nome, leituras, modo jogo ligado?, programas, quadros, títulos esperados, títulos que não podem aparecer)
CASOS = [
    ("em ordem", dict(gpu=50), True, [], {"16.0": 1000}, ["Nada de errado"], ["FPS caiu", "Falta o FPS"]),
    ("vram e ram cheias", dict(gpu=98, vram=7.9 * GB, ram=14 * GB), True, [["Harpy", 8, 3 * GB]], {"16.0": 900, "60.0": 50},
     ["memória de vídeo encheu", "RAM ficou apertada", "Harpy disputou", "FPS caiu"], ["Nada de errado"]),
    ("processador", dict(gpu=60, cpu_pico=97, cpu_t=94), False, [], {},
     ["limite de temperatura", "modo jogo estava desligado", "processador é quem define", "Falta o FPS"], ["DLSS"]),
    ("placa quente e capada", dict(gpu=98, gpu_t=89, gpu_w=119, gpu_w_lim=120), True, [], {},
     ["placa de vídeo chegou no limite"], ["limite de energia segurou"]),
    ("sem placa dedicada", dict(gpu=None, gpu_t=None, gpu_w=None, gpu_w_lim=None, vram=None), True, [], {}, ["Nada de errado"], []),
]
falhas = 0
with tempfile.TemporaryDirectory() as pasta:
    sessao.PASTA = pasta
    for n, (nome, leituras, modo, progs, quadros, tem, nao_tem) in enumerate(CASOS):
        arq = os.path.join(pasta, f"2026010{n}-000000-x.jsonl")
        with open(arq, "w") as f:
            f.write(json.dumps({"meta": dict(META, jogo=nome, inicio=time.time()), "colunas": sessao.COLUNAS}) + "\n")
            for t in range(300):
                v = {**BASE, **leituras}
                f.write(json.dumps([t] + [v.get(c) for c in sessao.COLUNAS[1:]]) + "\n")
            f.write(json.dumps({"ev": "estado", "gamemode": modo, "mangohud": bool(quadros), "modo_jogo": modo}) + "\n")
            f.write(json.dumps({"ev": "programas", "lista": progs}) + "\n" + json.dumps({"ev": "quadros", "h": quadros}) + "\n")
            f.write('[1, 2, "linha cortada')
        texto = " | ".join(m["titulo"] + " " + m["texto"] for m in sessao.analisar(arq)["melhorias"])
        erros = [f"faltou: {x}" for x in tem if x not in texto] + [f"sobrou: {x}" for x in nao_tem if x in texto]
        falhas += len(erros)
        print("ok   " if not erros else "FALHA", nome, *erros)
    # engasgos com causa conhecida, e antes/depois com e sem diferença de verdade
    import random
    random.seed(1)

    def cria(nome, fps, eventos=(), marcas=()):
        arq = os.path.join(pasta, nome + ".jsonl")
        with open(arq, "w") as f:
            f.write(json.dumps({"meta": dict(META, jogo="J", inicio=1), "colunas": sessao.COLUNAS}) + "\n")
            for t in range(600):
                v = {**BASE, "fps": fps + random.gauss(0, 3), "pior": 25, **dict(eventos).get(t, {})}
                f.write(json.dumps([t] + [v.get(c) for c in sessao.COLUNAS[1:]]) + "\n")
            f.write("".join(json.dumps({"ev": "marca", "t": m}) + "\n" for m in marcas))
            f.write(json.dumps({"ev": "quadros", "h": {"16.0": 1000}}) + "\n")
        return arq
    a, b, c = cria("a", 60), cria("b", 60), cria("c", 70)
    e = cria("e", 60, {100: {"fps": 20, "pior": 200, "vram": 7.9 * GB}, 300: {"pior": 900, "lido": 3e8}}, [305, 500])
    ms = sessao.analisar(e)["momentos"]
    for nome, ok in (("igual não vira melhora", "Não mudou" in sessao.comparar(a, b)["veredito"]),
                     ("melhora de verdade", "Melhorou de verdade" in sessao.comparar(a, c)["veredito"]),
                     ("piora de verdade", "Piorou" in sessao.comparar(c, a)["veredito"]),
                     ("momentos e causas", [m["t"] for m in ms] == [100, 300, 500] and "memória de vídeo" in ms[0]["causas"][0]
                      and "disco" in ms[1]["causas"][0] and [m["marcado"] for m in ms] == [False, True, True])):
        falhas += not ok
        print("ok   " if ok else "FALHA", nome)
sys.exit(1 if falhas else 0)
