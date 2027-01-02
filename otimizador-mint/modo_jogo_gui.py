"""Control Center: a janela "Personalizar" do modo jogo, a mesma na página Jogos e no XRay."""
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk   # noqa: E402

import controle as ct   # noqa: E402

PERFIS = (("silencioso", "Silencioso"), ("equilibrado", "Equilibrado"), ("desempenho", "Desempenho"), ("maximo", "Máximo"))


def _rot(texto, classe, largura=56):
    # a largura mínima evita que o GTK reserve altura como se cada palavra fosse uma linha
    r = Gtk.Label(label=texto, xalign=0, wrap=True, width_chars=min(largura, 44), max_width_chars=largura)
    r.get_style_context().add_class(classe)
    return r


def personalizar(pai, depois, simular=False, classes=("linha-titulo", "linha-sub", "status")):
    """Abre a janela. depois(texto) roda quando a escolha é salva, com o que dizer à pessoa."""
    geral, jogos = ct.modo_jogo_config(), {j: ct.modo_jogo_config(j) for j in ct.perfis_jogos()}
    antes = (dict(geral), {j: dict(c) for j, c in jogos.items()})
    aberto = ct.jogo_aberto()
    d = Gtk.Dialog(title="Personalizar o modo jogo", transient_for=pai, modal=True)
    d.set_resizable(False)
    area = d.get_content_area()
    area.set_spacing(12)
    area.set_border_width(20)
    area.pack_start(_rot("Escolha o que o modo jogo liga. Ao desligar, volta só o que ele mudou.", classes[1], 70),
                    False, False, 0)

    # ---- para qual jogo
    topo = Gtk.Box(spacing=12)
    topo.pack_start(_rot("Vale para", classes[0], 12), False, False, 0)
    qual = Gtk.ComboBoxText(valign=Gtk.Align.CENTER)
    qual.append("", "Todos os jogos")
    for j in ct.jogos_conhecidos():
        qual.append("j" + j, j + ("  (aberto agora)" if j == aberto else ""))
    for cel in qual.get_cells():
        cel.set_property("ellipsize", 3)
        cel.set_property("max-width-chars", 40)
    topo.pack_start(qual, True, True, 0)
    area.pack_start(topo, False, False, 0)
    proprio = Gtk.CheckButton(label="Este jogo tem um perfil só dele", no_show_all=True)
    area.pack_start(proprio, False, False, 0)
    area.pack_start(Gtk.Separator(), False, False, 0)

    # ---- as partes, com rolagem nas telas baixas
    partes = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                             max_content_height=max(260, pai.get_screen().get_height() - 360))
    rol.add(partes)
    area.pack_start(rol, True, True, 0)
    chaves = {}
    combo = Gtk.ComboBoxText(valign=Gtk.Align.CENTER)
    for k, n in PERFIS:
        combo.append(k, n)
    fps = Gtk.SpinButton.new_with_range(20, 500, 5)
    fps.set_valign(Gtk.Align.CENTER)
    extra = {"ventoinhas": combo, "fps": fps}
    for w in (combo, fps):            # a rodinha do mouse rola a janela, sem trocar o valor sem querer
        w.connect("scroll-event", lambda w, _e: (w.stop_emission_by_name("scroll-event"), False)[1])
    for chave, nome, texto, _padrao in ct.MODO_PARTES:
        linha = Gtk.Box(spacing=16, margin_end=14)
        tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        tx.pack_start(_rot(nome, classes[0]), False, False, 0)
        tx.pack_start(_rot(texto, classes[1]), False, False, 0)
        nota = ct.modo_jogo_situacao(chave)
        if nota and not ct.modo_jogo_ativo():         # com ele ligado, "já está no máximo" seria por causa dele
            tx.pack_start(_rot(nota, classes[2]), False, False, 0)
        linha.pack_start(tx, True, True, 0)
        sw = Gtk.Switch(valign=Gtk.Align.CENTER)
        linha.pack_end(sw, False, False, 0)
        if chave in extra:
            sw.connect("notify::active", lambda s, _p, w=extra[chave]: w.set_sensitive(s.get_active()))
            linha.pack_end(extra[chave], False, False, 0)
        chaves[chave] = sw
        partes.pack_start(linha, False, False, 0)
    est = {"jogo": "", "mexendo": False}

    def ler():
        return {**{k: sw.get_active() for k, sw in chaves.items()}, "perfil": combo.get_active_id(),
                "fps_max": fps.get_value_as_int()}

    def guardar():
        """O que está na tela vai para a escolha geral ou para a do jogo selecionado."""
        if not est["jogo"]:
            geral.update(ler())
        elif proprio.get_active():
            jogos[est["jogo"]] = ler()
        else:
            jogos.pop(est["jogo"], None)

    def mostrar():
        j = est["jogo"]
        est["mexendo"] = True
        proprio.set_visible(bool(j))
        proprio.set_active(j in jogos)
        c = jogos.get(j, geral) if j else geral
        for k, sw in chaves.items():
            sw.set_active(c[k])
        for k, w in extra.items():
            w.set_sensitive(c[k])
        combo.set_active_id(c["perfil"])
        fps.set_value(c["fps_max"])
        partes.set_sensitive(not j or j in jogos)
        est["mexendo"] = False

    def trocou(*_):
        guardar()
        est["jogo"] = (qual.get_active_id() or "")[1:]
        mostrar()

    def marcou(*_):
        if est["mexendo"]:
            return
        if proprio.get_active():
            jogos[est["jogo"]] = dict(geral)
        else:
            jogos.pop(est["jogo"], None)
        mostrar()
    qual.set_active_id("")
    mostrar()
    qual.connect("changed", trocou)
    proprio.connect("toggled", marcou)
    d.add_button("Cancelar", Gtk.ResponseType.CANCEL)
    d.add_button("Salvar", Gtk.ResponseType.OK).get_style_context().add_class("suggested-action")
    d.show_all()
    ok = d.run() == Gtk.ResponseType.OK
    fps.update()                      # um número digitado sem Enter também conta
    guardar()
    d.destroy()
    if not ok:
        return
    if simular:
        depois("Simulação: nada foi salvo.")
        return
    ct.modo_jogo_salvar(geral, jogos)
    valia = antes[1].get(aberto, antes[0])
    if jogos.get(aberto, geral) == valia or not ct.modo_jogo_ativo():
        depois("Escolha salva: vale na próxima vez que o modo jogo ligar.")
        return
    depois("Aplicando a escolha nova…")

    def trabalho():
        import bandeja
        bandeja.modo_jogo_refazer()
        GLib.idle_add(lambda: (depois("Escolha nova valendo."), False)[1])
    threading.Thread(target=trabalho, daemon=True).start()
