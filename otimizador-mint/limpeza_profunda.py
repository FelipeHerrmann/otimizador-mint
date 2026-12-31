"""Control Center: limpeza profunda.

Mede e apaga tudo que é lixo de verdade, de qualquer idade: caches de apps e navegadores, miniaturas, caches de
programação, restos da Steam, relatórios de travamento, logs antigos e lixeiras. Nunca toca em shaders da placa
de vídeo (o jogo voltaria a travar compilando), fontes, ícones, sessões, histórico, senhas, cookies, perfis ou
backups. Cache de um programa aberto fica para a próxima vez: é ele quem está usando.

    python3 limpeza_profunda.py --medir [--sistema]        JSON com o tamanho de cada categoria
    python3 limpeza_profunda.py --apagar CAT,CAT [--sistema]   apaga (o --sistema é a parte de root)
"""
import glob
import json
import os
import shutil
import sys
import time

CASA = os.path.expanduser("~")
UID = os.getuid()

# nunca apagados: recriar custa (shaders = travadas nos jogos) ou não é cache
PROTEGIDOS = {"mesa_shader_cache", "mesa_shader_cache_db", "nvidia", "radv_builtin_shaders", "fontconfig",
              "gstreamer-1.0", "gtk-3.0", "gtk-4.0", "xfce4", "sessions", "ibus", "thumbnails", "mozilla",
              "google-chrome", "chromium", "BraveSoftware", "microsoft-edge", "vscode-cpptools", "flatpak",
              "protonfixes", "otimizador-mint"}
# pastas de cache que apps Electron/Chromium guardam em ~/.config/<app>/ (e no perfil Default)
CACHES_APP = ("Cache", "Code Cache", "GPUCache", "DawnGraphiteCache", "DawnWebGPUCache",
              "Service Worker/CacheStorage", "Service Worker/ScriptCache")

CATEGORIAS = [
    # chave, nome, explicação, precisa de root
    ("apps", "Cache dos programas", "Tudo em ~/.cache, de qualquer idade. Os programas recriam o que precisarem.",
     False),
    ("navegadores", "Cache dos navegadores", "Páginas, imagens e scripts guardados. Histórico, senhas e cookies "
     "ficam. Navegador aberto é pulado.", False),
    ("electron", "Cache de apps como Discord, VS Code e Spotify", "As pastas de cache que esses apps guardam em "
     "~/.config. App aberto é pulado.", False),
    ("miniaturas", "Miniaturas de fotos e vídeos", "Todas. O gerenciador de arquivos refaz as que você abrir.",
     False),
    ("flatpakcache", "Cache dos apps Flatpak", "A pasta cache de cada app Flatpak.", False),
    ("programacao", "Caches de programação", "npm, pip, Cargo e Yarn. Baixam de novo o que um projeto pedir.",
     False),
    ("steam", "Restos da Steam", "Cache de páginas da loja, logs e relatórios de travamento. Jogos, saves e "
     "shaders ficam. Só com a Steam fechada.", False),
    ("logsusuario", "Logs antigos da sessão e do Control Center", "O .xsession-errors.old e os logs do app com "
     "mais de 30 dias.", False),
    ("lixeira", "Lixeiras", "A sua e as dos pendrives e HDs ligados. Não dá para desfazer.", False),
    ("coredumps", "Relatórios de travamento", "Cópias da memória de programas que travaram. Só servem para "
     "programadores investigarem o erro.", True),
    ("logsgirados", "Logs antigos do sistema", "Os logs já arquivados em /var/log (.gz, .1, .old). Os logs de "
     "agora ficam.", True),
]
NOMES = {c[0]: c for c in CATEGORIAS}


def _abertos():
    """Arquivos e pastas que algum processo do usuário (ou de todos, se root) tem abertos agora."""
    abertos = set()
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        base = f"/proc/{pid}"
        try:
            for fd in os.listdir(base + "/fd"):
                try:
                    abertos.add(os.readlink(f"{base}/fd/{fd}"))
                except OSError:
                    pass
            with open(base + "/maps") as f:
                for linha in f:
                    p = linha.split(None, 5)
                    if len(p) == 6 and p[5].startswith("/"):
                        abertos.add(p[5].strip())
        except OSError:
            continue
    return abertos


