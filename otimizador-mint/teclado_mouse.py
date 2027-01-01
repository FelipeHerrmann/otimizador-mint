"""Control Center: o desenho do teclado e do mouse, com o que está apertado aceso (Saúde > Teclado, mouse e controles).

Só vê o que chega à janela do Control Center: nada de /dev/input, nada com outro programa em foco. As teclas ficam na
memória enquanto a página existe e não são gravadas; só o formato escolhido vai para o arquivo de configuração.
O texto de cada tecla vem do layout em uso (br, us, pt...), e o USB não informa o formato do aparelho: daí a escolha.
"""
import glob
import math
import re

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo  # noqa: E402

import tema  # noqa: E402

FORMATOS = [("auto", "Formato automático"), ("completo", "Completo"), ("tkl", "Sem teclado numérico"),
            ("notebook", "Notebook"), ("notebooknum", "Notebook com numérico")]
FIXOS = {9: "Esc", 22: "←", 23: "Tab", 36: "Enter", 66: "Caps", 50: "Shift", 62: "Shift", 37: "Ctrl", 105: "Ctrl",
         133: "Win", 134: "Win", 64: "Alt", 65: "", 108: "AltGr", 135: "Menu", 107: "PrtSc", 78: "ScrLk", 127: "Pause",
         118: "Ins", 110: "Home", 112: "PgUp", 119: "Del", 115: "End", 117: "PgDn", 111: "↑", 113: "←", 114: "→",
         116: "↓", 77: "Num", 106: "/", 63: "*", 82: "−", 86: "+", 104: "Enter", 79: "7", 80: "8", 81: "9", 83: "4",
         84: "5", 85: "6", 87: "1", 88: "2", 89: "3", 90: "0", 95: "F11", 96: "F12",
         **{67 + i: f"F{i + 1}" for i in range(10)}}
NOMES = {22: "Backspace", 50: "Shift esq.", 62: "Shift dir.", 37: "Ctrl esq.", 105: "Ctrl dir.", 65: "Espaço",
         133: "Windows", 134: "Windows dir.", 66: "Caps Lock", 77: "Num Lock", 111: "Seta cima", 113: "Seta esq.",
         114: "Seta dir.", 116: "Seta baixo", 104: "Enter num.", 106: "/ num.", 63: "* num.", 82: "− num.",
         86: "+ num.", **{c: f"{FIXOS[c]} num." for c in (79, 80, 81, 83, 84, 85, 87, 88, 89, 90)}}
ACENTOS = {"dead_acute": "´", "dead_grave": "`", "dead_tilde": "~", "dead_perispomeni": "~", "dead_circumflex": "^",
           "dead_diaeresis": "¨", "dead_cedilla": "¸", "dead_abovering": "°", "dead_caron": "ˇ"}
BOTOES = {1: "Botão esquerdo", 2: "Rodinha (clique)", 3: "Botão direito", 8: "Lateral de trás", 9: "Lateral da frente"}
ROLAGEM = {Gdk.ScrollDirection.UP: "cima", Gdk.ScrollDirection.DOWN: "baixo",
           Gdk.ScrollDirection.LEFT: "esquerda", Gdk.ScrollDirection.RIGHT: "direita"}
LARGURA_MOUSE = 4.6         # em teclas, com o espaço até o teclado


# ================================================================ o aparelho
def e_notebook():
    try:
        with open("/sys/class/dmi/id/chassis_type") as f:
            return f.read().strip() in ("8", "9", "10", "14", "31", "32")
    except OSError:
        return False


def tela_larga():
    """Notebook de 15 polegadas ou mais costuma ter o teclado numérico. O EDID da tela embutida diz a largura em cm."""
    for c in glob.glob("/sys/class/drm/*eDP*/edid") + glob.glob("/sys/class/drm/*LVDS*/edid"):
        try:
            with open(c, "rb") as f:
                d = f.read(23)
        except OSError:
            continue
        if len(d) > 21 and d[21]:
            return d[21] >= 33
    return False


def embutido(nome):
    return "AT Translated" in nome and e_notebook()


