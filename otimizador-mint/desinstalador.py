#!/usr/bin/env python3
"""Desinstalação completa: programa, dependências que ninguém mais usa, configurações, cache e registros.

  desinstalador.py listar                       apps que dá para remover (JSON)
  desinstalador.py analisar ID [ID...]          o que sairia, sem mudar nada (JSON)
  desinstalador.py executar PLANO.json [--simular]   faz o que está no plano

Regras de segurança:
  - dependência só sai se nenhum pacote que fica precisa dela (Depends, Recommends ou Suggests) e nenhum programa
    instalado fora do apt (/opt, /usr/local, ~/.local) cita a biblioteca;
  - pasta com o nome de outro app instalado nunca é tocada; nome só parecido aparece desmarcado;
  - a base do sistema e da área de trabalho é bloqueada;
  - antes de remover, o apt é simulado: se fosse sair algo fora do plano, nada é feito;
  - só apaga dentro das pastas conhecidas (nunca Documentos, Imagens etc.) e nunca segue atalhos.
"""
import configparser
import gettext
import glob
import json
import mmap
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

CASA = os.path.expanduser("~")
RAIZ = os.environ.get("DESINST_RAIZ", "").rstrip("/")      # só para testes: um sistema de mentira
DPKG = f"{RAIZ}/var/lib/dpkg"
UID = os.getuid()

# base do sistema e da área de trabalho: estes pacotes e tudo de que eles dependem não saem
BASE = ("systemd sudo apt dpkg network-manager xorg xserver-xorg lightdm slick-greeter xfce4-session xfce4-panel xfwm4 "
        "xfdesktop4 xfce4-settings thunar cinnamon cinnamon-session nemo mate-session-manager mate-panel caja marco "
        "muffin pipewire wireplumber pulseaudio python3 python3-gi python3-apt gir1.2-gtk-3.0 zenity policykit-1 "
        "pkexec polkitd grub-common grub-pc grub-efi-amd64 initramfs-tools dbus udev flatpak bash coreutils "
        "ufw apparmor mintsystem mintupdate mint-artwork ubuntu-system-adjustments xdg-utils ca-certificates").split()
BASE_PADRAO = re.compile(r"^(linux-(image|modules|headers|generic|firmware)|grub-|shim|firmware-|nvidia-driver|"
                         r"language-pack|locales$|fonts-(ubuntu|dejavu)|xserver-xorg-)")

# nomes que são de todo mundo: nunca contam como pasta de um app
GENERICOS = set("""python python3 sh bash env java perl ruby node electron flatpak snap sudo pkexec xdg-open gio exo-open
 applications icons themes fonts autostart systemd dconf pulse gtk-2.0 gtk-3.0 gtk-4.0 xfce4 mime mimeapps menus trash
 keyrings sounds backgrounds dbus-1 cache config local ssh gnupg pki nautilus gvfs-metadata user-dirs thumbnails
 fontconfig mesa-shader-cache mesa-shader-cache-db sessions ibus enchant goa-1.0 bashrc profile bash-history
 bash-logout xauthority iceauthority xsession-errors dmrc gitconfig wireplumber pipewire qt5ct qt6ct kdeglobals
 mozilla evolution app bin lib share state opt home user default data settings system desktop common browser launcher
 linuxmint cinnamon mate gnome kde apt dpkg network ssl alternatives cron init.d default pam.d security udev
 otimizador-mint x11 log mail run tmp www games doc man info locale pixmaps""".split())

# pastas que o nome do pacote não entrega: (quem é, pastas)
CONHECIDOS = [
    ({"firefox", "firefox-esr"}, [".mozilla/firefox", ".cache/mozilla/firefox", ".config/mozilla/firefox"]),
    ({"google-chrome", "google-chrome-stable"}, [".config/google-chrome", ".cache/google-chrome"]),
    ({"chromium", "chromium-browser"}, [".config/chromium", ".cache/chromium"]),
    ({"brave-browser"}, [".config/BraveSoftware/Brave-Browser", ".cache/BraveSoftware/Brave-Browser"]),
    ({"microsoft-edge", "microsoft-edge-stable"}, [".config/microsoft-edge", ".cache/microsoft-edge"]),
    ({"vivaldi", "vivaldi-stable"}, [".config/vivaldi", ".cache/vivaldi"]),
    ({"code"}, [".config/Code", ".cache/vscode-cpptools", ".vscode"]),
    ({"codium"}, [".config/VSCodium", ".vscode-oss"]),
    ({"steam", "steam-launcher", "steam-installer"}, [".steam", ".steampath", ".steampid", ".local/share/Steam"]),
    ({"spotify-client", "spotify"}, [".config/spotify", ".cache/spotify"]),
    ({"telegram-desktop"}, [".local/share/TelegramDesktop"]),
    ({"gimp"}, [".config/GIMP", ".cache/gimp"]),
    ({"obs-studio"}, [".config/obs-studio"]),
    ({"wine", "wine-stable", "winehq-stable"}, [".cache/wine", ".cache/winetricks"]),
]

# onde procurar restos do usuário (só o primeiro nível de cada pasta)
BASES_CASA = [".config", ".cache", ".local/share", ".local/state", ".local/lib", ".local/opt", ".var/app", "snap",
              ".config/autostart", ".local/share/applications", ".config/systemd/user",
              ".config/xfce4/xfconf/xfce-perchannel-xml"]
BASES_SISTEMA = ["/etc", "/etc/default", "/etc/xdg", "/var/lib", "/var/cache", "/var/log", "/opt", "/usr/share",
                 "/usr/lib", "/usr/local/share", "/usr/local/lib", "/usr/local/bin", "/etc/apt/sources.list.d",
                 "/etc/apt/keyrings", "/etc/apt/trusted.gpg.d", "/usr/share/keyrings",
                 "/usr/share/applications", "/usr/local/share/applications"]


