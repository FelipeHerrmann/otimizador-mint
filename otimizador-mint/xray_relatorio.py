"""Control Center: a página de relatórios do XRay (o resumo de cada sessão de jogo, com as melhorias)."""
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import sessao  # noqa: E402
import tema  # noqa: E402

DESTAQUE, SEGUNDA = tema.rgb(), (0.78, 0.80, 0.84)
CORES_NIVEL = {"forte": (0.973, 0.318, 0.286), "media": (0.824, 0.6, 0.133), "dica": SEGUNDA,
               "bom": (0.247, 0.725, 0.314)}
NOMES_NIVEL = {"forte": "Importante", "media": "Vale a pena", "dica": "Dica", "bom": "Tudo certo"}
LINHAS = [("fps", "FPS", 1, ""), ("cpu", "Uso do processador", 1, " %"), ("cpu_t", "Temperatura do processador", 1, " °C"),
          ("cpu_clk", "Clock do processador", 1000, " GHz"), ("gpu", "Uso da placa de vídeo", 1, " %"),
          ("gpu_t", "Temperatura da placa de vídeo", 1, " °C"), ("gpu_w", "Energia da placa de vídeo", 1, " W"),
          ("gpu_clk", "Clock da placa de vídeo", 1, " MHz"), ("vram", "Memória de vídeo", 2**30, " GB"),
          ("ram", "Memória RAM", 2**30, " GB"), ("swap", "Memória comprimida", 2**30, " GB"),
          ("rx", "Baixando", 2**20, " MB/s"), ("lido", "Disco lendo", 2**20, " MB/s")]