def nome_limpo(nome):
    if embutido(nome):
        return "Teclado do notebook"
    return re.sub(r"(\s+(Keyboard|Mouse|Consumer Control|System Control))+$", "", nome)


# ================================================================ onde fica cada tecla
def forma_do_layout(mapa):
    """abnt2, iso ou ansi, pelo que as teclas que só existem em alguns formatos escrevem."""
    if simbolo(mapa, 97):
        return "abnt2"
    return "ansi" if simbolo(mapa, 51) == "\\" else "iso"


def simbolo(mapa, codigo, shift=False):
    r = mapa.translate_keyboard_state(codigo, Gdk.ModifierType.SHIFT_MASK if shift else Gdk.ModifierType(0), 0)
    if not r[0]:
        return ""
    u = Gdk.keyval_to_unicode(r[1])
    return chr(u) if u > 32 else ACENTOS.get(Gdk.keyval_name(r[1]) or "", "")


def teclas(formato, forma):
    """[(código, x, y, largura, altura)], medidas em teclas. Código 0: tecla que não chega ao sistema (Fn)."""
    t = []

    def fila(codigos, x, y, larg=1.0):
        for c in codigos:
            t.append((c, x, y, larg, 1))
            x += larg
        return x
    note = formato.startswith("notebook")
    num = formato in ("completo", "notebooknum")
    if note:
        fila([9, *range(67, 77), 95, 96, 107, 119], 0, 0)
        y = 1.0
    else:
        fila([9], 0, 0)
        fila(range(67, 71), 2, 0)
        fila(range(71, 75), 6.5, 0)
        fila([75, 76, 95, 96], 11, 0)
        fila([107, 78, 127], 15.25, 0)
        y = 1.25
    x = fila([49, *range(10, 22)], 0, y)
    t.append((22, x, y, 2, 1))
    t.append((23, 0, y + 1, 1.5, 1))
    x = fila(range(24, 36), 1.5, y + 1)
    t.append((66, 0, y + 2, 1.75, 1))
    x2 = fila(range(38, 49), 1.75, y + 2)
    if forma == "ansi":
        t += [(51, x, y + 1, 1.5, 1), (36, x2, y + 2, 2.25, 1), (50, 0, y + 3, 2.25, 1)]
        x = 2.25
    else:
        t += [(51, x2, y + 2, 1, 1), (36, x, y + 1, 1.5, 2), (50, 0, y + 3, 1.25, 1), (94, 1.25, y + 3, 1, 1)]
        x = 2.25
    x = fila(range(52, 62), x, y + 3)
    if forma == "abnt2":
        x = fila([97], x, y + 3)
    t.append((62, x, y + 3, 15 - x, 1))
    if note:
        x = 0
        for c, larg in ((37, 1.25), (0, 1), (133, 1), (64, 1), (65, 5.5), (108, 1), (105, 1.25)):
            t.append((c, x, y + 4, larg, 1))
            x += larg
        t += [(113, 12, y + 4.5, 1, .5), (111, 13, y + 4, 1, .5), (116, 13, y + 4.5, 1, .5), (114, 14, y + 4.5, 1, .5)]
    else:
        x = 0
        for c, larg in ((37, 1.25), (133, 1.25), (64, 1.25), (65, 6.25), (108, 1.25), (134, 1.25), (135, 1.25),
                        (105, 1.25)):
            t.append((c, x, y + 4, larg, 1))
            x += larg
        fila([118, 110, 112], 15.25, y)
        fila([119, 115, 117], 15.25, y + 1)
        fila([111], 16.25, y + 3)
        fila([113, 116, 114], 15.25, y + 4)
    if num:
        n = 15.25 if note else 18.5
        if note:
            fila([110, 112, 117, 115], n, 0)
        fila([77, 106, 63, 82], n, y)
        fila([79, 80, 81], n, y + 1)
        fila([83, 84, 85], n, y + 2)
        fila([87, 88, 89], n, y + 3)
        t += [(90, n, y + 4, 2, 1), (91, n + 2, y + 4, 1, 1), (104, n + 3, y + 3, 1, 2)]
        if forma == "abnt2":
            t += [(86, n + 3, y + 1, 1, 1), (129, n + 3, y + 2, 1, 1)]
        else:
            t.append((86, n + 3, y + 1, 1, 2))
    return t


