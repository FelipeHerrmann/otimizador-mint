"""Control Center: as telas do teste de velocidade (Rede), dos arquivos duplicados (Espaço) e dos ajustes em arquivo
(Configurações). A conta de cada uma fica em internet.py, duplicados.py e ajustes_arquivo.py."""
import os
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

import ajustes_arquivo as aa  # noqa: E402
import duplicados as dup  # noqa: E402
import internet  # noqa: E402
import tema  # noqa: E402

g = None                # o módulo da janela principal, preenchido por ela
MOSTRAR = 200           # grupos de duplicados na tela: mais que isso deixa a janela lenta
# ajustes que dependem da máquina ou de uma escolha feita na hora: não vão para o arquivo
FORA_DO_ARQUIVO = {"apps", "headset", "dns", "appsram", "grub", "desfragauto", "lazytime", "atualizar"}


def _limpar(caixa):
    for w in caixa.get_children():
        caixa.remove(w)


class ExtrasMixin:
    # ================================================================ velocidade da internet
    def _secao_velocidade(self, conteudo):
        topo = Gtk.Box(spacing=10)
        topo.pack_start(g.rotulo("Velocidade", "secao"), False, False, 0)
        self.vel_spin = Gtk.Spinner()
        topo.pack_start(self.vel_spin, False, False, 0)
        self.rede_b_vel = g.classe(Gtk.Button(label="Testar velocidade"), "botao-secundario")
        self.rede_b_vel.connect("clicked", self._testar_velocidade)
        topo.pack_end(self.rede_b_vel, False, False, 0)
        plano = Gtk.SpinButton.new_with_range(0, 10000, 50)
        plano.set_value(g.ler_config().get("plano_internet", 0) or 0)
        plano.set_tooltip_text("O download que você contratou, em Mb/s. Com 0, o teste não compara com o plano.")
        plano.connect("scroll-event", lambda w, _e: (w.stop_emission_by_name("scroll-event"), False)[1])
        plano.connect("value-changed", lambda w: g.gravar_config(plano_internet=w.get_value_as_int()))
        self.vel_plano = plano
        topo.pack_end(g.rotulo("Mb/s", "linha-sub"), False, False, 0)
        topo.pack_end(plano, False, False, 0)
        topo.pack_end(g.rotulo("Seu plano:", "linha-sub"), False, False, 0)
        conteudo.pack_start(topo, False, False, 0)
        self.rede_vel = g.rotulo("Mede o download, o upload e o ping com a internet livre e ocupada, e diz onde está o "
                                 "gargalo: no Wi-Fi, no cabo ou na operadora. Usa o speed.cloudflare.com e gasta cerca de 30 "
                                 "MB do seu plano de dados, ou até 130 MB em conexões rápidas.", "intro", wrap=True)
        conteudo.pack_start(self.rede_vel, False, False, 0)
        self.vel_lista = g.nova_lista()
        self.vel_lista.set_no_show_all(True)
        conteudo.pack_start(self.vel_lista, False, False, 0)
        self.vel_hist = Gtk.Expander(label="Testes anteriores", no_show_all=True)
        cx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=8)
        self.vel_hist_lista = g.nova_lista()
        cx.pack_start(self.vel_hist_lista, False, False, 0)
        b = g.classe(Gtk.Button(label="Apagar o histórico", halign=Gtk.Align.START), "botao-secundario")
        b.connect("clicked", lambda *_: (internet.apagar_historico(), self._historico_velocidade()))
        cx.pack_start(b, False, False, 0)
        cx.show_all()
        self.vel_hist.add(cx)
        conteudo.pack_start(self.vel_hist, False, False, 0)
        self._historico_velocidade()

    def _testar_velocidade(self, *_):
        self.rede_b_vel.set_sensitive(False)
        self.vel_spin.start()
        self.vel_lista.hide()

        def avisar(t):
            GLib.idle_add(self.rede_vel.set_text, t)

        def trabalho():
            r = None
            try:
                gw, dev = g.gateway_padrao()
                placa = next((p for p in g.placas_rede() if p["nome"] == dev), {})
                r = internet.medir(placa, gw, g.ping_stats, avisar)
            except OSError:            # sem o curl ou o ping
                pass
            GLib.idle_add(self._mostrar_velocidade, r)
        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_velocidade(self, r):
        self.vel_spin.stop()
        self.rede_b_vel.set_sensitive(True)
        if r is None:
            self.rede_vel.set_text("Não deu para testar: sem internet ou o servidor não respondeu.")
            return False
        antes = internet.historico()
        self.rede_vel.set_text(f"Download: {r['down']:.0f} Mb/s   ·   Upload: {r['up'] or 0:.0f} Mb/s"
                               + (f"   ·   Ping: {r['ping']:.0f} ms" if r["ping"] else "")
                               + (f" ({r['ping_cheio']:.0f} ms com a internet ocupada)" if r["ping_cheio"] else ""))
        _limpar(self.vel_lista)
        icones = {"ok": "emblem-ok-symbolic", "atencao": "dialog-warning-symbolic", "info": "dialog-information-symbolic"}
        for nivel, frase in internet.veredito(r, self.vel_plano.get_value_as_int(), antes):
            linha = Gtk.Box(spacing=12, margin=10)
            linha.pack_start(Gtk.Image.new_from_icon_name(icones[nivel], Gtk.IconSize.LARGE_TOOLBAR), False, False, 0)
            linha.pack_start(g.rotulo(frase, "linha-sub", wrap=True, chars=90), True, True, 0)
            self.vel_lista.add(linha)
        for w in self.vel_lista.get_children():
            w.show_all()
        self.vel_lista.show()
        internet.guardar(r)
        self._historico_velocidade()
        return False

    def _historico_velocidade(self):
        h = internet.historico()
        _limpar(self.vel_hist_lista)
        maior = max([x["down"] for x in h] or [1])
        for r in reversed(h[-15:]):
            caixa = Gtk.Box(spacing=10)
            barra = g.classe(Gtk.LevelBar(min_value=0, max_value=1, value=r["down"] / maior), "barra-neutra")
            barra.set_size_request(140, -1)
            barra.set_valign(Gtk.Align.CENTER)
            caixa.pack_start(barra, False, False, 0)
            self.vel_hist_lista.add(g.linha_lista(
                None, f"{r['down']:.0f} Mb/s de download", f"{g.fmt_data(r['t'])} · {'Wi-Fi' if r.get('wifi') else 'cabo'} · "
                f"upload {r.get('up') or 0:.0f} Mb/s" + (f" · ping {r['ping']:.0f} ms" if r.get("ping") else ""), caixa)[0])
        self.vel_hist_lista.show_all()
        self.vel_hist.set_visible(bool(h))

    # ================================================================ arquivos duplicados
    def _janela_duplicados(self, *_):
        j = Gtk.Window(title="Arquivos duplicados", transient_for=self, modal=True)
        j.set_default_size(860, min(640, self.get_screen().get_height() - 100))
        j.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        cx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=20)
        intro = g.rotulo("Procura na sua pasta pessoal arquivos de 1 MB ou mais com o conteúdo idêntico, mesmo com nomes "
                         "diferentes. Ficam de fora as pastas ocultas, os jogos da Steam e os projetos de programação. O que você "
                         "tirar vai para a lixeira, e dá para restaurar.", "intro", wrap=True, chars=100)
        cx.pack_start(intro, False, False, 0)
        barra = Gtk.ProgressBar()
        cx.pack_start(barra, False, False, 0)
        estado = g.rotulo("", "linha-sub")
        estado.set_ellipsize(2)
        cx.pack_start(estado, False, False, 0)
        lista = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        rol.add(lista)
        cx.pack_start(rol, True, True, 0)
        baixo = Gtk.Box(spacing=8)
        b_copias = Gtk.Button(label="Marcar as cópias", sensitive=False)
        b_copias.set_tooltip_text("Marca todos menos o mais antigo de cada grupo, que costuma ser o original")
        b_nada = Gtk.Button(label="Desmarcar tudo", sensitive=False)
        b_lixo = g.classe(Gtk.Button(label="Mover para a lixeira", sensitive=False), "destructive-action")
        b_sair = Gtk.Button(label="Parar")
        b_sair.connect("clicked", lambda *_: j.destroy())
        for b in (b_copias, b_nada):
            baixo.pack_start(b, False, False, 0)
        baixo.pack_end(b_lixo, False, False, 0)
        baixo.pack_end(b_sair, False, False, 0)
        cx.pack_end(baixo, False, False, 0)
        j.add(cx)
        st = {"parar": False, "grupos": [], "t": 0}
        caixas = {}               # caminho: a caixinha de marcar
        j.connect("destroy", lambda *_: st.update(parar=True))

        def avisar(texto, f):
            if time.monotonic() - st["t"] > .1:          # a busca passa por milhares de arquivos
                st["t"] = time.monotonic()
                GLib.idle_add(lambda: (not st["parar"] and (estado.set_text(texto), barra.set_fraction(min(1, f))), False)[1])

        def somar(*_):
            marcados = {c for c, w in caixas.items() if w.get_active()}
            tam = sum(gr["tam"] for gr in st["grupos"] for c, _m in gr["arquivos"] if c in marcados)
            todos = [gr for gr in st["grupos"] if all(c in marcados for c, _m in gr["arquivos"])]
            total = sum(gr["tam"] * (len(gr["arquivos"]) - 1) for gr in st["grupos"])
            estado.set_text(f"Marque pelo menos uma cópia para ficar: {len(todos)} grupo(s) estão com todas marcadas." if todos else
                            f"{len(marcados)} marcado(s), {g.humano(tam)}. As cópias somam {g.humano(total)}." if st["grupos"] else
                            "Nenhum arquivo duplicado.")
            b_lixo.set_sensitive(bool(marcados) and not todos)

        def marcar(copias):
            for gr in st["grupos"]:
                for i, (c, _m) in enumerate(gr["arquivos"]):
                    caixas[c].set_active(copias and i > 0)
            somar()

        def mostrar(grupos):
            if st["parar"]:
                return False
            barra.hide()
            b_sair.set_label("Fechar")
            _limpar(lista)
            caixas.clear()
            st["grupos"] = grupos[:MOSTRAR]
            for gr in st["grupos"]:
                card = g.classe(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4), "cartao")
                card.pack_start(g.rotulo(f"{len(gr['arquivos'])} iguais de {g.humano(gr['tam'])}", "linha-titulo"), False, False, 0)
                for i, (c, m) in enumerate(gr["arquivos"]):
                    l = Gtk.Box(spacing=8)
                    w = Gtk.CheckButton()
                    w.connect("toggled", somar)
                    caixas[c] = w
                    curto = "~" + c[len(g.CASA):] if c.startswith(g.CASA + "/") else c
                    r = g.rotulo(curto, "linha-sub")
                    r.set_ellipsize(2)
                    r.set_tooltip_text(c)
                    w.add(r)
                    l.pack_start(w, True, True, 0)
                    l.pack_start(g.rotulo(time.strftime("%d/%m/%Y", time.localtime(m / 1e9)) + (" · mais antigo" if i == 0 else ""),
                                          "status"), False, False, 0)
                    l.pack_start(self._botao_abrir(c, True), False, False, 0)
                    card.pack_start(l, False, False, 0)
                lista.pack_start(card, False, False, 0)
            lista.show_all()
            for b in (b_copias, b_nada):
                b.set_sensitive(bool(grupos))
            somar()
            if len(grupos) > MOSTRAR:
                intro.set_text(f"São {len(grupos)} grupos; aqui estão os {MOSTRAR} que mais ocupam. Depois de limpar, procure de novo.")
            return False

        def tirar(*_):
            marcados = {c for c, w in caixas.items() if w.get_active()}
            if not self._confirmar(f"Mover {len(marcados)} arquivo(s) para a lixeira?", "Fica pelo menos uma cópia de cada. O espaço "
                                   "só é liberado quando você esvaziar a lixeira."):
                return
            if g.SIMULAR:
                estado.set_text("Simulação: nada foi movido.")
                return
            foram, ficaram = set(), 0
            for gr in st["grupos"]:
                aqui = [c for c, _m in gr["arquivos"] if c in marcados]
                podem = dup.podem_sair(gr, marcados) if aqui else []
                ficaram += len(aqui) - len(podem)
                for c in podem:
                    try:
                        Gio.File.new_for_path(c).trash(None)
                        foram.add(c)
                    except GLib.Error:
                        ficaram += 1
            resto = [{**gr, "arquivos": [a for a in gr["arquivos"] if a[0] not in foram]} for gr in st["grupos"]]
            mostrar([gr for gr in resto if len(gr["arquivos"]) > 1])
            estado.set_text(f"{len(foram)} foram para a lixeira." + (f" {ficaram} ficaram: mudaram desde a busca ou o disco "
                                                                     "não tem lixeira." if ficaram else ""))
        b_copias.connect("clicked", lambda *_: marcar(True))
        b_nada.connect("clicked", lambda *_: marcar(False))
        b_lixo.connect("clicked", tirar)

        def trabalho():
            r = dup.procurar(g.CASA, avisar, lambda: st["parar"])
            if r is not None:
                GLib.idle_add(mostrar, r)
        j.show_all()
        threading.Thread(target=trabalho, daemon=True).start()

    # ================================================================ ajustes em arquivo
    def _secao_arquivo(self, conteudo):
        conteudo.pack_start(g.rotulo("Seus ajustes em um arquivo", "secao"), False, False, 0)
        lista = g.nova_lista()
        cx = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        for nome, acao in (("Exportar", self._exportar), ("Importar", self._importar)):
            b = g.classe(Gtk.Button(label=nome), "botao-secundario")
            b.connect("clicked", acao)
            cx.pack_start(b, False, False, 0)
        row, self.arq_desc = g.linha_lista(
            "document-save-symbolic", "Exportar e importar", "Para repetir a sua configuração depois de formatar ou em outro PC: as "
            "preferências do app, os perfis dos jogos e os ajustes ligados. Ficam de fora as senhas, as sessões de jogo e o que é de "
            "cada máquina, como as curvas das ventoinhas e o RGB.", cx)
        lista.add(row)
        conteudo.pack_start(lista, False, False, 0)

    def _ajustes_do_arquivo(self):
        """Os ajustes que dá para levar: os que têm interruptor e servem neste PC."""
        return ({i[0] for i in g.ITENS if i[6](self.sis)} - g.LIMPEZAS - FORA_DO_ARQUIVO
                | set(g.EXTRA_AJUSTES) - FORA_DO_ARQUIVO | {"cpufixo"})

    def _escolher_arquivo(self, titulo, acao, nome=None):
        d = Gtk.FileChooserDialog(title=titulo, transient_for=self, modal=True, action=acao)
        d.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        d.add_button("Salvar" if nome else "Abrir", Gtk.ResponseType.OK)
        if nome:
            d.set_current_name(nome)
            d.set_do_overwrite_confirmation(True)
        f = Gtk.FileFilter()
        f.set_name("Ajustes do Control Center (*.json)")
        f.add_pattern("*.json")
        d.add_filter(f)
        docs = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS)
        if docs and os.path.isdir(docs):
            d.set_current_folder(docs)
        arq = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
        d.destroy()
        return arq

    def _exportar(self, *_):
        arq = self._escolher_arquivo("Exportar os ajustes", Gtk.FileChooserAction.SAVE,
                                     time.strftime("control-center-%Y-%m-%d.json"))
        if not arq:
            return
        ligados = [k for k, e in self.estados.items() if e[1]]
        try:
            d = aa.exportar(arq, g.versao_local(), g.ler_ativados(), ligados, self._ajustes_do_arquivo())
            self.arq_desc.set_text(f"Exportado para {arq}: {len(d['ajustes'])} ajustes e {len(d['preferencias'])} preferências.")
        except OSError as e:
            self.arq_desc.set_text(f"Não deu para gravar: {e.strerror}.")

    def _importar(self, *_):
        arq = self._escolher_arquivo("Importar os ajustes", Gtk.FileChooserAction.OPEN)
        if not arq:
            return
        try:
            d = aa.ler(arq, self._ajustes_do_arquivo())
        except ValueError as e:
            self.arq_desc.set_text(str(e))
            return
        at = g.ler_ativados()

        def falta(item):
            k, _, v = item.partition("=")
            return not self.estados.get(k, (False, False))[1] or bool(v) and at.get(k, (0, ""))[1] != v
        novos = [i for i in d["ajustes"] if falta(i)]
        dlg = Gtk.Dialog(title="Importar os ajustes", transient_for=self, modal=True)
        area = dlg.get_content_area()
        area.set_spacing(10)
        area.set_border_width(20)
        pref = Gtk.CheckButton(label=f"Preferências do app e perfis dos jogos ({len(d['preferencias'])})",
                               active=bool(d["preferencias"]), sensitive=bool(d["preferencias"]))
        area.pack_start(pref, False, False, 0)
        area.pack_start(g.rotulo("Ajustes do arquivo que não estão ligados aqui. Desmarque o que não quiser:" if novos else
                                 "Os ajustes do arquivo já estão todos ligados aqui.", "linha-sub"), False, False, 0)
        cx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        marcas = {}
        for i in novos:
            k = i.partition("=")[0]
            marcas[i] = Gtk.CheckButton(label=g.nome_item(i) if "=" in i else
                                        g.EXTRA_AJUSTES[k][1] if k in g.EXTRA_AJUSTES else g.nome_ajuste(k), active=True)
            cx.pack_start(marcas[i], False, False, 0)
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, max_content_height=340)
        rol.add(cx)
        area.pack_start(rol, True, True, 0)
        notas = (["Nada que já está ligado aqui é desligado."] if novos else []) + (
            [f"{d['ignorados']} item(ns) do arquivo não servem neste PC e ficam de fora."] if d["ignorados"] else [])
        if notas:
            area.pack_start(g.rotulo(" ".join(notas), "status", wrap=True, chars=70), False, False, 0)
        dlg.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        g.classe(dlg.add_button("Importar", Gtk.ResponseType.OK), "suggested-action")
        dlg.show_all()
        ok = dlg.run() == Gtk.ResponseType.OK
        itens, quer_pref = [i for i, w in marcas.items() if w.get_active()], pref.get_active()
        dlg.destroy()
        if not ok:
            return
        if quer_pref and not g.SIMULAR:
            try:
                aa.aplicar_preferencias(d["preferencias"])
                tema.redesenhar_icone()
                self.arq_desc.set_text("Preferências importadas: feche e abra o Control Center para valer tudo.")
            except OSError as e:
                self.arq_desc.set_text(f"Não deu para gravar as preferências: {e.strerror}.")
                return
        elif g.SIMULAR:
            self.arq_desc.set_text("Simulação: nada foi importado.")
        self.iniciar(itens)
