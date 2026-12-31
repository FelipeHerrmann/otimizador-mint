#!/bin/bash
# Liga e desliga cada ajuste DE VERDADE numa cópia do /etc, isolado do sistema, e confere que desligar devolve tudo.
# uso: testes/pares.sh [item ...]     (sem itens: todos)
#      testes/pares.sh --cruzado      liga todos juntos e desliga um por um: nenhum pode mexer no que é de outro
#      testes/pares.sh --desfazer     liga todos e usa o Desfazer tudo: o que sobra?
# Precisa do bwrap.
set -u
AQUI=$(dirname "$(readlink -f "$0")"); APP=$(dirname "$AQUI")/otimizador-mint
T=$(mktemp -d); trap 'chmod -R u+w "$T"; rm -rf "$T"' EXIT; export T
mkdir -p "$T/base" "$T/bin"
for d in etc usr/local var/backups/otimizador-mint; do mkdir -p "$T/base/$d"; cp -a --no-preserve=ownership "/$d/." "$T/base/$d/" 2>/dev/null; done
mkdir -p "$T/base/home" "$T/base/sono"; cp -a --no-preserve=ownership /usr/lib/systemd/system-sleep/. "$T/base/sono/" 2>/dev/null
[ -n "${PREPARA:-}" ] && (cd "$T/base" && eval "$PREPARA")      # um cenário: PREPARA="sed -i ... etc/default/grub"
# comandos do sistema de mentira: anotam e dão certo; o systemctl lembra o que foi ligado
cat > "$T/bin/sudo" <<'S'
#!/bin/bash
while [[ "${1:-}" == -* ]]; do shift; done; [ $# -eq 0 ] && exit 0; exec "$@"
S
cat > "$T/bin/systemctl" <<'S'
#!/bin/bash
E=/run/teste; mkdir -p $E; v="" now=0 un=()
for a in "$@"; do case "$a" in --now) now=1 ;; --user) E=$E/u; mkdir -p $E ;; -*) ;; *) [ -z "$v" ] && v=$a || un+=("${a%.service}") ;; esac; done
for u in "${un[@]:-x}"; do case "$v" in
    enable) touch "$E/en-$u"; [ $now = 1 ] && touch "$E/at-$u" ;; disable) rm -f "$E/en-$u"; [ $now = 1 ] && rm -f "$E/at-$u" ;;
    start|restart|try-restart|reload-or-restart) touch "$E/at-$u" ;; stop) rm -f "$E/at-$u" ;; mask) ln -sf /dev/null "/etc/systemd/system/$u.service" ;;
    unmask) rm -f "/etc/systemd/system/$u.service" ;;
    is-enabled) [ -e "$E/en-$u" ] && echo enabled || { echo disabled; exit 1; } ;; is-active) [ -e "$E/at-$u" ] && echo active || { echo inactive; exit 3; } ;; esac; done
