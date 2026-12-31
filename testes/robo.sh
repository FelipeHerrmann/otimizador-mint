#!/bin/bash
# Clica em todos os controles da janela, isolado do sistema: / somente leitura, sem administrador, sem os serviços
# (D-Bus, systemd, NetworkManager) e com uma pasta pessoal falsa.   uso: testes/robo.sh SEGUNDOS paginas,... [paginas,...]
# Precisa do bwrap e do Xephyr. Cada grupo de páginas roda ao mesmo tempo, num processo seu.
set -u
AQUI=$(dirname "$(readlink -f "$0")"); S=${1:-50}; shift
export DISPLAY_X=:9 T; T=$(mktemp -d); trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$T"' EXIT
python3 "$AQUI/tela.py" $DISPLAY_X & sleep 2.5
caixa() { H=$1; shift; mkdir -p "$H/.config"
    bwrap --ro-bind / / --dev /dev --proc /proc --unshare-pid --unshare-ipc --die-with-parent --tmpfs /run --tmpfs /tmp \
        --dir /run/user/1000 --ro-bind /tmp/.X11-unix /tmp/.X11-unix --tmpfs /var/tmp --bind "$H" "$H" --setenv HOME "$H" \
        --setenv XDG_CONFIG_HOME "$H/.config" --setenv XDG_CACHE_HOME "$H/.cache" --setenv XDG_DATA_HOME "$H/.local/share" \
        --setenv XDG_RUNTIME_DIR /run/user/1000 --setenv DISPLAY $DISPLAY_X --setenv GTK_THEME Mint-Y-Dark \
        --unsetenv DBUS_SESSION_BUS_ADDRESS "$@"; }
caixa "$T/wm" dbus-run-session xfwm4 --compositor=off >/dev/null 2>&1 & sleep 3
p=()
for g in "$@"; do
    caixa "$T/${g//,/_}" dbus-run-session timeout $((S + 25)) python3 "$AQUI/robo.py" "$g" "$S" 2>"$T/${g//,/_}.err" & p+=($!)
done
wait "${p[@]}"
grep -a -h -A12 "^EXC\|Timeout (" "$T"/*.err | grep -v "^$\|^--" | head -80
