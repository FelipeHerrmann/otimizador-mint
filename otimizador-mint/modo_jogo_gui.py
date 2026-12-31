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
    c = ct.modo_jogo_config()
    d = Gtk.Dialog(title="Personalizar o modo jogo", transient_for=pai, modal=True)
    d.set_resizable(False)
    area = d.get_content_area()
    area.set_spacing(14)
    area.set_border_width(20)
    area.pack_start(_rot("Escolha o que o modo jogo liga. Ao desligar, volta só o que ele mudou.", classes[1], 70),
                    False, False, 0)
    chaves = {}
    combo = Gtk.ComboBoxText(valign=Gtk.Align.CENTER)
    for k, n in PERFIS:
        combo.append(k, n)
    combo.set_active_id(c["perfil"])
    for chave, nome, texto, _padrao in ct.MODO_PARTES:
        linha = Gtk.Box(spacing=16)
        tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        tx.pack_start(_rot(nome, classes[0]), False, False, 0)
        tx.pack_start(_rot(texto, classes[1]), False, False, 0)
        nota = ct.modo_jogo_situacao(chave)
        if nota and not ct.modo_jogo_ativo():         # com ele ligado, "já está no máximo" seria por causa dele
            tx.pack_start(_rot(nota, classes[2]), False, False, 0)
        linha.pack_start(tx, True, True, 0)
        sw = Gtk.Switch(active=c[chave], valign=Gtk.Align.CENTER)
        linha.pack_end(sw, False, False, 0)
        if chave == "ventoinhas":
            combo.set_sensitive(c[chave])
            sw.connect("notify::active", lambda s, _p: combo.set_sensitive(s.get_active()))
            linha.pack_end(combo, False, False, 0)
        chaves[chave] = sw
        area.pack_start(linha, False, False, 0)
    d.add_button("Cancelar", Gtk.ResponseType.CANCEL)
    d.add_button("Salvar", Gtk.ResponseType.OK).get_style_context().add_class("suggested-action")
    d.show_all()
    ok = d.run() == Gtk.ResponseType.OK
    nova = {**{k: sw.get_active() for k, sw in chaves.items()}, "perfil": combo.get_active_id()}
    d.destroy()
    if not ok:
        return
    if simular:
        depois("Simulação: nada foi salvo.")
        return
    ct.modo_jogo_salvar(nova)
    if nova == c or not ct.modo_jogo_ativo():
        depois("Escolha salva: vale na próxima vez que o modo jogo ligar.")
        return
    depois("Aplicando a escolha nova…")

    def trabalho():
        import bandeja
        bandeja.modo_jogo_refazer()
        GLib.idle_add(lambda: (depois("Escolha nova valendo."), False)[1])
    threading.Thread(target=trabalho, daemon=True).start()
