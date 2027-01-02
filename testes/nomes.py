#!/usr/bin/env python3
"""Confere se cada módulo só usa funções que existem (python3 testes/nomes.py).

Pega o que o compilador não pega: um `ct.jogo_aberto()` cuja função foi apagada do controle.py só daria erro na hora de
rodar. Olha os `modulo.nome` entre os arquivos do app e os nomes soltos que ninguém define."""
import ast
import builtins
import glob
import os
import sys

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "otimizador-mint")
arvores = {os.path.basename(f)[:-3]: ast.parse(open(f).read()) for f in glob.glob(os.path.join(APP, "*.py"))}


def do_modulo(arv):
    """Tudo que o módulo define no nível dele (inclusive dentro de if/try e por `global`)."""
    nomes = set()
    for n in ast.walk(arv):
        if isinstance(n, ast.Global):
            nomes |= set(n.names)
    fila = list(arv.body)
    while fila:
        n = fila.pop()
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            nomes.add(n.name)
            continue
        for a in ast.walk(n):
            if isinstance(a, (ast.Import, ast.ImportFrom)):
                nomes |= {(x.asname or x.name).split(".")[0] for x in a.names}
            elif isinstance(a, ast.Name) and isinstance(a.ctx, ast.Store):
                nomes.add(a.id)
            elif isinstance(a, (ast.FunctionDef, ast.ClassDef)):
                nomes.add(a.name)
            elif isinstance(a, ast.ExceptHandler) and a.name:
                nomes.add(a.name)
    return nomes


definidos = {m: do_modulo(a) for m, a in arvores.items()}
erros = []
for mod, arv in arvores.items():
    apelidos, locais = {}, set()
    for n in ast.walk(arv):
        if isinstance(n, ast.Import):
            apelidos.update({(x.asname or x.name): x.name for x in n.names if x.name in arvores})
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            locais |= {(x.asname or x.name).split(".")[0] for x in n.names}
        elif isinstance(n, ast.arg):
            locais.add(n.arg)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            locais.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            locais.add(n.name)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            locais.add(n.name)
    # um apelido de módulo reaproveitado como variável não dá para seguir: fica de fora
    variaveis = {n.id for n in ast.walk(arv) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)} \
        | {n.arg for n in ast.walk(arv) if isinstance(n, ast.arg)}
    apelidos = {k: v for k, v in apelidos.items() if k not in variaveis}
    if mod in ("controle_gui", "ferramentas_gui", "inicio_gui", "extras_gui"):
        apelidos["g"] = "otimizador-mint-gui"          # o módulo da janela principal
    for n in ast.walk(arv):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and isinstance(n.ctx, ast.Load) \
                and n.value.id in apelidos and n.attr not in definidos[apelidos[n.value.id]] and n.attr != "__file__":
            erros.append(f"{mod}.py:{n.lineno}: {n.value.id}.{n.attr} não existe em {apelidos[n.value.id]}.py")
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in locais \
                and n.id not in definidos[mod] and not hasattr(builtins, n.id) and n.id != "__file__":
            erros.append(f"{mod}.py:{n.lineno}: {n.id} não está definido")
print("\n".join(sorted(set(erros))) or f"ok: {len(arvores)} arquivos")
sys.exit(1 if erros else 0)