# ================================================================ utilidades
def sh(*args, **kw):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=kw.pop("timeout", 90),
                              env=dict(os.environ, LC_ALL="C"), **kw).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def ler(caminho):
    try:
        with open(caminho, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def humano(b):
    for un in ("B", "KB", "MB", "GB"):
        if b < 1024 or un == "GB":
            return (f"{b:.0f} {un}" if un in ("B", "KB") else f"{b:.1f} {un}").replace(".", ",")
        b /= 1024


def tamanho(caminho):
    try:
        total = os.lstat(caminho).st_size
    except OSError:
        return 0
    if os.path.isdir(caminho) and not os.path.islink(caminho):
        for raiz, _d, arqs in os.walk(caminho, onerror=lambda e: None):
            for a in arqs:
                try:
                    total += os.lstat(os.path.join(raiz, a)).st_size
                except OSError:
                    pass
    return total


def norm(nome):
    return re.sub(r"[\s_]+", "-", nome.strip().casefold())


def util(nome):
    n = norm(nome)
    return len(n) >= 3 and n not in GENERICOS and not n.isdigit()


def ler_desktop(caminho):
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    try:
        with open(caminho, errors="replace") as f:
            cp.read_file(f)
        return dict(cp["Desktop Entry"])
    except (OSError, configparser.Error, KeyError):
        return {}


def programa_do_exec(linha):
    """Primeira palavra de verdade do Exec= (pula env, VAR=valor e interpretadores)."""
    try:
        partes = shlex.split(linha)
    except ValueError:
        partes = linha.split()
    pulou = False
    for p in partes:
        base = os.path.basename(p)
        if "=" in p and not p.startswith("/"):
            continue
        if base in ("env", "sh", "bash", "python3", "python", "pkexec", "sudo", "nice", "gapplication"):
            pulou = True
            continue
        if p.startswith("-") or (pulou and " " in p):
            continue
        return p
    return ""


def area_de_trabalho():
    m = re.search(r'^XDG_DESKTOP_DIR="(.*)"', ler(f"{CASA}/.config/user-dirs.dirs"), re.M)
    return m.group(1).replace("$HOME", CASA) if m else f"{CASA}/Desktop"


# ================================================================ pacotes do apt
class Pacotes:
    """Os pacotes instalados, lidos direto do dpkg."""

    def __init__(self):
        self.p, self.provedores, self.nativo = {}, {}, sh("dpkg", "--print-architecture").strip()
        for bloco in ler(f"{DPKG}/status").split("\n\n"):
            c = dict(re.findall(r"^([A-Za-z-]+):[ \t]*(.*(?:\n[ \t].*)*)", bloco, re.M))
            if c.get("Status", "").split()[-1:] != ["installed"]:
                continue
            nome = c["Package"]
            if c.get("Architecture") not in (self.nativo, "all"):
                nome += ":" + c.get("Architecture", "")
            self.p[nome] = c
            for v in [c["Package"]] + [x.split("(")[0].strip() for x in c.get("Provides", "").split(",")]:
                if v:
                    self.provedores.setdefault(v, set()).add(nome)
        self._deps = {}
        self.auto = set()
        for bloco in ler(f"{RAIZ}/var/lib/apt/extended_states").split("\n\n"):
            c = dict(re.findall(r"^([A-Za-z-]+): *(.*)", bloco, re.M))
            if c.get("Auto-Installed") == "1":
                n = c["Package"]
                self.auto.add(n)
                if c.get("Architecture") not in (self.nativo, "all", None):
                    self.auto.add(f"{n}:{c['Architecture']}")
        self._listas = {}

    def deps(self, nome, fortes=False):
        """Pacotes instalados que atendem às dependências (fortes = só Depends/Pre-Depends)."""
        chave = (nome, fortes)
        if chave not in self._deps:
            c, res = self.p[nome], set()
            for campo in ("Depends", "Pre-Depends") + (() if fortes else ("Recommends", "Suggests")):
                for d in re.split(r"[,|]", c.get(campo, "")):
                    alvo = re.sub(r"\(.*?\)|\[.*?\]|<.*?>", "", d).strip().split(":")[0]
                    res |= self.provedores.get(alvo, set())
            res.discard(nome)
            self._deps[chave] = res
        return self._deps[chave]

    def fecho(self, nomes, fortes=False):
        visto, fila = set(), [n for n in nomes if n in self.p]
        while fila:
            n = fila.pop()
            if n not in visto:
                visto.add(n)
                fila += self.deps(n, fortes) - visto
        return visto

    def protegidos(self):
        if not hasattr(self, "_prot"):
            base = {n for b in BASE for n in self.provedores.get(b, ())}
            base |= {n for n, c in self.p.items() if c.get("Essential") == "yes" or c.get("Protected") == "yes"
                     or c.get("Priority") in ("required", "important") or BASE_PADRAO.match(n)}
            self._prot = self.fecho(base, fortes=True)
        return self._prot

    def arquivos(self, nome):
        if nome not in self._listas:
            texto = ler(f"{DPKG}/info/{nome}.list") or ler(f"{DPKG}/info/{nome}:{self.nativo}.list")
            self._listas[nome] = [l for l in texto.splitlines() if l and l != "/."]
        return self._listas[nome]

    def dono(self):
        """{arquivo .desktop: pacote} e o conjunto de todos os caminhos com os pacotes donos."""
        if not hasattr(self, "_dono"):
            self._dono = {}
            for n in self.p:
                for a in self.arquivos(n):
                    self._dono.setdefault(a, set()).add(n)
        return self._dono

    def orfaos(self, saindo):
        """Dependências dos que saem que ficam sem ninguém: (automáticas, marcadas como manuais)."""
        # um pacote-lista que sai (mint-meta) não faz do resto da lista dele uma sobra
        origem = {n for n in saindo if not n.startswith(("mint-meta", "task-"))}
        candidatos = self.fecho(origem) - set(saindo) - self.protegidos()
        candidatos = {c for c in candidatos if not c.startswith(("mint", "xapp", "task-"))}
        usados_por = {}
        for n in self.p:
            for d in self.deps(n):
                usados_por.setdefault(d, set()).add(n)

        def sobra(grupo):
            grupo = set(grupo)
            while True:
                presos = {c for c in grupo if usados_por.get(c, set()) - grupo - set(saindo)}
                if not presos:
                    return grupo
                grupo -= presos
        todos = sobra(candidatos)
        # quem um programa de fora do apt usa também fica (e o que ele arrasta)
        todos = sobra(todos - self.usados_fora_do_apt(todos))
        # apps com janela própria não são "dependência": a pessoa que escolha
        apps = {c for c in todos if any(a.startswith("/usr/share/applications/") and a.endswith(".desktop")
                                        and ler_desktop(RAIZ + a).get("NoDisplay", "").lower() != "true"
                                        for a in self.arquivos(c))}
        todos = sobra(todos - apps)
        autos = sobra(todos & self.auto)
        return sorted(autos), sorted(todos - autos)

    def usados_fora_do_apt(self, candidatos):
        sonames = {}
        for c in candidatos:
            for a in self.arquivos(c):
                b = os.path.basename(a)
                if re.match(r"lib.+\.so(\.\d+)*$", b):
                    sonames.setdefault(b.encode(), set()).add(c)
        if not sonames:
            return set()
        citadas = self.bibliotecas_citadas()
        return {c for s in citadas & set(sonames) for c in sonames[s]}

    def bibliotecas_citadas(self):
        """Nomes lib*.so citados nos binários que não vieram do apt (por texto: pega também quem usa dlopen)."""
        if hasattr(self, "_citadas"):
            return self._citadas
        busca, donos, self._citadas = re.compile(rb"lib[\w.+-]{1,80}?\.so(?:\.\d+)*"), self.dono(), set()
        for base in (f"{RAIZ}/opt", f"{RAIZ}/usr/local", f"{CASA}/.local/opt", f"{CASA}/.local/bin",
                     f"{CASA}/.local/lib", f"{CASA}/Applications"):
            for raiz, _d, arqs in os.walk(base):
                for a in arqs:
                    p = os.path.join(raiz, a)
                    try:
                        if os.path.islink(p) or p[len(RAIZ):] in donos or os.path.getsize(p) < 64:
                            continue
                        with open(p, "rb") as f:
                            if f.read(4) == b"\x7fELF":
                                with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
                                    self._citadas.update(busca.findall(m))
                    except (OSError, ValueError):
                        pass
        return self._citadas


def simular_apt(pacotes):
    """(saem, entram, erro) segundo o próprio apt."""
    if not pacotes:
        return set(), set(), ""
    r = subprocess.run(apt_cmd("-s", pacotes), capture_output=True, text=True, env=dict(os.environ, LC_ALL="C"))
    saem = set(re.findall(r"^(?:Remv|Purg) (\S+)", r.stdout, re.M))
    entram = set(re.findall(r"^Inst (\S+)", r.stdout, re.M))
    return saem, entram, "" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["erro no apt"])[-1]