def _em_uso(pasta, abertos):
    pasta = os.path.realpath(pasta).rstrip("/") + "/"
    return any(a.startswith(pasta) for a in abertos)


def _tamanho(caminho):
    """Espaço real em disco (blocos), sem seguir links."""
    try:
        st = os.lstat(caminho)
    except OSError:
        return 0
    if not os.path.isdir(caminho) or os.path.islink(caminho):
        return st.st_blocks * 512
    total = 0
    for raiz, pastas, arqs in os.walk(caminho):
        for n in arqs + [p for p in pastas if os.path.islink(os.path.join(raiz, p))]:
            try:
                total += os.lstat(os.path.join(raiz, n)).st_blocks * 512
            except OSError:
                pass
    return total


def _apagar(caminho):
    """Apaga o arquivo, ou o conteúdo da pasta (a pasta em si fica, vazia). Nunca segue links."""
    try:
        if os.path.islink(caminho) or not os.path.isdir(caminho):
            os.unlink(caminho)
            return
        for n in os.listdir(caminho):
            c = os.path.join(caminho, n)
            if os.path.isdir(c) and not os.path.islink(c):
                shutil.rmtree(c, ignore_errors=True)
            else:
                try:
                    os.unlink(c)
                except OSError:
                    pass
    except OSError:
        pass


def _steam():
    for c in (os.path.join(CASA, ".local/share/Steam"), os.path.join(CASA, ".steam/steam")):
        if os.path.isdir(c):
            return os.path.realpath(c)
    return None


def _rodando(*nomes):
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                if open(f"/proc/{pid}/comm").read().strip() in nomes:
                    return True
            except OSError:
                pass
    return False


def alvos(cat, abertos):
    """(lista de caminhos para apagar, lista do que foi pulado por estar em uso)."""
    lista, pulados = [], []

    def add(caminho, nome_uso=None):
        if not os.path.lexists(caminho):
            return
        if nome_uso is not None and _em_uso(caminho, abertos):
            pulados.append(nome_uso)
            return
        lista.append(caminho)

    cache = os.path.join(CASA, ".cache")
    if cat == "apps" and os.path.isdir(cache):
        for n in sorted(os.listdir(cache)):
            if n not in PROTEGIDOS:
                add(os.path.join(cache, n), n)
    elif cat == "navegadores":
        # navegador aberto: o perfil inteiro dele está em uso, e o cache fica para a próxima vez
        ff = [c for c in glob.glob(os.path.join(cache, "mozilla/firefox/*/cache2"))]
        if ff and any(_em_uso(os.path.join(CASA, d), abertos) for d in (".mozilla", ".config/mozilla")
                      if os.path.isdir(os.path.join(CASA, d))):
            pulados.append("Firefox")
        else:
            for c in ff:
                add(c, "Firefox")
        for nav, nome in (("google-chrome", "Chrome"), ("chromium", "Chromium"),
                          ("BraveSoftware/Brave-Browser", "Brave"), ("microsoft-edge", "Edge")):
            perfis = glob.glob(os.path.join(cache, nav, "*"))
            conf = os.path.join(CASA, ".config", nav)
            if perfis and os.path.isdir(conf) and _em_uso(conf, abertos):
                pulados.append(nome)
                continue
            for perfil in perfis:
                for sub in ("Cache", "Code Cache"):
                    add(os.path.join(perfil, sub), nome)
    elif cat == "electron":
        for app in sorted(glob.glob(os.path.join(CASA, ".config/*"))):
            nome = os.path.basename(app)
            if "backup" in nome.lower() or not os.path.isdir(app):
                continue
            # app aberto: nada dele sai (apagar o cache de um app rodando pode travá-lo)
            if any(os.path.isdir(os.path.join(b, sub)) for b in (app, os.path.join(app, "Default"))
                   for sub in CACHES_APP) and _em_uso(app, abertos):
                pulados.append(nome)
                continue
            for base in (app, os.path.join(app, "Default")):
                for sub in CACHES_APP:
                    add(os.path.join(base, sub), nome)
    elif cat == "miniaturas":
        add(os.path.join(cache, "thumbnails"))
    elif cat == "flatpakcache":
        for c in glob.glob(os.path.join(CASA, ".var/app/*/cache")):
            add(c, os.path.basename(os.path.dirname(c)))
    elif cat == "programacao":
        for c in (".npm/_cacache", ".cargo/registry/cache", ".cache/yarn", ".yarn/berry/cache"):
            add(os.path.join(CASA, c), c.split("/")[0].lstrip("."))
    elif cat == "steam":
        s = _steam()
        if s:
            if _rodando("steam", "steamwebhelper"):
                pulados.append("Steam")
            else:
                for sub in ("appcache/httpcache", "logs", "dumps"):
                    add(os.path.join(s, sub))
    elif cat == "logsusuario":
        add(os.path.join(CASA, ".xsession-errors.old"))
        limite = time.time() - 30 * 86400
        for c in glob.glob(os.path.join(CASA, ".local/share/otimizador-mint/otimizador-*.log")):
            try:
                if os.path.getmtime(c) < limite:
                    lista.append(c)
            except OSError:
                pass
    elif cat == "lixeira":
        add(os.path.join(CASA, ".local/share/Trash/files"))
        add(os.path.join(CASA, ".local/share/Trash/info"))
        for c in glob.glob(f"/media/*/*/.Trash-{UID}") + glob.glob(f"/run/media/*/*/.Trash-{UID}") \
                + glob.glob(f"/mnt/*/.Trash-{UID}"):
            add(c)
    elif cat == "coredumps":
        for c in glob.glob("/var/lib/systemd/coredump/*") + glob.glob("/var/crash/*"):
            lista.append(c)
    elif cat == "logsgirados":
        for raiz, _p, arqs in os.walk("/var/log"):
            for a in arqs:
                if a.endswith((".gz", ".old", ".xz", ".zst")) or a.rsplit(".", 1)[-1].isdigit():
                    lista.append(os.path.join(raiz, a))
    return lista, sorted(set(pulados))


