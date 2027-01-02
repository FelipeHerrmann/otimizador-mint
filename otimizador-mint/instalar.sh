#!/usr/bin/env bash
# Instala o Control Center no menu de aplicativos (só para o seu usuário)
set -e
cd "$(dirname "$0")"
DEST=~/.local/share/otimizador-mint/app
mkdir -p "$DEST" ~/.local/bin ~/.local/share/applications
install -m 755 otimizador-mint.sh otimizador-mint-gui.py harpy-ram.py desinstalador.py saude_discos.py saude_componentes.py ventoinhas.py rgb.py ferramentas.py ferramentas_gui.py controle.py controle_gui.py bandeja.py painel_jogo.py tema.py limpeza_profunda.py sessao.py navegador_mini.py xray_relatorio.py xray_extras.py inicio_gui.py modo_jogo_gui.py teclado_mouse.py extras_gui.py internet.py duplicados.py ajustes_arquivo.py fps_nativo.py headset.py "$DEST/"
install -m 644 openrgb-usb.rules "$DEST/"
install -m 644 otimizador-mint.svg "$DEST/"
[ -f NOVIDADES.md ] && install -m 644 NOVIDADES.md "$DEST/"
mkdir -p ~/.local/share/icons/hicolor/scalable/apps
install -m 644 otimizador-mint.svg ~/.local/share/icons/hicolor/scalable/apps/otimizador-mint.svg
python3 "$DEST/tema.py"      # o ícone instalado usa a cor de destaque escolhida
ln -sf "$DEST/otimizador-mint.sh" ~/.local/bin/otimizador-mint
ln -sf "$DEST/otimizador-mint-gui.py" ~/.local/bin/otimizador-mint-gui
ln -sf "$DEST/otimizador-mint-gui.py" ~/.local/bin/control-center-fh      # o nome novo abre a janela
rm -f ~/.local/share/applications/otimizador-mint-{4gb,8gb}.desktop   # atalhos da versão antiga

cat > ~/.local/share/applications/otimizador-mint.desktop <<DESK
[Desktop Entry]
Type=Application
Name=Control Center
GenericName=Central de controle do PC
Comment=Otimiza o Linux Mint e cuida da saúde do PC, das ventoinhas e do RGB
Exec=$DEST/otimizador-mint-gui.py
Icon=otimizador-mint
Terminal=false
Categories=System;Settings;
Keywords=limpeza;otimizar;cache;zram;desempenho;saude;ventoinha;fan;rgb;jogos;otimizador;control;center;
Actions=MonitorJogo;Terminal;

[Desktop Action MonitorJogo]
Name=XRay
Exec=/usr/bin/python3 $DEST/painel_jogo.py

[Desktop Action Terminal]
Name=Abrir versão de terminal
Exec=xfce4-terminal -e "$DEST/otimizador-mint.sh"
DESK
# o XRay (a tela do modo de jogo) também aparece sozinho no menu de aplicativos
cat > ~/.local/share/applications/control-center-fh-monitor-jogo.desktop <<DESK
[Desktop Entry]
Type=Application
Name=XRay (Control Center)
Comment=A tela do modo de jogo: FPS, temperaturas, ventoinhas, navegador e o resumo da jogatina
Exec=/usr/bin/python3 $DEST/painel_jogo.py
Icon=otimizador-mint
Terminal=false
Categories=Game;
Keywords=xray;fps;jogo;relatorio;monitor;temperatura;ventoinha;fan;
DESK
# confere 1 minuto depois do login se os ajustes ligados continuam valendo (só avisa, não muda nada)
mkdir -p ~/.config/autostart
cat > ~/.config/autostart/otimizador-mint-verificar.desktop <<AUTO
[Desktop Entry]
Type=Application
Name=Control Center: verificar ajustes
Comment=Avisa se algum ajuste ligado parou de valer depois de reiniciar
Exec=sh -c "sleep 60; exec nice -n 19 ionice -c 3 $DEST/otimizador-mint-gui.py --verificar"
NoDisplay=true
X-GNOME-Autostart-enabled=true
AUTO
update-desktop-database ~/.local/share/applications 2>/dev/null || true
gtk-update-icon-cache -f -t ~/.local/share/icons/hicolor 2>/dev/null || true
touch ~/.local/share/icons/hicolor ~/.local/share/applications
echo "Instalado! Procure por 'Control Center' no menu."