def apt_cmd(modo, pacotes):
    extra = []
    if RAIZ:
        extra = ["-o", f"Dir={RAIZ}", "-o", f"Dir::State::status={DPKG}/status", "-o", "Debug::NoLocking=1",
                 "-o", f"DPkg::Options::=--root={RAIZ}", "-o", "DPkg::Options::=--force-not-root",
                 "-o", "DPkg::Options::=--force-script-chrootless", "-o", "DPkg::Options::=--log=/dev/null"]
    return ["apt-get", modo, *extra, "-o", "APT::Get::AutomaticRemove=false", "purge", "--", *sorted(pacotes)]


# ================================================================ lista de apps
def nomes_do_desktop(caminho, d):
    ids = {os.path.basename(caminho)[:-8], d.get("StartupWMClass", ""), os.path.basename(d.get("TryExec", "")),
           os.path.basename(programa_do_exec(d.get("Exec", "")))}
    return {re.sub(r"\.(appimage|sh|py|bin)$", "", i, flags=re.I) for i in ids if i}


def nome_local(d, campo="Name"):
    lingua = (os.environ.get("LANG") or "").split(".")[0]
    pronto = d.get(f"{campo}[{lingua}]") or d.get(f"{campo}[{lingua.split('_')[0]}]")
    texto = d.get(campo, "")
    dominio = d.get("X-Ubuntu-Gettext-Domain") or d.get("X-GNOME-Gettext-Domain")
    if not pronto and texto and dominio and lingua:      # Ubuntu e Mint guardam a tradução nos pacotes de idioma
        for pasta in ("/usr/share/locale-langpack", "/usr/share/locale"):
            pronto = gettext.translation(dominio, pasta, [lingua], fallback=True).gettext(texto)
            if pronto != texto:
                break
    return pronto or texto


def pasta_do_programa(exe):
    """O que apagar de um programa instalado à mão: a pasta dele ou só o arquivo. None = não sei com segurança."""
    if not exe.startswith("/") or not os.path.lexists(RAIZ + exe if not exe.startswith(CASA) else exe):
        return None
    real = os.path.realpath(exe) if exe.startswith(CASA) else exe
    for base in (f"{CASA}/.local/opt", f"{CASA}/.local/share", f"{CASA}/Applications", "/opt",
                 "/usr/local/lib", "/usr/local/share"):
        if real.startswith(base + "/"):
            primeiro = real[len(base) + 1:].split("/")[0]
            if norm(primeiro) in GENERICOS:
                return None
            return f"{base}/{primeiro}"
    if real.lower().endswith(".appimage") or real.startswith((f"{CASA}/.local/bin/", "/usr/local/bin/")):
        return real
    return None


def listar(pac=None):
    pac = pac or Pacotes()
    apps, donos = {}, pac.dono()
    # ---- pacotes .deb com atalho no menu
    ids_do_sistema = set()
    for base in ("/usr/share/applications", "/usr/local/share/applications"):
        for arq in sorted(glob.glob(f"{RAIZ}{base}/*.desktop")):
            rel = arq[len(RAIZ):]
            ids_do_sistema.add(os.path.basename(arq))
            d = ler_desktop(arq)
            if d.get("Type") != "Application":
                continue
            oculto = d.get("NoDisplay", "").lower() == "true" or d.get("Hidden", "").lower() == "true"
            dono = sorted(donos.get(rel, ()))
            if dono:
                n = dono[0]
                a = apps.setdefault(f"deb:{n}", {
                    "id": f"deb:{n}", "tipo": "deb", "pacote": n, "nome": "", "icone": "", "desc": "", "nomes": {n},
                    "desktops": [], "peso": 9, "tam": int(pac.p[n].get("Installed-Size", 0) or 0) * 1024})
                a["nomes"] |= nomes_do_desktop(arq, d)
                a["desktops"].append(os.path.basename(arq))
                # o atalho principal dá o nome: visível, e de preferência com o nome do pacote
                peso = oculto * 4 + (norm(os.path.basename(arq)[:-8]).split(".")[-1] != norm(n)) * 2
                if peso < a["peso"]:
                    a.update(peso=peso, nome=nome_local(d), icone=d.get("Icon", ""), desc=nome_local(d, "Comment"),
                             nome_cru=d.get("Name", ""))
            elif not oculto:
                manual(apps, arq, rel, d)
    for k in [k for k, a in apps.items() if a.get("peso", 0) >= 4 or a.get("pacote") in pac.protegidos()]:
        del apps[k]                       # só atalhos ocultos, ou parte da base do sistema
    # ---- atalhos do usuário: programas instalados à mão e apps da web
    for arq in sorted(glob.glob(f"{CASA}/.local/share/applications/*.desktop")):
        d = ler_desktop(arq)
        if d.get("X-WebApp-Browser") or os.path.basename(arq).startswith("webapp-"):
            cod = os.path.basename(arq)[7:-8]
            extras = [p for n in ("firefox", "profiles", "epiphany", "falkon") for p in
                      glob.glob(f"{CASA}/.local/share/ice/{n}/{glob.escape(cod)}")]
            apps[f"web:{cod}"] = {"id": f"web:{cod}", "tipo": "web", "nome": nome_local(d), "icone": d.get("Icon", ""),
                                  "desc": d.get("X-WebApp-URL", "App da web"), "nomes": {os.path.basename(arq)[:-8]},
                                  "desktops": [os.path.basename(arq)], "programas": [arq] + extras,
                                  "tam": sum(tamanho(p) for p in extras)}
        elif os.path.basename(arq) not in ids_do_sistema and d.get("NoDisplay", "").lower() != "true":
            manual(apps, arq, arq, d)
    # ---- flatpak e snap
    if not RAIZ:
        for l in sh("flatpak", "list", "--app", "--columns=application,name,installation,size").splitlines():
            c = l.split("\t")
            if len(c) >= 3 and "." in c[0]:
                num = re.match(r"([\d.,]+)\s*(\w+)", c[3]) if len(c) > 3 else None
                fator = {"kB": 1e3, "MB": 1e6, "GB": 1e9}.get(num.group(2), 1) if num else 0
                apps[f"flatpak:{c[0]}"] = {
                    "id": f"flatpak:{c[0]}", "tipo": "flatpak", "nome": c[1], "icone": c[0], "desc": "", "ref": c[0],
                    "instalacao": c[2], "nomes": {c[0]}, "desktops": [c[0] + ".desktop"],
                    "tam": int(float(num.group(1).replace(",", ".")) * fator) if num else 0}
        for l in sh("snap", "list").splitlines()[1:]:
            n = l.split()[0]
            if n not in ("snapd", "bare") and not re.match(r"core\d*$", n):
                apps[f"snap:{n}"] = {"id": f"snap:{n}", "tipo": "snap", "nome": n, "icone": n, "desc": "", "ref": n,
                                     "nomes": {n}, "desktops": [], "tam": 0}
    for a in apps.values():
        a.pop("peso", None)
        a["nome"] = a["nome"] or a["id"].split(":", 1)[1]
        a["nomes"] = sorted(a["nomes"])
    return sorted(apps.values(), key=lambda a: a["nome"].casefold())


