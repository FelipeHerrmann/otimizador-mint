"""Control Center: acha arquivos iguais na pasta pessoal. Compara o conteúdo inteiro, e nunca apaga: manda para a lixeira.

Ficam de fora as pastas ocultas, os jogos da Steam, os projetos de programação (pastas com .git, node_modules...), os
atalhos e os outros discos: ali as cópias costumam ser de propósito.
"""
import hashlib
import os

MINIMO = 1 << 20               # abaixo de 1 MB não compensa o trabalho
COMECO = 1 << 16
PULAR = {"steamapps", "node_modules", "__pycache__", "venv", "site-packages", "lost+found"}


def _resumo(caminho, tudo, parar):
    h = hashlib.blake2b(digest_size=20)
    with open(caminho, "rb") as f:
        if not tudo:
            h.update(f.read(COMECO))
            return h.digest()
        while True:
            b = f.read(1 << 20)
            if not b:
                return h.digest()
            if parar():
                raise InterruptedError
            h.update(b)


def _listar(raiz, minimo, parar):
    """{tamanho: [(caminho, mtime_ns)]}. Um arquivo com dois nomes (hardlink) conta uma vez: apagar não libera nada."""
    por_tam, vistos = {}, set()
    disco = os.stat(raiz).st_dev
    for pasta, subs, nomes in os.walk(raiz):
        if parar():
            raise InterruptedError
        if ".git" in subs or ".git" in nomes:
            subs[:] = []
            continue
        mesmas = []
        for s in subs:
            try:
                if not s.startswith(".") and s not in PULAR and os.lstat(os.path.join(pasta, s)).st_dev == disco:
                    mesmas.append(s)
            except OSError:
                pass
        subs[:] = mesmas
        for n in nomes:
            c = os.path.join(pasta, n)
            try:
                st = os.lstat(c)
            except OSError:
                continue
            if n.startswith(".") or (st.st_mode & 0o170000) != 0o100000 or st.st_size < minimo or st.st_ino in vistos:
                continue
            vistos.add(st.st_ino)
            por_tam.setdefault(st.st_size, []).append((c, st.st_mtime_ns))
    return por_tam


def procurar(raiz, avisar=lambda texto, fracao: None, parar=lambda: False, minimo=MINIMO):
    """[{tam, arquivos: [(caminho, mtime_ns)]}], do que mais desperdiça para o que menos. O primeiro de cada grupo é o
    mais antigo, o provável original. Devolve None se a pessoa parou."""
    try:
        avisar("Listando os arquivos…", 0)
        suspeitos = {t: l for t, l in _listar(raiz, minimo, parar).items() if len(l) > 1}
        quase = []
        for i, (tam, lista) in enumerate(suspeitos.items()):       # o começo do arquivo já separa quase todos
            if parar():
                return None
            if i % 50 == 0:
                avisar("Comparando os de mesmo tamanho…", .1 * i / len(suspeitos))
            g = {}
            for c, m in lista:
                try:
                    g.setdefault(_resumo(c, False, parar), []).append((c, m))
                except OSError:
                    pass
            quase += [(tam, x) for x in g.values() if len(x) > 1]
        total, feito, grupos = sum(t * len(x) for t, x in quase) or 1, 0, []
        for tam, lista in quase:
            g = {}
            for c, m in lista:
                avisar(f"Conferindo {os.path.basename(c)}", .1 + .9 * feito / total)
                try:
                    g.setdefault(_resumo(c, True, parar), []).append((c, m))
                except InterruptedError:
                    raise
                except OSError:
                    pass
                feito += tam
            grupos += [{"tam": tam, "arquivos": sorted(x, key=lambda a: (a[1], len(a[0]), a[0]))} for x in g.values() if len(x) > 1]
    except InterruptedError:
        return None
    return sorted(grupos, key=lambda g: -g["tam"] * (len(g["arquivos"]) - 1))


def igual_ao_visto(tam, caminho, mtime):
    try:
        st = os.lstat(caminho)
    except OSError:
        return False
    return st.st_size == tam and st.st_mtime_ns == mtime


def podem_sair(grupo, marcados):
    """Os marcados do grupo que dá para tirar com segurança: nunca todos, e só se nada mudou desde a busca."""
    fica = [a for a in grupo["arquivos"] if a[0] not in marcados and igual_ao_visto(grupo["tam"], *a)]
    if not fica:
        return []
    return [c for c, m in grupo["arquivos"] if c in marcados and igual_ao_visto(grupo["tam"], c, m)]
