"""Control Center: os atalhos rápidos do Início, que a pessoa escolhe e ordena.

A janela principal herda AtalhosMixin; `g` é o módulo dela, preenchido por ela. Qualquer página do menu pode ser um
atalho, e há mais alguns que fazem algo direto (ACOES). A escolha fica em `atalhos` no otimizador-mint.json, e `uso`
conta o que é aberto, para o botão "Os que eu mais uso".
"""
import os
import subprocess
import sys
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk   # noqa: E402

import controle as ct   # noqa: E402

g = None        # o módulo da janela principal
MAXIMO = 12
PADRAO = ["xray", "modojogo", "jogatina", "limpezarapida", "saude", "processos", "ventoinhas", "atualizacoes"]
# (chave, nome, ícone, o que faz)
ACOES = [
    ("xray", "XRay", "applications-games-symbolic", "A tela do modo de jogo, no segundo monitor"),
    ("modojogo", "Modo jogo", "power-profile-performance-symbolic", "Liga e desliga: processador, ventoinhas e placa no máximo"),
    ("jogatina", "Última jogatina", "x-office-document-symbolic", "O resumo da sessão, com o que dá para melhorar"),
    ("limpezarapida", "Limpeza rápida", "edit-clear-all-symbolic", "Pacotes, cache velho, logs e temporários"),
    ("limpezaprofunda", "Limpeza profunda", "user-trash-symbolic", "Mede todo o lixo e mostra o que sai"),
    ("reiniciar", "Reiniciar o PC", "system-reboot-symbolic", "Pergunta antes de reiniciar"),
]


def catalogo():
    """{chave: (nome, ícone, descrição)}: as ações e todas as páginas do menu, menos o próprio Início."""
    c = {k: (n, i, d) for k, n, i, d in ACOES}
    c.update({k: (n, i, d) for _gr, ps in g.PAGINAS for k, n, i, d in ps if k != "inicio"})
    return c


def escolhidos():
    c = g.ler_config().get("atalhos")
    lista = c if isinstance(c, list) else PADRAO
    cat = catalogo()
    return [k for k in dict.fromkeys(lista) if k in cat]


def mais_usados():
    """Os que ela mais abre, completados com os padrões."""
    uso, cat = g.ler_config().get("uso") or {}, catalogo()
    ordem = sorted((k for k in uso if k in cat), key=lambda k: -uso[k])
    return (ordem + [k for k in PADRAO if k not in ordem])[:len(PADRAO)]


def contar(chave):
    if not g.SIMULAR:
        uso = g.ler_config().get("uso") or {}
        uso[chave] = uso.get(chave, 0) + 1
        g.gravar_config(uso=uso)