def manual(apps, arq, rel, d):
    exe = programa_do_exec(d.get("Exec", ""))
    pasta = pasta_do_programa(exe)
    if not pasta or norm(os.path.basename(pasta)) == "otimizador-mint":
        return
    a = apps.setdefault(f"manual:{pasta}", {
        "id": f"manual:{pasta}", "tipo": "manual", "nome": nome_local(d), "icone": d.get("Icon", ""),
        "desc": nome_local(d, "Comment"), "nomes": set(), "desktops": [], "programas": [pasta],
        "nome_cru": d.get("Name", ""),
        "tam": tamanho(pasta if pasta.startswith(CASA) else RAIZ + pasta)})
    a["nomes"] |= nomes_do_desktop(arq, d) | {re.sub(r"\.appimage$", "", os.path.basename(pasta), flags=re.I)}
    a["desktops"].append(os.path.basename(arq))
    a["programas"].append(rel)


# ================================================================ restos
def provaveis(app):
    """Nomes parecidos: ajudam a achar mais, mas o resultado vem desmarcado."""
    cru = app.get("nome_cru") or app["nome"]
    res = {cru, cru.replace(" ", "")}
    for n in app["nomes"]:
        if n.count(".") >= 2:
            res.add(n.split(".")[-1])
        res.add(re.sub(r"-(stable|desktop|bin|client|launcher|browser|gtk|qt|common|beta)$", "", n))
    return {norm(r) for r in res if util(r)}


def sem_extensao(nome):
    return re.sub(r"(\.(desktop|service|timer|json|conf|ini|xml|cfg|toml|yaml|yml|log|db|list|sources|gpg|asc)|"
                  r"(?<=\w)rc)$", "", nome.lstrip("."))


def achar_restos(sel, todos, pac, saindo):
    """[{app, caminho, tam, certo, root, motivo}] sem repetir e sem nada que seja de outro app."""
    ficam = [a for a in todos if a["id"] not in {s["id"] for s in sel}]
    de_outros = {norm(n) for a in ficam for n in a["nomes"]}
    de_outros |= {norm(n.split(":")[0]) for n in pac.p if n not in saindo}
    parecidos_de_outros = set().union(*(provaveis(a) for a in ficam)) if ficam else set()
    donos = pac.dono()
    res = {}

    def juntar(app, caminho, certo, motivo):
        sistema = not caminho.startswith(CASA + "/")
        real = RAIZ + caminho if sistema else caminho
        if not os.path.lexists(real) or not permitido(caminho):
            return
        quem = donos.get(caminho, set()) if sistema else set()
        if quem - set(saindo):
            return                       # um pacote que fica é dono
        if quem:                         # o apt apaga; só interessa a pasta que ele deixar para trás
            if not os.path.isdir(real):
                return
            certo, motivo = True, "o que o pacote deixar para trás"
        antigo = res.get(caminho)
        if antigo and (antigo["certo"] or not certo):
            return
        res[caminho] = {"app": app["id"], "caminho": caminho, "tam": 0 if quem else tamanho(real),
                        "do_pacote": bool(quem), "certo": certo, "root": sistema, "motivo": motivo}

    pastas = [(f"{CASA}/{b}", False) for b in BASES_CASA] + [(CASA, True)] + [(b, False) for b in BASES_SISTEMA]
    conteudo = []
    for base, so_ocultos in pastas:
        real = base if base.startswith(CASA) else RAIZ + base
        try:
            conteudo.append((base, [n for n in os.listdir(real) if not so_ocultos or n.startswith(".")]))
        except OSError:
            pass
    icones = [os.path.join(r, f) for r, _d, fs in os.walk(f"{CASA}/.local/share/icons") for f in fs]
    unidades = {u: ler(u) for u in glob.glob(f"{CASA}/.config/systemd/user/*.service")}
    lancadores = glob.glob(f"{CASA}/.config/xfce4/panel/launcher-*/*.desktop") + \
        glob.glob(f"{glob.escape(area_de_trabalho())}/*.desktop") + glob.glob(f"{CASA}/.config/autostart/*.desktop") + \
        glob.glob(f"{CASA}/.local/share/applications/*.desktop")

    for app in sel:
        certos = {norm(n) for n in app["nomes"] if util(n)} - de_outros
        talvez = provaveis(app) - certos - de_outros
        # programas em Electron usam o nome exato (com maiúsculas) como pasta de dados
        cru = app.get("nome_cru") or app["nome"]
        proprio = {cru} if norm(cru) in talvez else set()
        dados = {f"{CASA}/{b}" for b in (".config", ".cache", ".local/share")}
        for base, nomes in conteudo:
            for n in nomes:
                chave = norm(sem_extensao(n))
                p = f"{base}/{n}"
                if chave in GENERICOS:
                    continue
                if (chave in certos and chave not in parecidos_de_outros) or (
                        n in proprio and chave not in parecidos_de_outros and base in dados):
                    juntar(app, p, True, "nome igual ao do programa")
                elif chave in certos or chave in talvez:
                    juntar(app, p, False, "nome parecido: confira")
                elif (base.startswith(CASA) or base == "/opt") and any(len(c) >= 4 and chave.startswith((c + "-", c + "."))
                                                   for c in certos | talvez):
                    if not any(chave == o or chave.startswith((o + "-", o + ".")) and len(o) > 3 for o in de_outros):
                        juntar(app, p, False, "começa com o nome do programa: confira")
        meus = {norm(n) for n in app["nomes"]}
        for quem, caminhos in CONHECIDOS:
            if meus & quem and not quem & de_outros and app["tipo"] in ("deb", "manual"):
                for c in caminhos:
                    juntar(app, f"{CASA}/{c}", True, "pasta conhecida deste programa")
        if app["tipo"] == "flatpak":
            juntar(app, f"{CASA}/.var/app/{app['ref']}", True, "dados do flatpak")
        if app["tipo"] == "snap":
            juntar(app, f"{CASA}/snap/{app['ref']}", True, "dados do snap")
        for i in icones:
            if norm(os.path.splitext(os.path.basename(i))[0]) in certos | \
                    ({norm(app["icone"])} - de_outros if util(app["icone"]) else set()):
                juntar(app, i, True, "ícone do programa")
        # atalhos, inicialização e serviços que chamam o programa removido
        caminhos_prog = [p for p in app.get("programas", []) if not p.endswith(".desktop")]
        binarios = set()
        if app["tipo"] == "deb":
            binarios = {a for a in pac.arquivos(app["pacote"]) if re.match(r"/(usr/)?(local/)?(s?bin|games)/.", a)}
            binarios |= {os.path.basename(b) for b in binarios}
        for l in lancadores:
            d = ler_desktop(l)
            exe = programa_do_exec(d.get("Exec", ""))
            origem = os.path.basename(d.get("X-XFCE-Source", ""))
            if exe in binarios or origem in app["desktops"] or os.path.basename(l) in app["desktops"] or \
                    any(exe == p or exe.startswith(p + "/") for p in caminhos_prog):
                juntar(app, l, True, "atalho que abre o programa")
                if os.path.basename(l).startswith("webapp-"):
                    for p in glob.glob(f"{CASA}/.local/share/ice/*/{glob.escape(os.path.basename(l)[7:-8])}"):
                        juntar(app, p, True, "dados do atalho que abre o programa")
        for u, texto in unidades.items():
            if any(p + "/" in texto or p + " " in texto or p + "\n" in texto for p in caminhos_prog):
                juntar(app, u, True, "serviço que chama o programa")
        for p in caminhos_prog:
            for b in glob.glob(f"{CASA}/.local/bin/*"):
                if os.path.islink(b) and (os.path.realpath(b) + "/").startswith(p + "/"):
                    juntar(app, b, True, "comando que aponta para o programa")
            if p == f"{CASA}/.local/opt/navegador-leve":
                juntar(app, f"{CASA}/.config/systemd/user/otimizador-harpy-ram.service", True,
                       "ajuste do Control Center FH: Harpy na RAM")
                juntar(app, f"{CASA}/.config/navegador-leve", True, "perfil do Harpy")
        # instaladores baixados: só sugestão
        for base in ("Downloads",):
            for f in glob.glob(f"{CASA}/{base}/*"):
                b = norm(os.path.basename(f))
                if b.endswith((".deb", ".appimage", ".tar.gz", ".tar.xz", ".flatpakref", ".rpm")) and \
                        any(re.match(re.escape(c) + r"[-_.\d]", b) for c in certos | talvez):
                    juntar(app, f, False, "instalador baixado")
    repositorios(sel, pac, saindo, juntar)
    # tira o que já está dentro de outro item e o que já sai com o programa
    programas = {p for a in sel for p in a.get("programas", [])}
    finais = [r for c, r in sorted(res.items()) if c not in programas
              and not any(c != o and c.startswith(o + "/") and res[o]["certo"] >= r["certo"] for o in res)
              and not any(c.startswith(p + "/") for p in programas)]
    return finais