# ================================================================ o desenho
class Desenho(Gtk.DrawingArea):
    """Teclado à esquerda e mouse (ou touchpad) à direita."""

    def __init__(self):
        super().__init__(can_focus=True)
        self.mapa = Gdk.Keymap.get_for_display(Gdk.Display.get_default())
        self.formato = "completo"
        self.touchpad = False
        self.apertadas, self.vistas = {}, set()          # {código: nome}; códigos que já responderam
        self.botoes, self.botoes_vistos = set(), set()
        self.rolando = None
        self.ativo = False
        self.refazer()
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.SCROLL_MASK)
        self.connect("draw", self._desenhar)

    def refazer(self):
        self.teclas = teclas(self.formato, forma_do_layout(self.mapa))
        self.larg = max(x + w for _c, x, _y, w, _h in self.teclas)
        self.alt = max(y + h for _c, _x, y, _w, h in self.teclas)
        self.rotulos = {c: self._rotulo(c) for c, *_r in self.teclas}
        self.queue_resize()
        self.queue_draw()

    def _rotulo(self, c):
        """(texto principal, texto com Shift)"""
        if c == 0:
            return "Fn", ""
        if c in FIXOS:
            return FIXOS[c], ""
        if c in (91, 129):      # a vírgula e o ponto do numérico trocam de lugar conforme o layout
            r = self.mapa.translate_keyboard_state(c, Gdk.ModifierType.MOD2_MASK, 0)
            u = Gdk.keyval_to_unicode(r[1]) if r[0] else 0
            return (chr(u) if u > 32 else "." if c == 129 else ","), ""
        a, b = simbolo(self.mapa, c), simbolo(self.mapa, c, True)
        return (a.upper(), "") if a.isalpha() else (a, b)

    def nome(self, c, ev=None):
        if c in NOMES:
            return NOMES[c]
        r = self.rotulos.get(c) or self._rotulo(c)
        if r[0]:
            return r[0]
        return (Gdk.keyval_name(ev.keyval) if ev else None) or f"tecla {c}"

    # ---- tamanho: a altura acompanha a largura do cartão
    def _unidade(self, largura):
        return max(14, min(44, (largura - 4) / (self.larg + LARGURA_MOUSE)))

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_get_preferred_width(self):
        return 420, 700

    def do_get_preferred_height_for_width(self, largura):
        h = math.ceil(self._unidade(largura) * self.alt) + 6
        return h, h

    def do_get_preferred_height(self):
        return self.do_get_preferred_height_for_width(700)

    # ---- pintura
    def _desenhar(self, _w, cr):
        a = self.get_allocation()
        u = self._unidade(a.width)
        cor = self.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        self.fg = (cor.red, cor.green, cor.blue)
        self.cor = tema.rgb()
        cr.translate(max(2, (a.width - u * (self.larg + LARGURA_MOUSE)) / 2), 3)
        for c, x, y, w, h in self.teclas:
            self._tecla(cr, u, c, x, y, w, h)
        cr.translate((self.larg + .6) * u, 0)
        (self._touchpad if self.touchpad else self._mouse)(cr, (LARGURA_MOUSE - .6) * u, self.alt * u)
        return False

    def _pintar(self, cr, apertada, vista):
        """Preenche e contorna o caminho atual conforme o estado da peça."""
        if apertada:
            cr.set_source_rgba(*self.cor, 1)
        elif vista:
            cr.set_source_rgba(*self.cor, .2)
        else:
            cr.set_source_rgba(*self.fg, .07)
        cr.fill_preserve()
        cr.set_line_width(1)
        cr.set_source_rgba(*(self.cor if apertada or vista else self.fg), .75 if vista or apertada else .2)
        cr.stroke()

    def _tecla(self, cr, u, c, x, y, w, h):
        f = max(1, u * .05)
        x0, y0, x1, y1 = x * u + f, y * u + f, (x + w) * u - f, (y + h) * u - f
        r = min(u * .14, (y1 - y0) / 3)
        if c == 36 and h == 2:                  # o Enter em L do ABNT2 e do ISO
            xm, ym = x0 + .25 * u, y0 + u - 2 * f
            _caminho(cr, [(x0, y0), (x1, y0), (x1, y1), (xm, y1), (xm, ym), (x0, ym)], r)
        else:
            _caminho(cr, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], r)
        apertada = c in self.apertadas
        self._pintar(cr, apertada, c in self.vistas)
        cr.set_source_rgba(*((1, 1, 1) if apertada else self.fg), 1 if apertada else .35 if c == 0 else .85)
        texto, cima = self.rotulos[c]
        if h < 1:
            self._texto(cr, texto, (x0 + x1) / 2, (y0 + y1) / 2, u * .3, x1 - x0)
        elif cima:
            self._texto(cr, cima, x0 + (x1 - x0) * .32, y0 + (y1 - y0) * .3, u * .29, u)
            self._texto(cr, texto, x0 + (x1 - x0) * .32, y0 + (y1 - y0) * .72, u * .32, u)
        else:
            meio = y0 + u / 2 - f if c == 36 and h == 2 else (y0 + y1) / 2
            self._texto(cr, texto, (x0 + x1) / 2, meio, u * (.36 if len(texto) == 1 else .27), x1 - x0 - 2)

    def _texto(self, cr, texto, cx, cy, tam, cabe):
        """Pango, e não o texto simples do cairo: ele acha as setas e outros alfabetos em outra fonte."""
        if not texto:
            return
        lay = self.create_pango_layout(texto)
        f = lay.get_context().get_font_description().copy()
        f.set_absolute_size(tam * Pango.SCALE)
        lay.set_font_description(f)
        w, h = lay.get_pixel_size()
        if w > cabe:
            f.set_absolute_size(tam * cabe / w * Pango.SCALE)
            lay.set_font_description(f)
            w, h = lay.get_pixel_size()
        cr.move_to(cx - w / 2, cy - h / 2)
        PangoCairo.show_layout(cr, lay)

    def _mouse(self, cr, larg, alt):
        h = min(alt * .94, larg * 1.55)
        w = h / 1.62
        x, y = (larg - w) / 2 + w * .04, (alt - h) / 2
        meio, corte = x + w / 2, y + h * .42

        def corpo():
            cr.new_path()
            r = w / 2
            cr.arc(x + r, y + r, r, math.pi, 2 * math.pi)
            cr.arc(x + r, y + h - r, r, 0, math.pi)
            cr.close_path()
        for bt, lado in ((8, y + h * .55), (9, y + h * .42)):       # os laterais saem do corpo, atrás dele
            _caminho(cr, [(x - w * .07, lado), (x + w * .1, lado), (x + w * .1, lado + h * .11),
                          (x - w * .07, lado + h * .11)], w * .04)
            self._pintar(cr, bt in self.botoes, bt in self.botoes_vistos)
        corpo()
        cr.set_source_rgba(*self._fundo(), 1)
        cr.fill()
        for bt, x0, x1 in ((1, x, meio), (3, meio, x + w)):
            cr.save()
            cr.rectangle(x0, y, x1 - x0, corte - y)
            cr.clip()
            corpo()
            self._pintar(cr, bt in self.botoes, bt in self.botoes_vistos)
            cr.restore()
        cr.save()
        cr.rectangle(x - 1, corte, w + 2, h)
        cr.clip()
        corpo()
        self._pintar(cr, False, False)
        cr.restore()
        cr.set_source_rgba(*self.fg, .25)
        cr.set_line_width(1)
        cr.move_to(x, corte); cr.line_to(x + w, corte)
        cr.move_to(meio, y); cr.line_to(meio, corte)
        cr.stroke()
        rw, rh, ry = w * .17, h * .2, y + h * .12
        _caminho(cr, [(meio - rw / 2, ry), (meio + rw / 2, ry), (meio + rw / 2, ry + rh), (meio - rw / 2, ry + rh)], rw / 2)
        cr.set_source_rgba(*self._fundo(), 1)
        cr.fill_preserve()
        self._pintar(cr, 2 in self.botoes, 2 in self.botoes_vistos)
        if self.rolando:
            self._seta(cr, meio, ry + rh / 2, rh * .8, self.rolando)

    def _touchpad(self, cr, larg, alt):
        w, h = larg * .98, min(alt * .8, larg * .78)
        x, y = (larg - w) / 2, (alt - h) / 2
        _caminho(cr, [(x, y), (x + w, y), (x + w, y + h), (x, y + h)], w * .05)
        self._pintar(cr, 2 in self.botoes, 2 in self.botoes_vistos)
        m, topo = w * .02, y + h * .74
        for bt, x0, x1 in ((1, x + m, x + w / 2 - m / 2), (3, x + w / 2 + m / 2, x + w - m)):
            _caminho(cr, [(x0, topo), (x1, topo), (x1, y + h - m), (x0, y + h - m)], w * .03)
            self._pintar(cr, bt in self.botoes, bt in self.botoes_vistos)
        if self.rolando:
            self._seta(cr, x + w / 2, y + h * .37, h * .3, self.rolando)

    def _fundo(self):
        """Cor opaca parecida com a do cartão, para o que fica na frente cobrir o que fica atrás."""
        return (.16, .16, .18) if sum(self.fg) > 1.5 else (.95, .95, .95)

    def _seta(self, cr, cx, cy, tam, lado):
        cr.save()
        cr.translate(cx, cy)
        cr.rotate({"cima": 0, "direita": math.pi / 2, "baixo": math.pi, "esquerda": -math.pi / 2}[lado])
        t = tam / 2
        cr.move_to(0, -t); cr.line_to(t * .75, t * .5); cr.line_to(-t * .75, t * .5); cr.close_path()
        cr.set_source_rgba(*self.cor, 1)
        cr.fill()
        cr.restore()


