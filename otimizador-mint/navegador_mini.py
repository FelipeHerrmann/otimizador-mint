"""Control Center: a telinha do navegador dentro do XRay.

Usa o navegador que a pessoa já tem (com os logins dela). A janela de verdade é encaixada no espaço reservado do XRay e
fica por cima dele, sem aparecer na barra de tarefas; ao fechar a telinha ela volta ao tamanho e lugar de antes.
Navegadores que só trabalham com uma janela (o Harpy) emprestam a que já estiver aberta; os outros abrem uma nova.
"""
import os
import re
import shlex
import subprocess
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, Gio, GLib, Gtk  # noqa: E402

try:
    gi.require_version("Wnck", "3.0")
    from gi.repository import Wnck
except (ValueError, ImportError):
    Wnck = None

# quem abre uma janela separada com --new-window
NOVA_JANELA = re.compile(r"chrom|brave|edge|vivaldi|opera|thorium|firefox|librewolf|waterfox|zen|floorp|mullvad", re.I)


def navegadores():
    """[{id, nome, icone, cmd, classes, nova}] dos navegadores instalados; o padrão do sistema vem primeiro."""
    padrao = Gio.AppInfo.get_default_for_type("x-scheme-handler/https", False)
    pid = padrao.get_id() if padrao else ""
    if pid == "xfce4-web-browser.desktop":         # no XFCE o padrão é um atalho para o escolhido em Aplicativos preferidos
        try:
            with open(os.path.join(GLib.get_user_config_dir(), "xfce4", "helpers.rc")) as f:
                m = re.search(r"^WebBrowser=(.+)$", f.read(), re.M)
            pid = (m.group(1).strip() + ".desktop") if m else ""
        except OSError:
            pid = ""
    lista, vistos = [], set()
    for a in Gio.AppInfo.get_all():
        i = a.get_id() or ""
        if i == "xfce4-web-browser.desktop" or "WebBrowser" not in (a.get_categories() or "") or i in vistos:
            continue
        vistos.add(i)
        try:
            cmd = [p for p in shlex.split(a.get_commandline() or "") if not re.fullmatch(r"%[a-zA-Z]|@@u?", p)]
        except ValueError:
            continue
        if not cmd:
            continue
        exe = os.path.basename(cmd[0])
        classes = {x.lower() for x in (a.get_startup_wm_class(), exe, i[:-8], exe.split("-stable")[0]) if x}
        icone = a.get_icon()
        lista.append({"id": i, "nome": a.get_name(), "icone": icone.to_string() if icone else "web-browser-symbolic",
                      "cmd": cmd, "classes": classes, "nova": bool(NOVA_JANELA.search(" ".join(classes)))})
    lista.sort(key=lambda n: n["id"] != pid)
    return lista