def repositorios(sel, pac, saindo, juntar):
    """Repositório de terceiros (e a chave dele) que só servia aos pacotes que saem."""
    debs = [a for a in sel if a["tipo"] == "deb"]
    if not debs or RAIZ and not os.path.isdir(f"{RAIZ}/etc/apt/sources.list.d"):
        return
    fontes = {f: ler(f) for f in glob.glob(f"{RAIZ}/etc/apt/sources.list.d/*") + [f"{RAIZ}/etc/apt/sources.list"]}
    junta = lambda u: re.sub(r"[/_]+", "_", u).strip("_")  # noqa: E731
    enderecos = {f: {junta(u) for u in re.findall(r"https?://([^\s\]]+)", re.sub(r"^\s*#.*", "", t, flags=re.M))}
                 for f, t in fontes.items()}
    # só interessam arquivos de um endereço só, que não sejam os do próprio Mint/Ubuntu
    terceiros = {f: next(iter(us)) for f, us in enderecos.items() if len(us) == 1 and os.path.basename(f) not in
                 ("sources.list", "official-package-repositories.list")}
    por_site = {}
    for idx in glob.glob(f"{RAIZ}/var/lib/apt/lists/*_Packages"):
        site = junta(os.path.basename(idx).split("_dists_")[0])
        if site in terceiros.values():
            por_site.setdefault(site, set()).update(re.findall(r"^Package: (\S+)", ler(idx), re.M))
    instalados = {n.split(":")[0] for n in pac.p}
    indo = {n.split(":")[0] for n in saindo}
    for site, nomes in por_site.items():
        meus = [a for a in debs if a["pacote"].split(":")[0] in nomes]
        if not meus or (nomes & instalados) - indo:
            continue
        for f, do_arquivo in terceiros.items():
            texto = fontes[f]
            if do_arquivo != site:
                continue
            juntar(meus[0], f[len(RAIZ):], True, "repositório que só servia a ele")
            for chave in re.findall(r"signed-by[=:]\s*(/\S+?)[\s\],]", texto + " ", re.I):
                if not any(chave in t for g, t in fontes.items() if g != f):
                    juntar(meus[0], chave, True, "chave do repositório dele")


def permitido(caminho):
    """Última barreira: só dentro das pastas conhecidas e nunca a própria pasta conhecida."""
    if caminho != os.path.normpath(caminho) or not caminho.startswith("/") or "\n" in caminho:
        return False
    if caminho.startswith(CASA + "/"):
        rel = caminho[len(CASA) + 1:]
        pai, nome = os.path.split(rel)
        if os.path.realpath(os.path.dirname(caminho)) != os.path.dirname(os.path.join(os.path.realpath(CASA), rel)):
            return False                 # algum atalho no caminho leva para fora
        if rel in BASES_CASA or rel in (".local", ".var", ".config/xfce4", ".mozilla", ".cache/mozilla", ".ssh",
                                        ".gnupg", ".config/xfce4/panel", ".config/dconf", ".local/share/keyrings"):
            return False
        if pai == "":
            return nome.startswith(".") and norm(nome.lstrip(".")) not in GENERICOS or nome.lower().endswith(".appimage")
        if any(rel == c for _q, cs in CONHECIDOS for c in cs):
            return True
        if pai in BASES_CASA or pai in ("Applications", ".local/bin") or rel.startswith(".local/share/icons/") or \
                re.match(r"\.local/share/ice/\w+/[^/]+$", rel) or \
                re.match(r"\.config/xfce4/panel/launcher-\d+/[^/]+\.desktop$", rel):
            return True
        if os.path.dirname(caminho) == area_de_trabalho():
            return nome.endswith(".desktop")
        if pai == "Downloads" or rel.lower().endswith(".appimage"):
            return os.path.isfile(caminho) and not os.path.islink(caminho)
        return False
    if caminho in BASES_SISTEMA or norm(os.path.basename(caminho)) in GENERICOS:
        return False
    return os.path.dirname(caminho) in BASES_SISTEMA and \
        os.path.realpath(RAIZ + os.path.dirname(caminho)) == os.path.realpath(RAIZ or "/").rstrip("/") + \
        os.path.dirname(caminho)