exit 0
S
printf '#!/bin/bash\nexec /usr/bin/sleep $([ "${1%%[.s]*}" -gt 9 ] 2>/dev/null && echo 1 || echo 0.05)\n' > "$T/bin/sleep"
cat > "$T/bin/xfconf-query" <<'S'
#!/bin/bash
c= p= s= r=0; while [ $# -gt 0 ]; do case "$1" in -c) c=$2; shift ;; -p) p=$2; shift ;; -s) s=$2; shift ;; -t) shift ;; -r) r=1 ;; esac; shift; done
f=/run/xf-$(echo "$c$p" | tr '/<> ' '____'); if [ $r = 1 ]; then rm -f "$f"; elif [ -n "$s" ]; then echo "$s" > "$f"; else [ -f "$f" ] && cat "$f" || exit 1; fi
S
cat > "$T/bin/install" <<'S'
#!/bin/bash
a=(); while [ $# -gt 0 ]; do case "$1" in -o|-g) shift ;; *) a+=("$1") ;; esac; shift; done; exec /usr/bin/install "${a[@]}"
S
printf '#!/bin/bash\nexit 0\n' | tee "$T/bin/chown" > "$T/bin/chattr"
for c in update-grub update-initramfs modprobe rmmod depmod dkms sysctl udevadm swapoff swapon mount umount nmcli ethtool resolvectl apt-get \
    flatpak powerprofilesctl iw fstrim ufw pkill loginctl curl wget add-apt-repository notify-send zramctl mkswap renice; do printf '#!/bin/bash\nexit 0\n' > "$T/bin/$c"; done
chmod +x "$T/bin/"*
MIOLO='
foto() { find /etc /usr/local /usr/lib/systemd/system-sleep "$HOME" /run/teste /run/xf-* \( -type f -o -type l \) ! -name "otimizador-2*.log" ! -name ativados.txt ! -name askpass.sh ! -name "*.pyc" ! -name "*.orig" ! -path "*/ccfh-bandeja/*" -print0 2>/dev/null | xargs -0 -r md5sum 2>/dev/null | awk "{h=substr(\$1,1,8); \$1=\"\"; print \$0, h}" | sort; }
roda() { /tmp/app/otimizador-mint.sh --perfil 16gb --executar "$1" </dev/null 2>&1 | sed "s/\x1b\[[0-9;]*m//g" | grep -E "falhou\]|: linha |line [0-9]+:|command not found|não encontrado$" | grep -v "/sys/\|/proc/" | head -4 | cut -c1-170; }
mudou() { diff "$1" "$2" | grep "^[<>]" | awk "{print \$2}" | sort -u; }
'
caixa() {   # caixa PASTA COMANDOS : roda os comandos isolado, com a cópia da PASTA no lugar do sistema
    bwrap --unshare-user --ro-bind / / --dev /dev --proc /proc --unshare-pid --die-with-parent --tmpfs /run --tmpfs /tmp \
        --bind "$1/etc" /etc --bind "$1/usr/local" /usr/local --bind "$1/var/backups" /var/backups --bind "$1/sono" /usr/lib/systemd/system-sleep \
        --bind "$1/home" "$CASA" --ro-bind "$APP" /tmp/app --ro-bind "$T/bin" /tmp/bin --setenv PATH "/tmp/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
        --setenv HOME "$CASA" --setenv XDG_RUNTIME_DIR /run --setenv LIGAR "${LIGAR:-}" --setenv DESLIGAR "${DESLIGAR:-}" --setenv PARES "${PARES:-}" bash -c "$MIOLO$2"
}
um() {   # um LIGAR DESLIGAR
    local r="$T/r-${1//[^a-z0-9]/_}"; cp -a "$T/base" "$r"
    LIGAR=$1 DESLIGAR=$2 caixa "$r" '
        roda "$DESLIGAR" >/dev/null; foto > /tmp/a; e1=$(roda "$LIGAR"); foto > /tmp/b; e2=$(roda "$DESLIGAR"); foto > /tmp/c
        n=$(mudou /tmp/a /tmp/b | wc -l); d=$(diff /tmp/a /tmp/c | grep "^[<>]" | head -6 | cut -c1-130)
        if [ -z "$e1$e2$d" ] && [ "$n" -gt 0 ]; then echo "ok    $LIGAR ($n mudanças, todas desfeitas)"; else
        echo "VER   $LIGAR ($n mudanças)"; [ -n "$e1" ] && echo "$e1" | sed "s/^/        ao ligar: /"; [ -n "$e2" ] && echo "$e2" | sed "s/^/        ao desligar: /"; [ -n "$d" ] && echo "$d" | sed "s/^/        sobrou: /"; fi'
    chmod -R u+w "$r"; rm -rf "$r"
}
cruzado() {
    cp -a "$T/base" "$T/x"
    caixa "$T/x" 'mkdir /tmp/d
        for p in $PARES; do l=${p%%:*}; roda "${p#*:}" >/dev/null; done; touch "$HOME/.local/share/otimizador-mint/guardiao-desligado"
        for p in $PARES; do l=${p%%:*}; foto > /tmp/a; roda "$l" >/dev/null; foto > /tmp/b; mudou /tmp/a /tmp/b > "/tmp/d/$l"; done
        for p in $PARES; do l=${p%%:*}; foto > /tmp/a; roda "${p#*:}" >/dev/null; foto > /tmp/b; f=$(mudou /tmp/a /tmp/b | grep -vxFf "/tmp/d/$l")
            if [ -n "$f" ]; then echo "VER   desligar $l mexeu também em:"; echo "$f" | head -5 | while read -r x; do echo "        $x   (de: $(grep -lxF -- "$x" /tmp/d/* | xargs -rn1 basename | tr "\n" " "))"; done; else echo "ok    $l"; fi
            roda "$l" >/dev/null; done'
}
export -f um caixa; export APP MIOLO CASA=$HOME
P="animacoes aptrapido atalhojogo atalhoxray bandeja bootlimpo cacheram compositor cpu cpubat cpufixo=desempenho:cpufixooff cpufixo=economia:cpufixooff ddcnvidia disco dns dnsusar=google:dnsoff earlyoom firefox firewall gamemode grub guardiao harpyram hwpboost initramfs jogosgpu lazytime mangohud=completo:mangohudoff manutencao memfluida memoria mglru ntsync nvmeapst openrgb preempt preload priojogo psd rede redeplus regras rgbenergia shadercache temphist tlp tmpram trimauto desfragsemanal:desfragautooff ventoinhas videogpu wifi zram zswap"
if [ "${1:-}" = --desfazer ]; then PARES=$(for i in $P; do echo "${i%%:*}"; done | tr '\n' ' '); export PARES; cp -a "$T/base" "$T/x"
    caixa "$T/x" 'for p in $PARES; do roda "$p" >/dev/null; done; echo "ligados: $(foto | grep -c "otimizador")  arquivos do app"
        /tmp/app/otimizador-mint.sh --perfil 16gb --reverter </dev/null 2>&1 | sed "s/\x1b\[[0-9;]*m//g" | grep -E "falhou\]|: linha |command not found" | grep -v "/sys/\|/proc/" | head
        echo "sobrou depois de desfazer tudo:"; foto | grep -i "otimizador\|control-center" | grep -v "/otimizador-mint/app/\|ventoinhas-placa" | head -20'; exit; fi
if [ "${1:-}" = --cruzado ]; then PARES=$(for i in $P; do case $i in *:*) echo "$i" ;; *) echo "$i:${i}off" ;; esac; done | grep -v "^cpufixo=economia\|^dns:" | tr '\n' ' '); export PARES; cruzado; exit; fi
[ $# -gt 0 ] && P="$*"
for i in $P; do case $i in *:*) echo "${i%%:*} ${i#*:}" ;; *) echo "$i ${i}off" ;; esac; done | xargs -P 6 -L1 bash -c 'um "$1" "$2"' _