def tempo(seg):
    h, m = int(seg // 3600), int(seg % 3600 // 60)
    return f"{h} h {m:02d} min" if h else f"{m} min" if m else f"{seg:.0f} s"


def quando(t):
    d = time.localtime(t)
    dia = time.strftime("%Y%j", d)
    if dia == time.strftime("%Y%j"):
        return time.strftime("hoje, %H:%M", d)
    if dia == time.strftime("%Y%j", time.localtime(time.time() - 86400)):
        return time.strftime("ontem, %H:%M", d)
    return time.strftime("%d/%m/%Y, %H:%M", d)


def _num(x, div, un):
    casas = 2 if un == " GHz" else 1 if div > 1000 else 0
    return f"{x / div:.{casas}f}".replace(".", ",") + un


def rot(texto, classe, xalign=0, quebra=False):
    if classe == "titulo":
        texto = texto.replace(" ", "\u00a0")   # com letter-spacing, o GTK reservava duas linhas para títulos com espaço
    r = Gtk.Label(label=texto, xalign=xalign)
    r.get_style_context().add_class(classe)
    if quebra:
        r.set_line_wrap(True)
    return r


class GraficoSessao(Gtk.DrawingArea):
    """A sessão inteira. series: [(nome, cor, valores)] com o mesmo eixo de tempo (s)."""

    def __init__(self, tempos, series, unidade, piso=0, teto=None):
        super().__init__()
        self.t, self.series, self.un, self.piso, self.teto = tempos, series, unidade, piso, teto
        self.set_size_request(-1, 150)
        self.connect("draw", self._desenhar)

    def _desenhar(self, _w, cr):
        a = self.get_allocation()
        x0, y0, w, h = 42, 8, a.width - 50, a.height - 28
        total = max(self.t[-1], 1)
        maior = max((v for _n, _c, vs in self.series for v in vs if v is not None), default=1)
        topo = self.teto or max(10, (int(maior / 20) + 1) * 20)
        cr.select_font_face("Sans")
        cr.set_font_size(10)
        cr.set_line_width(1)
        for i in range(5):
            y = y0 + h - h * i / 4
            cr.set_source_rgba(1, 1, 1, 0.06)
            cr.move_to(x0, y)
            cr.line_to(x0 + w, y)
            cr.stroke()
            cr.set_source_rgba(0.6, 0.62, 0.68, 0.9)
            cr.move_to(2, y + 4)
            cr.show_text(f"{topo * i / 4:.0f}{self.un}")
        for i in range(5):
            seg = int(total * i / 4)
            txt = "início" if not i else f"{seg // 60}:{seg % 60:02d}" if total < 1200 else tempo(seg)
            ext = cr.text_extents(txt)
            cr.move_to(min(x0 + w * i / 4 - (ext.width / 2 if i else 0), x0 + w - ext.width), a.height - 5)
            cr.show_text(txt)
        # uma sessão de horas tem mais pontos que a tela tem de largura: cada coluna mostra a média do seu trecho
        colunas = max(1, min(int(w), len(self.t)))
        for _nome, cor, vs in self.series:
            soma, conta = [0.0] * colunas, [0] * colunas
            for t, v in zip(self.t, vs):
                if v is not None:
                    k = min(colunas - 1, int(t / total * (colunas - 1)))
                    soma[k] += v
                    conta[k] += 1
            cr.set_source_rgb(*cor)
            cr.set_line_width(1.8)
            ant = None
            vazio = max(3, colunas * 20 // total)           # 20 s sem leitura (XRay fechado) corta a linha
            for k in range(colunas):
                if not conta[k]:
                    continue
                x, y = x0 + w * k / max(colunas - 1, 1), y0 + h - h * min(soma[k] / conta[k], topo) / topo
                if ant is None or k - ant > vazio:
                    cr.move_to(x, y)
                else:
                    cr.line_to(x, y)
                ant = k
            cr.stroke()


class Relatorio(Gtk.Box):
    """Lista das sessões à esquerda, a escolhida à direita. acao(tipo, valor, botao) faz o que a melhoria oferece."""

    def __init__(self, acao):
        super().__init__(spacing=16)
        self.acao, self.atual = acao, None
        lado = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        lado.get_style_context().add_class("cartao")
        lado.set_size_request(300, -1)
        lado.pack_start(rot("SESSÕES", "titulo"), False, False, 0)
        self.lista = Gtk.ListBox()
        self.lista.connect("row-selected", lambda _l, r: r and r.arq != self.atual and self._abrir(r.arq))
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        rol.add(self.lista)
        lado.pack_start(rol, True, True, 0)
        self.pack_start(lado, False, False, 0)
        self.rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.pack_start(self.rol, True, True, 0)

    def carregar(self, arq=None):
        """Relê a lista e mostra `arq` (ou a mais nova)."""
        def ler():
            sessoes = sessao.listar()
            GLib.idle_add(self._listar, sessoes, arq)
        threading.Thread(target=ler, daemon=True).start()

    def _listar(self, sessoes, arq):
        for w in self.lista.get_children():
            self.lista.remove(w)
        self.atual = None
        if not sessoes:
            self._conteudo(self._vazio())
            return False
        escolhida = None
        for s in sessoes:
            row = Gtk.ListBoxRow()
            row.arq = s["arq"]
            c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin=8)
            nome = rot(s["jogo"], "medio-lista")
            nome.set_ellipsize(3)
            c.pack_start(nome, False, False, 0)
            c.pack_start(rot(f"{quando(s['inicio'])} · {tempo(s['segundos'])}"
                             + (f" · {s['fps']:.0f} FPS" if s["fps"] else ""), "sub"), False, False, 0)
            row.add(c)
            self.lista.add(row)
            if escolhida is None or s["arq"] == arq:
                escolhida = row
        self.lista.show_all()
        self.lista.select_row(escolhida)
        return False

    def _vazio(self):
        c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        c.pack_start(rot("Nenhuma sessão gravada ainda", "medio", 0.5), False, False, 0)
        c.pack_start(rot("Deixe o XRay aberto e jogue por pelo menos um minuto. Quando o jogo fechar, o resumo aparece "
                         "aqui sozinho.", "sub", 0.5), False, False, 0)
        return c

    def _conteudo(self, w):
        velho = self.rol.get_child()
        if velho:
            self.rol.remove(velho)
        self.rol.add(w)
        self.rol.show_all()

    def _abrir(self, arq):
        self.atual = arq

        def ler():
            r, s = sessao.analisar(arq), sessao.carregar(arq)
            GLib.idle_add(lambda: (self.atual == arq and r and self._conteudo(self._montar(r, s)), False)[1])
        threading.Thread(target=ler, daemon=True).start()

    # ------------------------------------------------------------ o relatório
    def _cartao(self, titulo=None):
        c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        c.get_style_context().add_class("cartao")
        if titulo:
            c.pack_start(rot(titulo, "titulo"), False, False, 0)
        return c

    def _montar(self, r, s):
        cx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        topo = Gtk.Box(spacing=12)
        topo.pack_start(rot(r["jogo"], "cabecalho"), False, False, 0)
        topo.pack_start(rot(f"{quando(r['inicio'])} · {tempo(r['segundos'])} de jogo", "sub"), False, False, 0)
        cx.pack_start(topo, False, False, 0)
        cx.pack_start(self._resumo(r), False, False, 0)
        meio = Gtk.Box(spacing=14)
        meio.pack_start(self._melhorias(r), True, True, 0)
        lado = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        lado.set_size_request(430, -1)
        if r["limite"]:
            lado.pack_start(self._limite(r["limite"]), False, False, 0)
        if r["programas"]:
            lado.pack_start(self._programas(r["programas"]), False, False, 0)
        meio.pack_start(lado, False, False, 0)
        cx.pack_start(meio, False, False, 0)
        col, t = s["col"], s["col"]["t"]
        graficos = Gtk.Box(spacing=14, homogeneous=True)
        if any(v is not None for v in col["fps"]):
            graficos.pack_start(self._grafico("FPS", t, [("FPS", DESTAQUE, col["fps"])], ""), True, True, 0)
        graficos.pack_start(self._grafico("TEMPERATURA", t, [("Processador", DESTAQUE, col["cpu_t"]),
                                                             ("Placa de vídeo", SEGUNDA, col["gpu_t"])], "°", 100), True, True, 0)
        graficos.pack_start(self._grafico("USO", t, [("Processador", DESTAQUE, col["cpu"]),
                                                     ("Placa de vídeo", SEGUNDA, col["gpu"])], "%", 100), True, True, 0)
        cx.pack_start(graficos, False, False, 0)
        cx.pack_start(self._tabela(r), False, False, 0)
        return cx

    def _resumo(self, r):
        t, ant = r["tabela"], r["antes"]
        grade = Gtk.Box(spacing=14, homogeneous=True)

        def bloco(titulo, valor, sub):
            c = self._cartao(titulo)
            c.pack_start(rot(valor, "grande-2"), False, False, 0)
            c.pack_start(rot(sub, "sub", quebra=True), False, False, 0)
            grade.pack_start(c, True, True, 0)

        def dif(agora, antes, un):
            d = round(agora) - round(antes)
            return "igual à anterior" if d == 0 else f"{'+' if d > 0 else '−'}{abs(d)}{un} que na anterior"
        f = r["fps"]
        if f:
            antes = ant and ant["fps"]
            bloco("FPS MÉDIO", f"{f['media']:.0f}", dif(f["media"], antes["media"], " FPS") if antes else "quadros por segundo")
            bloco("PIORES MOMENTOS (1 %)", f"{f['low1']:.0f} FPS", f"{f['travadas']} travadinhas" if f["travadas"] != 1
                  else "1 travadinha")
        for chave, nome in (("cpu_t", "PROCESSADOR"), ("gpu_t", "PLACA DE VÍDEO")):
            if chave in t:
                antes = ant and ant["tabela"].get(chave)
                bloco(nome, f"{t[chave]['media']:.0f} °C", f"máxima {t[chave]['max']:.0f} °C"
                      + (f" · {dif(t[chave]['media'], antes['media'], '°')}" if antes else ""))
        if "ram" in t:
            bloco("MEMÓRIA RAM", _num(t["ram"]["max"], 2**30, " GB"), "pico, com tudo que estava aberto")
        if r["wh_gpu"]:
            bloco("ENERGIA DA PLACA", f"{r['wh_gpu']:.0f} Wh" if r["wh_gpu"] >= 1 else "menos de 1 Wh",
                  f"média de {t['gpu_w']['media']:.0f} W")
        return grade

    def _melhorias(self, r):
        c = self._cartao("O QUE DÁ PARA MELHORAR")
        for m in r["melhorias"]:
            l = Gtk.Box(spacing=12)
            faixa = Gtk.DrawingArea()
            faixa.set_size_request(4, -1)
            faixa.connect("draw", lambda w, cr, cor=CORES_NIVEL[m["nivel"]]: (cr.set_source_rgb(*cor), cr.paint(), False)[-1])
            l.pack_start(faixa, False, False, 0)
            tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            tt = Gtk.Box(spacing=8)
            tt.pack_start(rot(m["titulo"], "medio-lista"), False, False, 0)
            tt.pack_start(rot(NOMES_NIVEL[m["nivel"]], "sub"), False, False, 0)
            tx.pack_start(tt, False, False, 0)
            corpo = rot(m["texto"], "sub", quebra=True)
            corpo.set_max_width_chars(80)
            tx.pack_start(corpo, False, False, 0)
            l.pack_start(tx, True, True, 0)
            if m["acao"]:
                tipo, valor, nome = m["acao"]
                b = Gtk.Button(label=nome, valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda b, t=tipo, v=valor: self.acao(t, v, b))
                l.pack_end(b, False, False, 0)
            c.pack_start(l, False, False, 5)
        return c

    def _limite(self, lim):
        c = self._cartao("O QUE SEGUROU O FPS")
        partes = [("Placa de vídeo no máximo", lim["placa"], DESTAQUE), ("Processador no máximo", lim["processador"], SEGUNDA),
                  ("Nenhum dos dois", lim["folga"], (0.30, 0.31, 0.34))]
        barra = Gtk.DrawingArea()
        barra.set_size_request(-1, 14)

        def desenhar(w, cr):
            a, x = w.get_allocation(), 0
            for _n, v, cor in partes:
                larg = a.width * v / 100
                cr.set_source_rgb(*cor)
                cr.rectangle(x, 0, max(0, larg - (2 if larg > 4 else 0)), a.height)
                cr.fill()
                x += larg
        barra.connect("draw", desenhar)
        c.pack_start(barra, False, False, 4)
        for nome, v, cor in partes:
            l = Gtk.Box(spacing=8)
            p = Gtk.DrawingArea(valign=Gtk.Align.CENTER)
            p.set_size_request(10, 10)
            p.connect("draw", lambda _w, cr, cor=cor: (cr.set_source_rgb(*cor), cr.arc(5, 5, 5, 0, 6.3), cr.fill(), False)[-1])
            l.pack_start(p, False, False, 0)
            l.pack_start(rot(nome, "sub"), False, False, 0)
            l.pack_end(rot(f"{v:.0f} % do tempo", "sub"), False, False, 0)
            c.pack_start(l, False, False, 0)
        return c

    def _programas(self, progs):
        c = self._cartao("ABERTO JUNTO COM O JOGO")
        for nome, cpu, mem in progs[:6]:
            l = Gtk.Box(spacing=8)
            n = rot(nome, "sub")
            n.set_ellipsize(3)
            l.pack_start(n, True, True, 0)
            l.pack_end(rot(("menos de 1" if cpu < 1 else f"{cpu:.0f}") + f" % do processador · {_num(mem, 2**30, ' GB')}", "sub"), False, False, 0)
            c.pack_start(l, False, False, 0)
        return c

    def _grafico(self, titulo, tempos, series, un, teto=None):
        c = self._cartao()
        topo = Gtk.Box(spacing=12)
        topo.pack_start(rot(titulo, "titulo"), False, False, 0)
        if len(series) > 1:
            for nome, cor, _v in series:
                p = Gtk.DrawingArea(valign=Gtk.Align.CENTER)
                p.set_size_request(10, 10)
                p.connect("draw", lambda _w, cr, cor=cor: (cr.set_source_rgb(*cor), cr.arc(5, 5, 5, 0, 6.3), cr.fill(), False)[-1])
                topo.pack_start(p, False, False, 0)
                topo.pack_start(rot(nome, "sub"), False, False, 0)
        c.pack_start(topo, False, False, 0)
        c.pack_start(GraficoSessao(tempos, series, un, teto=teto), True, True, 0)
        return c

    def _tabela(self, r):
        c = self._cartao("TODOS OS NÚMEROS")
        g = Gtk.Grid(column_spacing=40, row_spacing=6)
        for j, t in enumerate(("", "Mínimo", "Média", "Máximo")):
            g.attach(rot(t, "sub", 1 if j else 0), j, 0, 1, 1)
        i = 1
        for chave, nome, div, un in LINHAS:
            v = r["tabela"].get(chave)
            if not v:
                continue
            g.attach(rot(nome, "sub"), 0, i, 1, 1)
            for j, k in enumerate(("min", "media", "max"), 1):
                g.attach(rot(_num(v[k], div, un), "numero", 1), j, i, 1, 1)
            i += 1
        c.pack_start(g, False, False, 0)
        f = r["fps"]
        if f:
            c.pack_start(rot(f"{f['quadros']} medições de quadro"
                             + (f" · 0,1 % piores: {f['low01']:.0f} FPS" if f["low01"] else "")
                             + ". O MangoHud mede 10 vezes por segundo.", "sub"), False, False, 0)
        return c