# ================================================================ registros (dconf, tipos de arquivo, recentes)
def achar_registros(sel, pac, saindo):
    regs = []
    esquemas = {}
    for n in pac.p:
        for a in pac.arquivos(n):
            if a.startswith("/usr/share/glib-2.0/schemas/") and a.endswith(".gschema.xml"):
                for c in re.findall(r"<schema\b[^>]*\bpath=[\"'](/[^\"']+/)[\"']", ler(RAIZ + a)):
                    esquemas.setdefault(c, set()).add(n)
    for c, quem in sorted(esquemas.items()):
        if quem <= set(saindo) and c.count("/") >= 4 and not any(
                (o.startswith(c) or c.startswith(o)) and q - set(saindo) for o, q in esquemas.items()):
            if not RAIZ and sh("dconf", "dump", c).strip():
                regs.append({"tipo": "dconf", "alvo": c, "texto": f"Preferências no dconf: {c}"})
    ids = sorted({d for a in sel for d in a["desktops"]})
    for arq in (f"{CASA}/.config/mimeapps.list", f"{CASA}/.local/share/applications/mimeapps.list"):
        if any(i in re.split(r"[=;\n]", ler(arq)) for i in ids):
            regs.append({"tipo": "mime", "alvo": arq, "ids": ids, "texto": "Tipos de arquivo que abriam com ele"})
    nomes = sorted({norm(n) for a in sel for n in a["nomes"] + [a.get("nome_cru") or a["nome"]]})
    n = limpar_recentes(nomes, contar=True)
    if n:
        regs.append({"tipo": "recentes", "alvo": f"{CASA}/.local/share/recently-used.xbel", "nomes": nomes,
                     "texto": f"{n} registro(s) em “arquivos recentes”"})
    return regs


def limpar_mime(arq, ids):
    linhas = []
    for l in ler(arq).splitlines():
        if "=" in l:
            k, v = l.split("=", 1)
            valores = [x for x in v.split(";") if x and x not in ids]
            if not valores:
                continue
            if len(valores) != len([x for x in v.split(";") if x]):
                l = k + "=" + ";".join(valores) + (";" if v.endswith(";") else "")
        linhas.append(l)
    gravar(arq, "\n".join(linhas) + "\n")


def limpar_recentes(nomes, contar=False):
    arq = f"{CASA}/.local/share/recently-used.xbel"
    ns = {"bookmark": "http://www.freedesktop.org/standards/desktop-bookmarks",
          "mime": "http://www.freedesktop.org/standards/shared-mime-info"}
    for k, v in ns.items():
        ET.register_namespace(k, v)
    try:
        arvore = ET.parse(arq)
    except (OSError, ET.ParseError):
        return 0
    n = 0
    for b in list(arvore.getroot()):
        grupo = b.find(".//bookmark:applications", ns)
        if grupo is None:
            continue
        for a in list(grupo):
            exe = os.path.basename(programa_do_exec(a.get("exec", "").strip("'").split(" %")[0]))
            if norm(a.get("name", "")) in nomes or (exe and norm(exe) in nomes):
                n += 1
                grupo.remove(a)
        if not len(grupo):
            arvore.getroot().remove(b)
    if n and not contar:
        gravar(arq, ET.tostring(arvore.getroot(), encoding="unicode", xml_declaration=True))
    return n


def gravar(arq, texto):
    modo = os.stat(arq).st_mode & 0o777
    with open(arq + ".otimizador", "w") as f:
        f.write(texto)
    os.chmod(arq + ".otimizador", modo)
    os.replace(arq + ".otimizador", arq)


# ================================================================ análise
def processos(sel, pac):
    """[(pid, app)] dos processos do usuário que são destes apps."""
    exes, pastas, ids = {}, {}, {}
    for a in sel:
        if a["tipo"] == "deb":
            for f in pac.arquivos(a["pacote"]):
                exes[f] = a["id"]
        for p in a.get("programas", []):
            if not p.endswith(".desktop"):
                pastas[p] = a["id"]
        if a["tipo"] in ("flatpak", "snap"):
            ids[a["ref"]] = a["id"]
    res, eu = [], {os.getpid(), os.getppid()}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            if os.stat(f"/proc/{pid}").st_uid != UID or int(pid) in eu:
                continue
            exe = os.readlink(f"/proc/{pid}/exe").removesuffix(" (deleted)")
            args = ler(f"/proc/{pid}/cmdline").split("\0")
        except OSError:
            continue
        app = exes.get(exe) if not exe.startswith(("/usr/bin/python", "/usr/bin/perl", "/usr/bin/bash", "/usr/bin/dash")) \
            else exes.get(args[1] if len(args) > 1 else "")
        app = app or next((i for p, i in pastas.items() if exe == p or exe.startswith(p + "/")), None)
        if not app and ids:
            grupo = ler(f"/proc/{pid}/cgroup")
            app = next((i for r, i in ids.items() if f"app-flatpak-{r}-" in grupo or f"snap.{r}." in grupo), None)
        if app:
            res.append((int(pid), app))
    return res