def medir(sistema=False):
    abertos = _abertos()
    res = []
    for chave, nome, expl, root in CATEGORIAS:
        if root != sistema:
            continue
        lista, pulados = alvos(chave, abertos)
        res.append({"chave": chave, "nome": nome, "explica": expl, "root": root,
                    "bytes": sum(_tamanho(c) for c in lista), "itens": len(lista), "pulados": pulados})
    return res


def apagar(cats, sistema=False):
    abertos = _abertos()
    total = 0
    for chave in cats:
        if chave not in NOMES or NOMES[chave][3] != sistema:
            continue
        lista, pulados = alvos(chave, abertos)
        livre = 0
        for c in lista:
            livre += _tamanho(c)
            _apagar(c)
        total += livre
        extra = f" (em uso, ficou para depois: {', '.join(pulados)})" if pulados else ""
        print(f"  {NOMES[chave][1]}: {fmt(livre)}{extra}", flush=True)
    print(f"@@LIMPO {total}")
    return total


def fmt(b):
    for u, d in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if b >= d:
            return f"{b / d:.1f} {u}".replace(".", ",")
    return f"{b} B"


if __name__ == "__main__":
    sistema = "--sistema" in sys.argv
    if "--medir" in sys.argv:
        print(json.dumps(medir(sistema)))
    elif "--previa" in sys.argv:
        q = set(sys.argv[sys.argv.index("--previa") + 1].split(","))
        for c in medir(sistema):
            if c["chave"] in q:
                print(f"  [simulação] apagaria {c['nome']}: {fmt(c['bytes'])}")
    elif "--apagar" in sys.argv:
        i = sys.argv.index("--apagar")
        apagar([c for c in sys.argv[i + 1].split(",") if c], sistema)
    else:
        for c in medir(False) + (medir(True) if os.geteuid() == 0 else []):
            print(f"{c['nome']}: {fmt(c['bytes'])}" + (f"  (em uso: {', '.join(c['pulados'])})" if c["pulados"] else ""))