class AtalhosMixin:
    def _secao_atalhos(self, caixa):
        topo = Gtk.Box(spacing=10)
        topo.pack_start(g.rotulo("Atalhos rápidos", "secao"), False, False, 0)
        b = g.classe(Gtk.Button(label="Editar"), "flat")
        b.connect("clicked", self._atalhos_editar)
        topo.pack_end(b, False, False, 0)
        caixa.pack_start(topo, False, False, 0)
        self.at_grade = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        caixa.pack_start(self.at_grade, False, False, 0)
        self._atalhos_montar()

    def _atalhos_montar(self):
        for w in self.at_grade.get_children():
            self.at_grade.remove(w)
        cat = catalogo()
        self.at_modo = None
        chaves = escolhidos()
        for i, k in enumerate(chaves):
            nome, icone, desc = cat[k]
            b = g.classe(Gtk.Button(), "ferramenta", "atalho")
            cx = Gtk.Box(spacing=12)
            cx.pack_start(Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.LARGE_TOOLBAR), False, False, 0)
            r = g.rotulo(nome, "linha-titulo")
            r.set_ellipsize(3)
            cx.pack_start(r, True, True, 0)
            if k == "modojogo":
                self.at_modo = g.rotulo("", "linha-sub")
                cx.pack_end(self.at_modo, False, False, 0)
            b.add(cx)
            b.set_tooltip_text(desc)
            b.connect("clicked", lambda b, k=k: self._atalho(k, b))
            self.at_grade.attach(b, i % 4, i // 4, 1, 1)
        if not chaves:
            self.at_grade.attach(g.rotulo("Nenhum atalho escolhido: clique em Editar para pôr os seus.", "intro"), 0, 0, 4, 1)
        self.at_grade.show_all()
        self._atalho_modo()

    def _atalho_modo(self):
        if getattr(self, "at_modo", None):
            self.at_modo.set_text("ligado" if ct.modo_jogo_ativo() else "desligado")

    def _abrir_xray(self, *args):
        subprocess.Popen([sys.executable, os.path.join(g.AQUI, "painel_jogo.py"), *args]
                         + (["--simular"] if g.SIMULAR else []), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _alternar_modo_jogo(self, botao, depois):
        """Liga ou desliga o modo jogo numa thread; depois() roda na janela quando termina."""
        if g.SIMULAR:
            depois()
            return
        botao.set_sensitive(False)

        def trabalho():
            import bandeja
            bandeja.modo_jogo()
            GLib.idle_add(lambda: (botao.set_sensitive(True), depois(), False)[-1])
        threading.Thread(target=trabalho, daemon=True).start()

    def _atalho(self, k, botao):
        if k in dict((a[0], 1) for a in ACOES):       # as páginas são contadas ao abrir, venham de onde vierem
            contar(k)
        if k == "xray":
            self._abrir_xray()
        elif k == "jogatina":
            self._abrir_xray("--relatorio")
        elif k == "modojogo":
            self.at_modo.set_text("mudando…")
            self._alternar_modo_jogo(botao, self._atalho_modo)
        elif k == "limpezarapida":
            self.iniciar(g.LIMPEZA_RAPIDA)
        elif k == "limpezaprofunda":
            self._ir("limpeza")
            self._profunda_medir()
        elif k == "reiniciar":
            self._reiniciar()
        else:
            self._ir(k)

    # ------------------------------------------------------------ editar
    def _atalhos_editar(self, *_):
        cat = catalogo()
        ordem = escolhidos()
        d = Gtk.Dialog(title="Atalhos rápidos", transient_for=self, modal=True)
        d.set_default_size(560, 620)
        area = d.get_content_area()
        area.set_spacing(10)
        area.set_border_width(16)
        conta = g.rotulo("", "intro", wrap=True)
        area.pack_start(conta, False, False, 0)
        prontos = Gtk.Box(spacing=8)
        for nome, lista in (("Os que eu mais uso", mais_usados), ("Voltar ao padrão", lambda: list(PADRAO))):
            b = g.classe(Gtk.Button(label=nome), "botao-secundario")
            b.connect("clicked", lambda _b, f=lista: montar(f()))
            prontos.pack_start(b, False, False, 0)
        area.pack_start(prontos, False, False, 0)
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        lista = g.nova_lista()
        rol.add(lista)
        area.pack_start(rol, True, True, 0)

        def montar(nova=None):
            if nova is not None:
                ordem[:] = nova
            for w in lista.get_children():
                lista.remove(w)
            for k in ordem + [k for k in cat if k not in ordem]:
                nome, icone, desc = cat[k]
                dentro = k in ordem
                lado = Gtk.Box(spacing=6)
                if dentro:
                    i = ordem.index(k)
                    for seta, para, dica in (("go-up-symbolic", i - 1, "Subir"), ("go-down-symbolic", i + 1, "Descer")):
                        b = g.classe(Gtk.Button.new_from_icon_name(seta, Gtk.IconSize.BUTTON), "flat")
                        b.set_tooltip_text(dica)
                        b.set_sensitive(0 <= para < len(ordem))
                        b.connect("clicked", mover, k, para)
                        lado.pack_start(b, False, False, 0)
                sw = Gtk.Switch(active=dentro, valign=Gtk.Align.CENTER)
                sw.set_sensitive(dentro or len(ordem) < MAXIMO)
                sw.connect("notify::active", trocar, k)
                lado.pack_start(sw, False, False, 0)
                lista.add(g.linha_lista(icone, nome, desc, lado)[0])
            conta.set_text(f"{len(ordem)} de até {MAXIMO}. Ligue os que quiser no Início e use as setas para pôr na ordem.")
            lista.show_all()

        def mover(_b, k, para):
            ordem.remove(k)
            ordem.insert(para, k)
            montar()

        def trocar(sw, _p, k):
            if sw.get_active() and k not in ordem:
                ordem.append(k)
            elif not sw.get_active() and k in ordem:
                ordem.remove(k)
            GLib.idle_add(lambda: (montar(), False)[1])
        montar()
        d.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        d.add_button("Salvar", Gtk.ResponseType.OK).get_style_context().add_class("suggested-action")
        d.show_all()
        if d.run() == Gtk.ResponseType.OK:
            g.gravar_config(atalhos=list(ordem))
            self._atalhos_montar()
        d.destroy()