def analisar(ids):
    pac = Pacotes()
    todos = listar(pac)
    por_id = {a["id"]: a for a in todos}
    faltam = [i for i in ids if i not in por_id]
    if faltam:
        return {"erro": f"Não encontrei (ou é parte do sistema): {', '.join(faltam)}"}
    sel = [por_id[i] for i in dict.fromkeys(ids)]
    plano = {"versao": 1, "apps": sel, "erro": "", "avisos": []}
    escolhidos = {a["pacote"] for a in sel if a["tipo"] == "deb"}
    autos, manuais = [], []
    saem, entram, erro = simular_apt(escolhidos)
    if erro:
        return {"erro": f"O apt recusou: {erro}"}
    if escolhidos:
        presos = sorted(saem & pac.protegidos())
        if presos:
            return {"erro": "Isso arrancaria partes do sistema: " + ", ".join(presos[:6])}
        autos, manuais = pac.orfaos(saem)
        # confere cada grupo com o apt: se arrastar mais alguma coisa, o grupo não é oferecido
        for grupo, base in ((autos, saem), (manuais, saem | set(autos))):
            if not grupo:
                continue
            s2, e2, err2 = simular_apt(base | set(grupo))
            if err2 or s2 - base - set(grupo) or e2 - entram:
                grupo.clear()
    saindo = saem | set(autos)
    forcados = sorted(saem - escolhidos)
    if any(n.startswith("mint-meta") for n in forcados):
        plano["avisos"].append("Um pacote-lista do Mint (mint-meta) sai junto. Ele só agrupa programas; os outros "
                               "continuam instalados.")
    navegadores = {norm(n) for a in sel for n in a["nomes"]}
    orfaos_web = [ler_desktop(f) for f in glob.glob(f"{CASA}/.local/share/applications/webapp-*.desktop")]
    orfaos_web = sorted({nome_local(d) for d in orfaos_web if norm(d.get("X-WebApp-Browser", "-")) in navegadores})
    if orfaos_web and not {a["nome"] for a in sel if a["tipo"] == "web"} >= set(orfaos_web):
        plano["avisos"].append("Estes apps da web usam este navegador e vão parar de abrir: " + ", ".join(orfaos_web))
    # quem sai junto também deixa restos (menos os pacotes-lista do Mint, que não têm nada próprio)
    dos_pacotes = {a["pacote"]: a for a in todos if a["tipo"] == "deb"}
    com_junto = sel + [dos_pacotes.get(n) or {"id": f"deb:{n}", "tipo": "deb", "pacote": n, "nome": n, "icone": "",
                                              "nomes": [n], "desktops": []}
                       for n in forcados if not n.startswith("mint-meta")]
    restos = achar_restos(com_junto, todos, pac, saindo)
    abertos = {}
    for _pid, a in processos(sel, pac):
        abertos[a] = abertos.get(a, 0) + 1
    info = lambda n: {"nome": n, "tam": int(pac.p[n].get("Installed-Size", 0) or 0) * 1024,  # noqa: E731
                      "desc": pac.p[n].get("Description", "").split("\n")[0]}
    usado = lambda n, grupo: sorted(m for m in grupo if m != n and n in pac.deps(m, fortes=True))  # noqa: E731
    plano.update(
        pacotes=sorted(escolhidos), forcados=[info(n) for n in forcados], entram=sorted(entram),
        deps=[dict(info(n), usado_por=usado(n, autos)) for n in autos],
        deps_manuais=[dict(info(n), usado_por=usado(n, manuais)) for n in manuais],
        restos=restos, registros=achar_registros(com_junto, pac, saindo),
        abertos=[por_id[a]["nome"] for a in abertos], psd=psd_afetado(sel))
    return plano


def psd_afetado(sel):
    """Navegadores deste grupo cujo perfil o profile-sync-daemon está segurando na RAM."""
    m = re.search(r"^BROWSERS=\((.*?)\)", ler(f"{CASA}/.config/psd/psd.conf"), re.M)
    if RAIZ or not m or sh("systemctl", "--user", "is-active", "psd.service").strip() != "active":
        return []
    nomes = {norm(n) for a in sel for n in a["nomes"]}
    return [b for b in m.group(1).split() if b in nomes]