def _caminho(cr, pontos, r):
    """Polígono com os cantos arredondados."""
    cr.new_path()
    n = len(pontos)
    for i, (px, py) in enumerate(pontos):
        ax, ay = pontos[i - 1]
        bx, by = pontos[(i + 1) % n]
        da, db = math.hypot(ax - px, ay - py), math.hypot(bx - px, by - py)
        ra, rb = min(r, da / 2), min(r, db / 2)
        sx, sy = px + (ax - px) / da * ra, py + (ay - py) / da * ra
        fx, fy = px + (bx - px) / db * rb, py + (by - py) / db * rb
        cr.line_to(sx, sy)
        cr.curve_to(px, py, px, py, fx, fy)
    cr.close_path()


# ================================================================ o quadro do cartão
class QuadroEntrada(Gtk.Box):
    """O desenho, o que está apertado e os botões. `janela` é de onde vêm as teclas."""

    def __init__(self, janela, aparelhos, formato="auto", gravar=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.janela, self.gravar, self.formato = janela, gravar, formato
        self.ultimas = []
        self.relogio = 0
        teclados = [d["nome"] for d in aparelhos if "teclado" in d["papeis"]]
        self.teclado = ("Teclado do notebook" if "Teclado do notebook" in teclados
                        else teclados[0] if teclados else "Teclado")
        mouses = [d["nome"] for d in aparelhos if "mouse" in d["papeis"] and "touchpad" not in d["papeis"]]
        pads = [d["nome"] for d in aparelhos if "touchpad" in d["papeis"]]
        self.mouse = (mouses or pads or ["Mouse"])[0]
        self.des = Desenho()
        self.des.touchpad = bool(pads and not mouses)

        topo = Gtk.Box(spacing=8)
        self.r_nomes = self._rotulo("linha-sub")
        self.r_nomes.set_ellipsize(3)
        topo.pack_start(self.r_nomes, True, True, 0)
        self.b_testar = Gtk.ToggleButton(label="Testar todas as teclas")
        self.b_testar.set_tooltip_text("Enquanto estiver ligado, Espaço, Enter, Tab e as setas só acendem no desenho, "
                                       "sem mexer na página.")
        self.b_testar.connect("toggled", self._testar)
        limpar = Gtk.Button(label="Limpar")
        limpar.set_tooltip_text("Apaga as marcas do que já respondeu")
        limpar.connect("clicked", lambda *_: self.limpar())
        self.combo = Gtk.ComboBoxText()
        for ident, nome in FORMATOS:
            self.combo.append(ident, nome)
        self.combo.set_active_id(formato if formato in dict(FORMATOS) else "auto")
        self.combo.set_tooltip_text("O teclado não informa o formato dele ao PC. Se o desenho não parecer com o seu, "
                                    "escolha aqui.")
        self.combo.connect("changed", self._trocou_formato)
        for b in (self.combo, limpar, self.b_testar):
            topo.pack_end(b, False, False, 0)
        self.pack_start(topo, False, False, 0)
        self.pack_start(self.des, False, False, 0)
        self.r_agora = self._rotulo("linha-titulo")
        self.r_ultimas = self._rotulo("status")
        self.r_ultimas.set_ellipsize(1)            # corta o começo: o mais novo fica sempre à vista
        self.r_conta = self._rotulo("status")
        linha = Gtk.Box(spacing=12)
        linha.pack_start(self.r_agora, True, True, 0)
        linha.pack_end(self.r_conta, False, False, 0)
        self.pack_start(linha, False, False, 0)
        self.pack_start(self.r_ultimas, False, False, 0)
        ajuda = self._rotulo("status")
        ajuda.set_line_wrap(True)
        ajuda.set_text("Aperte as teclas com esta janela na frente; para o mouse, clique e role em cima do desenho. "
                       "Aceso é o que está apertado, e o contorno colorido é o que já respondeu. A tecla Fn e alguns "
                       "atalhos do sistema não chegam até aqui. Nada do que você digita é gravado.")
        self.pack_start(ajuda, False, False, 0)

        self.des.connect("button-press-event", self._clicou)
        self.des.connect("button-release-event", self._soltou_botao)
        self.des.connect("scroll-event", self._rolou)
        self.des.connect("focus-out-event", lambda *_: (GLib.idle_add(self._conferir_foco), False)[1])
        ligados = [(janela, janela.connect("key-press-event", self._apertou)),
                   (janela, janela.connect("key-release-event", self._soltou)),
                   (janela, janela.connect("focus-out-event", self._perdeu_foco)),
                   (self.des.mapa, self.des.mapa.connect("keys-changed", lambda *_: self.des.refazer()))]
        self.connect("unmap", lambda *_: (self.b_testar.set_active(False), self._perdeu_foco()))
        self.connect("destroy", lambda *_: self._desligar(ligados))
        self._aplicar_formato()
        self._atualizar()

    @staticmethod
    def _rotulo(classe):
        r = Gtk.Label(xalign=0)
        r.get_style_context().add_class(classe)
        return r

    def _desligar(self, ligados):
        while ligados:
            obj, ident = ligados.pop()
            obj.disconnect(ident)
        if self.relogio:
            GLib.source_remove(self.relogio)
            self.relogio = 0

    # ---- formato
    def _aplicar_formato(self):
        f = self.formato
        if f == "auto" or f not in dict(FORMATOS):
            f = ("notebooknum" if tela_larga() else "notebook") if self.teclado == "Teclado do notebook" else "completo"
        if f != self.des.formato:
            self.des.formato = f
            self.des.refazer()

    def _trocou_formato(self, combo):
        self.formato = combo.get_active_id()
        self._aplicar_formato()
        self._atualizar()
        if self.gravar:
            self.gravar(self.formato)

    # ---- teclado
    def _testar(self, b):
        self.des.ativo = b.get_active()
        b.set_label("Parar o teste" if b.get_active() else "Testar todas as teclas")
        if b.get_active():
            self.des.grab_focus()
        self._atualizar()

    def _conferir_foco(self):
        """Clicar em outra parte da página encerra o teste; trocar de janela (Alt+Tab, tecla Windows), não."""
        if self.janela.get_focus() is not self.des:
            self.b_testar.set_active(False)
        return False

    def _digitando_em_campo(self):
        """Num campo de texto (a busca, uma senha) o desenho não olha."""
        return isinstance(self.janela.get_focus(), (Gtk.Editable, Gtk.TextView))

    def _aparelho(self, ev):
        d = ev.get_source_device()
        return d if d and "XTEST" not in d.get_name() and not d.get_name().startswith("Virtual core") else None

    def _apertou(self, _w, ev):
        if not self.get_mapped() or self._digitando_em_campo():
            return False
        c = ev.hardware_keycode
        d = self._aparelho(ev)
        if d and nome_limpo(d.get_name()) != self.teclado:
            self.teclado = nome_limpo(d.get_name())
            self._aplicar_formato()
        if c not in self.des.apertadas:            # segurar a tecla repete o evento: conta uma vez só
            nome = self.des.nome(c, ev)
            self.des.apertadas[c] = nome
            self.des.vistas.add(c)
            self._anotar(nome)
        return self.des.ativo

    def _soltou(self, _w, ev):
        if self.des.apertadas.pop(ev.hardware_keycode, None) is None:
            return False
        self._atualizar()
        return self.des.ativo

    def _perdeu_foco(self, *_):
        """Com outra janela na frente, o "soltou" não chega: sem isto a tecla ficaria acesa."""
        self.des.apertadas.clear()
        self.des.botoes.clear()
        self._atualizar()
        return False

    # ---- mouse
    def _ver_mouse(self, ev):
        d = self._aparelho(ev)
        if d:
            self.mouse = nome_limpo(d.get_name())
            self.des.touchpad = d.get_source() == Gdk.InputSource.TOUCHPAD

    def _clicou(self, _w, ev):
        if ev.type != Gdk.EventType.BUTTON_PRESS:
            return True
        self.des.grab_focus()           # sai do campo de busca, se era lá que se digitava
        self._ver_mouse(ev)
        self.des.botoes.add(ev.button)
        self.des.botoes_vistos.add(ev.button)
        self._anotar(BOTOES.get(ev.button, f"Botão {ev.button}"))
        return True

    def _soltou_botao(self, _w, ev):
        self.des.botoes.discard(ev.button)
        self._atualizar()
        return True

    def _rolou(self, _w, ev):
        lado = ROLAGEM.get(ev.direction)
        if not lado:
            return self.des.ativo
        self._ver_mouse(ev)
        nome = f"Rolar para {lado}" if lado in ("cima", "baixo") else f"Rolar para a {lado}"
        self.des.rolando = lado
        if not self.ultimas or self.ultimas[-1] != nome:       # uma girada são muitos passos: anota uma vez
            self._anotar(nome)
        else:
            self._atualizar()
        if self.relogio:
            GLib.source_remove(self.relogio)
        self.relogio = GLib.timeout_add(350, self._parou_de_rolar)
        return self.des.ativo                                  # fora do teste a página continua rolando

    def _parou_de_rolar(self):
        self.relogio = 0
        self.des.rolando = None
        self.des.queue_draw()
        return False

    # ---- textos
    def _anotar(self, nome):
        self.ultimas = (self.ultimas + [nome])[-30:]
        self._atualizar()

    def limpar(self):
        self.ultimas = []
        self.des.vistas.clear()
        self.des.botoes_vistos.clear()
        self._atualizar()

    def _atualizar(self):
        self.r_nomes.set_text(f"{self.teclado}  ·  {self.mouse}" if self.teclado != self.mouse else self.teclado)
        ap = list(self.des.apertadas.values()) + [BOTOES.get(b, f"Botão {b}") for b in sorted(self.des.botoes)]
        self.r_agora.set_text(" + ".join(ap) if ap else "Nada apertado")
        todas = {c for c, *_r in self.des.teclas if c}
        self.r_conta.set_text(f"{len(todas & self.des.vistas)} de {len(todas)} teclas já responderam")
        self.r_ultimas.set_text("Últimas: " + ("  ".join(self.ultimas) or "nenhuma"))
        self.des.queue_draw()