class Telinha:
    """Encaixa a janela do navegador sobre o widget `area` da janela `dono`."""

    def __init__(self, dono, area, ao_mudar):
        self.dono, self.area, self.ao_mudar = dono, area, ao_mudar
        self.win = self.nav = self.antes = None
        self.emprestada = self.escondida = self.esperando = False
        self._pos = None
        self.tela = Wnck.Screen.get_default() if Wnck and isinstance(Gdk.Display.get_default(), GdkX11.X11Display) else None
        if self.tela:
            self.tela.force_update()
            self.tela.connect("window-closed", self._fechou)
        area.connect("size-allocate", lambda *_: self._agendar())
        dono.connect("configure-event", lambda *_: (self._agendar(), False)[1])

    # ------------------------------------------------------------ abrir e fechar
    def disponivel(self):
        return self.tela is not None

    def _janelas(self, nav):
        r = []
        for w in self.tela.get_windows_stacked():
            if w.get_window_type() != Wnck.WindowType.NORMAL:
                continue
            nomes = {(w.get_class_group_name() or "").lower(), (w.get_class_instance_name() or "").lower()}
            if nomes & nav["classes"]:
                r.append(w)
        return r

    def abrir(self, nav):
        if self.win or self.esperando:
            return
        self.nav = nav
        self.foco = self.tela.get_active_window()
        abertas = self._janelas(nav)
        if abertas and not nav["nova"]:
            self._encaixar(abertas[-1], True)
            return
        antes = {w.get_xid() for w in abertas}
        try:
            subprocess.Popen(nav["cmd"] + (["--new-window"] if nav["nova"] else []), start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            self.ao_mudar(f"Não deu para abrir o {nav['nome']}: {e.strerror}")
            return
        self.esperando, limite = True, time.time() + 25
        self.ao_mudar(f"Abrindo o {nav['nome']}…")

        def procurar():
            if not self.esperando:
                return False
            novas = [w for w in self._janelas(nav) if w.get_xid() not in antes]
            if novas:
                self.esperando = False
                self._encaixar(novas[-1], False)
                return False
            if time.time() > limite:
                self.esperando = False
                abertas = self._janelas(nav)
                if abertas:
                    self._encaixar(abertas[-1], True)
                else:
                    self.ao_mudar(f"O {nav['nome']} não abriu nenhuma janela.")
                return False
            return True
        GLib.timeout_add(200, procurar)

    def _encaixar(self, w, emprestada):
        self.win, self.emprestada, self.escondida = w, emprestada, False
        self.antes = {"geo": w.get_geometry(), "max": w.is_maximized(), "acima": w.is_above(),
                      "min": w.is_minimized(), "area": w.get_workspace()}
        agora = Gtk.get_current_event_time() or GdkX11.x11_get_server_time(self.dono.get_window())
        if w.is_minimized():
            w.unminimize(agora)
        if w.is_fullscreen():
            w.set_fullscreen(False)
        if w.is_maximized():
            w.unmaximize()
        w.set_skip_tasklist(True)
        w.set_skip_pager(True)
        self._transiente(True)
        w.make_above()
        self._pos = None
        self._posicionar()
        self.ao_mudar("")
        # alguns navegadores acertam o próprio tamanho logo depois de abrir: confere de novo
        for ms in (300, 900, 2000):
            GLib.timeout_add(ms, lambda: (setattr(self, "_pos", None), self._posicionar(), False)[-1])
        GLib.timeout_add(400, self._devolver_foco)

    def _devolver_foco(self):
        """Quem estava jogando continua com o teclado no jogo."""
        f = self.foco
        if f and f in self.tela.get_windows() and f != self.win and f.get_xid() != self._xid_dono() \
                and f.get_window_type() == Wnck.WindowType.NORMAL and not f.is_minimized():
            f.activate(GdkX11.x11_get_server_time(self.dono.get_window()))
        return False

    def _xid_dono(self):
        g = self.dono.get_window()
        return g.get_xid() if g else 0

    def _transiente(self, ligar):
        """Filha do XRay: o gerenciador de janelas a mantém por cima dele mesmo em tela cheia."""
        xid = self.win.get_xid()
        if not ligar:
            subprocess.run(["xprop", "-id", str(xid), "-remove", "WM_TRANSIENT_FOR"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            return
        Gdk.error_trap_push()
        try:
            g = GdkX11.X11Window.foreign_new_for_display(Gdk.Display.get_default(), xid)
            if g:
                g.set_transient_for(self.dono.get_window())
        finally:
            Gdk.flush()
            Gdk.error_trap_pop_ignored()

    def esconder(self, esconder=True):
        if not self.win or esconder == self.escondida:
            return
        self.escondida = esconder
        if esconder:
            self.win.minimize()
        else:
            self.foco = self.tela.get_active_window()
            self.win.unminimize(GdkX11.x11_get_server_time(self.dono.get_window()))
            self._pos = None
            GLib.idle_add(self._posicionar)
            GLib.timeout_add(300, self._devolver_foco)

    def soltar(self):
        """Tira da telinha e devolve a janela como era; o navegador continua aberto."""
        self.esperando = False
        w, a = self.win, self.antes
        if not w:
            return
        self._transiente(False)
        self.win = None
        if not a["acima"]:
            w.unmake_above()
        w.set_skip_tasklist(False)
        w.set_skip_pager(False)
        self._mover(w, *a["geo"])
        if a["max"]:
            w.maximize()
        if a["min"]:
            w.minimize()
        elif self.escondida:
            w.unminimize(GdkX11.x11_get_server_time(self.dono.get_window()) if self.dono.get_window() else 0)
        self.escondida = False
        Gdk.flush()
        self.ao_mudar("")

    def fechar(self):
        """Fecha a janela que a telinha abriu; a emprestada só volta para o lugar dela."""
        if self.win and not self.emprestada:
            # volta ao tamanho normal antes de fechar: o navegador guarda o último tamanho para a próxima vez
            w = self.win
            self.soltar()
            GLib.timeout_add(300, lambda: (w in self.tela.get_windows() and w.close(
                GdkX11.x11_get_server_time(self.dono.get_window()) if self.dono.get_window() else 0), False)[1])
        else:
            self.soltar()
            self.ao_mudar("")

    def _fechou(self, _tela, w):
        if self.win and w.get_xid() == self.win.get_xid():
            self.win, self.escondida = None, False
            self.ao_mudar("")

    # ------------------------------------------------------------ posição
    def _agendar(self):
        if self.win and not self.escondida and not getattr(self, "_ag", 0):
            self._ag = GLib.timeout_add(60, self._posicionar_agendado)

    def _posicionar_agendado(self):
        self._ag = 0
        return self._posicionar()

    def _posicionar(self):
        g = self.dono.get_window()
        if not self.win or self.escondida or not g or not self.area.get_mapped():
            return False
        x, y = self.area.translate_coordinates(self.dono, 0, 0)
        ox, oy = g.get_origin()[1:]
        a, esc = self.area.get_allocation(), self.dono.get_scale_factor()
        alvo = ((ox + x) * esc, (oy + y) * esc, a.width * esc, a.height * esc)
        if alvo != self._pos:
            self._pos = alvo
            self._mover(self.win, *alvo)
        return False

    @staticmethod
    def _mover(w, x, y, larg, alt):
        m = Wnck.WindowMoveResizeMask
        w.set_geometry(Wnck.WindowGravity.CURRENT, m.X | m.Y | m.WIDTH | m.HEIGHT, x, y, larg, alt)