# ================================================================ execução
class Executor:
    def __init__(self, plano, simular=False):
        self.pl, self.simular, self.falhas = plano, simular, []
        self.etapa = ""
        self.sudo = [] if RAIZ else ["sudo", "-A"] if os.environ.get("SUDO_ASKPASS") and not sys.stdin.isatty() \
            else ["sudo"]

    def diz(self, texto):
        print(texto, flush=True)

    def sem_permissao(self):
        # já liberado (sudo sem senha, ou senha digitada há pouco): não pergunta de novo
        if subprocess.run(["sudo", "-n", "true"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            return False
        return subprocess.run([*self.sudo, "-v"]).returncode != 0

    def falhou(self, texto):
        self.falhas.append((self.etapa, texto))
        self.diz(f"[falhou] {texto}")

    def roda(self, *cmd, root=False, tolera=False):
        cmd = ([*self.sudo, "env", "DEBIAN_FRONTEND=noninteractive"] if root and self.sudo else []) + list(cmd)
        if self.simular:
            self.diz("  [simulação] " + shlex.join(cmd))
            return True
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                             stdin=subprocess.DEVNULL if not sys.stdin.isatty() else None)
        for l in p.stdout:
            self.diz("  " + l.rstrip())
        ok = p.wait() == 0
        if not ok and not tolera:
            self.falhou(shlex.join(cmd[-4:]))
        return ok

    def apagar(self, caminho):
        """Apaga um item já conferido. Pasta do usuário pode ir para a lixeira."""
        sistema = not caminho.startswith(CASA + "/")
        real = RAIZ + caminho if sistema else caminho
        if not os.path.lexists(real):
            return
        if not permitido(caminho) or os.path.ismount(real):
            self.falhou(f"recusado por segurança: {caminho}")
            return
        self.diz(f"  apagando {caminho}")
        if self.pl.get("lixeira") and not sistema:
            self.roda("gio", "trash", "--", real)
        else:
            self.roda("rm", "-rf", "--one-file-system", "--", real, root=sistema)
        # pasta do fabricante que ficou vazia (ex.: ~/.config/BraveSoftware)
        pai = os.path.dirname(real)
        if not sistema and not self.simular and permitido(pai) and os.path.isdir(pai) and not os.listdir(pai):
            os.rmdir(pai)

    def etapas(self):
        p = self.pl
        tipos = {a["tipo"] for a in p["apps"]}
        return [e for e, tem in (
            ("ap-ponto", p.get("timeshift")), ("ap-fechar", True), ("ap-pacotes", p["pacotes"]),
            ("ap-flatpak", "flatpak" in tipos), ("ap-snap", "snap" in tipos),
            ("ap-programas", any(a.get("programas") for a in p["apps"])),
            ("ap-restos", p["restos"]), ("ap-registros", p["registros"]), ("ap-conferir", True)) if tem]

    def executar(self):
        etapas = self.etapas()
        livre = shutil.disk_usage(CASA).free
        self.pac = Pacotes()
        if self.pl["pacotes"] and not self.conferir_apt():
            return 1
        precisa_root = self.pl["pacotes"] or self.pl.get("timeshift") or any(r["root"] for r in self.pl["restos"]) \
            or any(a["tipo"] == "snap" or a.get("instalacao") == "system"
                   or any(not x.startswith(CASA + "/") for x in a.get("programas", [])) for a in self.pl["apps"])
        if precisa_root and self.sudo and not self.simular and self.sem_permissao():
            self.diz("@@ERRO Senha não informada ou sem permissão de administrador. Nada foi removido.")
            return 1
        for n, e in enumerate(etapas, 1):
            self.etapa = e
            self.diz(f"@@PROGRESSO {n} {len(etapas)} {e}")
            if getattr(self, e.replace("ap-", "e_"))() is False:
                self.diz("@@ERRO Parei antes de apagar os restos, para não deixar pela metade. Veja os detalhes.")
                break
        for e, t in self.falhas:
            self.diz(f"@@FALHA {e}|{t}")
        self.diz(f"@@LIBERADO {max(0, shutil.disk_usage(CASA).free - livre) // 2**20}")
        return 2 if self.falhas else 0

    def lista_apt(self):
        return sorted(set(self.pl["pacotes"]) | {d["nome"] for d in self.pl["deps"] + self.pl["deps_manuais"]})

    def conferir_apt(self):
        """O sistema pode ter mudado desde a análise: tudo que sairia tem de estar no plano que a pessoa viu."""
        saem, entram, erro = simular_apt(self.lista_apt())
        vistos = set(self.lista_apt()) | {f["nome"] for f in self.pl["forcados"]}
        extra = (saem - vistos) | (entram - set(self.pl["entram"])) | (saem & self.pac.protegidos())
        if erro or extra:
            self.diz("@@ERRO Nada foi removido: " + (erro or "o sistema mudou desde a análise (" +
                                                    ", ".join(sorted(extra)[:5]) + "). Analise de novo."))
            return False
        return True

    # ---- etapas
    def e_ponto(self):
        return self.roda("timeshift", "--create", "--comments", "Antes de desinstalar programas", "--scripted", root=True)

    def e_fechar(self):
        alvo = processos(self.pl["apps"], self.pac)
        self.diz(f"==> Fechando os programas ({len(alvo)} processos abertos)")
        if self.simular:
            return
        # serviços do usuário primeiro, senão eles abrem o programa de novo
        for r in self.pl["restos"]:
            if r["caminho"].startswith(f"{CASA}/.config/systemd/user/") and not RAIZ:
                self.roda("systemctl", "--user", "disable", "--now", os.path.basename(r["caminho"]), tolera=True)
        for sinal, espera in ((signal.SIGTERM, 8), (signal.SIGKILL, 2)):
            for pid, _a in alvo:
                try:
                    os.kill(pid, sinal)
                except OSError:
                    pass
            fim = time.time() + espera
            while alvo and time.time() < fim:
                time.sleep(0.2)
                alvo = processos(self.pl["apps"], self.pac)
            if not alvo:
                break
        if alvo:
            self.falhou("não consegui fechar: " + ", ".join(sorted({a for _p, a in alvo})))
            return False
        if self.pl.get("psd"):          # devolve o perfil da RAM ao disco antes de apagar
            self.roda("systemctl", "--user", "stop", "psd.service")

    def e_pacotes(self):
        self.diz("==> Removendo pacotes: " + " ".join(self.lista_apt()))
        return self.roda(*apt_cmd("-y", self.lista_apt()), root=True)

    def e_flatpak(self):
        for a in self.pl["apps"]:
            if a["tipo"] == "flatpak":
                self.diz(f"==> Removendo o flatpak {a['ref']}")
                onde = "--user" if a["instalacao"] == "user" else "--system"
                if not self.roda("flatpak", "uninstall", onde, "-y", "--noninteractive", a["ref"], root=onde == "--system"):
                    return False
                # só as bases que nenhum outro flatpak usa (quem decide é o próprio flatpak)
                self.roda("flatpak", "uninstall", onde, "--unused", "-y", "--noninteractive", root=onde == "--system",
                          tolera=True)

    def e_snap(self):
        for a in self.pl["apps"]:
            if a["tipo"] == "snap" and not self.roda("snap", "remove", "--purge", a["ref"], root=True):
                return False

    def e_programas(self):
        self.diz("==> Removendo programas instalados à mão")
        for a in self.pl["apps"]:
            for p in a.get("programas", []):
                self.apagar(p)

    def e_restos(self):
        self.diz(f"==> Apagando {len(self.pl['restos'])} pastas e arquivos que sobraram")
        for r in self.pl["restos"]:
            if self.simular and r.get("do_pacote"):
                continue                 # numa remoção de verdade o apt já teria tirado
            self.apagar(r["caminho"])
        if self.simular or RAIZ:
            return
        if any("/systemd/user/" in r["caminho"] for r in self.pl["restos"]):
            self.roda("systemctl", "--user", "daemon-reload", tolera=True)
        if self.pl.get("psd"):
            self.arrumar_psd()

    def arrumar_psd(self):
        arq = f"{CASA}/.config/psd/psd.conf"
        t = ler(arq)
        ficam = [b for b in re.search(r"^BROWSERS=\((.*?)\)", t, re.M).group(1).split() if b not in self.pl["psd"]]
        gravar(arq, re.sub(r"^BROWSERS=\(.*?\)", f"BROWSERS=({' '.join(ficam)})", t, flags=re.M))
        self.roda("systemctl", "--user", *(["start"] if ficam else ["disable"]), "psd.service")

    def e_registros(self):
        self.diz("==> Limpando registros")
        for r in self.pl["registros"]:
            self.diz(f"  {r['texto']}")
            if self.simular:
                continue
            try:
                if r["tipo"] == "dconf":
                    if r["alvo"].count("/") >= 4 and r["alvo"].endswith("/"):
                        self.roda("dconf", "reset", "-f", r["alvo"])
                elif r["tipo"] == "mime":
                    limpar_mime(r["alvo"], r["ids"])
                elif r["tipo"] == "recentes":
                    limpar_recentes(r["nomes"])
            except (OSError, ET.ParseError) as e:
                self.falhou(f"{r['texto']}: {e}")

    def e_conferir(self):
        """Lê o sistema de novo em vez de confiar nos comandos."""
        self.diz("==> Conferindo")
        if self.simular:
            self.diz("  [simulação] nada foi mudado")
            return
        if not RAIZ:
            for pasta in (f"{CASA}/.local/share/applications",):
                self.roda("update-desktop-database", pasta, tolera=True)
        pac = Pacotes()
        ficou = [n for n in self.lista_apt() if n in pac.p]
        ficou += [c for c in [r["caminho"] for r in self.pl["restos"]] +
                  [p for a in self.pl["apps"] for p in a.get("programas", [])]
                  if os.path.lexists(c if c.startswith(CASA + "/") else RAIZ + c)]
        vivos = {a["id"] for a in listar(pac)}
        ficou += [a["nome"] for a in self.pl["apps"] if a["id"] in vivos]
        quebrados = [n for n in pac.p for d in re.split(r",", ", ".join(filter(None, (
            pac.p[n].get("Depends"), pac.p[n].get("Pre-Depends"))))) if d.strip() and not any(
                re.sub(r"\(.*?\)", "", o).strip().split(":")[0] in pac.provedores for o in d.split("|"))]
        antes = {n for n in self.pac.p for d in re.split(r",", ", ".join(filter(None, (
            self.pac.p[n].get("Depends"), self.pac.p[n].get("Pre-Depends"))))) if d.strip() and not any(
                re.sub(r"\(.*?\)", "", o).strip().split(":")[0] in self.pac.provedores for o in d.split("|"))}
        quebrados = sorted(set(quebrados) - antes)
        if quebrados:
            self.falhou("ficaram sem dependência: " + ", ".join(quebrados))
        if ficou:
            self.falhou("ainda existe: " + ", ".join(ficou[:8]))
        if not ficou and not quebrados:
            self.diz("  Nada do plano sobrou, e nenhum outro pacote perdeu dependência.")


def main():
    acao, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if UID == 0 and not RAIZ:
        sys.exit("Rode como seu usuário: a senha é pedida quando precisar.")
    if acao == "listar":
        print(json.dumps(listar(), ensure_ascii=False))
    elif acao == "analisar" and args:
        print(json.dumps(analisar(args), ensure_ascii=False))
    elif acao == "executar" and args:
        with open(args[0]) as f:
            plano = json.load(f)
        sys.exit(Executor(plano, "--simular" in args).executar())
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
