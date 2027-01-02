#!/usr/bin/env bash
# =====================================================================
#  Control Center - limpeza e otimização para Linux Mint 22.x XFCE
#  Perfis: 2gb (bem fracas), 4gb (fracas), 8gb (uso normal), 16gb e 32gb (32 GB ou mais). Detecta sozinho.
#
#  Uso:
#    ./otimizador-mint.sh                  # detecta a RAM e escolhe o perfil
#    ./otimizador-mint.sh --perfil 4gb     # força o perfil de 4 GB
#    ./otimizador-mint.sh --perfil 8gb     # força o perfil de 8 GB
#    ./otimizador-mint.sh --perfil 16gb    # força o perfil de 16 GB (também 2gb e 32gb)
#    ./otimizador-mint.sh --simular        # só mostra o que faria
#    ./otimizador-mint.sh --executar "apt cache zram"   # sem menu (usado pela janela gráfica)
#    ./otimizador-mint.sh --reverter [--purgar]         # desfaz sem menu
#    ./otimizador-mint.sh --desinstalar [--purgar] [--manter-ajustes]  # remove o app
#    ./otimizador-mint.sh --atualizar                  # baixa e instala a versão nova
# =====================================================================
set -u

VERSAO="1.69"
APP="Control Center"
APP_ANTIGO="Otimizador Mint XFCE"     # arquivos gerados antes da troca de nome
SIMULAR=0
PERFIL=""
SEM_MENU=0          # 1 = chamado pela interface gráfica / linha de comando
EXECUTAR=""
SERVICOS=""
REVERTER=0
PURGAR=0
AUTOMATICO=0        # 1 = rodado pelo agendamento semanal (avisa com notificação)
DESINSTALAR=0
PLANO_APPS=""       # plano da página "Desinstalar programas"
ATUALIZAR=0
MANTER_AJUSTES=0    # 1 = desinstala o app mas deixa as otimizações aplicadas
CONFIRMADO=0        # 1 = o usuário já confirmou (não pergunta de novo)
GUARDIAO=0          # 1 = rodado pelo guardião (root, sem janela): reaplica o que parou de valer

# ---------- argumentos ----------
while [ $# -gt 0 ]; do
    case "$1" in
        --perfil) PERFIL="${2:-}"; shift 2 ;;
        --perfil=*) PERFIL="${1#*=}"; shift ;;
        --simular|-n) SIMULAR=1; shift ;;
        --executar) EXECUTAR="${2:-}"; SEM_MENU=1; shift 2 ;;
        --reverter) REVERTER=1; SEM_MENU=1; shift ;;
        --servicos) SERVICOS="${2:-}"; SEM_MENU=1; shift 2 ;;
        --purgar) PURGAR=1; shift ;;
        --desinstalar) DESINSTALAR=1; SEM_MENU=1; shift ;;
        --desinstalar-apps) PLANO_APPS="${2:-}"; SEM_MENU=1; shift 2 ;;
        --atualizar) ATUALIZAR=1; shift ;;
        --manter-ajustes) MANTER_AJUSTES=1; shift ;;
        --automatico) AUTOMATICO=1; shift ;;
        --guardiao) GUARDIAO=1; shift ;;
        --autorizar) AUTORIZAR=1; SEM_MENU=1; shift ;;
        -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
        *) echo "Opção desconhecida: $1"; exit 1 ;;
    esac
done

if [ "$(id -u)" -eq 0 ] && [ "$GUARDIAO" -eq 0 ]; then
    echo "Não rode com sudo. Rode como seu usuário: a senha será pedida quando precisar."
    exit 1
fi

# ---------- atualizar o próprio app (sem senha: ele fica na pasta do usuário) ----------
atualizar_app() {
    local site="${OTIMIZADOR_SITE:-https://otimizador-mint.onrender.com}" info nova sha zip tmp pasta
    echo "Procurando atualização em ${site#*//} (o site pode levar até 30 s para acordar)..."
    if info=$(curl -fsSL --max-time 90 "$site/versao" 2>/dev/null); then
        nova=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["versao"])' <<<"$info")
        sha=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["sha256"])' <<<"$info")
        zip=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["zip"])' <<<"$info")
    else
        echo "O site não respondeu; olhando o GitHub..."
        nova=$(curl -fsSL --max-time 30 "https://raw.githubusercontent.com/FelipeHerrmann/otimizador-mint/main/otimizador-mint/otimizador-mint.sh" 2>/dev/null \
               | sed -n 's/^VERSAO="\([^"]*\)"/\1/p' | head -1)
        sha=""; zip="https://codeload.github.com/FelipeHerrmann/otimizador-mint/zip/refs/heads/main"
    fi
    [ -n "$nova" ] || { echo "Sem resposta do site nem do GitHub. Confira a internet."; return 1; }
    if [ "$(printf '%s\n%s\n' "$VERSAO" "$nova" | sort -V | tail -1)" = "$VERSAO" ]; then
        echo "Você já tem a versão mais nova ($VERSAO)."; return 0
    fi
    echo "Versão $nova disponível (você tem a $VERSAO). Baixando..."
    tmp=$(mktemp -d); trap 'rm -rf "$tmp"' RETURN
    curl -fsSL --max-time 180 -o "$tmp/pacote.zip" "$zip" || { echo "Não consegui baixar."; return 1; }
    if [ -n "$sha" ] && [ "$(sha256sum "$tmp/pacote.zip" | cut -d' ' -f1)" != "$sha" ]; then
        echo "O arquivo baixado não confere com o do site (SHA-256). Nada foi instalado."; return 1
    fi
    python3 -m zipfile -e "$tmp/pacote.zip" "$tmp/x" || { echo "Pacote corrompido."; return 1; }
    pasta=$(dirname "$(find "$tmp/x" -path '*otimizador-mint/instalar.sh' | head -1)")
    [ -f "$pasta/otimizador-mint.sh" ] || { echo "Pacote incompleto. Nada foi instalado."; return 1; }
    bash "$pasta/instalar.sh" && echo "Pronto: atualizado para a versão $nova."
}
if [ "$ATUALIZAR" -eq 1 ]; then atualizar_app; exit $?; fi

DEPS="sudo"; [ "$SEM_MENU" -eq 0 ] && DEPS="whiptail sudo"
for dep in $DEPS; do
    command -v "$dep" >/dev/null || { echo "Falta o programa: $dep"; exit 1; }
done

# ---------- detecção do sistema ----------
MEM_KB=$(awk '/MemTotal/ {print $2}' /proc/meminfo)
MEM_GB=$(( (MEM_KB + 524288) / 1048576 ))
if [ -z "$PERFIL" ]; then
    if [ "$MEM_KB" -le 3000000 ]; then PERFIL="2gb"
    elif [ "$MEM_KB" -le 6000000 ]; then PERFIL="4gb"
    elif [ "$MEM_KB" -le 12000000 ]; then PERFIL="8gb"
    elif [ "$MEM_KB" -le 24000000 ]; then PERFIL="16gb"
    else PERFIL="32gb"; fi
fi
case "$PERFIL" in 2gb|4gb|8gb|16gb|32gb) ;; *) echo "Perfil inválido: $PERFIL (use 2gb, 4gb, 8gb, 16gb ou 32gb)"; exit 1 ;; esac
pouca_ram() { [ "$PERFIL" = 2gb ] || [ "$PERFIL" = 4gb ]; }

TEM_BATERIA=0
ls /sys/class/power_supply/BAT* >/dev/null 2>&1 && TEM_BATERIA=1

DISCO_RAIZ=$(lsblk -no PKNAME "$(findmnt -no SOURCE /)" 2>/dev/null | head -1)
# máquina virtual: o disco e o processador são do hospedeiro (agendador, TRIM, energia ficam com ele)
VIRT=$(systemd-detect-virt 2>/dev/null) || VIRT=none
TIPO_DISCO="SSD"
case "$DISCO_RAIZ" in nvme*) TIPO_DISCO="NVMe" ;; mmcblk*) TIPO_DISCO="eMMC" ;; esac
if [ -n "$DISCO_RAIZ" ] && [ "$(cat "/sys/block/$DISCO_RAIZ/queue/rotational" 2>/dev/null)" = "1" ]; then
    TIPO_DISCO="HD"
fi
case "$DISCO_RAIZ" in vd*|xvd*) TIPO_DISCO="Virtual" ;; esac
[ "$VIRT" != none ] && TIPO_DISCO="Virtual"
# placa de vídeo: 0x8086 Intel, 0x1002 AMD, 0x10de NVIDIA
GPU_FAB=$(cat /sys/class/drm/card[0-9]*/device/vendor 2>/dev/null | sort -u | tr '\n' ' ')
GPU_DRV=$(for d in /sys/class/drm/card[0-9]*/device/driver; do basename "$(readlink -f "$d")"; done 2>/dev/null | sort -u | tr '\n' ' ')

DISTRO=$(. /etc/os-release && echo "$PRETTY_NAME")
LOG_DIR="$HOME/.local/share/otimizador-mint"
LOG="$LOG_DIR/otimizador-$(date +%Y%m%d-%H%M%S).log"
BACKUP_DIR="/var/backups/otimizador-mint"
# "zz" no nome: o arquivo é lido por último e ganha de outros ajustes (ex.: 99-swappiness.conf)
SYSCTL_FILE="/etc/sysctl.d/99-zz-otimizador-mint.conf"
SYSCTL_ANTIGO="/etc/sysctl.d/99-otimizador-mint.conf"
UDEV_FILE="/etc/udev/rules.d/60-otimizador-iosched.rules"
MODULO_FILE="/etc/modules-load.d/otimizador-bfq.conf"
mkdir -p "$LOG_DIR"
# guarda só os 40 logs mais recentes (cada execução cria um)
ls -1t "$LOG_DIR"/otimizador-*.log 2>/dev/null | tail -n +41 | while IFS= read -r velho; do rm -f -- "$velho"; done

# ---------- utilidades ----------
log()   { echo -e "$*" | tee -a "$LOG"; }
titulo(){ log "\n\e[1;32m==> $*\e[0m"; }
aviso() { log "\e[1;33m[aviso]\e[0m $*"; }

# sem terminal (janela gráfica) a senha é pedida numa janelinha do zenity
SUDO=(sudo)
if [ "$GUARDIAO" -eq 1 ]; then
    SUDO=()          # o guardião já roda como root
elif [ "$SEM_MENU" -eq 1 ] && ! [ -t 0 ]; then
    ASKPASS="$LOG_DIR/askpass.sh"
    printf '#!/bin/sh\nexec zenity --password --title="Control Center - senha de administrador"\n' >"$ASKPASS"
    chmod 700 "$ASKPASS"
    export SUDO_ASKPASS="$ASKPASS"
    SUDO=(sudo -A)
fi

# senha de administrador: pedida no máximo uma vez a cada 30 minutos.
# Sem isto, cada clique na janela abre um processo novo, e o sudo (sem terminal) guarda a
# autorização só para aquele processo: a senha voltava a ser pedida a cada ajuste.
# A regra abaixo faz o sudo lembrar da senha para o usuário inteiro por 30 minutos.
SUDO_REGRA="/etc/sudoers.d/otimizador-mint"
SUDO_MINUTOS=30
pedir_senha() {
    { [ "$SIMULAR" -eq 1 ] || [ "$GUARDIAO" -eq 1 ]; } && return 0
    # já liberado: sudo sem senha, ou senha digitada há menos de 30 minutos
    sudo -n true 2>/dev/null && return 0
    local pw="" tentativa
    for tentativa in 1 2 3; do
        if [ "${SUDO[*]}" = "sudo" ]; then
            read -rsp "Digite sua senha (necessária para mexer no sistema): " pw </dev/tty || return 1; echo >/dev/tty
        else
            local msg="Digite a sua senha para o Control Center mexer no sistema.\nEla fica valendo por $SUDO_MINUTOS minutos."
            [ "$tentativa" -gt 1 ] && msg="Senha incorreta. Tente de novo."
            pw=$(zenity --password --title="Control Center - senha de administrador" --text="$msg" 2>/dev/null) || return 1
        fi
        if printf '%s\n' "$pw" | sudo -S -p '' -v 2>/dev/null; then
            sudo_lembrar "$pw"; pw=""
            return 0
        fi
    done
    pw=""
    return 1
}
# grava a regra (uma vez só) e já deixa a senha valendo nela
sudo_lembrar() {
    [ -f "$SUDO_REGRA" ] && return 0
    local tmp; tmp=$(mktemp)
    printf '# Control Center: lembra a senha de administrador por %s minutos, para a janela\n# não pedir a senha de novo a cada ajuste. Sai junto com a desinstalação do app.\nDefaults:%s timestamp_type=global, timestamp_timeout=%s\n' \
        "$SUDO_MINUTOS" "$USER" "$SUDO_MINUTOS" >"$tmp"
    if visudo -cqf "$tmp" >/dev/null 2>&1 && sudo -n install -m 440 -o root -g root "$tmp" "$SUDO_REGRA" 2>/dev/null; then
        # a autorização de antes era só deste processo: refaz já no modo novo (sem perguntar de novo)
        printf '%s\n' "$1" | sudo -S -p '' -v 2>/dev/null
    fi
    rm -f "$tmp"
    return 0
}
# só pede a senha (a janela usa antes de ações que rodam como root fora deste script, como o autoteste do disco)
if [ "${AUTORIZAR:-0}" -eq 1 ]; then pedir_senha; exit $?; fi

# saída dos comandos: no menu vai só para o log; na janela gráfica aparece ao vivo
saida() {
    if [ "$SEM_MENU" -eq 1 ]; then "$@" 2>&1 | tee -a "$LOG"; return "${PIPESTATUS[0]}"
    else "$@" >>"$LOG" 2>&1; fi
}
# roda comando como usuário
# falhas são anotadas para o resumo final (a janela mostra "concluído com problemas")
ITEM_ATUAL="geral"
FALHAS=()
falhou() { FALHAS+=("$ITEM_ATUAL|$*"); log "\e[1;31m[falhou]\e[0m $*"; return 1; }
run() {
    if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] $*"; return 0; fi
    saida "$@" || falhou "$*"
}
# roda comando como root
root() {
    if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] sudo $*"; return 0; fi
    local cmd=("$@")
    if [ "$1" = "apt-get" ]; then
        # sem terminal ninguém responde "manter ou trocar o arquivo de configuração?":
        # mantém sempre a versão que já existe (a do otimizador)
        cmd=(apt-get -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold "${@:2}")
    fi
    saida "${SUDO[@]}" env DEBIAN_FRONTEND=noninteractive "${cmd[@]}" || falhou "$*"
}
# atualização do sistema interrompida no meio trava qualquer instalação
dpkg_interrompido() {
    [ -n "$(ls -A /var/lib/dpkg/updates 2>/dev/null)" ] && return 0
    # algum pacote em estado intermediário (desempacotado, meio instalado, meio configurado...)
    dpkg-query -W -f='${Status}\n' 2>/dev/null | grep -qvE ' (installed|config-files|not-installed)$'
}
consertar_dpkg() {
    dpkg_interrompido || return 0
    titulo "Consertando uma atualização do sistema que foi interrompida"
    log "  (sem isso nenhum programa consegue ser instalado)"
    root dpkg --force-confdef --force-confold --configure -a
    root apt-get -f install -y
}
# grava um arquivo do sistema (conteúdo vem do stdin)
grava_root() {
    local destino="$1" conteudo
    conteudo=$(cat)
    if [ "$SIMULAR" -eq 1 ]; then
        log "  [simulação] gravaria $destino:"; log "$(sed 's/^/      /' <<<"$conteudo")"; return 0
    fi
    printf '%s\n' "$conteudo" | "${SUDO[@]}" tee "$destino" >/dev/null || falhou "gravar $destino"
}
backup() {
    [ -f "$1" ] || return 0
    root mkdir -p "$BACKUP_DIR"
    [ -f "$BACKUP_DIR/$(basename "$1").orig" ] || root cp -a "$1" "$BACKUP_DIR/$(basename "$1").orig"
}
instalar() {
    local faltando=()
    for p in "$@"; do
        dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q ' installed$' || faltando+=("$p")
    done
    [ ${#faltando[@]} -eq 0 ] && { log "  já instalado: $*"; return 0; }
    log "  instalando: ${faltando[*]}"
    root apt-get install -y "${faltando[@]}"
}
fmt_bytes() { numfmt --to=iec --suffix=B "${1:-0}"; }
espaco_livre_mb() { df -Pm / | awk 'NR==2 {print $4}'; }
tamanho() { du -sh "$1" 2>/dev/null | cut -f1; }
apt_atualizado=0
apt_update() { [ $apt_atualizado -eq 1 ] && return; root apt-get update; apt_atualizado=1; }

# ======================= LIMPEZA =======================
limpa_apt() {
    titulo "Limpando pacotes do APT (cache, órfãos, configs residuais)"
    root apt-get autoremove --purge -y
    root apt-get autoclean -y
    root apt-get clean
    local residuos
    residuos=$(dpkg -l | awk '/^rc/ {print $2}')
    if [ -n "$residuos" ]; then
        log "  removendo configs residuais: $(echo $residuos)"
        # shellcheck disable=SC2086
        root apt-get purge -y $residuos
    fi
}

limpa_journal() {
    local limite="200M"; [ "$PERFIL" = "4gb" ] && limite="100M"; [ "$PERFIL" = "2gb" ] && limite="50M"
    titulo "Reduzindo logs do sistema (journal) para no máximo $limite / 2 semanas"
    root journalctl --vacuum-time=2weeks --vacuum-size="$limite"
    # deixa o limite permanente
    root mkdir -p /etc/systemd/journald.conf.d
    grava_root /etc/systemd/journald.conf.d/99-otimizador-mint.conf <<EOF
[Journal]
SystemMaxUse=$limite
EOF
    root systemctl restart systemd-journald
}

# ---- cache SELETIVO: nunca apaga tudo, só o que não é usado há muito tempo ----
DIAS_CACHE=30
# caches que NUNCA são apagados: o sistema demora para recriar (shaders da placa de
# vídeo, fontes, ícones, sessões). Navegadores e miniaturas têm tratamento próprio.
PROTEGIDOS="mesa_shader_cache mesa_shader_cache_db nvidia radv_builtin_shaders fontconfig
 gstreamer-1.0 gtk-3.0 gtk-4.0 xfce4 sessions ibus thumbnails mozilla google-chrome
 chromium BraveSoftware microsoft-edge vscode-cpptools"
LIBERADO_CACHE=0

# apaga_antigos DIAS PASTA [filtros do find]: apaga só arquivos sem uso há DIAS dias
apaga_antigos() {
    local dias="$1" dir="$2"; shift 2
    [ -d "$dir" ] || return 0
    local lista qtd bytes
    lista=$(find "$dir" -xdev "$@" -type f -atime +"$dias" -printf '%s\n' 2>/dev/null)
    qtd=$(grep -c . <<<"$lista"); bytes=$(awk '{s+=$1} END {print s+0}' <<<"$lista")
    [ "$qtd" -eq 0 ] && return 0
    log "  ${dir/#$HOME/\~}: $qtd arquivos sem uso há mais de $dias dias ($(fmt_bytes "$bytes"))"
    LIBERADO_CACHE=$(( LIBERADO_CACHE + bytes ))
    [ "$SIMULAR" -eq 1 ] && return 0
    # -print0 | rm em vez de -delete: o -delete desliga o -prune (que protege pastas)
    find "$dir" -xdev "$@" -type f -atime +"$dias" -print0 2>/dev/null | xargs -0 -r rm -f --
}

# miniaturas: só as de arquivos que não existem mais, ou sem uso há 90 dias
limpa_miniaturas() {
    local d="$HOME/.cache/thumbnails" res qtd bytes
    [ -d "$d" ] || return 0
    res=$(python3 - "$d" "$SIMULAR" <<'PY'
import os, struct, sys, time, urllib.parse
base, simular = sys.argv[1], sys.argv[2] == "1"
limite = time.time() - 90 * 86400
qtd = tam = 0
def uri_de(caminho):
    try:
        with open(caminho, "rb") as f:
            if f.read(8) != b"\x89PNG\r\n\x1a\n":
                return None
            while True:
                cab = f.read(8)
                if len(cab) < 8:
                    return None
                n, tipo = struct.unpack(">I4s", cab)
                if tipo in (b"IDAT", b"IEND"):
                    return None
                dados = f.read(n); f.read(4)
                if tipo == b"tEXt":
                    k, _, v = dados.partition(b"\0")
                    if k == b"Thumb::URI":
                        return v.decode("utf-8", "replace")
    except OSError:
        return None
for raiz, _, arqs in os.walk(base):
    for a in arqs:
        c = os.path.join(raiz, a)
        try:
            st = os.stat(c)
        except OSError:
            continue
        apagar = st.st_atime < limite
        if not apagar:
            uri = uri_de(c)
            if uri and uri.startswith("file://"):
                alvo = urllib.parse.unquote(uri[7:])
                # arquivos de pendrive/HD externo podem só estar desconectados
                if not alvo.startswith(("/media/", "/mnt/", "/run/media/")) and not os.path.exists(alvo):
                    apagar = True
        if apagar:
            qtd += 1; tam += st.st_size
            if not simular:
                try: os.remove(c)
                except OSError: pass
print(qtd, tam)
PY
)
    qtd=${res% *}; bytes=${res#* }
    [ "${qtd:-0}" -gt 0 ] 2>/dev/null || { log "  miniaturas: nada para apagar"; return 0; }
    log "  miniaturas: $qtd de fotos/arquivos que não existem mais ou sem uso há 90+ dias ($(fmt_bytes "$bytes"))"
    LIBERADO_CACHE=$(( LIBERADO_CACHE + bytes ))
}

limpa_cache_usuario() {
    titulo "Limpando só o cache VELHO (sem uso há $DIAS_CACHE+ dias) - o cache em uso fica"
    LIBERADO_CACHE=0
    limpa_miniaturas

    # Firefox: só entradas velhas do cache de páginas (nunca o perfil nem shaders)
    if pgrep -x firefox >/dev/null || pgrep -f firefox-bin >/dev/null; then
        aviso "Firefox aberto: cache dele foi pulado (feche e rode de novo)."
    else
        local d
        for d in "$HOME"/.cache/mozilla/firefox/*/cache2/entries; do apaga_antigos "$DIAS_CACHE" "$d"; done
    fi

    # Chrome e parecidos: só entradas velhas de Cache e Code Cache.
    # GPUCache/ShaderCache e os arquivos de índice nunca são tocados.
    local par nav proc perfil
    for par in google-chrome:chrome chromium:chromium BraveSoftware/Brave-Browser:brave microsoft-edge:msedge; do
        nav=${par%%:*}; proc=${par##*:}
        [ -d "$HOME/.cache/$nav" ] || continue
        if pgrep -x "$proc" >/dev/null; then
            aviso "$nav aberto: cache dele foi pulado (feche e rode de novo)."; continue
        fi
        for perfil in "$HOME/.cache/$nav"/*/; do
            apaga_antigos "$DIAS_CACHE" "${perfil}Cache" -regextype posix-extended -regex '.*/[0-9a-f]{16}_([0-9]+|s)'
            apaga_antigos "$DIAS_CACHE" "${perfil}Code Cache" -regextype posix-extended -regex '.*/[0-9a-f]{16}_([0-9]+|s)'
        done
    done

    # demais apps em ~/.cache (pip, yarn, etc.), exceto os protegidos
    local prune=() p
    for p in $PROTEGIDOS; do prune+=(-path "$HOME/.cache/$p" -o); done
    unset 'prune[${#prune[@]}-1]'
    apaga_antigos "$DIAS_CACHE" "$HOME/.cache" \( "${prune[@]}" \) -prune -o -path "$HOME/.cache/*/*"
    apaga_antigos 60 "$HOME/.npm/_cacache"

    log "  Total do cache velho: $(fmt_bytes "$LIBERADO_CACHE") (protegidos: shaders, fontes, ícones, sessões)"
}

# ---- navegadores: compacta os bancos de dados (histórico, favoritos...) ----
limpa_navegadores() {
    titulo "Compactando os bancos de dados dos navegadores (histórico, favoritos, cookies)"
    local res
    res=$(python3 - "$HOME" "$SIMULAR" <<'PY'
import glob, os, sqlite3, subprocess, sys
casa, simular = sys.argv[1], sys.argv[2] == "1"
def aberto(*nomes):
    for n in nomes:
        if subprocess.run(["pgrep", "-x", n], capture_output=True).returncode == 0:
            return True
    return False
alvos = []
if aberto("firefox", "firefox-bin"):
    print("AVISO Firefox aberto: pulado (feche e rode de novo).")
else:
    for base in (".mozilla/firefox", ".config/mozilla/firefox", "snap/firefox/common/.mozilla/firefox"):
        alvos += glob.glob(os.path.join(casa, base, "*", "*.sqlite"))
for pasta, proc in ((".config/google-chrome", "chrome"), (".config/chromium", "chromium"),
                    (".config/BraveSoftware/Brave-Browser", "brave"), (".config/microsoft-edge", "msedge")):
    if not os.path.isdir(os.path.join(casa, pasta)):
        continue
    if aberto(proc):
        print(f"AVISO {pasta.split('/')[-1]} aberto: pulado (feche e rode de novo).")
        continue
    for perfil in glob.glob(os.path.join(casa, pasta, "*")):
        for nome in ("History", "Favicons", "Web Data", "Top Sites", "Shortcuts"):
            c = os.path.join(perfil, nome)
            if os.path.isfile(c):
                alvos.append(c)
antes = depois = n = 0
for c in alvos:
    try:
        t = os.path.getsize(c)
        if simular:
            antes += t; depois += t; n += 1
            continue
        con = sqlite3.connect(c, timeout=2)
        con.execute("VACUUM")
        con.close()
        antes += t; depois += os.path.getsize(c); n += 1
    except Exception:
        pass
print(f"RES {n} {antes} {depois}")
PY
)
    local linha n antes depois
    while read -r linha; do
        case "$linha" in
            AVISO*) aviso "${linha#AVISO }" ;;
            RES*) read -r _ n antes depois <<<"$linha" ;;
        esac
    done <<<"$res"
    if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] compactaria $n bancos ($(fmt_bytes "${antes:-0}"))"; return 0; fi
    log "  $n bancos compactados: $(fmt_bytes "${antes:-0}") -> $(fmt_bytes "${depois:-0}") (navegador abre e busca mais rápido)"
}

# ---- limpeza profunda: todo o lixo, de qualquer idade (a lista de pastas fica no limpeza_profunda.py) ----
PROFUNDA_USUARIO="apps navegadores electron miniaturas flatpakcache programacao steam logsusuario lixeira"
PROFUNDA_SISTEMA="coredumps logsgirados"
otim_profunda() {   # otim_profunda [cat,cat,...]   (sem lista: tudo)
    local escolha=",${1:-tudo}," prog usu="" sis="" c linha total=0
    quer() { [[ "$escolha" == *",tudo,"* || "$escolha" == *",$1,"* ]]; }
    prog="$(dirname "$(readlink -f "$0")")/limpeza_profunda.py"
    [ -f "$prog" ] || { falhou "não achei o limpeza_profunda.py ao lado do script"; return 1; }
    titulo "Limpeza profunda: todo o lixo, de qualquer idade (shaders, fontes, senhas e histórico ficam)"
    for c in $PROFUNDA_USUARIO; do quer "$c" && usu+="$c,"; done
    for c in $PROFUNDA_SISTEMA; do quer "$c" && sis+="$c,"; done
    if [ "$SIMULAR" -eq 1 ]; then
        [ -n "$usu" ] && python3 -I "$prog" --previa "$usu" | tee -a "$LOG"
        [ -n "$sis" ] && sudo -n python3 -I "$prog" --previa "$sis" --sistema 2>/dev/null | tee -a "$LOG"
    else
        while read -r linha; do
            case "$linha" in @@LIMPO*) total=$(( total + ${linha#@@LIMPO } )) ;; *) log "$linha" ;; esac
        done < <( [ -n "$usu" ] && python3 -I "$prog" --apagar "$usu"
                  [ -n "$sis" ] && sudo -n python3 -I "$prog" --apagar "$sis" --sistema )
        log "  Arquivos apagados: $(fmt_bytes "$total")"
    fi
    if quer journal; then
        titulo "Logs do sistema (journal): fica só o dos últimos 3 dias"
        root journalctl --vacuum-time=3d
    fi
    quer apt && limpa_apt
    quer kernels && limpa_kernels
    quer flatpak && limpa_flatpak
    quer temp && limpa_temporarios
    quer compactar && limpa_navegadores
    return 0
}

limpa_lixeira() {
    titulo "Esvaziando a lixeira ($(tamanho "$HOME/.local/share/Trash") ) - não dá para desfazer"
    run rm -rf "$HOME/.local/share/Trash/files" "$HOME/.local/share/Trash/info"
    run mkdir -p "$HOME/.local/share/Trash/files" "$HOME/.local/share/Trash/info"
}

limpa_flatpak() {
    command -v flatpak >/dev/null || return 0
    titulo "Removendo runtimes Flatpak que não são mais usados"
    run flatpak uninstall --unused -y
    root flatpak uninstall --system --unused -y
}

limpa_temporarios() {
    titulo "Apagando relatórios de crash e temporários com mais de 7 dias"
    [ -d /var/crash ] && root find /var/crash -type f -delete
    root find /var/tmp -mindepth 1 -type f -atime +7 -delete
}

limpa_kernels() {
    titulo "Removendo kernels antigos (mantém o atual e o anterior, por segurança)"
    local atual versoes anterior="" v remover=() base pacotes
    atual=$(uname -r)
    versoes=$(dpkg-query -W -f='${Package} ${db:Status-Abbrev}\n' 'linux-image-[0-9]*' 2>/dev/null \
              | awk '$2 ~ /^ii/ {sub("linux-image-", "", $1); print $1}' | sort -V)
    for v in $versoes; do
        dpkg --compare-versions "$v" lt "$atual" && anterior="$v"
    done
    for v in $versoes; do
        [ "$v" = "$atual" ] && continue
        [ "$v" = "$anterior" ] && continue
        dpkg --compare-versions "$v" gt "$atual" && continue   # kernel novo esperando reinício
        base=${v%-generic}; base=${base%-lowlatency}
        pacotes=$(dpkg-query -W -f='${Package} ${db:Status-Abbrev}\n' "linux-*-$base" "linux-*-$base-*" 2>/dev/null \
                  | awk '$2 ~ /^ii/ {print $1}')
        remover+=($pacotes)
    done
    log "  em uso: $atual   |   reserva: ${anterior:-nenhum}"
    if [ ${#remover[@]} -eq 0 ]; then log "  nenhum kernel antigo para remover"; return 0; fi
    log "  removendo: ${remover[*]}"
    root apt-get purge -y "${remover[@]}"
}

otim_timeshift() {
    titulo "Criando ponto de restauração no Timeshift (para voltar atrás se algo der errado)"
    command -v timeshift >/dev/null || { aviso "Timeshift não está instalado: pulando."; return 0; }
    if [ ! -f /etc/timeshift/timeshift.json ]; then
        aviso "Timeshift ainda não foi configurado. Abra o Timeshift pelo menu uma vez, escolha o disco e rode de novo. Pulando."
        return 0
    fi
    root timeshift --create --comments "Antes do Control Center" --scripted
}

# serviços que podem ser desligados com segurança (chave -> unidades do systemd)
unidades_servico() {
    case "$1" in
        bluetooth)   echo "bluetooth.service blueman-mechanism.service" ;;
        ananicy)     echo "ananicy.service" ;;
        impressao)   echo "cups.service cups.socket cups.path cups-browsed.service" ;;
        modem)       echo "ModemManager.service" ;;
        avahi)       echo "avahi-daemon.service avahi-daemon.socket" ;;
        kerneloops)  echo "kerneloops.service" ;;
        espera-rede) echo "NetworkManager-wait-online.service" ;;
        mongodb)     echo "mongod.service" ;;
        apache)      echo "apache2.service" ;;
        nginx)       echo "nginx.service" ;;
        mysql)       echo "mysql.service mariadb.service" ;;
        postgresql)  echo "postgresql.service" ;;
        redis)       echo "redis-server.service" ;;
        docker)      echo "docker.service docker.socket containerd.service" ;;
        *) return 1 ;;
    esac
}
ESTADO_SERVICOS="$LOG_DIR/servicos-desligados.txt"

# o ícone do Bluetooth (blueman) acorda o serviço no login: desliga/religa junto
blueman_autostart() {
    local oculto="$1" sis=/etc/xdg/autostart/blueman.desktop usr="$HOME/.config/autostart/blueman.desktop"
    [ -f "$sis" ] || return 0
    log "  ícone do Bluetooth no login (blueman): $([ "$oculto" = true ] && echo desligado || echo ligado)"
    [ "$SIMULAR" -eq 1 ] && return 0
    mkdir -p "$HOME/.config/autostart"
    [ -f "$usr" ] || cp "$sis" "$usr"
    if grep -q '^Hidden=' "$usr"; then sed -i "s/^Hidden=.*/Hidden=$oculto/" "$usr"
    else sed -i "/^\[Desktop Entry\]/a Hidden=$oculto" "$usr"; fi
}

# servicos "desligar:bluetooth ligar:impressao ..."
servicos() {
    titulo "Aplicando mudanças nos serviços"
    local par acao chave unidades u existentes
    for par in $1; do
        acao=${par%%:*}; chave=${par##*:}
        unidades=$(unidades_servico "$chave") || { aviso "serviço desconhecido: $chave"; continue; }
        existentes=()
        for u in $unidades; do
            systemctl list-unit-files "$u" --no-legend 2>/dev/null | grep -q . && existentes+=("$u")
        done
        [ ${#existentes[@]} -eq 0 ] && continue
        if [ "$acao" = "desligar" ]; then
            log "  desligando $chave: ${existentes[*]}"
            root systemctl disable --now "${existentes[@]}"
            grep -qx "$chave" "$ESTADO_SERVICOS" 2>/dev/null || { [ "$SIMULAR" -eq 1 ] || echo "$chave" >>"$ESTADO_SERVICOS"; }
            [ "$chave" = "bluetooth" ] && blueman_autostart true
        else
            log "  ligando $chave: ${existentes[*]}"
            root systemctl enable --now "${existentes[@]}"
            [ -f "$ESTADO_SERVICOS" ] && [ "$SIMULAR" -eq 0 ] && sed -i "/^$chave\$/d" "$ESTADO_SERVICOS"
            [ "$chave" = "bluetooth" ] && blueman_autostart false
        fi
    done
}

# ======================= NAVEGADOR =======================
navegador_aberto() { pgrep -x chrome >/dev/null || pgrep -x chromium >/dev/null || pgrep -x firefox >/dev/null || pgrep -x brave >/dev/null || pgrep -x navegador-leve >/dev/null; }

# o profile-sync-daemon não traz definição para o Brave nem para o Harpy: o app cria (nome -> pasta do perfil, processo)
PSD_EXTRAS="brave:BraveSoftware/Brave-Browser:brave navegador-leve:navegador-leve:navegador-leve"
psd_definicoes() {
    local def nome pasta proc
    for def in $PSD_EXTRAS; do
        IFS=: read -r nome pasta proc <<<"$def"
        [ -d "$HOME/.config/$pasta" ] || continue
        [ -f "/usr/share/psd/browsers/$nome" ] && grep -q "Gerado pelo" "/usr/share/psd/browsers/$nome" 2>/dev/null \
            && continue
        [ -f "/usr/share/psd/browsers/$nome" ] && continue          # o pacote já trouxe uma: fica a dele
        grava_root "/usr/share/psd/browsers/$nome" <<EOF
# Gerado pelo $APP: perfil do $( [ "$nome" = brave ] && echo Brave || echo Harpy ) no profile-sync-daemon
DIRArr[0]="\$XDG_CONFIG_HOME/$pasta"
PSNAME="$proc"
EOF
    done
}

# navegadores que o profile-sync-daemon sabe levar para a RAM
psd_navegadores() {
    local l=()
    [ -d "$HOME/.config/google-chrome" ] && l+=(google-chrome)
    [ -d "$HOME/.config/chromium" ] && l+=(chromium)
    [ -d "$HOME/.config/BraveSoftware/Brave-Browser" ] && l+=(brave)
    [ -f "$HOME/.mozilla/firefox/profiles.ini" ] && l+=(firefox)
    [ -d "$HOME/.config/navegador-leve" ] && l+=(navegador-leve)
    echo "${l[*]}"
}

PSD_LOGIND="/etc/systemd/logind.conf.d/otimizador-psd.conf"
psd_pasta() {   # pasta do perfil de cada navegador do psd
    case "$1" in
        google-chrome) echo "$HOME/.config/google-chrome" ;; chromium) echo "$HOME/.config/chromium" ;;
        brave) echo "$HOME/.config/BraveSoftware/Brave-Browser" ;; firefox) echo "$HOME/.mozilla/firefox" ;;
        navegador-leve) echo "$HOME/.config/navegador-leve" ;;
    esac
}
psd_tam() {     # MB do perfil; com o psd ligado a pasta vira um atalho para a RAM: mede o destino
    local d; d=$(psd_pasta "$1")
    [ -e "$d" ] || { echo 0; return; }
    du -sm "$(readlink -f "$d")" 2>/dev/null | cut -f1
}

otim_psd() {    # otim_psd [nav1,nav2,...]  (sem lista: todos os compatíveis)
    titulo "Levando o perfil dos navegadores para a RAM (profile-sync-daemon)"
    local todos navs="" n tam=0 run total usado psd_usado cap pct novo
    todos=" $(psd_navegadores) "
    if [ -n "${1:-}" ]; then
        for n in ${1//,/ }; do [[ "$todos" == *" $n "* ]] && navs+="$n "; done
    else
        navs=$todos
    fi
    navs=$(echo $navs)
    [ -z "$navs" ] && { aviso "Nenhum navegador compatível encontrado (Chrome, Chromium, Brave, Firefox ou Harpy)."; return 0; }
    for n in $navs; do tam=$(( tam + $(psd_tam "$n") )); done
    # o psd guarda o perfil em /run/user (RAM, 10% dela por padrão). O que ele já ocupa volta a ficar livre na
    # troca; deixa 30% da pasta para o resto do sistema.
    run="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
    read -r total usado <<<"$(df -m --output=size,used "$run" 2>/dev/null | tail -1)"
    psd_usado=$(du -sm "$run/psd" 2>/dev/null | cut -f1)
    total=${total:-0}; usado=${usado:-0}; psd_usado=${psd_usado:-0}
    cap=$(( total * 7 / 10 - (usado - psd_usado) ))
    log "  navegadores: $navs (perfis somam $tam MB; cabem $cap MB na pasta de memória do usuário)"
    if [ "$tam" -gt "$cap" ] && [ "$MEM_KB" -ge 7000000 ]; then
        pct=20; [ "$PERFIL" = 16gb ] || [ "$PERFIL" = 32gb ] && pct=25
        novo=$(( MEM_KB / 1024 * pct / 100 ))
        if [ $(( novo * 7 / 10 - (usado - psd_usado) )) -ge "$tam" ]; then
            log "  aumentando a pasta de memória do usuário de $total MB para $novo MB ($pct% da RAM; só usa o que ocupar)"
            grava_root "$PSD_LOGIND" <<EOF
# Gerado pelo $APP: espaço para o perfil dos navegadores na RAM (o padrão é 10% da RAM)
[Login]
RuntimeDirectorySize=$pct%
EOF
            root mount -o remount,size="${novo}M" "$run"
            cap=$(( novo * 7 / 10 - (usado - psd_usado) ))
        fi
    fi
    if [ "$tam" -gt "$cap" ]; then
        aviso "Os perfis escolhidos ($tam MB) não cabem na RAM deste PC ($cap MB): escolha menos navegadores."
        falhou "perfis de $tam MB passam do espaço ($cap MB)"; return 1
    fi
    if navegador_aberto && [ "$SIMULAR" -eq 0 ]; then
        falhou "feche os navegadores antes (inclusive o Harpy): eles não podem estar abertos na troca"; return 1
    fi
    apt_update
    instalar profile-sync-daemon rsync
    psd_definicoes
    if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] gravaria ~/.config/psd/psd.conf com BROWSERS=($navs)"; else
        mkdir -p "$HOME/.config/psd"
        cat >"$HOME/.config/psd/psd.conf" <<EOF
# Gerado pelo $APP
BROWSERS=($navs)
USE_OVERLAYFS="no"
USE_BACKUPS="yes"
BACKUP_LIMIT=3
EOF
    fi
    run systemctl --user daemon-reload
    run systemctl --user enable psd.service
    run systemctl --user restart psd.service          # restart: troca a lista de navegadores se já estava ligado
    [ "$SIMULAR" -eq 0 ] && log "  $(systemctl --user is-active psd.service 2>/dev/null): na RAM agora: $navs (salvo no disco a cada hora e ao desligar)"
}

otim_psdoff() {
    titulo "Devolvendo o perfil dos navegadores para o disco"
    if navegador_aberto && [ "$SIMULAR" -eq 0 ]; then
        falhou "feche o navegador antes de desativar"; return 1
    fi
    run systemctl --user disable --now psd.service
    log "  perfil sincronizado de volta para o disco"
}

# Firefox: espaça o salvamento da sessão e põe o cache na RAM (via user.js, reversível)
firefox_perfis() {
    local base ini linha
    for base in "$HOME/.mozilla/firefox" "$HOME/.config/mozilla/firefox" "$HOME/snap/firefox/common/.mozilla/firefox"; do
        ini="$base/profiles.ini"; [ -f "$ini" ] || continue
        while IFS= read -r linha; do
            linha=${linha#Path=}
            case "$linha" in /*) [ -d "$linha" ] && echo "$linha" ;; *) [ -d "$base/$linha" ] && echo "$base/$linha" ;; esac
        done < <(grep '^Path=' "$ini")
    done
}
firefox_bloco() {   # firefox_bloco ARQUIVO conteúdo-do-bloco
    local uj="$1/user.js"
    [ "$SIMULAR" -eq 1 ] && { log "  [simulação] ajustaria ${uj/#$HOME/\~}"; return 0; }
    [ -f "$uj" ] && sed -i '/^\/\/ >>> Otimizador Mint/,/^\/\/ <<< Otimizador Mint/d' "$uj"
    printf '%s\n' "// >>> Otimizador Mint" "$2" "// <<< Otimizador Mint" >>"$uj"
    log "  ${uj/#$HOME/\~} atualizado"
}
otim_firefox() {
    titulo "Firefox: menos gravações no disco (sessão a cada 1 min, cache na RAM)"
    local mem=524288
    case "$PERFIL" in 2gb) mem=65536 ;; 4gb) mem=131072 ;; 16gb) mem=1048576 ;; 32gb) mem=2097152 ;; esac
    local p achou=0
    while read -r p; do
        [ -n "$p" ] || continue; achou=1
        firefox_bloco "$p" "user_pref(\"browser.sessionstore.interval\", 60000);
user_pref(\"browser.cache.disk.enable\", false);
user_pref(\"browser.cache.memory.enable\", true);
user_pref(\"browser.cache.memory.capacity\", $mem);"
    done < <(firefox_perfis)
    [ $achou -eq 0 ] && { aviso "Nenhum perfil do Firefox encontrado."; return 0; }
    log "  vale a partir da próxima vez que o Firefox abrir"
}
otim_firefoxoff() {
    titulo "Firefox: voltando ao padrão"
    local p
    while read -r p; do
        [ -n "$p" ] || continue
        # o Firefox guarda as preferências: o bloco volta os valores padrão em vez de só sumir
        grep -q '^// >>> Otimizador Mint' "$p/user.js" 2>/dev/null || continue
        firefox_bloco "$p" "user_pref(\"browser.sessionstore.interval\", 15000);
user_pref(\"browser.cache.disk.enable\", true);
user_pref(\"browser.cache.memory.capacity\", -1);"
    done < <(firefox_perfis)
}

# ======================= ZSWAP (versão 1.12) =======================
# zswap: cache comprimido na RAM na frente do swap do disco. Páginas usadas ficam comprimidas na RAM, as frias
# vão para o disco. zram e zswap juntos desperdiçam CPU e prendem páginas frias na RAM: só um dos dois.
ZSWAP_GRUB="/etc/default/grub.d/99-otimizador-zswap.cfg"
ZSWAP_P="/sys/module/zswap/parameters"
swap_em_disco() { awk 'NR > 1 && $1 !~ /zram/ {print $1}' /proc/swaps; }
otim_zswap() {
    titulo "zswap: memória comprimida na frente do swap do disco (zstd, até 25% da RAM)"
    [ -d "$ZSWAP_P" ] || { falhou "este kernel não tem zswap"; return 1; }
    if [ -z "$(swap_em_disco)" ]; then
        falhou "não há swap no disco (arquivo ou partição): o zswap precisa de um. Use o zram no lugar"
        return 1
    fi
    local comp=zstd
    grep -qw zstd /proc/crypto 2>/dev/null || modinfo zstd >/dev/null 2>&1 || comp=lz4
    if systemctl is-enabled zramswap >/dev/null 2>&1 || grep -q zram /proc/swaps; then
        log "  o zram sai: os dois juntos prendem páginas frias na RAM e gastam CPU à toa"
        otim_zramoff
        [ "$SIMULAR" -eq 0 ] && [ -f "$ATIVADOS" ] && sed -i '/^zram|/d' "$ATIVADOS"
    fi
    root mkdir -p /etc/default/grub.d
    grava_root "$ZSWAP_GRUB" <<EOF
# Gerado pelo $APP: zswap ligado em todo boot
GRUB_CMDLINE_LINUX_DEFAULT="\$GRUB_CMDLINE_LINUX_DEFAULT zswap.enabled=1 zswap.compressor=$comp zswap.max_pool_percent=25"
EOF
    root update-grub
    # vale já, sem reiniciar
    root sh -c "echo $comp > $ZSWAP_P/compressor; echo 25 > $ZSWAP_P/max_pool_percent; echo Y > $ZSWAP_P/enabled"
    [ "$SIMULAR" -eq 0 ] && log "  agora: zswap $(cat $ZSWAP_P/enabled), $(cat $ZSWAP_P/compressor), swap no disco: $(swap_em_disco | tr '\n' ' ')"
}
otim_zswapoff() {
    [ -f "$ZSWAP_GRUB" ] || return 0
    titulo "zswap de volta ao padrão (desligado)"
    root rm -f "$ZSWAP_GRUB"
    root update-grub
    root sh -c "echo N > $ZSWAP_P/enabled"
}

# ======================= GUARDIÃO (versão 1.14) =======================
# Mantém os ajustes aplicados sem você precisar reaplicar: no boot e a cada 20 min confere o que está ligado e
# reaplica o que parou de valer (atualização do sistema, outro programa, troca de versão do app).
# Roda como root uma CÓPIA do app em /usr/local/lib (dono root): a pasta do usuário nunca é executada como root.
GUARDIAO_DIR="/usr/local/lib/otimizador-mint"
GUARDIAO_UNIT="/etc/systemd/system/otimizador-mint-guardiao"
SEM_GUARDIAO="$LOG_DIR/guardiao-desligado"
guardiao_instalar() {
    local quieto="${1:-}"
    [ -z "$quieto" ] && titulo "Manter os ajustes sempre aplicados (guardião)"
    local aqui; aqui=$(dirname "$(readlink -f "$0")")
    if [ ! -f "$aqui/otimizador-mint-gui.py" ]; then
        [ -z "$quieto" ] && falhou "não achei a janela do app ao lado do script"; return 0
    fi
    # a janela importa os módulos ao lado dela (ferramentas_gui.py e outros): o guardião leva todos
    local mudou=0 f
    cmp -s "$0" "$GUARDIAO_DIR/otimizador-mint.sh" || mudou=1
    for f in "$aqui"/*.py; do cmp -s "$f" "$GUARDIAO_DIR/$(basename "$f")" || mudou=1; done
    if [ -z "$quieto" ] || [ "$mudou" -eq 1 ] || [ ! -f "$GUARDIAO_UNIT.timer" ]; then
        [ -n "$quieto" ] && titulo "Guardião: mantém seus ajustes aplicados sozinho"
        root install -d -m 755 -o root -g root "$GUARDIAO_DIR"
        root install -m 755 -o root -g root "$(readlink -f "$0")" "$GUARDIAO_DIR/otimizador-mint.sh"
        root install -m 755 -o root -g root "$aqui"/*.py "$GUARDIAO_DIR/"
        grava_root "$GUARDIAO_UNIT.service" <<EOF
# Gerado pelo $APP: reaplica os ajustes que pararam de valer
[Unit]
Description=Control Center: mantém os ajustes aplicados
After=network-online.target NetworkManager.service

[Service]
Type=oneshot
Environment=HOME=$HOME
Nice=19
IOSchedulingClass=idle
ExecStart=/usr/bin/python3 $GUARDIAO_DIR/otimizador-mint-gui.py --guardiao
EOF
        grava_root "$GUARDIAO_UNIT.timer" <<EOF
# Gerado pelo $APP
[Unit]
Description=Control Center: confere os ajustes no boot e a cada 20 minutos

[Timer]
OnBootSec=90s
OnUnitActiveSec=20min
RandomizedDelaySec=60s

[Install]
WantedBy=timers.target
EOF
        root systemctl daemon-reload
        root systemctl enable --now otimizador-mint-guardiao.timer
        log "  confere no boot e a cada 20 min; reaplica sozinho o que parar de valer (sem pedir senha)"
    fi
    [ "$SIMULAR" -eq 0 ] && rm -f "$SEM_GUARDIAO"
    return 0
}
# a cópia do controle.py sai quando ninguém mais a usa
controle_se_sobrar() {
    [ -f "$REGRAS_UNIT" ] || [ -f "$GPU_UNIT" ] || { [ -d "$GUARDIAO_DIR/controle" ] && root rm -rf "$GUARDIAO_DIR/controle"; }
    [ -d "$GUARDIAO_DIR" ] && [ -z "$(ls -A "$GUARDIAO_DIR")" ] && root rmdir "$GUARDIAO_DIR"
    return 0
}
otim_guardiao() { guardiao_instalar; }
otim_guardiaooff() {
    [ "$SIMULAR" -eq 0 ] && touch "$SEM_GUARDIAO"     # não reinstala sozinho depois
    [ -f "$GUARDIAO_UNIT.timer" ] || [ -f "$GUARDIAO_DIR/otimizador-mint.sh" ] || return 0
    titulo "Guardião desligado: os ajustes continuam, mas ninguém reaplica sozinho"
    root systemctl disable --now otimizador-mint-guardiao.timer
    root rm -f "$GUARDIAO_UNIT.timer" "$GUARDIAO_UNIT.service"
    # a subpasta "controle" é do serviço de prioridade dos jogos e do limite da placa de vídeo: não é do guardião
    root find "$GUARDIAO_DIR" -mindepth 1 -maxdepth 1 ! -name controle -exec rm -rf {} +
    root rm -rf /var/lib/otimizador-mint
    controle_se_sobrar
    root systemctl daemon-reload
}

# ======================= OTIMIZAÇÃO =======================
otim_memoria() {
    # Com zram, swappiness alto é o recomendado: o kernel comprime páginas
    # na RAM em vez de travar. No perfil 4gb isso é ainda mais agressivo.
    local swappiness page_cluster pressure
    local escrita="vm.dirty_background_ratio=5
vm.dirty_ratio=10"
    case "$PERFIL" in
        # 2 GB: troca cedo para o zram e grava no disco em blocos pequenos (a RAM não pode acumular escrita)
        2gb) swappiness=180; pressure=100
             [ -f "$ZSWAP_GRUB" ] && swappiness=100
             escrita="vm.dirty_background_bytes=33554432
vm.dirty_bytes=134217728" ;;
        4gb) swappiness=180; pressure=100
             # 180 só faz sentido com o zram (troca para a RAM); com zswap o swap vai ao disco: 100 no máximo
             [ -f "$ZSWAP_GRUB" ] && swappiness=100 ;;
        8gb) swappiness=100; pressure=50 ;;
        # 16 GB: menos troca para o zram (sobra RAM) e limite de escrita em MB: 10% de 16 GB seriam
        # 1,6 GB acumulados antes de gravar, e o PC travaria por segundos ao copiar arquivos grandes
        16gb) swappiness=80; pressure=50
              escrita="vm.dirty_background_bytes=134217728
vm.dirty_bytes=536870912" ;;
        # 32 GB ou mais: quase nunca precisa trocar; blocos de escrita maiores, mas ainda em MB (sem travadas)
        32gb) swappiness=60; pressure=50
              escrita="vm.dirty_background_bytes=268435456
vm.dirty_bytes=1073741824" ;;
    esac
    page_cluster=0
    titulo "Ajustando memória virtual (perfil $PERFIL: swappiness=$swappiness)"
    [ -f "$SYSCTL_ANTIGO" ] && root rm -f "$SYSCTL_ANTIGO"
    local outro chave
    for outro in $(grep -lE '^ *vm\.(swappiness|vfs_cache_pressure|page-cluster|dirty_ratio|dirty_background_ratio)' \
                   /etc/sysctl.conf /etc/sysctl.d/*.conf 2>/dev/null); do
        [ "$outro" = "$SYSCTL_FILE" ] || [ "$outro" = "$SYSCTL_ANTIGO" ] && continue
        # guarda o original e comenta só as linhas de memória: fica um ajuste só, e o desligar devolve o seu
        chave="$BACKUP_DIR/sysctl-de-fora/$(echo "$outro" | tr / _)"
        log "  $outro também mexia na memória: guardado em $BACKUP_DIR e desativado (volta ao desligar)"
        root mkdir -p "$BACKUP_DIR/sysctl-de-fora"
        [ -f "$chave" ] || root cp -a "$outro" "$chave"
        root sed -i -E 's/^( *vm\.(swappiness|vfs_cache_pressure|page-cluster|dirty_ratio|dirty_background_ratio).*)/# desativado pelo Control Center: \1/' "$outro"
    done
    grava_root "$SYSCTL_FILE" <<EOF
# Gerado pelo $APP - perfil $PERFIL
# Valores pensados para uso junto com zram (swap comprimido na RAM).
vm.swappiness=$swappiness
vm.page-cluster=$page_cluster
vm.vfs_cache_pressure=$pressure
$escrita
EOF
    root sysctl --system
}

otim_zram() {
    local pct=50
    case "$PERFIL" in 2gb) pct=150 ;; 4gb) pct=100 ;; 16gb) pct=25 ;; 32gb) pct=12 ;; esac
    titulo "Ativando zram (swap comprimido na RAM, ${pct}% da memória, zstd)"
    if [ -f "$ZSWAP_GRUB" ]; then
        log "  o zswap sai: os dois juntos gastam CPU à toa"; otim_zswapoff
        [ "$SIMULAR" -eq 0 ] && [ -f "$ATIVADOS" ] && sed -i '/^zswap|/d' "$ATIVADOS"
    fi
    apt_update
    instalar zram-tools
    backup /etc/default/zramswap
    [ -f /etc/default/zramswap ] && [ ! -f "$BACKUP_DIR/zramswap.orig" ] && root cp -a /etc/default/zramswap "$BACKUP_DIR/zramswap.orig"
    grava_root /etc/default/zramswap <<EOF
# Gerado pelo $APP - perfil $PERFIL
ALGO=zstd
PERCENT=$pct
PRIORITY=100
EOF
    root systemctl enable zramswap
    root systemctl restart zramswap
}

otim_earlyoom() {
    titulo "Instalando earlyoom (evita que o PC congele quando a RAM acaba)"
    apt_update
    instalar earlyoom
    # sem espaços/aspas: o systemd divide EARLYOOM_ARGS por espaços
    local args='-m 5 -s 10 -r 3600 --avoid (Xorg|xfwm4|xfce4-session|xfce4-panel|lightdm|steam|wineserver|gamescope|.*[.]exe) --prefer (Web.Content|Isolated|chrome|chromium|electron)'
    [ "$PERFIL" = "2gb" ] && args="${args/-m 5/-m 10}"     # 10% de 2 GB = 200 MB: age antes de travar
    [ "$PERFIL" = "4gb" ] && args="${args/-m 5/-m 8}"
    [ "$PERFIL" = "16gb" ] && args="${args/-m 5/-m 3}"      # 3% de 16 GB ainda são ~480 MB livres
    [ "$PERFIL" = "32gb" ] && args="${args/-m 5/-m 2}"      # 2% de 32 GB = ~640 MB livres
    backup /etc/default/earlyoom
    grava_root /etc/default/earlyoom <<EOF
# Gerado pelo $APP - perfil $PERFIL
EARLYOOM_ARGS="$args"
EOF
    root systemctl enable earlyoom
    root systemctl restart earlyoom
    # dois "matadores" de processos disputariam quem fecha o quê
    if systemctl is-enabled systemd-oomd.service >/dev/null 2>&1; then
        log "  systemd-oomd desligado: ele e o earlyoom brigariam para fechar programas"
        root systemctl disable --now systemd-oomd.service systemd-oomd.socket
        [ "$SIMULAR" -eq 0 ] && { root mkdir -p "$BACKUP_DIR"; root touch "$BACKUP_DIR/systemd-oomd-desligado"; }
    fi
}

otim_preload() {
    titulo "Instalando preload (deixa os programas que você mais usa abrindo mais rápido)"
    apt_update
    instalar preload
    root systemctl enable --now preload
}

otim_disco() {
    case "$TIPO_DISCO" in
        HD)   titulo "HD detectado: agendador BFQ (o sistema responde melhor com o disco ocupado)" ;;
        SSD)  titulo "SSD detectado: agendador mq-deadline" ;;
        NVMe) titulo "SSD NVMe detectado: sem agendador extra (none)" ;;
        eMMC) titulo "Memória eMMC detectada: agendador mq-deadline" ;;
        Virtual) titulo "Máquina virtual ($VIRT): sem agendador extra (quem organiza o disco é o hospedeiro)" ;;
    esac
    # uma regra para cada tipo: vale também para discos extras e pendrives/HDs externos
    grava_root "$UDEV_FILE" <<'EOF'
# Gerado pelo Control Center
# HD: BFQ dá prioridade ao que você está usando e respeita tarefas de "prioridade mínima"
ACTION=="add|change", KERNEL=="sd[a-z]*", ATTR{queue/rotational}=="1", ATTR{queue/scheduler}="bfq"
# SSD SATA: mq-deadline, fila simples e rápida
ACTION=="add|change", KERNEL=="sd[a-z]*", ATTR{queue/rotational}=="0", ATTR{queue/scheduler}="mq-deadline"
# NVMe: o próprio SSD tem dezenas de filas; um agendador no Linux só atrasaria
ACTION=="add|change", KERNEL=="nvme[0-9]*n[0-9]*", ATTR{queue/scheduler}="none"
# eMMC e cartões: mq-deadline
ACTION=="add|change", KERNEL=="mmcblk[0-9]*", ATTR{queue/scheduler}="mq-deadline"
# disco virtual (máquina virtual): o hospedeiro já organiza; aqui fica sem fila extra
ACTION=="add|change", KERNEL=="vd[a-z]*|xvd[a-z]*", ATTR{queue/scheduler}="none"
EOF
    if ls /sys/block/sd* >/dev/null 2>&1 && grep -qs 1 /sys/block/sd*/queue/rotational; then
        # o BFQ vem como módulo desligado no Mint: carrega agora e em todo boot
        echo bfq | grava_root "$MODULO_FILE"
        root modprobe bfq
    fi
    root udevadm control --reload-rules
    root udevadm trigger --subsystem-match=block
    [ "$SIMULAR" -eq 0 ] && [ -n "$DISCO_RAIZ" ] && log "  agendador de $DISCO_RAIZ agora: $(cat "/sys/block/$DISCO_RAIZ/queue/scheduler" 2>/dev/null)"
}

# NVMe: o APST desliga partes do SSD entre um acesso e outro. Alguns modelos demoram para "acordar"
# (travadinhas de meio segundo) ou até somem do sistema. Desligar dá latência sempre baixa.
NVME_CONF="/etc/modprobe.d/otimizador-nvme.conf"
otim_nvmeapst() {
    titulo "NVMe sem economia de energia (APST desligado): latência sempre baixa"
    ls /sys/block/nvme* >/dev/null 2>&1 || { log "  nenhum SSD NVMe neste PC: nada a fazer"; return 0; }
    grava_root "$NVME_CONF" <<EOF
# Gerado pelo $APP: o SSD NVMe não entra nos estados de economia (APST)
options nvme_core default_ps_max_latency_us=0
EOF
    # o módulo nvme carrega no initramfs: precisa refazê-lo para valer no boot
    root update-initramfs -u
    log "  Vale no próximo boot. Num notebook, a bateria dura um pouco menos."
}
otim_nvmeapstoff() {
    [ -f "$NVME_CONF" ] || return 0
    titulo "NVMe: economia de energia (APST) de volta ao padrão"
    root rm -f "$NVME_CONF"
    root update-initramfs -u
    log "  Vale no próximo boot."
}

# ======================= DESFRAGMENTAÇÃO (HD) E TRIM (SSD) =======================
FRAG_FILE="$LOG_DIR/fragmentacao.txt"           # última análise manual: alvo|tipo|pontuação|data
DESFRAG_BIN="/usr/local/sbin/otimizador-mint-desfrag"
DESFRAG_UNIT="/etc/systemd/system/otimizador-mint-desfrag"
DESFRAG_ESTADO="/var/lib/otimizador-mint"

# Lista os sistemas de arquivos montados que dá para otimizar, um por linha:
#   ponto|tipo|dispositivo|disco|modelo|rotacional(1=HD)|conexão|removível
# (subvolumes do mesmo Btrfs aparecem uma vez só)
lista_fs() {
    local vistos=" " alvo origem tipo disco modelo rota tran rm
    while read -r alvo origem tipo; do
        alvo=$(printf '%b' "$alvo"); origem=${origem%%\[*}
        case "$origem" in /dev/*) ;; *) continue ;; esac
        case "$alvo" in /boot|/boot/efi|/efi) continue ;; esac
        case "$vistos" in *" $origem "*) continue ;; esac
        vistos+="$origem "
        disco=$(lsblk -snro NAME,TYPE "$origem" 2>/dev/null | awk '$2=="disk"{d=$1} END{print d}')
        [ -n "$disco" ] || continue
        rota=$(cat "/sys/block/$disco/queue/rotational" 2>/dev/null || echo 0)
        rm=$(cat "/sys/block/$disco/removable" 2>/dev/null || echo 0)
        tran=$(lsblk -dno TRAN "/dev/$disco" 2>/dev/null | tr -d ' ')
        modelo=$(lsblk -dno MODEL "/dev/$disco" 2>/dev/null | sed 's/[[:space:]]*$//')
        echo "$alvo|$tipo|$origem|$disco|${modelo:-disco $disco}|$rota|${tran:-?}|$rm"
    done < <(findmnt -rn -o TARGET,SOURCE,FSTYPE -t ext4,xfs,btrfs)
}
# só HDs internos (externo USB pode ser desconectado no meio)
fs_hd() { lista_fs | awk -F'|' '$6=="1" && $7!="usb" && $8=="0"'; }
tem_ssd() { lista_fs | awk -F'|' '$6=="0"{a=1} END{exit !a}'; }

frag_texto() {   # frag_texto TIPO PONTUAÇÃO
    local lim1=30 lim2=55
    [ "$1" = "xfs" ] && { lim1=10; lim2=30; }
    if [ "$2" -le $lim1 ]; then echo "ótimo, não precisa desfragmentar"
    elif [ "$2" -le $lim2 ]; then echo "um pouco fragmentado"
    else echo "fragmentado: vale desfragmentar"; fi
}

# mede a fragmentação (ext4: 0-30 ok, 31-55 pouco, 56+ precisa; XFS: % de fragmentação)
disco_analisar() {
    titulo "Analisando a fragmentação do HD"
    local achou=0 alvo tipo origem disco modelo resto saida_c pont
    while IFS='|' read -r alvo tipo origem disco modelo resto; do
        achou=1
        case "$tipo" in
            ext4|xfs) ;;
            btrfs) log "  $alvo ($modelo, Btrfs): o Btrfs não informa uma pontuação de fragmentação."; continue ;;
        esac
        log "  $alvo ($modelo, $tipo): verificando a posição dos arquivos no disco..."
        if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] sudo e4defrag -c $alvo"; continue; fi
        if [ "$tipo" = "ext4" ]; then
            saida_c=$("${SUDO[@]}" ionice -c3 nice -n19 e4defrag -c "$alvo" 2>&1)
            pont=$(sed -n 's/.*Fragmentation score[[:space:]]*\([0-9][0-9]*\).*/\1/p' <<<"$saida_c" | tail -1)
        else
            saida_c=$("${SUDO[@]}" xfs_db -r -c frag "$origem" 2>&1)
            pont=$(grep -o 'factor [0-9.]*' <<<"$saida_c" | awk '{printf "%d", $2}')
        fi
        echo "$saida_c" >>"$LOG"
        if [ -z "$pont" ]; then falhou "não consegui medir a fragmentação de $alvo"; continue; fi
        log "  Pontuação de $alvo: $pont ($(frag_texto "$tipo" "$pont"))"
        echo "@@FRAG $alvo $pont"
        { grep -v "^$alvo|" "$FRAG_FILE" 2>/dev/null; echo "$alvo|$tipo|$pont|$(date +%s)"; } >"$FRAG_FILE.tmp" \
            && mv "$FRAG_FILE.tmp" "$FRAG_FILE"
    done < <(fs_hd)
    [ "$achou" -eq 1 ] || log "  Nenhum HD interno com ext4, XFS ou Btrfs: nada para analisar."
}

# o e4defrag escreve uma linha por arquivo; aqui vira um "progresso: 35%"
progresso_e4defrag() {
    awk '{ gsub(/\033\[[0-9;]*[A-Za-z]/, "") }
         match($0, /\[[0-9]+\/[0-9]+\]/) {
             split(substr($0, RSTART + 1, RLENGTH - 2), p, "/")
             pc = int(p[1] * 100 / p[2])
             if (pc >= ult + 5) { ult = pc - pc % 5; printf "  progresso: %d%% (%d de %d arquivos)\n", ult, p[1], p[2]; fflush() }
             next }
         /Success|Failure/ { gsub(/\t+/, " "); print "  " $0; fflush() }'
}

disco_desfrag() {
    titulo "Desfragmentando o HD"
    log "  Roda com prioridade mínima: dá para continuar usando o PC (fica só um pouco mais lento)."
    log "  Num HD grande pode levar de alguns minutos a mais de uma hora. Não desligue o PC no meio."
    local achou=0 alvo tipo origem disco modelo resto
    while IFS='|' read -r alvo tipo origem disco modelo resto; do
        achou=1
        log "  $alvo ($modelo, $tipo)"
        if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] desfragmentaria $alvo"; continue; fi
        case "$tipo" in
            ext4)
                "${SUDO[@]}" ionice -c3 nice -n19 stdbuf -oL e4defrag "$alvo" 2>&1 | progresso_e4defrag | tee -a "$LOG"
                log "  (\"Failure\" são arquivos em uso ou que não podem ser movidos agora: é normal)" ;;
            xfs)
                root ionice -c3 nice -n19 xfs_fsr -t 3600 "$alvo" ;;
            btrfs)
                aviso "Btrfs: desfragmentar separa arquivos compartilhados com snapshots (ex.: Timeshift em modo BTRFS) e pode ocupar mais espaço."
                root ionice -c3 nice -n19 btrfs filesystem defragment -r "$alvo" ;;
        esac
    done < <(fs_hd)
    if [ "$achou" -eq 0 ]; then log "  Nenhum HD interno com ext4, XFS ou Btrfs: nada para desfragmentar."; return; fi
    disco_analisar
}

# desfragmentação automática: um serviço do sistema verifica toda semana (ou mês)
# e só desfragmenta quando a pontuação passa de 30. Não roda na bateria.
disco_desfrag_auto() {   # disco_desfrag_auto weekly|monthly
    local quando="$1" texto="toda semana"
    [ "$quando" = "monthly" ] && texto="todo mês"
    titulo "Ligando a desfragmentação automática ($texto)"
    grava_root "$DESFRAG_BIN" <<EOF
#!/bin/bash
# Gerado pelo Control Center: desfragmentação automática dos HDs internos.
# Mede a fragmentação e só desfragmenta o que passou do limite. Funciona sozinho,
# mesmo sem o Control Center instalado.
LIMITE=30
ESTADO=$DESFRAG_ESTADO/desfrag-auto.txt
mkdir -p $DESFRAG_ESTADO
$(declare -f lista_fs)
$(declare -f fs_hd)
: >"\$ESTADO.tmp"
while IFS='|' read -r alvo tipo origem disco modelo resto; do
    case "\$tipo" in
        ext4)
            antes=\$(e4defrag -c "\$alvo" 2>/dev/null | sed -n 's/.*Fragmentation score[[:space:]]*\([0-9][0-9]*\).*/\1/p' | tail -1)
            if [ "\${antes:-0}" -gt "\$LIMITE" ]; then
                e4defrag "\$alvo" >/dev/null 2>&1
                depois=\$(e4defrag -c "\$alvo" 2>/dev/null | sed -n 's/.*Fragmentation score[[:space:]]*\([0-9][0-9]*\).*/\1/p' | tail -1)
                acao="desfragmentado: pontuação \$antes → \${depois:-?}"
            else
                acao="não precisava: pontuação \${antes:-?}"
            fi ;;
        xfs) xfs_fsr -t 3600 "\$alvo" >/dev/null 2>&1; acao="reorganizado com xfs_fsr" ;;
        *) continue ;;
    esac
    echo "\$alvo: \$acao"
    echo "\$(date +%s)|\$alvo|\$tipo|\$acao" >>"\$ESTADO.tmp"
done < <(fs_hd)
mv "\$ESTADO.tmp" "\$ESTADO"
chmod 644 "\$ESTADO"
EOF
    root chmod 755 "$DESFRAG_BIN"
    grava_root "$DESFRAG_UNIT.service" <<EOF
[Unit]
Description=Control Center - desfragmentação automática do HD
# só na tomada: num notebook na bateria fica para a próxima vez
ConditionACPower=true

[Service]
Type=oneshot
ExecStart=$DESFRAG_BIN
Nice=19
IOSchedulingClass=idle
CPUSchedulingPolicy=idle
EOF
    grava_root "$DESFRAG_UNIT.timer" <<EOF
[Unit]
Description=Desfragmentação automática do HD ($texto) - Control Center

[Timer]
OnCalendar=$quando
RandomizedDelaySec=1h
Persistent=true

[Install]
WantedBy=timers.target
EOF
    root systemctl daemon-reload
    root systemctl enable --now otimizador-mint-desfrag.timer
    log "  Verifica $texto, só desfragmenta se a pontuação passar de 30 e só com o PC na tomada."
}

disco_desfrag_auto_off() {
    titulo "Desligando a desfragmentação automática"
    if [ -f "$DESFRAG_UNIT.timer" ]; then
        root systemctl disable --now otimizador-mint-desfrag.timer
    fi
    root rm -f "$DESFRAG_UNIT.timer" "$DESFRAG_UNIT.service" "$DESFRAG_BIN"
    root rm -rf "$DESFRAG_ESTADO"
    root systemctl daemon-reload
}

disco_trim() {
    titulo "Rodando o TRIM no SSD"
    if ! tem_ssd; then log "  Nenhum SSD neste computador: o TRIM só vale para SSD."; return; fi
    log "  Avisa o SSD quais blocos estão livres, para ele apagar com antecedência e gravar mais rápido."
    root fstrim -av
}
disco_trim_auto() {
    titulo "Ligando o TRIM automático toda semana (fstrim.timer)"
    root systemctl enable --now fstrim.timer
}
disco_trim_auto_off() {
    titulo "Desligando o TRIM automático"
    aviso "Sem TRIM o SSD vai ficando mais lento para gravar com o tempo."
    root systemctl disable --now fstrim.timer
}

menu_disco() {
    local ssd=0 hd=0 op
    tem_ssd && ssd=1
    [ -n "$(fs_hd)" ] && hd=1
    local itens=()
    [ "$hd" -eq 1 ] && itens+=(fraganalise "HD: analisar a fragmentação" desfrag "HD: desfragmentar agora" \
        desfragsemanal "HD: desfragmentação automática toda semana" desfragmensal "HD: desfragmentação automática todo mês" \
        desfragautooff "HD: desligar a desfragmentação automática")
    [ "$ssd" -eq 1 ] && itens+=(trim "SSD: rodar o TRIM agora" trimauto "SSD: TRIM automático toda semana" \
        trimautooff "SSD: desligar o TRIM automático")
    [ ${#itens[@]} -eq 0 ] && { whiptail --msgbox "Nenhum HD ou SSD interno com ext4, XFS ou Btrfs encontrado." 8 60; return; }
    op=$(whiptail --title "Disco" --menu "HD (disco mecânico): a desfragmentação junta os pedaços dos arquivos e deixa a leitura mais rápida.\nSSD: não desfragmente; o TRIM mantém a velocidade de gravação." 20 78 8 "${itens[@]}" 3>&1 1>&2 2>&3) || return
    clear
    SEM_MENU_ANTES=$SEM_MENU; SEM_MENU=1
    executar "$op"
    SEM_MENU=$SEM_MENU_ANTES
    read -rp "Enter para voltar ao menu..." _
}

otim_tlp() {
    titulo "Notebook detectado: instalando TLP (bateria dura mais e esquenta menos)"
    apt_update
    if dpkg -s power-profiles-daemon >/dev/null 2>&1; then
        log "  removendo power-profiles-daemon (conflita com o TLP)"
        root apt-get remove -y power-profiles-daemon
    fi
    instalar tlp tlp-rdw
    root systemctl enable --now tlp
}

otim_compositor() {
    titulo "Desligando o compositor do XFCE (sem sombras/transparência, menos RAM e GPU)"
    command -v xfconf-query >/dev/null || { aviso "xfconf-query não encontrado"; return; }
    run xfconf-query -c xfwm4 -p /general/use_compositing -s false
}

# ---- internet: BBR (controle de tráfego do Google, mais rápido em Wi-Fi e conexões ruins) ----
REDE_FILE="/etc/sysctl.d/99-zz-otimizador-rede.conf"
REDE_MOD="/etc/modules-load.d/otimizador-bbr.conf"
otim_rede() {
    titulo "Ativando o BBR (internet mais estável e rápida em Wi-Fi e conexões ruins)"
    echo tcp_bbr | grava_root "$REDE_MOD"
    root modprobe tcp_bbr
    grava_root "$REDE_FILE" <<EOF
# Gerado pelo $APP
net.core.default_qdisc=fq
net.ipv4.tcp_congestion_control=bbr
EOF
    root sysctl -p "$REDE_FILE"
}

# ---- apt mais rápido: não baixa traduções das descrições dos pacotes ----
APT_FILE="/etc/apt/apt.conf.d/99-otimizador-mint"
# ---- disco: lazytime (as datas de acesso ficam na RAM e vão ao disco em lote) ----
FSTAB="${OTIM_FSTAB:-/etc/fstab}"
LAZY_ESTADO="$BACKUP_DIR/lazytime-pontos"
fstab_lazytime() {   # fstab_lazytime ENTRADA SAÍDA add|del "pontos"  -> imprime os pontos alterados
    python3 - "$@" <<'PY'
import re, sys
entrada, saida, modo, pontos = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].split()
mudou, linhas = [], []
for linha in open(entrada):
    recuo = linha[:len(linha) - len(linha.lstrip())]
    partes = re.split(r"(\s+)", linha.strip())
    campos = partes[0::2]
    if linha.lstrip().startswith("#") or len(campos) < 4:
        linhas.append(linha.rstrip("\n")); continue
    ponto, tipo, opcoes = campos[1], campos[2], campos[3].split(",")
    if ponto in pontos and tipo in ("ext4", "xfs", "btrfs"):
        if modo == "add" and "lazytime" not in opcoes:
            opcoes = opcoes + ["lazytime"]
            mudou.append(ponto)
        elif modo == "del" and "lazytime" in opcoes:
            opcoes = [o for o in opcoes if o != "lazytime"] or ["defaults"]
            mudou.append(ponto)
        partes[6] = ",".join(opcoes)
    linhas.append(recuo + "".join(partes))
open(saida, "w").write("\n".join(linhas) + "\n")
print(" ".join(mudou))
PY
}
fstab_erros() {   # quantos erros o findmnt acha no arquivo (parse + verificação)
    LC_ALL=C findmnt --verify --tab-file "$1" 2>&1 | sed -n 's/^\([0-9]*\) parse errors*, \([0-9]*\) errors*.*/\1 \2/p' |
        awk '{print $1+$2} END{if(!NR) print 999}'
}
otim_lazytime() {
    titulo "Disco: datas de acesso gravadas em lote (lazytime)"
    local tmp mudou p
    tmp=$(mktemp)
    mudou=$(fstab_lazytime "$FSTAB" "$tmp" add "/ /home") || { rm -f "$tmp"; falhou "não consegui ler o $FSTAB"; return 1; }
    if [ -z "$mudou" ]; then
        log "  já está ligado (ou o disco não é ext4/xfs/btrfs): nada a mudar"; rm -f "$tmp"; return 0
    fi
    local l
    while IFS= read -r l; do log "  $l"; done < <(diff "$FSTAB" "$tmp" | grep '^[<>]' | sed 's/^</antes:/; s/^>/depois:/')
    # a única diferença permitida é o ",lazytime" acrescentado: qualquer outra mudança cancela tudo
    if [ "$(wc -l <"$tmp")" -ne "$(wc -l <"$FSTAB")" ] || [ "$(sed 's/,lazytime//g' "$tmp")" != "$(sed 's/,lazytime//g' "$FSTAB")" ]; then
        rm -f "$tmp"; falhou "o fstab novo ficou diferente do esperado: nada foi alterado"; return 1
    fi
    # confere o arquivo novo antes de gravar: um fstab errado pode impedir o boot.
    # O novo não pode ter nenhum erro a mais que o atual (um pendrive desconectado já conta como erro).
    if [ "$(fstab_erros "$tmp")" -gt "$(fstab_erros "$FSTAB")" ]; then
        while IFS= read -r l; do log "  $l"; done < <(LC_ALL=C findmnt --verify --tab-file "$tmp" 2>&1 | grep '\[E\]')
        rm -f "$tmp"; falhou "o fstab novo não passou na verificação: nada foi alterado"; return 1
    fi
    log "  verificação do fstab novo: ok"
    if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] gravaria $FSTAB (cópia em $BACKUP_DIR) e remontaria: $mudou"; rm -f "$tmp"; return 0; fi
    if [ "$FSTAB" = /etc/fstab ]; then
        backup /etc/fstab
        root cp -a /etc/fstab "$BACKUP_DIR/fstab.antes-lazytime"
        root install -m 644 "$tmp" /etc/fstab
        printf '%s\n' $mudou | grava_root "$LAZY_ESTADO"
        root systemctl daemon-reload
        for p in $mudou; do root mount -o remount,lazytime "$p"; done
        findmnt -no OPTIONS / | grep -q lazytime && log "  ativo agora (sem precisar reiniciar)"
    else
        cp "$tmp" "$FSTAB"; printf '%s\n' $mudou > "${OTIM_FSTAB}.pontos"
    fi
    rm -f "$tmp"
}
otim_lazytimeoff() {
    local pontos tmp mudou p
    if [ "$FSTAB" = /etc/fstab ]; then pontos=$(cat "$LAZY_ESTADO" 2>/dev/null); else pontos=$(cat "${OTIM_FSTAB}.pontos" 2>/dev/null); fi
    [ -z "$pontos" ] && return 0
    titulo "Disco: tirando o lazytime"
    tmp=$(mktemp)
    mudou=$(fstab_lazytime "$FSTAB" "$tmp" del "$pontos")
    if [ -n "$mudou" ] && [ "$(fstab_erros "$tmp")" -le "$(fstab_erros "$FSTAB")" ]; then
        if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] tiraria o lazytime de: $mudou"
        elif [ "$FSTAB" = /etc/fstab ]; then
            root install -m 644 "$tmp" /etc/fstab; root systemctl daemon-reload
            for p in $mudou; do root mount -o remount,nolazytime "$p"; done
        else cp "$tmp" "$FSTAB"; fi
    fi
    [ "$SIMULAR" -eq 0 ] && { [ "$FSTAB" = /etc/fstab ] && root rm -f "$LAZY_ESTADO" || rm -f "${OTIM_FSTAB}.pontos"; }
    rm -f "$tmp"
}

# ---- Wi-Fi: sem economia de energia (o modo econômico causa picos de latência) ----
# "zz": o NetworkManager lê conf.d em ordem alfabética e o último ganha. Com "99-" o
# default-wifi-powersave-on.conf do Ubuntu era lido depois e religava a economia.
WIFI_NM="/etc/NetworkManager/conf.d/zz-otimizador-wifi.conf"
WIFI_NM_ANTIGO="/etc/NetworkManager/conf.d/99-otimizador-wifi.conf"
WIFI_TLP="/etc/tlp.d/99-otimizador-wifi.conf"
# 1.11: a economia do Wi-Fi volta sozinha em vários momentos (driver, suspensão, reconexão, pm-utils).
# Um guarda leve confere a cada 15 s, um gancho reaplica ao voltar da suspensão e cada rede salva
# guarda o "desligado" no próprio perfil.
WIFI_GUARDA="/etc/systemd/system/otimizador-wifi.service"
WIFI_SONO="/usr/lib/systemd/system-sleep/otimizador-wifi"
WIFI_PM="/etc/pm/power.d/wireless"
WIFI_CONEXOES="/var/backups/otimizador-mint/wifi-conexoes"
DNS_ESTADO="$BACKUP_DIR/dns-conexoes"
DNS4="1.1.1.1 9.9.9.9"
DNS6="2606:4700:4700::1111 2620:fe::fe"
interfaces_wifi() { local d; for d in /sys/class/net/*/wireless; do [ -d "$d" ] && basename "$(dirname "$d")"; done; }
otim_redeoff() {
    [ -f "$REDE_FILE" ] || return 0
    titulo "BBR desligado: controle de congestionamento padrão (cubic)"
    root rm -f "$REDE_FILE" "$REDE_MOD"
    root sysctl -w net.ipv4.tcp_congestion_control=cubic
    root sysctl -w net.core.default_qdisc=fq_codel
}
otim_wifi() {
    titulo "Wi-Fi: desligando a economia de energia do adaptador (menos picos de latência)"
    local ifs i
    ifs=$(interfaces_wifi)
    [ -z "$ifs" ] && { log "  nenhum adaptador Wi-Fi: nada a fazer"; return 0; }
    # o iw (que desliga a economia na hora) não vem em toda instalação do Mint
    if ! command -v iw >/dev/null; then apt_update; instalar iw; fi
    [ -f "$WIFI_NM_ANTIGO" ] && root rm -f "$WIFI_NM_ANTIGO"
    grava_root "$WIFI_NM" <<EOF
# Gerado pelo $APP: 2 = economia de energia do Wi-Fi desligada
[connection]
wifi.powersave = 2
EOF
    if [ -d /etc/tlp.d ]; then
        grava_root "$WIFI_TLP" <<EOF
# Gerado pelo $APP: o TLP também não liga a economia do Wi-Fi na bateria
WIFI_PWR_ON_AC="off"
WIFI_PWR_ON_BAT="off"
EOF
    fi
    instalar_dispatcher
    root nmcli general reload conf
    local iw_bin; iw_bin=$(command -v iw || echo /usr/sbin/iw)
    # 1) guarda: confere a cada 15 s e desliga se algo religou (custa uma leitura do iw)
    grava_root "$WIFI_GUARDA" <<EOF
# Gerado pelo $APP: mantém a economia de energia do Wi-Fi desligada
[Unit]
Description=Control Center: Wi-Fi sem economia de energia
After=NetworkManager.service

[Service]
Type=simple
Nice=19
ExecStart=/bin/sh -c 'while :; do for d in /sys/class/net/*/wireless; do [ -d "\$\$d" ] || continue; i=\$\${d%%/wireless}; i=\$\${i##*/}; $iw_bin dev "\$\$i" get power_save 2>/dev/null | grep -q ": on" && $iw_bin dev "\$\$i" set power_save off; done; sleep 15; done'
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
    root systemctl daemon-reload
    root systemctl enable --now otimizador-wifi.service
    # 2) ao voltar da suspensão, desliga na hora (sem esperar o guarda)
    grava_root "$WIFI_SONO" <<EOF
#!/bin/sh
# Gerado pelo $APP: Wi-Fi sem economia de energia depois de suspender
[ "\$1" = post ] || exit 0
sleep 2
for d in /sys/class/net/*/wireless; do
    [ -d "\$d" ] || continue
    i=\${d%/wireless}; $iw_bin dev "\${i##*/}" set power_save off 2>/dev/null
done
exit 0
EOF
    root chmod 755 "$WIFI_SONO"
    # 3) o pm-utils religa a economia na bateria: um arquivo de mesmo nome em /etc/pm desliga o dele
    if [ -f /usr/lib/pm-utils/power.d/wireless ]; then
        root mkdir -p /etc/pm/power.d
        grava_root "$WIFI_PM" <<EOF
# Gerado pelo $APP: sem permissão de execução, desliga o script do pm-utils que liga a economia do Wi-Fi
EOF
        root chmod 644 "$WIFI_PM"
    fi
    # 4) cada rede Wi-Fi salva guarda o "desligado" no próprio perfil (redes novas: o dispatcher faz)
    local uuid n=0
    root mkdir -p "$(dirname "$WIFI_CONEXOES")"
    while IFS=: read -r uuid tipo; do
        [ "$tipo" = 802-11-wireless ] || continue
        [ "$(nmcli -g 802-11-wireless.powersave con show "$uuid" 2>/dev/null)" = disable ] && continue
        root nmcli con mod "$uuid" 802-11-wireless.powersave 2 && n=$((n + 1))
        [ "$SIMULAR" -eq 0 ] && echo "$uuid" | "${SUDO[@]}" tee -a "$WIFI_CONEXOES" >/dev/null
    done < <(nmcli -t -f UUID,TYPE con show 2>/dev/null)
    log "  $n redes Wi-Fi salvas com a economia desligada no próprio perfil"
    for i in $ifs; do
        root iw dev "$i" set power_save off
        [ "$SIMULAR" -eq 0 ] && log "  $i: $(iw dev "$i" get power_save 2>/dev/null)"
    done
    log "  um guarda confere a cada 15 s e desliga de novo se o driver, a suspensão ou a bateria religarem"
    log "  (gasta um pouco mais de bateria; a conexão fica mais estável e responde mais rápido)"
}
otim_wifioff() {
    [ -f "$WIFI_NM" ] || [ -f "$WIFI_NM_ANTIGO" ] || [ -f "$WIFI_TLP" ] || [ -f "$WIFI_GUARDA" ] || return 0
    titulo "Wi-Fi: economia de energia de volta ao padrão"
    if [ -f "$WIFI_GUARDA" ]; then
        root systemctl disable --now otimizador-wifi.service
        root rm -f "$WIFI_GUARDA"
        root systemctl daemon-reload
    fi
    root rm -f "$WIFI_NM" "$WIFI_NM_ANTIGO" "$WIFI_TLP" "$WIFI_SONO" "$WIFI_PM"
    if [ -f "$WIFI_CONEXOES" ]; then
        local uuid
        sort -u "$WIFI_CONEXOES" | while IFS= read -r uuid; do
            root nmcli con mod "$uuid" 802-11-wireless.powersave 0 2>/dev/null
        done
        root rm -f "$WIFI_CONEXOES"
    fi
    remover_dispatcher_se_sobrar
    root nmcli general reload conf
    command -v iw >/dev/null || return 0
    local i; for i in $(interfaces_wifi); do root iw dev "$i" set power_save on; done
}

# ---- DNS rápido (só nas conexões em uso agora; as outras redes continuam com o DNS delas) ----
otim_dns() {
    titulo "DNS rápido (${DNS_NOME:-Cloudflare 1.1.1.1 e Quad9 9.9.9.9}) em todas as redes"
    local linha uuid tipo dev nome feitas=""
    # todas as redes salvas (não só a atual); as novas recebem pelo dispatcher
    while IFS=: read -r uuid tipo dev; do
        case "$tipo" in 802-11-wireless|802-3-ethernet) ;; *) continue ;; esac
        nome=$(nmcli -g connection.id con show "$uuid" 2>/dev/null)
        log "  conexão: $nome${dev:+ ($dev, ativa)}"
        root nmcli con mod "$uuid" ipv4.dns "$DNS4" ipv4.ignore-auto-dns yes ipv6.dns "$DNS6" ipv6.ignore-auto-dns yes
        [ -n "$dev" ] && root nmcli dev reapply "$dev"
        feitas="$feitas $uuid"
    done < <(nmcli -t -f UUID,TYPE,DEVICE con show 2>/dev/null)
    [ -z "$feitas" ] && { log "  nenhuma conexão Wi-Fi ou cabo salva"; return 0; }
    root mkdir -p "$ESCOLHAS"
    printf 'DNS4="%s"\nDNS6="%s"\n' "$DNS4" "$DNS6" | grava_root "$DNS_ESCOLHA"
    instalar_dispatcher
    log "  redes Wi-Fi novas também vão usar esse DNS"
    if [ "$SIMULAR" -eq 0 ]; then
        { cat "$DNS_ESTADO" 2>/dev/null; printf '%s\n' $feitas; } | sort -u | grava_root "$DNS_ESTADO"
        sleep 2
        log "  DNS em uso agora: $(resolvectl dns 2>/dev/null | grep -oE "$(echo $DNS4 | sed 's/\./\\./g; s/ /|/g')" | sort -u | tr '\n' ' ')"
    fi
}
otim_dnsoff() {
    local uuid dev
    [ -s "$DNS_ESTADO" ] || [ -f "$DNS_ESCOLHA" ] || return 0
    titulo "DNS de volta ao do roteador"
    while read -r uuid; do
        [ -n "$uuid" ] || continue
        nmcli con show "$uuid" >/dev/null 2>&1 || continue
        root nmcli con mod "$uuid" ipv4.dns "" ipv4.ignore-auto-dns no ipv6.dns "" ipv6.ignore-auto-dns no
        dev=$(nmcli -g GENERAL.DEVICES con show "$uuid" 2>/dev/null)
        [ -n "$dev" ] && root nmcli dev reapply "$dev"
    done < <(sort -u "$DNS_ESTADO" 2>/dev/null)
    [ "$SIMULAR" -eq 0 ] && root rm -f "$DNS_ESTADO"
    root rm -f "$DNS_ESCOLHA"
    remover_dispatcher_se_sobrar
}

# ---- processador: modo desempenho (na tomada, em notebook; sempre, em PC de mesa) ----
CPU_TLP="/etc/tlp.d/99-otimizador-cpu.conf"
CPU_SERV="/etc/systemd/system/otimizador-cpu.service"
# O power-profiles-daemon (que o Mint traz) também escolhe a preferência de energia do processador e desfaz a
# nossa depois do boot. Com ele ativo, o modo pedido vai para ele também: os dois passam a concordar.
ppd_perfil() {   # ppd_perfil performance|balanced|power-saver
    systemctl is-active -q power-profiles-daemon 2>/dev/null && command -v powerprofilesctl >/dev/null || return 0
    log "  perfil de energia do sistema (power-profiles-daemon): $1"
    root powerprofilesctl set "$1"
}

# O power-profiles-daemon é dado como iniciado antes de gravar o perfil salvo no processador: no boot ele
# gravava o dele por cima do nosso. Os serviços do modo do processador esperam ele terminar (sem segurar o boot).
PPD_ESPERA='if systemctl is-enabled -q power-profiles-daemon 2>/dev/null; then i=0; while [ $$i -lt 30 ] && ! systemctl is-active -q power-profiles-daemon; do sleep 1; i=$$((i+1)); done; sleep 4; fi; '

otim_cpu() {
    if [ -f "$CPU_FIXO_TLP" ] || [ -f "$CPU_FIXO_SERV" ]; then
        titulo "Processador: já controlado pelo \"Modo do processador\""
        log "  Para usar este ajuste, escolha \"Padrão do sistema\" no modo do processador."
        return 0
    fi
    if command -v tlp >/dev/null; then
        titulo "Processador: modo desempenho quando estiver na tomada (TLP)"
        grava_root "$CPU_TLP" <<EOF
# Gerado pelo $APP: na tomada, o processador sobe a frequência mais rápido
CPU_ENERGY_PERF_POLICY_ON_AC=performance
PLATFORM_PROFILE_ON_AC=performance
CPU_BOOST_ON_AC=1
EOF
        root tlp start
    else
        titulo "Processador: modo automático (acelera na hora e descansa parado)"
        grava_root "$CPU_SERV" <<EOF
[Unit]
Description=$APP - processador no modo automático (acelera na hora, descansa parado)
# depois do power-profiles-daemon: senão ele volta a preferência para "equilibrado" no boot
After=power-profiles-daemon.service tlp.service

[Service]
Type=simple
ExecStart=/bin/sh -c '${PPD_ESPERA}for c in /sys/devices/system/cpu/cpu[0-9]*/cpufreq; do if [ -w \$\$c/energy_performance_preference ]; then echo powersave > \$\$c/scaling_governor; echo performance > \$\$c/energy_performance_preference; else echo performance > \$\$c/scaling_governor; fi; done 2>/dev/null; true'

[Install]
WantedBy=multi-user.target
EOF
        root systemctl daemon-reload
        # o perfil "performance" do power-profiles-daemon prenderia o clock alto mesmo parado: fica no equilibrado,
        # e o nosso serviço (que roda depois dele) acerta a preferência
        ppd_perfil balanced
        root systemctl enable otimizador-cpu.service
        # o serviço espera o power-profiles-daemon (é para o boot); agora já vale direto
        root sh -c 'for c in /sys/devices/system/cpu/cpu[0-9]*/cpufreq; do if [ -w $c/energy_performance_preference ]; then echo powersave > $c/scaling_governor; echo performance > $c/energy_performance_preference; else echo performance > $c/scaling_governor; fi; done 2>/dev/null; true'
    fi
    if [ "$SIMULAR" -eq 0 ]; then
        local e g
        e=$(cat /sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference 2>/dev/null)
        g=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null)
        log "  agora: ${e:+preferência $e, }governador $g$( [ -n "$(ls /sys/class/power_supply/*/online 2>/dev/null)" ] && grep -q 0 /sys/class/power_supply/A*/online 2>/dev/null && echo ' (na bateria: continua econômico até ligar na tomada)')"
    fi
}
otim_cpuoff() {
    [ -f "$CPU_TLP" ] || [ -f "$CPU_SERV" ] || return 0
    titulo "Processador: modo padrão"
    if [ -f "$CPU_TLP" ]; then root rm -f "$CPU_TLP"; command -v tlp >/dev/null && root tlp start; fi
    if [ -f "$CPU_SERV" ]; then
        root systemctl disable otimizador-cpu.service
        root rm -f "$CPU_SERV"
        root systemctl daemon-reload
    fi
    ppd_perfil balanced
}

# ---- desempenho máximo também na bateria (só faz sentido em notebook com TLP) ----
CPU_BAT="/etc/tlp.d/99-otimizador-bateria-desempenho.conf"
otim_cpubat() {
    titulo "Desempenho máximo também na bateria"
    if ! command -v tlp >/dev/null; then
        log "  sem TLP: o processador já não economiza na bateria (ou este PC não tem bateria)"; return 0
    fi
    local cpu_bat="CPU_ENERGY_PERF_POLICY_ON_BAT=performance
PLATFORM_PROFILE_ON_BAT=performance
CPU_BOOST_ON_BAT=1"
    if [ -f "$CPU_FIXO_TLP" ] || [ -f "$CPU_FIXO_SERV" ]; then
        cpu_bat="# processador: controlado pelo Modo do processador"
    fi
    grava_root "$CPU_BAT" <<EOF
# Gerado pelo $APP: na bateria o notebook trabalha como na tomada (a bateria dura menos)
$cpu_bat
# HD: não desliga o motor para economizar (cada religada trava o PC por 1-2 s)
DISK_APM_LEVEL_ON_BAT="254 254"
SATA_LINKPWR_ON_BAT=max_performance
# SSD NVMe e SATA: o link PCIe e o controlador não "cochilam" (sem travadinhas ao acordar)
PCIE_ASPM_ON_BAT=default
AHCI_RUNTIME_PM_ON_BAT=on
# som: sem o atraso de "acordar" a placa de som
SOUND_POWER_SAVE_ON_BAT=0
EOF
    root tlp start
    log "  a bateria vai durar menos e o notebook pode esquentar mais"
}
otim_cpubatoff() {
    [ -f "$CPU_BAT" ] || return 0
    titulo "Bateria: economia de energia de volta"
    root rm -f "$CPU_BAT"
    command -v tlp >/dev/null && root tlp start
}

# limite de carga: vale na hora, no boot e na volta da suspensão (o firmware de alguns notebooks esquece)
BATERIA_UNIT="/etc/systemd/system/otimizador-mint-bateria.service"
otim_bateria80() {
    titulo "Bateria: a carga para em 80%"
    local f achou=0 lido antes
    for f in /sys/class/power_supply/BAT*/charge_control_end_threshold; do [ -e "$f" ] && achou=1; done
    if [ $achou -eq 0 ]; then falhou "este notebook não tem controle do limite de carga"; return 0; fi
    antes=$(sed -n 's/^# antes: //p' "$BATERIA_UNIT" 2>/dev/null)          # ligar de novo não perde o valor de antes
    [ -n "$antes" ] || antes=$(cat /sys/class/power_supply/BAT*/charge_control_end_threshold 2>/dev/null | head -1)
    grava_root "$BATERIA_UNIT" <<EOF
# Gerado pelo $APP: a carga da bateria para em 80%
# antes: ${antes:-100}
[Unit]
Description=Control Center: limite de carga da bateria
After=multi-user.target tlp.service suspend.target hibernate.target hybrid-sleep.target suspend-then-hibernate.target

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'echo 80 | tee /sys/class/power_supply/BAT*/charge_control_end_threshold'

[Install]
WantedBy=multi-user.target suspend.target hibernate.target hybrid-sleep.target suspend-then-hibernate.target
EOF
    root systemctl daemon-reload
    root systemctl enable otimizador-mint-bateria.service
    root systemctl restart otimizador-mint-bateria.service
    if [ "$SIMULAR" -eq 0 ]; then
        for f in /sys/class/power_supply/BAT*/charge_control_end_threshold; do
            lido=$(cat "$f" 2>/dev/null)
            [ "$lido" = 80 ] && log "  $(basename "$(dirname "$f")"): para em 80%" || aviso "o notebook não aceitou o limite (está em ${lido:-?}%)"
        done
    fi
    registrar_item bateria80
}
otim_bateria80off() {
    [ -f "$BATERIA_UNIT" ] || return 0
    local antes; antes=$(sed -n 's/^# antes: //p' "$BATERIA_UNIT")
    [[ "$antes" =~ ^[0-9]+$ ]] && [ "$antes" -ne 80 ] || antes=100
    titulo "Bateria: carga até $antes% de novo"
    root systemctl disable --now otimizador-mint-bateria.service
    root rm -f "$BATERIA_UNIT"
    root systemctl daemon-reload
    root sh -c 'echo '"$antes"' | tee /sys/class/power_supply/BAT*/charge_control_end_threshold >/dev/null'
    registrar_item bateria80off
}

# ======================= REGISTRO DE ATIVAÇÃO =======================
# Guarda quando cada ajuste foi ligado (a janela mostra "ativo desde ...").
# Formato: chave|data(epoch)|detalhe
ATIVADOS="$LOG_DIR/ativados.txt"
LIMPEZAS="apt cache journal flatpak temp kernels navegadores lixeira fraganalise desfrag trim"
registrar_item() {   # registrar_item ITEM
    [ "$SIMULAR" -eq 1 ] && return 0
    [ "$GUARDIAO" -eq 1 ] && return 0      # reaplicar não muda a data em que você ligou o ajuste
    local item="$1" chave detalhe="" apagar=""
    case "$item" in
        *=*) chave=${item%%=*}; detalhe=${item#*=} ;;
        *) chave=$item ;;
    esac
    case "$chave" in
        desfragsemanal|desfragmensal) detalhe=${chave#desfrag}; chave=desfragauto ;;
        dnsusar) chave=dns; [ "$detalhe" = roteador ] && apagar=dns ;;
        memoria|zram|earlyoom) detalhe=$PERFIL ;;       # lembra com qual perfil foi aplicado
        eth) chave="eth:${detalhe%%:*}"; detalhe=${detalhe#*:} ;;
        *off)       # todo item terminado em off desfaz o item de mesmo nome sem o off
            apagar=${chave%off} ;;
    esac
    {
        grep -v "^${apagar:-$chave}|" "$ATIVADOS" 2>/dev/null
        [ -n "$apagar" ] || echo "$chave|$(date +%s)|$detalhe"   # com && o bloco falhava ao desligar e nada era gravado
    } >"$ATIVADOS.tmp" && mv "$ATIVADOS.tmp" "$ATIVADOS"
}
esquecer_ajustes() {   # depois do desfazer: mantém só as datas das limpezas
    [ -f "$ATIVADOS" ] || return 0
    local l chave
    while IFS= read -r l; do
        chave=${l%%|*}
        case " $LIMPEZAS " in *" $chave "*) echo "$l" ;; esac
    done <"$ATIVADOS" >"$ATIVADOS.tmp"
    mv "$ATIVADOS.tmp" "$ATIVADOS"
}

# ======================= PROCESSADOR (governor, EPP, turbo) =======================
CPU_FIXO_SERV="/etc/systemd/system/otimizador-governor.service"
CPU_FIXO_TLP="/etc/tlp.d/99-zz-otimizador-governor.conf"
CPU_DIR="/sys/devices/system/cpu"

# traduz o modo para o que este processador aceita. Define G (governor), E (EPP) e T (turbo 1/0)
cpu_tem_hwp() {   # driver que escolhe a frequência sozinho (Intel HWP / AMD EPP)
    [ "$(cat $CPU_DIR/intel_pstate/status 2>/dev/null)" = active ] && return 0
    [ "$(cat $CPU_DIR/cpu0/cpufreq/scaling_driver 2>/dev/null)" = amd-pstate-epp ]
}
tem_bateria() {   # notebook (bateria do próprio PC, não a de mouse ou teclado)
    local b
    for b in /sys/class/power_supply/*; do
        [ "$(cat "$b/type" 2>/dev/null)" = Battery ] && [ "$(cat "$b/scope" 2>/dev/null)" != Device ] && return 0
    done
    return 1
}
cpu_valores() {
    local disp; disp=" $(cat $CPU_DIR/cpu0/cpufreq/scaling_available_governors 2>/dev/null) "
    case "$1" in
        desempenho)
            # Notebook: com HWP/EPP, o governor "powersave" + preferência "performance" já sobe ao máximo na hora
            # e deixa o processador descansar parado; o "performance" prenderia a frequência alta mesmo parado
            # e o calor extra cortaria o turbo em carga longa. PC de mesa: "Desempenho máximo" é o clock sempre
            # alto (o jeito dinâmico é o modo Automático), para a resposta mais rápida possível.
            if cpu_tem_hwp && tem_bateria; then G=powersave; else G=performance; fi
            E=performance; T=1 ;;
        equilibrado)
            # intel_pstate/amd_pstate: "powersave" já é dinâmico; nos outros drivers, schedutil
            case "$disp" in *" schedutil "*) G=schedutil ;; *" ondemand "*) G=ondemand ;; *) G=powersave ;; esac
            E=balance_performance; T=1 ;;
        economia) G=powersave; E=power; T=0 ;;
        *) falhou "modo de processador desconhecido: $1"; return 1 ;;
    esac
    case "$disp" in *" $G "*) ;; *) G=$(awk '{print $1}' <<<"$disp") ;; esac
}
cpu_script() {   # comando de shell que aplica G/E/T em todos os núcleos
    echo "for c in $CPU_DIR/cpu[0-9]*/cpufreq; do echo $G > \$c/scaling_governor; \
[ -w \$c/energy_performance_preference ] && echo $E > \$c/energy_performance_preference; done 2>/dev/null; \
[ -w $CPU_DIR/intel_pstate/no_turbo ] && echo $((1 - T)) > $CPU_DIR/intel_pstate/no_turbo; \
[ -w $CPU_DIR/cpufreq/boost ] && echo $T > $CPU_DIR/cpufreq/boost; true"
}
cpu_modo() {   # aplica agora (vale até reiniciar ou até o TLP trocar tomada/bateria)
    cpu_valores "$1" || return 1
    titulo "Processador: modo $1 (governor $G, preferência $E, turbo $([ "$T" = 1 ] && echo ligado || echo desligado))"
    root sh -c "$(cpu_script)"
    cpu_mostrar
}
cpu_mostrar() {
    [ "$SIMULAR" -eq 1 ] && return 0
    local g e t=""
    g=$(cat $CPU_DIR/cpu0/cpufreq/scaling_governor 2>/dev/null)
    e=$(cat $CPU_DIR/cpu0/cpufreq/energy_performance_preference 2>/dev/null)
    [ -r $CPU_DIR/intel_pstate/no_turbo ] && t=$([ "$(cat $CPU_DIR/intel_pstate/no_turbo)" = 0 ] && echo ligado || echo desligado)
    log "  agora: governor $g${e:+, preferência $e}${t:+, turbo $t}"
}
cpu_tirar_outros_controles() {
    # "Processador em modo desempenho" e a parte de CPU de "Desempenho máximo na bateria" mexiam nas mesmas
    # chaves do TLP. Com um modo fixo, ele passa a ser o único a controlar o processador.
    if [ -f "$CPU_TLP" ] || [ -f "$CPU_SERV" ]; then
        log "  \"Processador em modo desempenho\" agora é controlado pelo modo escolhido"
        [ -f "$CPU_TLP" ] && root rm -f "$CPU_TLP"
        if [ -f "$CPU_SERV" ]; then
            root systemctl disable otimizador-cpu.service
            root rm -f "$CPU_SERV"
        fi
    fi
    if [ -f "$CPU_BAT" ] && grep -q '^CPU_\|^PLATFORM_' "$CPU_BAT"; then
        log "  \"Desempenho máximo na bateria\" continua cuidando do HD, SATA e som; o processador fica com o modo"
        root sed -i '/^CPU_/d; /^PLATFORM_/d' "$CPU_BAT"
    fi
}
cpu_fixo() {   # mantém o modo depois de reiniciar
    cpu_valores "$1" || return 1
    titulo "Processador: modo $1 fixo (vale também depois de reiniciar)"
    cpu_tirar_outros_controles
    if [ "$1" = economia ] && [ -f "$TMPF/otimizador-hwpboost.conf" ]; then
        log "  o HWP boost sai: ele acelera o processador e iria contra o modo Economia"
        otim_hwpboostoff
        [ "$SIMULAR" -eq 0 ] && [ -f "$ATIVADOS" ] && sed -i '/^hwpboost|/d' "$ATIVADOS"
    fi
    if command -v tlp >/dev/null; then
        # com TLP, é ele quem manda: o arquivo "zz" é lido por último e ganha dos outros
        grava_root "$CPU_FIXO_TLP" <<EOF
# Gerado pelo $APP: modo do processador "$1" na tomada e na bateria
CPU_SCALING_GOVERNOR_ON_AC=$G
CPU_SCALING_GOVERNOR_ON_BAT=$G
CPU_ENERGY_PERF_POLICY_ON_AC=$E
CPU_ENERGY_PERF_POLICY_ON_BAT=$E
CPU_BOOST_ON_AC=$T
CPU_BOOST_ON_BAT=$T
EOF
        root tlp start
    else
        grava_root "$CPU_FIXO_SERV" <<EOF
[Unit]
Description=$APP - processador no modo $1
After=multi-user.target power-profiles-daemon.service

[Service]
Type=simple
ExecStart=/bin/sh -c '${PPD_ESPERA}$(cpu_script | sed 's/\$/$$/g')'

[Install]
WantedBy=multi-user.target
EOF
        root systemctl daemon-reload
        root systemctl enable otimizador-governor.service
        if [ "$G" = performance ]; then ppd_perfil performance; elif [ "$E" = power ]; then ppd_perfil power-saver
        else ppd_perfil balanced; fi
    fi
    root sh -c "$(cpu_script)"
    cpu_mostrar
}
cpu_fixo_off() {
    [ -f "$CPU_FIXO_TLP" ] || [ -f "$CPU_FIXO_SERV" ] || return 0
    titulo "Processador: modo padrão do sistema"
    if [ -f "$CPU_FIXO_TLP" ]; then root rm -f "$CPU_FIXO_TLP"; command -v tlp >/dev/null && root tlp start; fi
    if [ -f "$CPU_FIXO_SERV" ]; then
        root systemctl disable otimizador-governor.service
        root rm -f "$CPU_FIXO_SERV"
        root systemctl daemon-reload
    fi
    # volta já ao comportamento padrão (equilibrado), sem esperar reiniciar
    cpu_valores equilibrado && root sh -c "$(cpu_script)"
    [ -f "$CPU_BAT" ] && otim_cpubat
    cpu_mostrar
    ppd_perfil balanced
}

# ======================= PASTAS E APPS NA RAM =======================
TMP_UNIT="/etc/systemd/system/tmp.mount"
USUARIO_UID=$(id -u); USUARIO_GID=$(id -g)
CACHE_UNIT="/etc/systemd/system/$(systemd-escape --path --suffix=mount "$HOME/.cache" 2>/dev/null)"
APPS_RAM_LISTA="$LOG_DIR/apps-ram.txt"        # a janela grava aqui as pastas escolhidas
APPS_RAM_AUTO="$HOME/.config/autostart/otimizador-apps-ram.desktop"

ram_tmp() {
    # limite menor que o padrão (50%): somado ao zram, cache e perfil do navegador não passa da RAM
    local lim=25; [ "$PERFIL" = "4gb" ] && lim=20; [ "$PERFIL" = "2gb" ] && lim=15
    titulo "/tmp na RAM (tmpfs), até ${lim}% da memória"
    [ -f /usr/share/systemd/tmp.mount ] || { falhou "tmp.mount não encontrado no systemd"; return 1; }
    root sh -c "sed 's/size=[0-9]*%%/size=${lim}%%/' /usr/share/systemd/tmp.mount > $TMP_UNIT"
    root systemctl daemon-reload
    root systemctl enable tmp.mount
    if findmnt -no FSTYPE /tmp 2>/dev/null | grep -q tmpfs; then
        root mount -o remount,size=${lim}% /tmp && log "  já estava na RAM: limite ajustado agora para ${lim}%"
    else
        log "  Vale no próximo boot (trocar agora apagaria arquivos abertos em /tmp)."
    fi
    log "  Usa só a RAM que os temporários ocuparem, até ${lim}% dela."
}
ram_tmp_off() {
    [ -f "$TMP_UNIT" ] || return 0
    titulo "/tmp de volta ao disco (no próximo boot)"
    root systemctl disable tmp.mount
    root rm -f "$TMP_UNIT"
    root systemctl daemon-reload
}
# navegador instalado -> pasta de políticas dele
CHROME_POLITICAS="/opt/google/chrome:/etc/opt/chrome/policies/managed /usr/lib/chromium:/etc/chromium/policies/managed /opt/brave.com:/etc/brave/policies/managed"
CHROME_POLITICA_ARQ="otimizador-mint-cache.json"
ram_cache() {
    local tam="1536M" d
    [ "$PERFIL" = "16gb" ] && tam="2048M"; [ "$PERFIL" = "32gb" ] && tam="4096M"
    if pouca_ram; then
        titulo "Cache dos programas na RAM: não recomendado com ${PERFIL%gb} GB"
        log "  Com ${PERFIL%gb} GB a RAM já fica apertada com o zram; o cache continua no disco."
        return 0
    fi
    titulo "Cache dos programas (~/.cache) na RAM, até $tam"
    # mesmo já montado, regrava a unidade e o limite do navegador (atualiza quem ativou numa versão antiga)
    findmnt -no FSTYPE "$HOME/.cache" 2>/dev/null | grep -q tmpfs && log "  já está na RAM: conferindo a configuração"
    grava_root "$CACHE_UNIT" <<EOF
# Gerado pelo $APP: ~/.cache na RAM (é apagado a cada boot; os programas recriam)
[Unit]
Description=Control Center - cache do usuário na RAM

[Mount]
What=tmpfs
Where=$HOME/.cache
Type=tmpfs
Options=rw,nosuid,nodev,size=$tam,mode=0700,uid=$USUARIO_UID,gid=$USUARIO_GID

[Install]
WantedBy=local-fs.target
EOF
    root systemctl daemon-reload
    root systemctl enable "$(basename "$CACHE_UNIT")"
    # o Chrome dimensiona o cache pelo espaço livre: sem limite, ele sozinho encheria o ~/.cache na RAM
    for d in $CHROME_POLITICAS; do
        [ -d "${d%%:*}" ] || continue
        root mkdir -p "${d#*:}"
        echo '{ "DiskCacheSize": 419430400 }' | grava_root "${d#*:}/$CHROME_POLITICA_ARQ"
        log "  ${d%%:*}: cache do navegador limitado a 400 MB (nas configurações aparece \"gerenciado pela organização\")"
    done
    log "  Vale no próximo boot. Navegadores, miniaturas e afins passam a usar a RAM para cache."
    log "  O cache começa vazio a cada boot (os primeiros acessos refazem o que precisarem)."
}
ram_cache_off() {
    [ -f "$CACHE_UNIT" ] || return 0
    titulo "Cache dos programas de volta ao disco (no próximo boot)"
    local d; for d in $CHROME_POLITICAS; do [ -f "${d#*:}/$CHROME_POLITICA_ARQ" ] && root rm -f "${d#*:}/$CHROME_POLITICA_ARQ"; done
    root systemctl disable "$(basename "$CACHE_UNIT")"
    root rm -f "$CACHE_UNIT"
    root systemctl daemon-reload
}
ram_apps() {
    titulo "Apps pré-carregados na RAM (vmtouch)"
    if pouca_ram; then
        log "  Com ${PERFIL%gb} GB não sobra RAM para pré-carregar apps sem atrapalhar os que estão abertos."
        return 0
    fi
    [ -s "$APPS_RAM_LISTA" ] || { falhou "nenhum app escolhido"; return 1; }
    command -v vmtouch >/dev/null || { apt_update; instalar vmtouch; }
    local pastas=() p
    while IFS= read -r p; do
        case "$p" in *" "*|"") continue ;; esac
        [ -d "$p" ] && pastas+=("$p")
    done <"$APPS_RAM_LISTA"
    [ ${#pastas[@]} -gt 0 ] || { falhou "as pastas escolhidas não existem mais"; return 1; }
    mkdir -p "$(dirname "$APPS_RAM_AUTO")"
    if [ "$SIMULAR" -eq 1 ]; then
        log "  [simulação] criaria $APPS_RAM_AUTO e carregaria: ${pastas[*]}"; return 0
    fi
    # o login chama um script: ele pula as pastas de apps que foram desinstalados depois
    {
        echo '#!/bin/sh'
        echo "# Gerado pelo $APP: carrega na RAM os apps escolhidos (os que ainda existem)"
        echo 'sleep 45'
        echo "for d in ${pastas[*]}; do"
        echo '    [ -d "$d" ] && nice -n 19 ionice -c 3 vmtouch -tqf "$d"'
        echo 'done'
    } >"$LOG_DIR/apps-ram.sh"
    chmod 755 "$LOG_DIR/apps-ram.sh"
    cat >"$APPS_RAM_AUTO" <<EOF
[Desktop Entry]
Type=Application
Name=Control Center: apps na RAM
Comment=Carrega os apps escolhidos na memória, 45 s depois do login, com prioridade mínima
Exec=$LOG_DIR/apps-ram.sh
X-GNOME-Autostart-enabled=true
Hidden=false
NoDisplay=true
EOF
    log "  carregando agora (com prioridade mínima):"
    local saida_v
    saida_v=$(nice -n 19 ionice -c 3 vmtouch -tf "${pastas[@]}" 2>&1)
    echo "$saida_v" >>"$LOG"
    grep -E 'Touched Pages|Elapsed' <<<"$saida_v" | sed 's/^ */  /'
    log "  A cada login eles são carregados de novo, 45 s depois de entrar."
    log "  É o cache do Linux: se a RAM ficar apertada, o sistema libera sozinho."
}
ram_apps_off() {
    [ -f "$APPS_RAM_AUTO" ] || return 0
    titulo "Apps na RAM: desligado"
    run rm -f "$APPS_RAM_AUTO" "$LOG_DIR/apps-ram.sh"
}

# ---- Harpy travado na RAM (serviço do usuário, sem senha) ----
HARPY_PASTA="$HOME/.local/opt/navegador-leve"
HARPY_PROG="$LOG_DIR/app/harpy-ram.py"
HARPY_SERV="otimizador-harpy-ram.service"
HARPY_UNIT="$HOME/.config/systemd/user/$HARPY_SERV"
otim_harpyram() {
    titulo "Programa do Harpy na RAM (os arquivos do programa travados com mlock)"
    if [ ! -x "$HARPY_PASTA/app/navegador-leve" ]; then
        falhou "Harpy não encontrado em $HARPY_PASTA (o AppImage solto não serve: instale pelo próprio Harpy)"; return 1
    fi
    if [ "$MEM_KB" -le 6000000 ]; then
        falhou "com ${MEM_GB} GB de RAM, travar o Harpy tiraria memória das abas: não foi ligado"; return 1
    fi
    local tam livre limite origem
    tam=$(du -sm "$HARPY_PASTA/app" | cut -f1)
    livre=$(( $(awk '/MemAvailable/ {print $2}' /proc/meminfo) / 1024 ))
    if [ "$livre" -lt $(( tam + 1024 )) ]; then
        falhou "pouca RAM livre agora ($livre MB; o Harpy ocupa $tam MB): feche alguns programas e tente de novo"; return 1
    fi
    limite=$(ulimit -Hl)
    if [ "$limite" != unlimited ] && [ $(( limite / 1024 )) -lt "$tam" ]; then
        falhou "o sistema só deixa travar $(( limite / 1024 )) MB e o Harpy precisa de $tam MB"; return 1
    fi
    if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] travaria $tam MB de $HARPY_PASTA/app pelo serviço $HARPY_SERV"; return 0; fi
    origem="$(dirname "$(readlink -f "$0")")/harpy-ram.py"
    [ -f "$origem" ] || { falhou "não achei o harpy-ram.py ao lado do script"; return 1; }
    mkdir -p "$(dirname "$HARPY_PROG")" "$(dirname "$HARPY_UNIT")"
    [ "$origem" -ef "$HARPY_PROG" ] || install -m 755 "$origem" "$HARPY_PROG" || { falhou "gravar $HARPY_PROG"; return 1; }
    cat >"$HARPY_UNIT" <<EOF
# Gerado pelo $APP: mantém os arquivos do Harpy travados na RAM
[Unit]
Description=Control Center: Harpy travado na RAM

[Service]
Type=notify
ExecStart=/usr/bin/python3 -I "%h/.local/share/otimizador-mint/app/harpy-ram.py" segurar
Restart=on-failure
RestartSec=60
TimeoutStartSec=300
Nice=10

[Install]
WantedBy=default.target
EOF
    run systemctl --user daemon-reload || return 1
    run systemctl --user enable "$HARPY_SERV" || return 1
    log "  lendo o Harpy para a RAM ($tam MB)..."
    run systemctl --user restart "$HARPY_SERV" || return 1
    # não confia no serviço: pergunta ao kernel página por página
    if saida python3 -I "$HARPY_PROG" conferir; then
        log "  Conferido no kernel: 100% do Harpy está na RAM e não sai de lá. Volta sozinho a cada login."
        log "  Quando o Harpy se atualizar, a versão nova é travada sozinha em alguns segundos."
    else
        falhou "o Harpy não ficou inteiro na RAM (veja a medição acima)"; return 1
    fi
}
otim_harpyramoff() {
    [ -f "$HARPY_UNIT" ] || return 0
    titulo "Harpy na RAM: desligado"
    run systemctl --user disable --now "$HARPY_SERV"
    run rm -f "$HARPY_UNIT"
    run systemctl --user daemon-reload
    log "  a memória volta a ser do sistema; o Harpy continua funcionando normalmente"
}

# ======================= VENTOINHAS E RGB =======================
VENT_DIR="/usr/local/lib/otimizador-mint-ventoinhas"
VENT_SERV="otimizador-mint-ventoinhas"
VENT_UNIT="/etc/systemd/system/$VENT_SERV.service"
VENT_CONF="/etc/otimizador-mint/ventoinhas.json"
IT87_VER="otimizador"
IT87_SRC="/usr/src/it87-$IT87_VER"
IT87_URL="https://github.com/frankcrawford/it87/archive/refs/heads/master.tar.gz"
IT87_CONF="/etc/modprobe.d/otimizador-it87.conf"
IT87_LOAD="/etc/modules-load.d/otimizador-it87.conf"
OPENRGB_VER="1.1"
OPENRGB_URL="https://codeberg.org/OpenRGB/OpenRGB/releases/download/release_1.1/OpenRGB_1.1_x86_64_8e16de2.AppImage"
OPENRGB_SHA="d556c2273b0ef863dbee7ffdb438304b382add5d685c93c60758b42de3b0268d"
OPENRGB_DIR="$HOME/.local/share/otimizador-mint/openrgb"
OPENRGB_UDEV="/etc/udev/rules.d/60-otimizador-openrgb.rules"
OPENRGB_SMBUS="/etc/udev/rules.d/61-otimizador-openrgb-smbus.rules"
OPENRGB_I2C="/etc/modules-load.d/otimizador-rgb-i2c.conf"     # o brilho do monitor tem o arquivo dele (DDC_I2C)

otim_ventoinhas() {
    titulo "Controle das ventoinhas (velocidade fixa ou curva por temperatura)"
    local aqui f; aqui=$(dirname "$(readlink -f "$0")")
    for f in ventoinhas.py saude_componentes.py saude_discos.py; do
        [ -f "$aqui/$f" ] || { falhou "não achei o $f ao lado do script"; return 1; }
    done
    # o serviço roda como root: usa uma cópia do root (o usuário não pode trocar o código que o root executa)
    root install -d -m 755 -o root -g root "$VENT_DIR" /etc/otimizador-mint
    for f in ventoinhas.py saude_componentes.py saude_discos.py; do
        root install -m 644 -o root -g root "$aqui/$f" "$VENT_DIR/$f"
    done
    if [ "$SIMULAR" -eq 1 ] || ! [ -f "$VENT_CONF" ]; then
        # começa no automático: nada muda até você escolher um perfil ou uma curva na página
        grava_root "$VENT_CONF" <<<'{"perfil": "auto", "ventoinhas": {}}'
    fi
    grava_root "$VENT_UNIT" <<EOF
# Gerado pelo $APP: aplica a curva de cada ventoinha a cada 2 segundos.
# Ao parar (ou se cair), as ventoinhas voltam para o controle automático do BIOS e do driver.
[Unit]
Description=Control Center: controle das ventoinhas
After=systemd-modules-load.service nvidia-persistenced.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 -I $VENT_DIR/ventoinhas.py --servico
Restart=always
RestartSec=5
Nice=-5

[Install]
WantedBy=multi-user.target
EOF
    root systemctl daemon-reload
    root systemctl enable "$VENT_SERV.service"
    root systemctl restart "$VENT_SERV.service"
    if [ "$SIMULAR" -eq 0 ]; then
        sleep 3
        if systemctl is-active -q "$VENT_SERV.service"; then
            log "  Conferido: o serviço está rodando. Escolha o perfil ou a curva na página Ventoinhas e RGB."
        else
            falhou "o serviço das ventoinhas não ficou rodando (veja: journalctl -u $VENT_SERV)"; return 1
        fi
    fi
}
otim_ventoinhasoff() {
    [ -f "$VENT_UNIT" ] || [ -d "$VENT_DIR" ] || return 0
    titulo "Controle das ventoinhas: desligado (voltam para o automático do BIOS e do driver)"
    root systemctl disable --now "$VENT_SERV.service"       # ao parar, o serviço devolve o automático
    root rm -f "$VENT_UNIT" "$VENT_CONF"
    root rm -rf "$VENT_DIR"
    root systemctl daemon-reload
}

otim_it87() {
    titulo "Driver das ventoinhas da placa-mãe (it87, do projeto frankcrawford/it87): em teste até reiniciar"
    log "  O kernel não tem driver para o chip das ventoinhas de várias placas Gigabyte (IT8686E, IT8688E, IT8689E)."
    log "  Este é o driver mais usado para elas; ele é compilado para o seu kernel (DKMS) e recompilado sozinho"
    log "  quando o kernel atualiza. Fica valendo só até reiniciar: se estiver tudo bem, confirme na página."
    apt_update
    instalar dkms build-essential "linux-headers-$(uname -r)" curl || { falhou "instalar o que o driver precisa"; return 1; }
    if [ "$SIMULAR" -eq 1 ]; then
        log "  [simulação] baixaria $IT87_URL, compilaria com o DKMS e carregaria o it87 (sem ignore_resource_conflict)"
        return 0
    fi
    if ! dkms status -m it87 -v "$IT87_VER" 2>/dev/null | grep -q "$(uname -r).*installed"; then
        local tmp; tmp=$(mktemp -d)
        curl -fsSL --max-time 180 -o "$tmp/it87.tar.gz" "$IT87_URL" || { rm -rf "$tmp"; falhou "baixar o driver (sem internet?)"; return 1; }
        dkms status -m it87 -v "$IT87_VER" 2>/dev/null | grep -q . && root dkms remove -m it87 -v "$IT87_VER" --all
        root rm -rf "$IT87_SRC"
        root mkdir -p "$IT87_SRC"
        # a pasta Research tem 29 MB de PDFs dos chips: não precisa para compilar
        root tar -xzf "$tmp/it87.tar.gz" --strip-components=1 --exclude='*/Research' -C "$IT87_SRC" \
            || { rm -rf "$tmp"; falhou "abrir o driver baixado"; return 1; }
        rm -rf "$tmp"
        grava_root "$IT87_SRC/VERSION" <<<"$IT87_VER"
        grava_root "$IT87_SRC/dkms.conf" <<FIM_DKMS
PACKAGE_NAME="it87"
PACKAGE_VERSION="$IT87_VER"
MAKE[0]="make TARGET=\${kernelver} DRIVER_VERSION=$IT87_VER"
BUILT_MODULE_NAME[0]="it87"
DEST_MODULE_LOCATION[0]="/updates/dkms"
AUTOINSTALL="yes"
FIM_DKMS
        root dkms add -m it87 -v "$IT87_VER" || { falhou "registrar o driver no DKMS"; return 1; }
        root dkms install -m it87 -v "$IT87_VER" || { falhou "compilar o driver (veja /var/lib/dkms/it87/$IT87_VER/build/make.log)"; return 1; }
    fi
    # sem ignore_resource_conflict: nas Gigabyte novas o driver usa o MMIO e não disputa o chip com o BIOS.
    # Se o BIOS não deixar, é melhor ficar sem do que arriscar travamentos.
    root modprobe -r it87 2>/dev/null
    if ! root modprobe it87; then
        falhou "o driver não reconheceu o chip desta placa ou o BIOS não liberou o acesso (nada ficou carregado)"
        return 1
    fi
    sleep 1
    if grep -qlE '^it8' /sys/class/hwmon/hwmon*/name 2>/dev/null; then
        log "  Conferido: o Linux agora vê as ventoinhas da placa-mãe ($(grep -hE '^it8' /sys/class/hwmon/hwmon*/name | cut -d_ -f1 | sort -u | tr '\n' ' '))."
        log "  Em teste: reiniciar o PC tira o driver. Use o PC um pouco e, se estiver tudo bem, clique em"
        log "  \"Está funcionando, manter\" na página Ventoinhas e RGB."
        systemctl is-active -q "$VENT_SERV.service" && root systemctl restart "$VENT_SERV.service"
    else
        falhou "o driver carregou, mas não apareceu nenhuma ventoinha controlável"; return 1
    fi
}
otim_it87manter() {
    titulo "Driver das ventoinhas da placa-mãe: carrega sozinho em todo boot"
    dkms status -m it87 -v "$IT87_VER" 2>/dev/null | grep -q installed || { falhou "o driver não está instalado"; return 1; }
    grava_root "$IT87_LOAD" <<<"it87"
}
otim_it87off() {
    [ -f "$IT87_CONF" ] || [ -f "$IT87_LOAD" ] || [ -d "$IT87_SRC" ] || [ -d /var/lib/dkms/it87 ] || return 0
    titulo "Driver das ventoinhas da placa-mãe: removido (o BIOS volta a cuidar delas sozinho)"
    systemctl is-active -q "$VENT_SERV.service" && root systemctl restart "$VENT_SERV.service"
    root modprobe -r it87 2>/dev/null
    root rm -f "$IT87_CONF" "$IT87_LOAD"
    dkms status -m it87 -v "$IT87_VER" 2>/dev/null | grep -q . && root dkms remove -m it87 -v "$IT87_VER" --all
    root rm -rf "$IT87_SRC"
}

RGB_SIS_DIR="/usr/local/lib/otimizador-mint-rgb"
RGB_SIS_SERV="otimizador-mint-rgb"
RGB_SIS_UNIT="/etc/systemd/system/$RGB_SIS_SERV.service"
RGB_SONO="/usr/lib/systemd/system-sleep/otimizador-mint-rgb"

otim_rgbenergia() {
    titulo "RGB: apagar as luzes ao desligar e suspender, e acender ao ligar"
    log "  A placa-mãe continua mandando energia para a controladora RGB com o PC desligado, então as luzes"
    log "  ficavam acesas. Um serviço do sistema apaga ao desligar, reiniciar ou suspender e acende de novo"
    log "  com a sua escolha logo no boot (antes do login) e ao voltar da suspensão."
    local aqui; aqui=$(dirname "$(readlink -f "$0")")
    [ -f "$aqui/rgb.py" ] || { falhou "não achei o rgb.py ao lado do script"; return 1; }
    [ -x "$OPENRGB_DIR/OpenRGB.AppImage" ] || { falhou "ative o RGB primeiro (página Ventoinhas e RGB)"; return 1; }
    if [ "$SIMULAR" -eq 1 ]; then
        log "  [simulação] copiaria o OpenRGB e o rgb.py para $RGB_SIS_DIR (do root) e criaria $RGB_SIS_UNIT e $RGB_SONO"
        return 0
    fi
    echo "$OPENRGB_SHA  $OPENRGB_DIR/OpenRGB.AppImage" | sha256sum -c --status \
        || { falhou "o OpenRGB da pasta do app não confere com o oficial: ative o RGB de novo"; return 1; }
    # o serviço roda como root: usa uma cópia do root (o usuário não pode trocar o que o root executa).
    # Extraído, para não depender do FUSE durante o desligamento.
    root install -d -m 755 -o root -g root "$RGB_SIS_DIR" "$RGB_SIS_DIR/config"
    root install -m 644 -o root -g root "$aqui/rgb.py" "$RGB_SIS_DIR/rgb.py"
    # só extrai de novo quando a versão muda (a marca guarda o sha256 do AppImage extraído)
    if [ "$(cat "$RGB_SIS_DIR/versao" 2>/dev/null)" != "$OPENRGB_SHA" ] || [ ! -x "$RGB_SIS_DIR/squashfs-root/AppRun" ]; then
        root rm -rf "$RGB_SIS_DIR/squashfs-root" "$RGB_SIS_DIR/OpenRGB.AppImage"
        root install -m 755 -o root -g root "$OPENRGB_DIR/OpenRGB.AppImage" "$RGB_SIS_DIR/OpenRGB.AppImage"
        root sh -c "cd '$RGB_SIS_DIR' && ./OpenRGB.AppImage --appimage-extract >/dev/null" \
            || { falhou "extrair o OpenRGB"; return 1; }
        root rm -f "$RGB_SIS_DIR/OpenRGB.AppImage"           # o serviço usa só a versão extraída
        root chown -R root:root "$RGB_SIS_DIR/squashfs-root"
        root chmod -R go-w "$RGB_SIS_DIR/squashfs-root"
        grava_root "$RGB_SIS_DIR/versao" <<<"$OPENRGB_SHA"
    fi
    # o tamanho dos conectores ARGB que você configurou vale também para o serviço
    [ -f "$OPENRGB_DIR/config/Configuration.json" ] && \
        root install -m 644 -o root -g root "$OPENRGB_DIR/config/Configuration.json" "$RGB_SIS_DIR/config/Configuration.json"
    grava_root "$RGB_SIS_UNIT" <<EOF
# Gerado pelo $APP: apaga o RGB ao desligar/reiniciar e acende com a sua escolha ao ligar
[Unit]
Description=Control Center: luzes RGB apagam ao desligar e acendem ao ligar
After=systemd-udevd.service systemd-udev-trigger.service local-fs.target
Wants=systemd-udev-trigger.service

[Service]
# "simple" para o boot não esperar: acender as luzes leva uns 3 segundos
Type=simple
RemainAfterExit=yes
Environment=HOME=/root QT_QPA_PLATFORM=offscreen CCFH_RGB_PASTA=$RGB_SIS_DIR CCFH_RGB_ESCOLHA=$HOME/.config/otimizador-mint/rgb.json
ExecStart=/bin/sh -c 'sleep 2; exec /usr/bin/python3 -I $RGB_SIS_DIR/rgb.py --reaplicar'
ExecStop=/usr/bin/python3 -I $RGB_SIS_DIR/rgb.py --apagar
TimeoutSec=60

[Install]
WantedBy=multi-user.target
EOF
    grava_root "$RGB_SONO" <<EOF
#!/bin/sh
# Gerado pelo $APP: apaga o RGB ao suspender ou hibernar e acende ao voltar
export HOME=/root QT_QPA_PLATFORM=offscreen CCFH_RGB_PASTA=$RGB_SIS_DIR CCFH_RGB_ESCOLHA=$HOME/.config/otimizador-mint/rgb.json
case "\$1" in
    pre)  timeout 30 /usr/bin/python3 -I $RGB_SIS_DIR/rgb.py --apagar ;;
    post) sleep 2; timeout 30 /usr/bin/python3 -I $RGB_SIS_DIR/rgb.py --reaplicar ;;
esac
exit 0
EOF
    root chmod 755 "$RGB_SONO"
    root systemctl daemon-reload
    root systemctl enable "$RGB_SIS_SERV.service"
    root systemctl start "$RGB_SIS_SERV.service"
    if systemctl is-active -q "$RGB_SIS_SERV.service"; then
        log "  Conferido: o serviço está ligado. As luzes apagam ao desligar e acendem no próximo boot."
    else
        falhou "o serviço do RGB não ficou ligado (veja: journalctl -u $RGB_SIS_SERV)"; return 1
    fi
}
otim_rgbenergiaoff() {
    [ -f "$RGB_SIS_UNIT" ] || [ -f "$RGB_SONO" ] || [ -d "$RGB_SIS_DIR" ] || return 0
    titulo "RGB: as luzes voltam a ficar como estão ao desligar"
    root systemctl disable --now "$RGB_SIS_SERV.service"       # parar apaga as luzes agora...
    root rm -f "$RGB_SIS_UNIT" "$RGB_SONO"
    root systemctl daemon-reload
    root systemctl reset-failed "$RGB_SIS_SERV.service" 2>/dev/null
    root rm -rf "$RGB_SIS_DIR"
    # ...então acende de novo com a sua escolha (como usuário, que tem acesso ao USB enquanto está logado)
    [ "$SIMULAR" -eq 0 ] && [ -f "$(dirname "$(readlink -f "$0")")/rgb.py" ] && \
        python3 -I "$(dirname "$(readlink -f "$0")")/rgb.py" --reaplicar >/dev/null 2>&1
    return 0
}

otim_openrgb() {
    titulo "RGB: OpenRGB $OPENRGB_VER embutido no Control Center (acesso só pelo USB)"
    log "  O OpenRGB é software livre (GPL-2.0, https://codeberg.org/OpenRGB/OpenRGB). O app baixa a versão oficial"
    log "  para dentro da pasta dele ($OPENRGB_DIR), confere o arquivo e usa por baixo da página Ventoinhas e RGB."
    [ "$(uname -m)" = x86_64 ] || { falhou "o OpenRGB embutido só existe para PC de 64 bits (x86_64)"; return 1; }
    local aqui; aqui=$(dirname "$(readlink -f "$0")")
    [ -f "$aqui/openrgb-usb.rules" ] || { falhou "não achei o openrgb-usb.rules ao lado do script"; return 1; }
    if [ "$SIMULAR" -eq 1 ]; then
        log "  [simulação] baixaria $OPENRGB_URL (37 MB) e conferiria o sha256 $OPENRGB_SHA"
        log "  [simulação] instalaria $OPENRGB_UDEV (só USB e HID: sem SMBus e sem Super I/O)"
        return 0
    fi
    mkdir -p "$OPENRGB_DIR"
    local arq="$OPENRGB_DIR/OpenRGB.AppImage"
    if ! echo "$OPENRGB_SHA  $arq" | sha256sum -c --status 2>/dev/null; then
        log "  baixando o OpenRGB $OPENRGB_VER (37 MB)..."
        curl -fsSL --max-time 600 -o "$arq.part" "$OPENRGB_URL" || { rm -f "$arq.part"; falhou "baixar o OpenRGB (sem internet?)"; return 1; }
        if ! echo "$OPENRGB_SHA  $arq.part" | sha256sum -c --status; then
            rm -f "$arq.part"; falhou "o arquivo baixado não confere com o oficial (sha256): não foi usado"; return 1
        fi
        mv "$arq.part" "$arq"
        rm -rf "$OPENRGB_DIR/squashfs-root"
    fi
    chmod 755 "$arq"
    log "  Conferido: é o arquivo oficial do OpenRGB $OPENRGB_VER (sha256 igual ao publicado)."
    # sem a libfuse2 o AppImage não abre direto: extrai uma vez dentro da mesma pasta
    if ! ls /usr/lib/x86_64-linux-gnu/libfuse.so.2* >/dev/null 2>&1 && [ ! -x "$OPENRGB_DIR/squashfs-root/AppRun" ]; then
        log "  sem a libfuse2: extraindo o OpenRGB na pasta do app"
        ( cd "$OPENRGB_DIR" && ./OpenRGB.AppImage --appimage-extract >/dev/null ) || { falhou "extrair o OpenRGB"; return 1; }
    fi
    root install -m 644 -o root -g root "$aqui/openrgb-usb.rules" "$OPENRGB_UDEV"
    root udevadm control --reload-rules
    root udevadm trigger --subsystem-match=hidraw --subsystem-match=usb --action=change
    log "  Pronto: a página Ventoinhas e RGB mostra o que tem RGB neste PC (acesso só pelo USB)."
}
otim_openrgboff() {
    [ -d "$OPENRGB_DIR" ] || [ -f "$OPENRGB_UDEV" ] || [ -f "$OPENRGB_SMBUS" ] || return 0
    titulo "OpenRGB: removido do Control Center (o RGB fica como está até o PC ficar sem energia)"
    otim_rgbenergiaoff
    if [ "$SIMULAR" -eq 1 ]; then
        log "  [simulação] fecharia o OpenRGB escondido e apagaria $OPENRGB_DIR e a escolha de RGB salva"
    else
        pkill -f "$OPENRGB_DIR/" 2>/dev/null
        rm -rf "$OPENRGB_DIR"
        rm -f "$HOME/.config/otimizador-mint/rgb.json"
    fi
    otim_openrgbsmbusoff
    [ -f "$OPENRGB_UDEV" ] && root rm -f "$OPENRGB_UDEV" && root udevadm control --reload-rules
    return 0
}
otim_openrgbsmbus() {
    titulo "RGB: acesso ao SMBus (RGB de memória e de algumas placas de vídeo)"
    log "  Deixa o OpenRGB procurar RGB no barramento SMBus. Em casos raros, essa procura já fez controladores"
    log "  de RGB pararem de responder: ligue só se a sua memória ou placa de vídeo tem RGB."
    grava_root "$OPENRGB_I2C" <<<"i2c-dev"
    grava_root "$OPENRGB_SMBUS" <<<'# Gerado pelo Control Center: OpenRGB no SMBus (RGB de memória e de placas de vídeo)
KERNEL=="i2c-[0-9]*", TAG+="uaccess"'
    root modprobe i2c-dev
    root udevadm control --reload-rules
    root udevadm trigger --subsystem-match=i2c-dev --action=change
}
otim_openrgbsmbusoff() {
    [ -f "$OPENRGB_SMBUS" ] || [ -f "$OPENRGB_I2C" ] || return 0
    titulo "RGB: acesso ao SMBus desligado"
    root rm -f "$OPENRGB_SMBUS" "$OPENRGB_I2C"
    root udevadm control --reload-rules
}

# ======================= REDE: pacotes, DNS e placa de rede =======================
PACOTES_FILE="/etc/sysctl.d/99-zz-otimizador-pacotes.conf"
PACOTES_ANTES="$BACKUP_DIR/pacotes-antes.conf"
PACOTES_CHAVES="net.ipv4.tcp_fastopen net.ipv4.tcp_mtu_probing net.ipv4.tcp_slow_start_after_idle net.core.rmem_max net.core.wmem_max net.ipv4.tcp_rmem net.ipv4.tcp_wmem net.core.netdev_max_backlog"
ETH_ESTADO="$BACKUP_DIR/eth-forcado"

rede_pacotes() {
    titulo "Ajustes de pacotes TCP (abertura rápida, MTU automático, buffers maiores)"
    if [ ! -f "$PACOTES_ANTES" ] && [ "$SIMULAR" -eq 0 ]; then
        local k; for k in $PACOTES_CHAVES; do echo "$k=$(sysctl -n "$k" 2>/dev/null)"; done | grava_root "$PACOTES_ANTES"
    fi
    grava_root "$PACOTES_FILE" <<EOF
# Gerado pelo $APP
# TCP Fast Open: reconexões aos mesmos sites mandam dados já no primeiro pacote
net.ipv4.tcp_fastopen=3
# descobre o tamanho máximo de pacote do caminho sozinho (evita travadas em VPN/PPPoE)
net.ipv4.tcp_mtu_probing=1
# não volta à "partida lenta" depois de uma pausa (streaming e jogos respondem melhor)
net.ipv4.tcp_slow_start_after_idle=0
# buffers maiores: downloads rápidos aproveitam melhor a banda
net.core.rmem_max=16777216
net.core.wmem_max=16777216
net.ipv4.tcp_rmem=4096 131072 16777216
net.ipv4.tcp_wmem=4096 65536 16777216
net.core.netdev_max_backlog=4096
EOF
    root sysctl -p "$PACOTES_FILE"
}
rede_pacotes_off() {
    [ -f "$PACOTES_FILE" ] || return 0
    titulo "Ajustes de pacotes TCP: de volta ao padrão"
    root rm -f "$PACOTES_FILE"
    if [ -f "$PACOTES_ANTES" ]; then
        local l
        while IFS= read -r l; do [ -n "${l#*=}" ] && root sysctl -w "$l"; done <"$PACOTES_ANTES"
        root rm -f "$PACOTES_ANTES"
    fi
}
dns_usar() {   # dns_usar IP-principal  (escolhido pelo teste de latência da janela)
    case "$1" in
        1.1.1.1) DNS_NOME="Cloudflare"; DNS4="1.1.1.1 1.0.0.1"; DNS6="2606:4700:4700::1111 2606:4700:4700::1001" ;;
        8.8.8.8) DNS_NOME="Google"; DNS4="8.8.8.8 8.8.4.4"; DNS6="2001:4860:4860::8888 2001:4860:4860::8844" ;;
        9.9.9.9) DNS_NOME="Quad9"; DNS4="9.9.9.9 149.112.112.112"; DNS6="2620:fe::fe 2620:fe::9" ;;
        208.67.222.222) DNS_NOME="OpenDNS"; DNS4="208.67.222.222 208.67.220.220"; DNS6="2620:119:35::35 2620:119:53::53" ;;
        94.140.14.14) DNS_NOME="AdGuard"; DNS4="94.140.14.14 94.140.15.15"; DNS6="2a10:50c0::ad1:ff 2a10:50c0::ad2:ff" ;;
        roteador) otim_dnsoff; return ;;
        *) falhou "DNS desconhecido: $1"; return 1 ;;
    esac
    DNS_NOME="$DNS_NOME: ${DNS4// / e }"
    otim_dns
}
rede_eth() {   # rede_eth IFACE:auto | IFACE:VELOCIDADE:full|half
    local ifc=${1%%:*} resto=${1#*:} vel dup uuid tipo dev nomeif
    [ -d "/sys/class/net/$ifc" ] || { falhou "placa $ifc não encontrada"; return 1; }
    command -v ethtool >/dev/null || { apt_update; instalar ethtool; }
    if [ "$resto" = auto ]; then
        titulo "Placa $ifc: negociação automática de velocidade e duplex (recomendado)"
        root ethtool -s "$ifc" autoneg on
    else
        vel=${resto%%:*}; dup=${resto#*:}
        case "$dup" in full|half) ;; *) falhou "duplex inválido: $dup"; return 1 ;; esac
        titulo "Placa $ifc: fixando $vel Mb/s, $dup duplex (sem negociação)"
        aviso "Se o roteador/switch não estiver no mesmo modo, a conexão fica lenta ou cai. Volte para automático se notar isso."
        root ethtool -s "$ifc" speed "$vel" duplex "$dup" autoneg off
    fi
    # grava na conexão do NetworkManager, para valer depois de reiniciar
    while IFS=: read -r uuid tipo dev; do
        [ "$tipo" = 802-3-ethernet ] || continue
        nomeif=$(nmcli -g connection.interface-name con show "$uuid" 2>/dev/null)
        [ "$dev" = "$ifc" ] || [ "$nomeif" = "$ifc" ] || [ -z "$nomeif" ] || continue
        if [ "$resto" = auto ]; then
            root nmcli con mod "$uuid" 802-3-ethernet.auto-negotiate yes 802-3-ethernet.speed 0 802-3-ethernet.duplex ""
        else
            root nmcli con mod "$uuid" 802-3-ethernet.auto-negotiate no 802-3-ethernet.speed "$vel" 802-3-ethernet.duplex "$dup"
        fi
        log "  salvo na conexão \"$(nmcli -g connection.id con show "$uuid" 2>/dev/null)\""
    done < <(nmcli -t -f UUID,TYPE,DEVICE con show 2>/dev/null)
    if [ "$SIMULAR" -eq 0 ]; then
        if [ "$resto" = auto ]; then
            [ -f "$ETH_ESTADO" ] && grep -vx "$ifc" "$ETH_ESTADO" | grava_root "$ETH_ESTADO"
        else
            { cat "$ETH_ESTADO" 2>/dev/null; echo "$ifc"; } | sort -u | grava_root "$ETH_ESTADO"
        fi
        sleep 2
        log "  agora: $(cat "/sys/class/net/$ifc/speed" 2>/dev/null || echo ?) Mb/s, $(cat "/sys/class/net/$ifc/duplex" 2>/dev/null || echo ?) duplex (sem cabo aparece desconhecido)"
    fi
}
rede_eth_reverter() {
    [ -s "$ETH_ESTADO" ] || return 0
    local i; while read -r i; do [ -n "$i" ] && rede_eth "$i:auto"; done < <(cat "$ETH_ESTADO")
}

# ======================= DESLIGAR CADA AJUSTE (um por um) =======================
# Cada interruptor da janela liga com "item" e desliga com "itemoff".
otim_zramoff() {
    titulo "zram desligado (o swap volta a ser só o do disco)"
    systemctl list-unit-files zramswap.service >/dev/null 2>&1 && root systemctl disable --now zramswap
    [ -f "$BACKUP_DIR/zramswap.orig" ] && root cp -a "$BACKUP_DIR/zramswap.orig" /etc/default/zramswap
}
otim_earlyoomoff() {
    titulo "Anti-travamento (earlyoom) desligado"
    systemctl list-unit-files earlyoom.service >/dev/null 2>&1 && root systemctl disable --now earlyoom
    [ -f "$BACKUP_DIR/earlyoom.orig" ] && root cp -a "$BACKUP_DIR/earlyoom.orig" /etc/default/earlyoom
    if [ -f "$BACKUP_DIR/systemd-oomd-desligado" ]; then
        root systemctl enable --now systemd-oomd.socket systemd-oomd.service
        root rm -f "$BACKUP_DIR/systemd-oomd-desligado"
    fi
}
otim_preloadoff() {
    titulo "preload desligado"
    systemctl list-unit-files preload.service >/dev/null 2>&1 && root systemctl disable --now preload
}
otim_tlpoff() {
    titulo "TLP desligado (a economia de bateria volta ao padrão do sistema)"
    systemctl list-unit-files tlp.service >/dev/null 2>&1 && root systemctl disable --now tlp
}
restaurar_sysctl_de_fora() {
    # devolve os arquivos de memória que eram seus (ou de outro programa) antes do otimizador
    local b destino
    for b in "$BACKUP_DIR"/sysctl-de-fora/*; do
        [ -f "$b" ] || continue
        destino=$(basename "$b" | tr _ /)
        log "  restaurando $destino"
        root cp -a "$b" "$destino" && root rm -f "$b"
    done
}
otim_memoriaoff() {
    titulo "Memória virtual de volta ao padrão do Mint"
    root rm -f "$SYSCTL_FILE" "$SYSCTL_ANTIGO"
    restaurar_sysctl_de_fora
    if grep -qs zram /proc/swaps && grep -hsE '^ *vm\.swappiness *= *[0-5]?[0-9] *$' /etc/sysctl.d/*.conf /etc/sysctl.conf >/dev/null; then
        aviso "O swappiness que voltou é baixo para quem usa zram (o recomendado é 100 ou mais)."
    fi
    # valores padrão do kernel do Ubuntu/Mint (o arquivo removido só some no próximo boot)
    root sysctl -w vm.swappiness=60 vm.page-cluster=3 vm.vfs_cache_pressure=100 \
        vm.dirty_background_ratio=10 vm.dirty_ratio=20
    root sysctl --system
}
otim_discooff() {
    titulo "Agendador do disco de volta ao padrão"
    if [ -f "$APPS_RAM_AUTO" ] || [ -f "$DESFRAG_UNIT.timer" ]; then
        aviso "Apps na RAM e desfragmentação automática usam prioridade mínima de disco, que só o BFQ respeita: sem ele, eles passam a disputar o HD com o que você estiver usando."
    fi
    root rm -f "$UDEV_FILE" "$MODULO_FILE"
    root udevadm control --reload-rules
    local d
    for d in /sys/block/sd*; do
        [ "$(cat "$d/queue/rotational" 2>/dev/null)" = 1 ] && root sh -c "echo mq-deadline > $d/queue/scheduler"
    done
}
ANIM_ANTES="$LOG_DIR/animacoes-antes.txt"
# canal|propriedade|tipo|valor desejado
ANIM_PROPS="xsettings|/Gtk/EnableAnimations|bool|false
xfwm4|/general/show_frame_shadow|bool|false
xfwm4|/general/show_popup_shadow|bool|false
xfwm4|/general/show_dock_shadow|bool|false
xfwm4|/general/frame_opacity|int|100
xfwm4|/general/inactive_opacity|int|100
xfwm4|/general/move_opacity|int|100
xfwm4|/general/resize_opacity|int|100
xfwm4|/general/popup_opacity|int|100
xfce4-notifyd|/do-fadeout|bool|false
xfce4-notifyd|/do-slideout|bool|false"
gtk_ini() {   # gtk_ini ARQUIVO VALOR: grava gtk-enable-animations sem mexer no resto do arquivo
    local f="$1" v="$2"
    [ "$SIMULAR" -eq 1 ] && { log "  [simulação] gtk-enable-animations=$v em ${f/#$HOME/\~}"; return 0; }
    mkdir -p "$(dirname "$f")"
    [ -f "$f" ] || printf '[Settings]\n' >"$f"
    grep -q '^\[Settings\]' "$f" || printf '[Settings]\n' >>"$f"
    if grep -q '^gtk-enable-animations' "$f"; then sed -i "s/^gtk-enable-animations.*/gtk-enable-animations=$v/" "$f"
    else sed -i "/^\[Settings\]/a gtk-enable-animations=$v" "$f"; fi
}
otim_animacoes() {
    titulo "Sem animações e efeitos: menus, abas e janelas aparecem na hora"
    command -v xfconf-query >/dev/null || { aviso "xfconf-query não encontrado"; return; }
    local canal prop tipo valor atual
    if [ ! -f "$ANIM_ANTES" ] && [ "$SIMULAR" -eq 0 ]; then   # guarda como estava, para o desfazer
        while IFS='|' read -r canal prop tipo valor; do
            atual=$(xfconf-query -c "$canal" -p "$prop" 2>/dev/null) || atual="@vazio@"
            echo "$canal|$prop|$tipo|$atual"
        done <<<"$ANIM_PROPS" >"$ANIM_ANTES"
    fi
    while IFS='|' read -r canal prop tipo valor; do
        run xfconf-query -c "$canal" -p "$prop" -n -t "$tipo" -s "$valor"
    done <<<"$ANIM_PROPS"
    gtk_ini "$HOME/.config/gtk-3.0/settings.ini" 0
    gtk_ini "$HOME/.config/gtk-4.0/settings.ini" 0
    log "  GTK sem animações, janelas e menus sem sombra nem transparência, notificações sem esmaecer"
    log "  o tema, os ícones e o compositor continuam como estão; programas já abertos mudam na hora"
}
otim_animacoesoff() {
    [ -f "$ANIM_ANTES" ] || grep -qs '^gtk-enable-animations=0' "$HOME/.config/gtk-3.0/settings.ini" || return 0
    titulo "Animações e efeitos de volta"
    local canal prop tipo valor
    if [ -f "$ANIM_ANTES" ]; then
        while IFS='|' read -r canal prop tipo valor; do
            if [ "$valor" = "@vazio@" ]; then run xfconf-query -c "$canal" -p "$prop" -r
            else run xfconf-query -c "$canal" -p "$prop" -n -t "$tipo" -s "$valor"; fi
        done <"$ANIM_ANTES"
        [ "$SIMULAR" -eq 0 ] && rm -f "$ANIM_ANTES"
    fi
    local f; for f in "$HOME/.config/gtk-3.0/settings.ini" "$HOME/.config/gtk-4.0/settings.ini"; do
        [ -f "$f" ] && { [ "$SIMULAR" -eq 1 ] || sed -i '/^gtk-enable-animations=0$/d' "$f"; }
    done
}
otim_compositoroff() {
    titulo "Efeitos visuais do XFCE de volta"
    command -v xfconf-query >/dev/null && run xfconf-query -c xfwm4 -p /general/use_compositing -s true
}
otim_gruboff() {
    if [ -f "$BACKUP_DIR/grub.orig" ]; then
        titulo "Menu do GRUB de volta ao tempo original"
        # só a linha do tempo: o arquivo guarda também outros ajustes (preempt, zswap) e o que você tiver mudado
        local linha; linha=$(grep -m1 '^GRUB_TIMEOUT=' "$BACKUP_DIR/grub.orig")
        if [ -n "$linha" ] && [ "$linha" != "$(grep -m1 '^GRUB_TIMEOUT=' /etc/default/grub)" ]; then
            root sed -i "s/^GRUB_TIMEOUT=.*/$linha/" /etc/default/grub
            root update-grub
        fi
    else
        titulo "GRUB: o app não mudou o tempo do menu (nada a desfazer)"
    fi
}
otim_aptrapidooff() {
    titulo "apt update volta a baixar as traduções"
    root rm -f "$APT_FILE"
}

# ======================= PERMANÊNCIA NA REDE =======================
# Um script de "dispatcher" do NetworkManager roda toda vez que uma conexão sobe:
# reaplica o Wi-Fi sem economia e o DNS escolhido, inclusive em redes novas.
DISPATCHER="/etc/NetworkManager/dispatcher.d/90-otimizador-mint"
ESCOLHAS="/etc/otimizador-mint"
DNS_ESCOLHA="$ESCOLHAS/dns"
instalar_dispatcher() {
    grava_root "$DISPATCHER" <<'EOF'
#!/bin/sh
# Gerado pelo Control Center: mantém os ajustes de rede em toda conexão nova.
IFACE="$1"; ACAO="$2"
[ "$ACAO" = up ] || exit 0
# Wi-Fi sem economia de energia (se o ajuste estiver ligado)
if [ -f /etc/NetworkManager/conf.d/zz-otimizador-wifi.conf ] && [ -d "/sys/class/net/$IFACE/wireless" ] \
   && command -v iw >/dev/null; then
    iw dev "$IFACE" set power_save off 2>/dev/null
    if [ -n "$CONNECTION_UUID" ] && [ "$(nmcli -g 802-11-wireless.powersave con show "$CONNECTION_UUID" 2>/dev/null)" != disable ]; then
        nmcli con mod "$CONNECTION_UUID" 802-11-wireless.powersave 2 2>/dev/null
        mkdir -p /var/backups/otimizador-mint
        echo "$CONNECTION_UUID" >>/var/backups/otimizador-mint/wifi-conexoes
    fi
fi
# DNS escolhido (se houver)
if [ -f /etc/otimizador-mint/dns ] && [ -n "$CONNECTION_UUID" ]; then
    . /etc/otimizador-mint/dns
    tipo=$(nmcli -g connection.type con show "$CONNECTION_UUID" 2>/dev/null)
    case "$tipo" in 802-11-wireless|802-3-ethernet) ;; *) exit 0 ;; esac
    atual=$(nmcli -g ipv4.dns con show "$CONNECTION_UUID" 2>/dev/null | tr ',' ' ')
    if [ "$atual" != "$DNS4" ]; then
        nmcli con mod "$CONNECTION_UUID" ipv4.dns "$DNS4" ipv4.ignore-auto-dns yes \
            ipv6.dns "$DNS6" ipv6.ignore-auto-dns yes
        mkdir -p /var/backups/otimizador-mint
        echo "$CONNECTION_UUID" >>/var/backups/otimizador-mint/dns-conexoes
        nmcli dev reapply "$IFACE" >/dev/null 2>&1 &
    fi
fi
exit 0
EOF
    root chmod 755 "$DISPATCHER"
}
remover_dispatcher_se_sobrar() {
    [ -f "$WIFI_NM" ] || [ -f "$DNS_ESCOLHA" ] || root rm -f "$DISPATCHER"
}

# ======================= BOOT (versão 1.9) =======================
INITRAMFS_CONF="/etc/initramfs-tools/initramfs.conf"
otim_initramfs() {
    titulo "Initramfs enxuto: o boot carrega só os módulos deste PC"
    local kern; kern=$(uname -r)
    local antes; antes=$(du -m "/boot/initrd.img-$kern" 2>/dev/null | cut -f1)
    grep -q '^MODULES=dep' "$INITRAMFS_CONF" && { log "  já está enxuto (${antes:-?} MB)"; return 0; }
    if [ -f "$BACKUP_DIR/initramfs-nao-ajuda" ]; then
        log "  neste PC o enxuto fica maior (firmware da placa de vídeo): continua o completo"; return 0
    fi
    backup "$INITRAMFS_CONF"
    root sed -i 's/^MODULES=.*/MODULES=dep/' "$INITRAMFS_CONF"
    # só o kernel atual: os mais antigos continuam completos, de reserva
    root update-initramfs -u -k "$kern"
    [ "$SIMULAR" -eq 1 ] && return 0
    local depois; depois=$(du -m "/boot/initrd.img-$kern" | cut -f1)
    # com o driver da NVIDIA o "só deste PC" leva o firmware de todas as placas dela e fica MAIOR: aí não vale a pena
    if [ -n "$antes" ] && [ "$depois" -ge "$antes" ]; then
        aviso "Neste PC o initramfs enxuto ficou maior ($antes MB -> $depois MB), por causa do firmware da placa de vídeo. Voltei ao completo."
        root sed -i 's/^MODULES=.*/MODULES=most/' "$INITRAMFS_CONF"
        root update-initramfs -u -k "$kern"
        echo "$antes $depois" | grava_root "$BACKUP_DIR/initramfs-nao-ajuda"
        return 0
    fi
    echo "$antes" | grava_root "$BACKUP_DIR/initramfs-antes-mb"
    # confere se o novo tem o que o boot precisa (sistema de arquivos e controlador do disco)
    if ! lsinitramfs "/boot/initrd.img-$kern" 2>/dev/null | grep -qE '/(ext4|btrfs|xfs)(\.ko|/)' \
       || ! lsinitramfs "/boot/initrd.img-$kern" 2>/dev/null | grep -qE '(ahci|nvme|sd_mod)'; then
        aviso "O initramfs novo parece incompleto: voltando ao completo por segurança."
        root sed -i 's/^MODULES=.*/MODULES=most/' "$INITRAMFS_CONF"
        root update-initramfs -u -k "$kern"
        falhou "initramfs enxuto desfeito"; return 1
    fi
    log "  $antes MB -> $depois MB (menos para o disco ler a cada boot)"
    log "  Se um dia não ligar: segure Shift ao ligar e escolha o kernel anterior no menu do GRUB."
}
otim_initramfsoff() {
    grep -q '^MODULES=dep' "$INITRAMFS_CONF" 2>/dev/null || return 0
    titulo "Initramfs completo de volta"
    root sed -i 's/^MODULES=.*/MODULES=most/' "$INITRAMFS_CONF"
    root update-initramfs -u -k "$(uname -r)"
}

BOOT_ESTADO="$BACKUP_DIR/boot-limpo"
gpus_no_pc() { ls -d /sys/class/drm/card[0-9]* 2>/dev/null | grep -cE 'card[0-9]+$'; }
otim_bootlimpo() {
    titulo "Boot sem serviços que não servem para este PC"
    local feitos=""
    if systemctl list-unit-files casper-md5check.service 2>/dev/null | grep -q casper; then
        log "  casper-md5check: confere o pendrive de instalação, que não está aqui (falha todo boot)"
        root systemctl mask casper-md5check.service; feitos+=" casper-md5check.service"
    fi
    if [ "$(gpus_no_pc)" -le 1 ] && systemctl list-unit-files switcheroo-control.service 2>/dev/null | grep -q enabled; then
        log "  switcheroo-control: só serve para notebook com duas placas de vídeo (este tem uma)"
        root systemctl disable --now switcheroo-control.service; feitos+=" switcheroo-control.service"
    fi
    [ -z "$feitos" ] && { log "  nada a tirar neste PC"; return 0; }
    [ "$SIMULAR" -eq 0 ] && printf '%s\n' $feitos | grava_root "$BOOT_ESTADO"
}
otim_bootlimpooff() {
    [ -f "$BOOT_ESTADO" ] || return 0
    titulo "Serviços do boot de volta ao padrão"
    local u
    while read -r u; do
        case "$u" in
            casper-md5check.service) root systemctl unmask "$u" ;;
            *) root systemctl enable "$u" ;;
        esac
    done <"$BOOT_ESTADO"
    root rm -f "$BOOT_ESTADO"
}

# Tarefas de manutenção que "perderam o horário" rodam logo depois de ligar e disputam o HD.
# Elas passam a esperar 10 min depois do boot e a usar prioridade mínima de processador e disco.
MANUT_TAREFAS="apt-daily apt-daily-upgrade man-db plocate-updatedb dpkg-db-backup fwupd-refresh e2scrub_all logrotate"
MANUT_DROPIN="zz-otimizador-mint.conf"
otim_manutencao() {
    titulo "Manutenção do sistema fora do boot (espera 10 min, prioridade mínima)"
    local t feitos=0
    for t in $MANUT_TAREFAS; do
        systemctl list-unit-files "$t.service" >/dev/null 2>&1 || continue
        systemctl cat "$t.service" >/dev/null 2>&1 || continue
        root mkdir -p "/etc/systemd/system/$t.service.d"
        grava_root "/etc/systemd/system/$t.service.d/$MANUT_DROPIN" <<'EOF'
# Gerado pelo Control Center: não disputa o disco logo depois do boot
[Service]
Nice=19
IOSchedulingClass=idle
CPUSchedulingPolicy=idle
# "$$" = "$" para o systemd (sem isso ele troca por variáveis dele)
ExecStartPre=/bin/sh -c 'u=$$(cut -d. -f1 /proc/uptime); [ "$$u" -lt 600 ] && sleep $$((600 - u)); true'
TimeoutStartSec=infinity
EOF
        feitos=$((feitos + 1))
    done
    root systemctl daemon-reload
    log "  $feitos tarefas ajustadas (apt, man-db, plocate, fwupd, backup do dpkg, e2scrub, logrotate)"
}
otim_manutencaooff() {
    ls /etc/systemd/system/*.service.d/$MANUT_DROPIN >/dev/null 2>&1 || return 0
    titulo "Manutenção do sistema de volta ao horário padrão"
    root sh -c "rm -f /etc/systemd/system/*.service.d/$MANUT_DROPIN; rmdir --ignore-fail-on-non-empty /etc/systemd/system/*.service.d 2>/dev/null; true"
    root systemctl daemon-reload
}

# ======================= AJUSTES FINOS DO KERNEL (versão 1.9) =======================
TMPF="/etc/tmpfiles.d"
HWP_BOOST="/sys/devices/system/cpu/intel_pstate/hwp_dynamic_boost"
modo_economia() { grep -q '^CPU_ENERGY_PERF_POLICY_ON_AC=power$' "$CPU_FIXO_TLP" 2>/dev/null || \
                  grep -q 'echo power ' "$CPU_FIXO_SERV" 2>/dev/null; }
otim_hwpboost() {
    titulo "Processador acelera assim que um programa termina de esperar o disco (HWP boost)"
    [ -e "$HWP_BOOST" ] || { log "  este processador não tem esse recurso (só Intel com HWP)"; return 0; }
    if modo_economia; then
        log "  pulado: o modo do processador está em Economia, e o boost iria contra ele (esquenta e gasta bateria)"
        return 0
    fi
    echo "w $HWP_BOOST - - - - 1" | grava_root "$TMPF/otimizador-hwpboost.conf"
    root sh -c "echo 1 > $HWP_BOOST"
}
otim_hwpboostoff() {
    [ -f "$TMPF/otimizador-hwpboost.conf" ] || return 0
    titulo "HWP boost de volta ao padrão"
    root rm -f "$TMPF/otimizador-hwpboost.conf"
    [ -e "$HWP_BOOST" ] && root sh -c "echo 0 > $HWP_BOOST"
}
MGLRU_TTL="/sys/kernel/mm/lru_gen/min_ttl_ms"
otim_mglru() {
    titulo "Proteger o que você está usando (MGLRU: o usado no último segundo fica na memória)"
    [ -e "$MGLRU_TTL" ] || { log "  este kernel não tem o MGLRU"; return 0; }
    echo "w $MGLRU_TTL - - - - 1000" | grava_root "$TMPF/otimizador-mglru.conf"
    root sh -c "echo 1000 > $MGLRU_TTL"
    log "  O que você usou no último segundo nunca sai da memória; se não couber, o app mais pesado é fechado"
}
otim_mglruoff() {
    [ -f "$TMPF/otimizador-mglru.conf" ] || return 0
    titulo "Proteção do MGLRU desligada"
    root rm -f "$TMPF/otimizador-mglru.conf"
    [ -e "$MGLRU_TTL" ] && root sh -c "echo 0 > $MGLRU_TTL"
}
RECLAIM_FILE="/etc/sysctl.d/99-zz-otimizador-reclaim.conf"
otim_memfluida() {
    titulo "Memória sem travadinhas (libera com antecedência e não reorganiza à toa)"
    grava_root "$RECLAIM_FILE" <<EOF
# Gerado pelo $APP
# o kernel começa a liberar memória mais cedo, em segundo plano, em vez de travar o app que pediu
vm.watermark_scale_factor=125
# não fica reorganizando a memória sem necessidade (gasta processador em segundo plano)
vm.compaction_proactiveness=0
EOF
    root sysctl -p "$RECLAIM_FILE"
}
otim_memfluidaoff() {
    [ -f "$RECLAIM_FILE" ] || return 0
    titulo "Liberação de memória de volta ao padrão"
    root rm -f "$RECLAIM_FILE"
    root sysctl -w vm.watermark_scale_factor=10 vm.compaction_proactiveness=20
}
KSM_RUN="/sys/kernel/mm/ksm/run"
# o "Desligar o KSM" saiu do app na 1.49 (o KSM só age com máquinas virtuais); fica o desfazer
otim_ksmoff() {
    [ -f "$TMPF/otimizador-ksm.conf" ] || return 0
    titulo "KSM de volta ao padrão"
    root rm -f "$TMPF/otimizador-ksm.conf"
}
otim_preempt() {
    titulo "Preempção completa: o sistema responde melhor com o processador 100% ocupado"
    grep -q 'PREEMPT_DYNAMIC=y' "/boot/config-$(uname -r)" 2>/dev/null || { log "  este kernel não permite trocar"; return 0; }
    grep -q 'preempt=full' /etc/default/grub && { log "  já configurado"; return 0; }
    backup /etc/default/grub
    root sed -i 's/^\(GRUB_CMDLINE_LINUX_DEFAULT="[^"]*\)"/\1 preempt=full"/' /etc/default/grub
    root update-grub
    log "  Vale no próximo boot."
}
otim_preemptoff() {
    grep -q 'preempt=full' /etc/default/grub 2>/dev/null || return 0
    titulo "Preempção de volta ao padrão (no próximo boot)"
    root sed -i 's/ preempt=full//' /etc/default/grub
    root update-grub
}

# ======================= VÍDEO PELA GPU (versão 1.9) =======================
CHROME_FLAGS="--enable-features=AcceleratedVideoDecodeLinuxGL,AcceleratedVideoDecodeLinuxZeroCopyGL,AcceleratedVideoEncoder"
MARCA_VIDEO="# otimizador-mint: video pela GPU"
otim_videogpu() {
    titulo "Vídeo pela GPU: o processador fica livre ao assistir vídeos"
    case " $GPU_DRV " in
        *" nvidia "*)
            log "  placa NVIDIA com driver proprietário: o Chrome não decodifica vídeo por ela no Linux; nada a fazer"
            return 0 ;;
    esac
    if [ "$VIRT" != none ]; then log "  máquina virtual: a placa de vídeo virtual não decodifica vídeo"; return 0; fi
    # o driver de vídeo (VA-API) de cada fabricante
    local pacote=""
    case " $GPU_FAB " in
        *" 0x8086 "*) pacote=intel-media-va-driver ;;      # Intel de 2014 em diante
        *" 0x1002 "*) pacote=mesa-va-drivers ;;
    esac
    if [ -n "$pacote" ] && ! dpkg -s "$pacote" >/dev/null 2>&1; then
        apt_update; instalar "$pacote"
    fi
    command -v vainfo >/dev/null || instalar vainfo
    # Intel antiga (antes de 2014) só funciona com o driver antigo
    if [ "$pacote" = intel-media-va-driver ] && [ "$SIMULAR" -eq 0 ] && ! vainfo >/dev/null 2>&1; then
        instalar i965-va-driver
    fi
    if command -v vainfo >/dev/null && ! vainfo >/dev/null 2>&1; then
        log "  a GPU deste PC não aceitou a decodificação de vídeo (VA-API): nada a fazer"; return 0
    fi
    command -v vainfo >/dev/null && [ "$SIMULAR" -eq 0 ] && \
        log "  a GPU decodifica: $(vainfo 2>/dev/null | grep -oE 'VAProfile(H264|HEVC|VP9|AV1)[A-Za-z0-9]*' | sed 's/VAProfile//; s/Main.*//; s/Profile.*//' | sort -u | tr '\n' ' ')"
    local f nome destino
    mkdir -p "$HOME/.local/share/applications"
    for f in /usr/share/applications/google-chrome.desktop /usr/share/applications/chromium*.desktop \
             /usr/share/applications/brave-browser.desktop; do
        [ -f "$f" ] || continue
        nome=$(basename "$f"); destino="$HOME/.local/share/applications/$nome"
        if [ -f "$destino" ] && ! grep -q "$MARCA_VIDEO" "$destino"; then
            log "  $nome: você já tem um atalho próprio; não mexi"; continue
        fi
        if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] criaria $destino com a decodificação pela GPU"; continue; fi
        { echo "$MARCA_VIDEO"; sed -E "s#^(Exec=[^ ]+)#\\1 $CHROME_FLAGS#" "$f"; } >"$destino"
        log "  $nome: decodificação pela GPU ligada (vale ao abrir pelo menu)"
    done
    # mpv e Celluloid (o player do Mint)
    [ "$SIMULAR" -eq 0 ] && mkdir -p "$HOME/.config/mpv"
    if ! grep -qs '^hwdec' "$HOME/.config/mpv/mpv.conf"; then
        run sh -c "printf '%s\nhwdec=auto-safe\n' '$MARCA_VIDEO' >> '$HOME/.config/mpv/mpv.conf'"
        log "  mpv/Celluloid: decodificação pela GPU ligada"
    fi
    if command -v vainfo >/dev/null && vainfo 2>/dev/null | grep -q VAProfileAV1; then
        log "  esta GPU decodifica até AV1: o YouTube inteiro vai pela placa de vídeo"
    else
        log "  No YouTube, vídeos em AV1 continuam no processador (esta GPU não decodifica AV1)."
    fi
}
otim_videogpuoff() {
    titulo "Vídeo pela GPU: de volta ao padrão"
    local f
    for f in "$HOME"/.local/share/applications/*.desktop; do
        grep -q "$MARCA_VIDEO" "$f" 2>/dev/null && run rm -f "$f"
    done
    [ -f "$HOME/.config/mpv/mpv.conf" ] && run sed -i "/$MARCA_VIDEO/,+1d" "$HOME/.config/mpv/mpv.conf"
}

# ======================= JOGOS (versão 1.15) =======================
# Nada aqui "inventa" FPS: o ganho real é frametime estável (menos travadinhas) e garantir que o jogo use a placa
# certa. Cada ajuste olha as placas de vídeo deste PC e só faz o que vale para elas.
#
# jogos_detectar define:
#   JG_CARD   placa dos jogos (cardN): a dedicada, se houver; senão a única
#   JG_FAB    nvidia | amd | intel | ""      JG_IDX  número N do cardN (o "gpu_device" do GameMode)
#   JG_HIBRIDO=1 com duas placas (integrada + dedicada)
#   JG_PRINCIPAL=1 se a placa dos jogos é a que desenha a área de trabalho (então tudo já roda nela)
#   JG_MESA=1 se há placa AMD/Intel (driver aberto, cache de shaders do Mesa)
JG_MARCA="# otimizador-mint: jogos na placa dedicada"
GAMEMODE_INI="/etc/gamemode.ini"
JG_AJUDANTE="/usr/local/bin/otimizador-mint-jogo"
SHADER_ENV="/etc/profile.d/otimizador-jogos.sh"
NTSYNC_MOD="/etc/modules-load.d/otimizador-ntsync.conf"
NTSYNC_UDEV="/etc/udev/rules.d/60-otimizador-ntsync.rules"
jogos_detectar() {
    JG_CARD=""; JG_FAB=""; JG_IDX=""; JG_HIBRIDO=0; JG_PRINCIPAL=0; JG_MESA=0
    local c v n=0 nv="" amds=() intel="" maior=0 vram
    for c in /sys/class/drm/card[0-9]*; do
        [[ "$(basename "$c")" =~ ^card[0-9]+$ ]] || continue
        v=$(cat "$c/device/vendor" 2>/dev/null) || continue
        case "$v" in
            0x10de) nv=$(basename "$c"); n=$((n + 1)) ;;
            0x1002) amds+=("$(basename "$c")"); n=$((n + 1)); JG_MESA=1 ;;
            0x8086) intel=$(basename "$c"); n=$((n + 1)); JG_MESA=1 ;;
        esac
    done
    [ "$n" -gt 1 ] && JG_HIBRIDO=1
    if [ -n "$nv" ]; then
        JG_CARD=$nv; JG_FAB=nvidia
    elif [ ${#amds[@]} -gt 0 ]; then
        # duas AMD (APU + Radeon): a de mais memória de vídeo é a dedicada
        for c in "${amds[@]}"; do
            vram=$(cat "/sys/class/drm/$c/device/mem_info_vram_total" 2>/dev/null || echo 0)
            [ "$vram" -ge "$maior" ] && { maior=$vram; JG_CARD=$c; }
        done
        JG_FAB=amd
    elif [ -n "$intel" ]; then
        JG_CARD=$intel; JG_FAB=intel
    fi
    [ -n "$JG_CARD" ] || return 0
    JG_IDX=${JG_CARD#card}
    if [ "$JG_HIBRIDO" -eq 0 ] || [ "$(cat "/sys/class/drm/$JG_CARD/device/boot_vga" 2>/dev/null)" = 1 ]; then
        JG_PRINCIPAL=1
    fi
}
jogos_detectar

# o ajudante roda (como você) quando um jogo abre e quando fecha: só mexe no que dá para devolver
otim_gamemode() {
    titulo "GameMode: o PC entra em modo jogo enquanto um jogo está aberto"
    [ -n "$JG_CARD" ] || log "  nenhuma placa de vídeo reconhecida: só o processador e a prioridade do jogo"
    apt_update
    instalar gamemode
    local renice=10 gpu="" gpu_txt=""
    if systemctl is-active ananicy-cpp >/dev/null 2>&1 || systemctl is-active ananicy >/dev/null 2>&1; then
        renice=0
        log "  o ananicy está ligado e já cuida da prioridade dos programas: o GameMode não mexe nela (os dois brigariam)"
    elif getent group gamemode >/dev/null; then
        id -nG "$USER" | grep -qw gamemode || { root usermod -aG gamemode "$USER"; log "  prioridade do jogo: vale depois de sair e entrar de novo na sessão"; }
    fi
    case "$JG_FAB" in
        amd)
            # a placa AMD fica no clock máximo só enquanto o jogo está aberto (o próprio GameMode faz e desfaz)
            gpu="apply_gpu_optimisations=accept-responsibility
gpu_device=$JG_IDX
amd_performance_level=high"
            gpu_txt="placa AMD ($JG_CARD) no clock máximo" ;;
        nvidia)
            # o GameMode chama a NVIDIA pelo número do cardN, que nem sempre é o da NVIDIA: o ajudante faz isso
            command -v nvidia-settings >/dev/null || instalar nvidia-settings
            gpu_txt="placa NVIDIA em \"desempenho máximo\" (PowerMizer)" ;;
    esac
    grava_root "$JG_AJUDANTE" <<'EOF'
#!/bin/sh
# Gerado pelo Control Center: roda quando um jogo abre (inicio) e quando fecha (fim)
estado="/tmp/otimizador-jogo-$(id -u)"
case "$1" in
inicio)
    mkdir -p "$estado"
    # compositor: jogo em janela ou em tela cheia sem bordas fica sem a cópia extra de cada quadro
    if command -v xfconf-query >/dev/null && [ "$(xfconf-query -c xfwm4 -p /general/use_compositing 2>/dev/null)" = true ]; then
        touch "$estado/compositor"
        xfconf-query -c xfwm4 -p /general/use_compositing -s false
    fi
    # NVIDIA: clock alto o tempo todo (sem cair e subir a cada cena mais leve)
    if command -v nvidia-settings >/dev/null && [ -e /proc/driver/nvidia/version ]; then
        modo=$(DISPLAY=${DISPLAY:-:0} nvidia-settings -t -q '[gpu:0]/GPUPowerMizerMode' 2>/dev/null)
        if [ -n "$modo" ] && [ "$modo" != 1 ]; then
            echo "$modo" >"$estado/powermizer"
            DISPLAY=${DISPLAY:-:0} nvidia-settings -a '[gpu:0]/GPUPowerMizerMode=1' >/dev/null 2>&1
        fi
    fi ;;
fim)
    # o GameMode só chama o "fim" quando o último jogo fecha
    if [ -f "$estado/compositor" ]; then
        xfconf-query -c xfwm4 -p /general/use_compositing -s true
        rm -f "$estado/compositor"
    fi
    if [ -f "$estado/powermizer" ]; then
        DISPLAY=${DISPLAY:-:0} nvidia-settings -a "[gpu:0]/GPUPowerMizerMode=$(cat "$estado/powermizer")" >/dev/null 2>&1
        rm -f "$estado/powermizer"
    fi ;;
esac
exit 0
EOF
    root chmod 755 "$JG_AJUDANTE"
    backup "$GAMEMODE_INI"
    grava_root "$GAMEMODE_INI" <<EOF
; Gerado pelo $APP - placa dos jogos: ${JG_CARD:-nenhuma} (${JG_FAB:-?})
; Ligue num jogo da Steam com a opção de inicialização:  gamemoderun %command%
[general]
; processador no máximo enquanto o jogo está aberto (volta sozinho quando fecha)
desiredgov=performance
; prioridade maior para o jogo (0 = não mexe)
renice=$renice
; disco: o jogo carrega antes dos outros programas
ioprio=0
; tela não apaga nem bloqueia no meio do jogo
inhibit_screensaver=1
; sem a trava de "split lock" (alguns jogos ficam lentos com ela em processadores Intel novos)
disable_splitlock=1
softrealtime=off

[gpu]
$gpu

[custom]
start=$JG_AJUDANTE inicio
end=$JG_AJUDANTE fim
script_timeout=10
EOF
    log "  ao abrir um jogo: processador no máximo${gpu_txt:+, $gpu_txt}, compositor desligado e tela sem apagar"
    log "  Na Steam: clique com o direito no jogo > Propriedades > Opções de inicialização:  gamemoderun %command%"
}
otim_gamemodeoff() {
    grep -qsE "Gerado pelo ($APP|$APP_ANTIGO)" "$GAMEMODE_INI" || [ -f "$JG_AJUDANTE" ] || return 0
    titulo "GameMode de volta ao padrão"
    if [ -f "$BACKUP_DIR/gamemode.ini.orig" ]; then root cp -a "$BACKUP_DIR/gamemode.ini.orig" "$GAMEMODE_INI"
    else root rm -f "$GAMEMODE_INI"; fi
    root rm -f "$JG_AJUDANTE"
    log "  o GameMode continua instalado e funciona com os ajustes de fábrica"
}

# cache de shaders: com o padrão (~1 GB) ele enche, o driver descarta e recompila no meio do jogo (travadas)
otim_shadercache() {
    local livre tam
    livre=$(( $(espaco_livre_mb) / 1024 ))
    tam=10; [ "$livre" -lt 60 ] && tam=4; [ "$livre" -lt 20 ] && tam=2
    titulo "Cache de shaders maior (${tam} GB): menos travadas quando aparece algo novo no jogo"
    [ -n "$JG_FAB" ] || { log "  nenhuma placa de vídeo reconhecida: nada a fazer"; return 0; }
    local linhas=""
    if [ "$JG_FAB" = nvidia ]; then
        linhas+="# NVIDIA: cache maior e o driver não apaga sozinho o que já compilou
export __GL_SHADER_DISK_CACHE_SIZE=$(( tam * 1073741824 ))
export __GL_SHADER_DISK_CACHE_SKIP_CLEANUP=1
"
    fi
    if [ "$JG_MESA" -eq 1 ]; then
        linhas+="# Mesa (AMD e Intel): OpenGL e Vulkan (RADV/ANV)
export MESA_SHADER_CACHE_MAX_SIZE=${tam}G
"
    fi
    grava_root "$SHADER_ENV" <<EOF
# Gerado pelo $APP - ${livre} GB livres no disco quando foi aplicado
$linhas
EOF
    log "  Vale no próximo login. O que já está compilado continua no cache (a limpeza do app nunca apaga shaders)."
}
otim_shadercacheoff() {
    [ -f "$SHADER_ENV" ] || return 0
    titulo "Cache de shaders de volta ao tamanho padrão (no próximo login)"
    root rm -f "$SHADER_ENV"
}

# ======================= FERRAMENTAS DA SAÚDE DOS COMPONENTES (1.37) =======================
MANGOHUD_CONF="$HOME/.config/MangoHud/MangoHud.conf"
TEMPS_UNIT="$HOME/.config/systemd/user/otimizador-mint-temperaturas.service"
DDC_NVIDIA="/etc/modprobe.d/otimizador-ddc-nvidia.conf"
DDC_I2C="/etc/modules-load.d/otimizador-i2c-dev.conf"

# MangoHud: FPS, frametime, temperaturas e uso por cima do jogo (Shift direito + F12 mostra e esconde)
otim_mangohud() {    # otim_mangohud [minimo|completo]
    local modo="${1:-completo}"
    titulo "MangoHud: FPS e frametime na tela dos jogos ($modo)"
    command -v mangohud >/dev/null || { apt_update; instalar mangohud; }
    local corpo
    if [ "$modo" = minimo ]; then
        corpo="fps
frametime=0
cpu_stats=0
gpu_stats=0
position=top-left
font_size=20
background_alpha=0.3"
    else
        corpo="fps
frame_timing
frametime
cpu_stats
cpu_temp
gpu_stats
gpu_temp
gpu_core_clock
ram
vram
gamemode
position=top-left
font_size=20
background_alpha=0.4"
    fi
    if [ "$SIMULAR" -eq 1 ]; then
        log "  [simulação] gravaria $MANGOHUD_CONF"
    else
        mkdir -p "$(dirname "$MANGOHUD_CONF")"
        cat > "$MANGOHUD_CONF" <<CONF
# Gerado pelo $APP ($modo). Shift direito + F12 mostra e esconde. Shift esquerdo + F2 grava o frametime.
$corpo
toggle_hud=Shift_R+F12
toggle_logging=Shift_L+F2
output_folder=$HOME/.local/share/otimizador-mint/fps
# grava cada quadro sozinho, para o relatório de sessão do XRay achar as travadas. O XRay apaga depois de ler
autostart_log=1
log_interval=0
CONF
        mkdir -p "$HOME/.local/share/otimizador-mint/fps"
    fi
    log "  Na Steam: Propriedades do jogo > Opções de inicialização: mangohud gamemoderun %command%"
    log "  Shift direito + F12 mostra e esconde; o FPS de cada sessão vai para o relatório do XRay"
    registrar_item "mangohud=$modo"
}
otim_mangohudoff() {
    [ -f "$MANGOHUD_CONF" ] || return 0
    grep -q -e "Gerado pelo $APP" -e "Gerado pelo $APP_ANTIGO" "$MANGOHUD_CONF" || return 0
    titulo "MangoHud: configuração do app removida (o programa continua instalado)"
    run rm -f "$MANGOHUD_CONF"
    registrar_item mangohudoff
}

# Histórico de temperaturas: um serviço do seu usuário lê a cada 30 s e avisa quando esquenta demais
otim_temphist() {
    titulo "Histórico de temperaturas: grava o processador e a placa de vídeo a cada 30 segundos"
    local aqui; aqui=$(dirname "$(readlink -f "$0")")
    [ -f "$aqui/ferramentas.py" ] || { falhou "não achei o ferramentas.py ao lado do script"; return 1; }
    if [ "$SIMULAR" -eq 1 ]; then
        log "  [simulação] criaria $TEMPS_UNIT e ligaria o serviço"
        return 0
    fi
    mkdir -p "$(dirname "$TEMPS_UNIT")"
    cat > "$TEMPS_UNIT" <<UNIT
# Gerado pelo $APP
[Unit]
Description=$APP: histórico de temperaturas e alerta de calor

[Service]
ExecStart=/usr/bin/python3 -I $aqui/ferramentas.py --gravar
Restart=on-failure
RestartSec=30
Nice=10

[Install]
WantedBy=default.target
UNIT
    systemctl --user daemon-reload
    systemctl --user enable --now otimizador-mint-temperaturas.service >/dev/null 2>&1
    log "  guarda as últimas 48 horas (uns 300 KB) e avisa se o processador passar de 90 °C ou a placa de vídeo"
    log "  chegar perto do limite dela"
    registrar_item temphist
}
otim_temphistoff() {
    [ -f "$TEMPS_UNIT" ] || return 0
    titulo "Histórico de temperaturas desligado"
    [ "$SIMULAR" -eq 1 ] && { log "  [simulação] desligaria e apagaria $TEMPS_UNIT"; return 0; }
    systemctl --user disable --now otimizador-mint-temperaturas.service >/dev/null 2>&1
    rm -f "$TEMPS_UNIT"
    systemctl --user daemon-reload
    registrar_item temphistoff
}

# O som segue o headset sem fio: a regra deixa o seu usuário ler o receptor, e um serviço seu faz a troca
HEADSET_UDEV="/etc/udev/rules.d/60-otimizador-headset.rules"
HEADSET_UNIT="$HOME/.config/systemd/user/otimizador-mint-headset.service"
otim_headset() {
    titulo "Headset sem fio: o som vai para ele quando liga e volta quando desliga"
    local aqui; aqui=$(dirname "$(readlink -f "$0")")
    [ -f "$aqui/headset.py" ] || { falhou "não achei o headset.py ao lado do script"; return 1; }
    grava_root "$HEADSET_UDEV" <<'REGRA'
# Gerado pelo Control Center: quem está usando o PC pode perguntar ao receptor se o headset está ligado
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0e6a", ATTRS{idProduct}=="0110", TAG+="uaccess"
REGRA
    root udevadm control --reload
    root udevadm trigger --action=change --subsystem-match=hidraw
    root udevadm settle --timeout=5
    [ "$SIMULAR" -eq 1 ] && { log "  [simulação] criaria $HEADSET_UNIT e ligaria o serviço"; return 0; }
    mkdir -p "$(dirname "$HEADSET_UNIT")"
    cat > "$HEADSET_UNIT" <<UNIT
# Gerado pelo $APP
[Unit]
Description=$APP: o som segue o headset sem fio
After=pipewire-pulse.service

[Service]
ExecStart=/usr/bin/python3 -I $aqui/headset.py --vigiar
Restart=on-failure
RestartSec=30

[Install]
WantedBy=default.target
UNIT
    systemctl --user daemon-reload
    systemctl --user enable otimizador-mint-headset.service >/dev/null 2>&1
    systemctl --user restart otimizador-mint-headset.service
    log "  $(/usr/bin/python3 -I "$aqui/headset.py" 2>&1)"
    registrar_item headset
}
otim_headsetoff() {
    [ -f "$HEADSET_UNIT" ] || [ -f "$HEADSET_UDEV" ] || return 0
    titulo "Headset sem fio: troca automática do som desligada"
    root rm -f "$HEADSET_UDEV"
    root udevadm control --reload
    [ "$SIMULAR" -eq 1 ] && { log "  [simulação] desligaria e apagaria $HEADSET_UNIT"; return 0; }
    systemctl --user disable --now otimizador-mint-headset.service >/dev/null 2>&1
    rm -f "$HEADSET_UNIT"
    systemctl --user daemon-reload
    registrar_item headsetoff
}

# Brilho pelo DDC/CI: o ddcutil e o acesso aos barramentos I2C dos monitores
otim_ddc() {
    titulo "Brilho e contraste do monitor pelo PC (DDC/CI)"
    apt_update
    instalar ddcutil
    echo i2c-dev | grava_root "$DDC_I2C"
    root modprobe i2c-dev
    registrar_item ddc
}
# Na placa NVIDIA com o driver dela, o DDC/CI pelo HDMI/DisplayPort só funciona com o I2C por software
otim_ddcnvidia() {
    titulo "DDC/CI nos monitores ligados na placa NVIDIA (vale depois de reiniciar)"
    otim_ddc
    if grep -h -o "NVreg_RegistryDwords=[^ ]*" /etc/modprobe.d/*.conf 2>/dev/null | grep -v RMUseSwI2c | grep -q .; then
        falhou "já existe outra opção NVreg_RegistryDwords no /etc/modprobe.d: junte RMUseSwI2c=0x01;RMI2cSpeed=100 a ela à mão"
        return 1
    fi
    grava_root "$DDC_NVIDIA" <<EOF2
# Gerado pelo $APP: o driver da NVIDIA fala com o monitor (DDC/CI) por I2C de software, como o ddcutil recomenda
options nvidia NVreg_RegistryDwords=RMUseSwI2c=0x01;RMI2cSpeed=100
EOF2
    if [ -d /etc/initramfs-tools ] && lsinitramfs "/boot/initrd.img-$(uname -r)" 2>/dev/null | grep -q "/nvidia.ko"; then
        root update-initramfs -u
    fi
    log "  reinicie o PC para valer"
    registrar_item ddcnvidia
}
otim_ddcnvidiaoff() {
    [ -f "$DDC_NVIDIA" ] || return 0
    titulo "DDC/CI na NVIDIA: opção do driver removida (vale depois de reiniciar)"
    root rm -f "$DDC_NVIDIA"
    if [ -d /etc/initramfs-tools ] && lsinitramfs "/boot/initrd.img-$(uname -r)" 2>/dev/null | grep -q "/nvidia.ko"; then
        root update-initramfs -u
    fi
    registrar_item ddcnvidiaoff
}

# Benchmark da placa de vídeo: o vkmark (Vulkan, a mesma API dos jogos)
otim_benchgpu() {
    titulo "Benchmark da placa de vídeo: instalando o vkmark"
    apt_update
    instalar vkmark
}

# ======================= CONTROLE (1.41): placa de vídeo, regras, firewall, atualizações, bandeja =======================
GPU_UNIT="/etc/systemd/system/otimizador-mint-gpu.service"
REGRAS_UNIT="/etc/systemd/system/otimizador-mint-regras.service"
CONTROLE_SIS_DIR="/usr/local/lib/otimizador-mint/controle"
BANDEJA_AUTO="$HOME/.config/autostart/control-center-fh-bandeja.desktop"
ATALHO_JOGO="/commands/custom/<Primary><Alt>j"
ATALHO_XRAY="/commands/custom/<Primary><Alt>x"
ATALHO_NAVEGADOR="/commands/custom/<Primary><Alt>b"
ATALHOS_XRAY=("$ATALHO_XRAY|painel_jogo.py --alternar" "$ATALHO_NAVEGADOR|painel_jogo.py --navegador"
              "/commands/custom/<Primary><Alt>m|painel_jogo.py --mouse" "/commands/custom/<Primary><Alt>n|painel_jogo.py --marcar"
              "/commands/custom/<Primary><Alt>g|painel_jogo.py --clipe" "/commands/custom/<Primary><Alt>k|controle.py --fechar-jogo")
ATALHOS_NOSSOS='/(painel_jogo|controle)\.py --'
GRAVADOR_CLIPES="com.dec05eba.gpu_screen_recorder"

controle_copiar() {     # o controle.py e o que ele importa, numa pasta do root (o serviço não lê a pasta do usuário)
    local aqui; aqui=$(dirname "$(readlink -f "$0")")
    [ -f "$aqui/controle.py" ] || { falhou "não achei o controle.py ao lado do script"; return 1; }
    root install -d -m 755 -o root -g root "$CONTROLE_SIS_DIR"
    root install -m 644 -o root -g root "$aqui/controle.py" "$aqui/ventoinhas.py" "$aqui/saude_componentes.py" \
        "$aqui/saude_discos.py" "$aqui/ferramentas.py" "$CONTROLE_SIS_DIR/"
}

# Limite de energia e clock da placa de vídeo, reaplicados em todo boot (o driver volta ao padrão ao desligar)
otim_gpu() {
    titulo "Placa de vídeo: limite de energia e clock reaplicados em todo boot"
    [ "$SIMULAR" -eq 1 ] || [ -f /etc/otimizador-mint/gpu.json ] || { falhou "sem /etc/otimizador-mint/gpu.json (salve pela página Placa de vídeo)"; return 1; }
    controle_copiar || return 1
    grava_root "$GPU_UNIT" <<UNIT
# Gerado pelo $APP
[Unit]
Description=$APP: limite de energia e clock da placa de vídeo
After=nvidia-persistenced.service systemd-modules-load.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I $CONTROLE_SIS_DIR/controle.py --gpu-aplicar
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
UNIT
    root systemctl daemon-reload
    root systemctl enable otimizador-mint-gpu.service
    root python3 -I "$CONTROLE_SIS_DIR/controle.py" --gpu-aplicar
    registrar_item gpu
}
otim_gpuoff() {
    [ -f "$GPU_UNIT" ] || [ -f /etc/otimizador-mint/gpu.json ] || return 0
    titulo "Placa de vídeo de volta ao padrão de fábrica"
    root systemctl disable otimizador-mint-gpu.service 2>/dev/null
    root rm -f "$GPU_UNIT" /etc/otimizador-mint/gpu.json
    controle_se_sobrar
    root systemctl daemon-reload
    local aqui; aqui=$(dirname "$(readlink -f "$0")")
    root python3 -I "$aqui/controle.py" --gpu-padrao
    registrar_item gpuoff
}

# Regras de prioridade: com um jogo aberto, os programas escolhidos ficam com prioridade baixa
otim_regras() {
    titulo "Regras de prioridade: programas mais leves enquanto um jogo está aberto"
    controle_copiar || return 1
    grava_root "$REGRAS_UNIT" <<UNIT
# Gerado pelo $APP
[Unit]
Description=$APP: regras de prioridade durante os jogos

[Service]
ExecStart=/usr/bin/python3 -I $CONTROLE_SIS_DIR/controle.py --regras
Restart=on-failure
RestartSec=10
Nice=5

[Install]
WantedBy=multi-user.target
UNIT
    root systemctl daemon-reload
    root systemctl enable otimizador-mint-regras.service
    root systemctl restart otimizador-mint-regras.service
    registrar_item regras
}
# prioridade máxima para o jogo: o mesmo serviço das regras, que já percebe o jogo abrir
PRIO_JOGO="/etc/otimizador-mint/prioridade-jogo"
otim_priojogo() {
    titulo "Prioridade máxima para o jogo, assim que ele abrir"
    echo "Gerado pelo $APP: o jogo sobe de prioridade enquanto está aberto" | grava_root "$PRIO_JOGO"
    otim_regras
    registrar_item priojogo
}
otim_priojogooff() {
    [ -f "$PRIO_JOGO" ] || return 0
    titulo "Jogo de volta à prioridade normal"
    root rm -f "$PRIO_JOGO"
    # sem nenhuma regra, o serviço não tem mais o que fazer
    if ! grep -q '"programa"' /etc/otimizador-mint/regras.json 2>/dev/null; then otim_regrasoff; fi
    registrar_item priojogooff
}
otim_regrasoff() {
    [ -f "$PRIO_JOGO" ] && { root rm -f "$PRIO_JOGO"; registrar_item priojogooff; }
    [ -f "$REGRAS_UNIT" ] || return 0
    titulo "Regras de prioridade desligadas (os programas voltam à prioridade normal)"
    root systemctl disable --now otimizador-mint-regras.service 2>/dev/null
    root rm -f "$REGRAS_UNIT"
    root systemctl daemon-reload
    controle_se_sobrar
    registrar_item regrasoff
}

# Firewall: bloqueia conexões que chegam de fora e deixa sair tudo (o normal para um PC de casa)
otim_firewall() {
    titulo "Firewall ligado: bloqueia o que chega de fora, deixa sair o que você usa"
    command -v ufw >/dev/null || { apt_update; instalar ufw; }
    root ufw default deny incoming
    root ufw default allow outgoing
    root ufw --force enable
    registrar_item firewall
}
otim_firewalloff() {
    command -v ufw >/dev/null || return 0
    titulo "Firewall desligado"
    root ufw disable
    registrar_item firewalloff
}
otim_nethogs() {
    titulo "Uso de rede por programa: instalando o nethogs"
    apt_update
    instalar nethogs
}

# Atualizações (cada uma separada, para a página mostrar o progresso de cada parte)
otim_pontorestauracao() {
    titulo "Ponto de restauração do sistema (Timeshift)"
    command -v timeshift >/dev/null || { falhou "o Timeshift não está instalado"; return 1; }
    # só com o Timeshift já configurado (disco escolhido por você): sem isso ele mesmo se configuraria sozinho
    grep -q '"backup_device_uuid" *: *"[^"]' /etc/timeshift/timeshift.json 2>/dev/null \
        || { falhou "o Timeshift não está configurado: configure pelo próprio Timeshift se quiser pontos de restauração"; return 1; }
    log "  pode levar alguns minutos na primeira vez (ele copia o sistema; das próximas, só o que mudou)"
    root timeshift --create --comments "Control Center: antes de atualizar" --tags O
}
otim_atualizarapt() {
    titulo "Atualizando o sistema (programas, kernel e drivers pelo apt)"
    if command -v mintupdate-cli >/dev/null; then
        root env DEBIAN_FRONTEND=noninteractive mintupdate-cli upgrade -r -y --keep-configuration
    else
        root apt-get update
        root env DEBIAN_FRONTEND=noninteractive apt-get -y -o Dpkg::Options::=--force-confold full-upgrade
    fi
    [ -f /var/run/reboot-required ] && log "  reinicie o PC para terminar (kernel ou driver novos)"
    return 0
}
otim_atualizarflatpak() {
    command -v flatpak >/dev/null || return 0
    titulo "Atualizando os Flatpaks"
    run flatpak update --user -y --noninteractive
    root flatpak update --system -y --noninteractive
}
otim_atualizarfirmware() {
    command -v fwupdmgr >/dev/null || { apt_update; instalar fwupd; }
    titulo "Atualizando o firmware (fwupd: SSD, mouse, teclado, BIOS de alguns fabricantes)"
    root fwupdmgr refresh --force
    root fwupdmgr update -y --no-reboot-check
    log "  se a atualização for do BIOS ou do SSD, ela termina no próximo boot: não desligue o PC no meio"
    return 0
}

# Ícone na bandeja (perto do relógio) e o atalho Ctrl+Alt+J do modo jogo: tudo do seu usuário, sem senha
otim_bandeja() {
    titulo "Ícone na bandeja: temperaturas e trocas rápidas perto do relógio"
    local aqui; aqui=$(dirname "$(readlink -f "$0")")
    [ -f "$aqui/bandeja.py" ] || { falhou "não achei o bandeja.py ao lado do script"; return 1; }
    [ "$SIMULAR" -eq 1 ] && { log "  [simulação] criaria $BANDEJA_AUTO"; return 0; }
    mkdir -p "$(dirname "$BANDEJA_AUTO")"
    cat > "$BANDEJA_AUTO" <<AUTO
[Desktop Entry]
Type=Application
Name=$APP: bandeja
Comment=Temperaturas e trocas rápidas perto do relógio
Exec=/usr/bin/python3 $aqui/bandeja.py
Icon=otimizador-mint
X-GNOME-Autostart-enabled=true
NoDisplay=true
AUTO
    # num subshell: o ícone fica órfão e o script não espera por ele no fim
    pgrep -f "$aqui/bandeja.py" >/dev/null || ( setsid /usr/bin/python3 "$aqui/bandeja.py" >/dev/null 2>&1 < /dev/null & )
    registrar_item bandeja
}
otim_bandejaoff() {
    [ -f "$BANDEJA_AUTO" ] || return 0
    titulo "Ícone na bandeja desligado"
    [ "$SIMULAR" -eq 1 ] && return 0
    rm -f "$BANDEJA_AUTO"
    pkill -f "otimizador-mint/app/bandeja.py" 2>/dev/null
    pkill -f "/bandeja.py$" 2>/dev/null
    registrar_item bandejaoff
}
# Modo jogo: as tarefas de fundo esperam o jogo fechar. Nada é gravado em /etc: um serviço temporário para os
# agendadores e fica olhando o modo-jogo.json; quando o modo jogo desliga (ou depois de 12 horas), religa só os que
# parou e que continuam habilitados. Reiniciar o PC também devolve tudo.
TAREFAS_JOGO="apt-daily apt-daily-upgrade anacron man-db plocate-updatedb updatedb mlocate dpkg-db-backup fwupd-refresh
logrotate e2scrub_all fstrim xfs_scrub_all systemd-tmpfiles-clean mintupdate-automation-upgrade mintupdate-automation-autoremove
otimizador-mint-desfrag"
TAREFAS_JOGO_UNIT="otimizador-mint-tarefas-jogo"
TAREFAS_JOGO_PASSO="${OTIM_TAREFAS_PASSO:-10}"
segurar_timers() {   # segurar_timers "" TIMER...  (do sistema)   ou   segurar_timers --user TIMER...
    local u="$1" t lista="" soltar="" ctl="systemctl${1:+ $1}" quem=(root); shift
    [ -n "$u" ] && quem=(run)
    $ctl is-active --quiet "$TAREFAS_JOGO_UNIT.service" && "${quem[@]}" $ctl stop "$TAREFAS_JOGO_UNIT.service"
    for t in "$@"; do
        $ctl is-active --quiet "$t.timer" 2>/dev/null || continue
        lista+=" $t.timer"; soltar+="$ctl is-enabled --quiet $t.timer && $ctl --no-block start $t.timer; "
    done
    [ -n "$lista" ] || return 0
    # "$$" = "$" para o systemd. No ExecStopPost não pode haver nenhum "$": num daemon-reload (apt, guardião) o systemd
    # dobra os "$" do serviço temporário, e os agendadores não voltariam
    "${quem[@]}" systemd-run ${u:+"$u"} --quiet --collect --unit="$TAREFAS_JOGO_UNIT" \
        --description="Control Center: tarefas de fundo esperando o jogo fechar" \
        -p "ExecStopPost=/bin/sh -c '${soltar}true'" \
        /bin/sh -c "$ctl stop$lista; i=0; while grep -qs '\"tarefas\"' \"\$\$0\" && [ \$\$i -lt 4320 ]; do sleep $TAREFAS_JOGO_PASSO; i=\$\$((i + 1)); done" \
        "$HOME/.local/share/otimizador-mint/modo-jogo.json"
    log "  esperando:$(sed 's/\.timer//g' <<<"$lista")"
}
otim_tarefasjogo() {
    titulo "Tarefas de fundo esperam o jogo fechar"
    # shellcheck disable=SC2086
    segurar_timers "" $TAREFAS_JOGO
    segurar_timers --user otimizador-mint-limpeza
}
otim_tarefasjogooff() {
    systemctl --user is-active --quiet "$TAREFAS_JOGO_UNIT.service" 2>/dev/null && run systemctl --user stop "$TAREFAS_JOGO_UNIT.service"
    systemctl is-active --quiet "$TAREFAS_JOGO_UNIT.service" || return 0
    titulo "Tarefas de fundo liberadas"
    root systemctl stop "$TAREFAS_JOGO_UNIT.service"
}
otim_atalhojogo() {
    titulo "Atalho Ctrl+Alt+J: liga e desliga o modo jogo"
    local aqui; aqui=$(dirname "$(readlink -f "$0")")
    command -v xfconf-query >/dev/null || { falhou "o atalho precisa do XFCE (xfconf-query)"; return 1; }
    [ "$SIMULAR" -eq 1 ] && { log "  [simulação] criaria o atalho $ATALHO_JOGO"; return 0; }
    xfconf-query -c xfce4-keyboard-shortcuts -p "$ATALHO_JOGO" -n -t string -s "/usr/bin/python3 $aqui/bandeja.py --modo-jogo" 2>/dev/null \
        || xfconf-query -c xfce4-keyboard-shortcuts -p "$ATALHO_JOGO" -s "/usr/bin/python3 $aqui/bandeja.py --modo-jogo"
    registrar_item atalhojogo
}
otim_atalhojogooff() {
    command -v xfconf-query >/dev/null || return 0
    xfconf-query -c xfce4-keyboard-shortcuts -p "$ATALHO_JOGO" >/dev/null 2>&1 || return 0
    titulo "Atalho Ctrl+Alt+J removido"
    [ "$SIMULAR" -eq 1 ] && return 0
    xfconf-query -c xfce4-keyboard-shortcuts -p "$ATALHO_JOGO" -r
    registrar_item atalhojogooff
}

otim_atalhoxray() {
    titulo "Atalhos do XRay (Ctrl+Alt+): X abre, B navegador, M leva o mouse, N marca uma travada, G salva um clipe, K duas vezes fecha o jogo travado"
    local aqui par tecla cmd atual; aqui=$(dirname "$(readlink -f "$0")")
    command -v xfconf-query >/dev/null || { falhou "o atalho precisa do XFCE (xfconf-query)"; return 1; }
    for par in "${ATALHOS_XRAY[@]}"; do
        tecla=${par%|*}; cmd="/usr/bin/python3 $aqui/${par#*|}"
        atual=$(xfconf-query -c xfce4-keyboard-shortcuts -p "$tecla" 2>/dev/null)
        if [ -n "$atual" ] && [[ ! "$atual" =~ $ATALHOS_NOSSOS ]]; then
            log "  ${tecla##*/} já é usado por: $atual (não mexi)"; continue
        fi
        [ "$SIMULAR" -eq 1 ] && { log "  [simulação] criaria o atalho ${tecla##*/}"; continue; }
        xfconf-query -c xfce4-keyboard-shortcuts -p "$tecla" -n -t string -s "$cmd" 2>/dev/null \
            || xfconf-query -c xfce4-keyboard-shortcuts -p "$tecla" -s "$cmd"
    done
    [ "$SIMULAR" -eq 1 ] || registrar_item atalhoxray
}
otim_atalhoxrayoff() {
    command -v xfconf-query >/dev/null || return 0
    local tecla achou=0
    for tecla in "${ATALHOS_XRAY[@]%|*}"; do
        [[ "$(xfconf-query -c xfce4-keyboard-shortcuts -p "$tecla" 2>/dev/null)" =~ $ATALHOS_NOSSOS ]] || continue
        [ "$achou" -eq 0 ] && titulo "Atalhos do XRay removidos"
        achou=1
        [ "$SIMULAR" -eq 1 ] || xfconf-query -c xfce4-keyboard-shortcuts -p "$tecla" -r
    done
    [ "$SIMULAR" -eq 1 ] || [ "$achou" -eq 0 ] || registrar_item atalhoxrayoff
    return 0
}

# clipes do XRay: o GPU Screen Recorder, do Flathub
otim_clipes() {
    titulo "Gravador de clipes do XRay (GPU Screen Recorder, do Flathub)"
    command -v flatpak >/dev/null || { falhou "o flatpak não está instalado"; return 1; }
    root flatpak install --system -y --noninteractive flathub "$GRAVADOR_CLIPES"
}
otim_clipesoff() {
    flatpak info "$GRAVADOR_CLIPES" >/dev/null 2>&1 || return 0
    titulo "Gravador de clipes removido (os vídeos ficam)"
    root flatpak uninstall --system -y --noninteractive "$GRAVADOR_CLIPES"
}

# ntsync: os jogos do Windows (Proton/Wine) sincronizam as threads pelo kernel, sem ir e voltar ao wineserver
otim_ntsync() {
    titulo "ntsync: jogos do Windows (Proton/Wine) com menos travadinhas quando o processador aperta"
    modinfo ntsync >/dev/null 2>&1 || { log "  este kernel não tem o ntsync (precisa do 6.14 ou mais novo)"; return 0; }
    echo ntsync | grava_root "$NTSYNC_MOD"
    grava_root "$NTSYNC_UDEV" <<EOF
# Gerado pelo $APP: os jogos (seu usuário) podem usar o /dev/ntsync
KERNEL=="ntsync", MODE="0666"
EOF
    root udevadm control --reload
    root modprobe ntsync
    root udevadm trigger --name-match=ntsync
    [ "$SIMULAR" -eq 0 ] && log "  agora: $(ls -l /dev/ntsync 2>/dev/null | cut -d' ' -f1) /dev/ntsync"
    log "  O Proton-GE e as versões recentes do Proton usam sozinhos quando ele existe."
}
otim_ntsyncoff() {
    [ -f "$NTSYNC_MOD" ] || [ -f "$NTSYNC_UDEV" ] || return 0
    titulo "ntsync: não carrega mais no boot"
    root rm -f "$NTSYNC_MOD" "$NTSYNC_UDEV"
    root udevadm control --reload
}

# notebook (ou PC) com duas placas em que a integrada desenha a tela: Steam, Lutris e Heroic abrem os jogos na dedicada
jogos_vars() {
    case "$JG_FAB" in
        nvidia) echo "__NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia __VK_LAYER_NV_optimus=NVIDIA_only" ;;
        amd) echo "DRI_PRIME=1" ;;
    esac
}
JG_LANCADORES="steam.desktop lutris.desktop net.lutris.Lutris.desktop heroic.desktop com.heroicgameslauncher.hgl.desktop"
JG_FLATPAKS="com.valvesoftware.Steam net.lutris.Lutris com.heroicgameslauncher.hgl"
otim_jogosgpu() {
    titulo "Jogos na placa de vídeo dedicada"
    if [ "$JG_HIBRIDO" -eq 0 ]; then log "  este PC tem uma placa de vídeo só: os jogos já rodam nela"; return 0; fi
    if [ "$JG_PRINCIPAL" -eq 1 ]; then
        log "  a placa dedicada já desenha a área de trabalho: os jogos já rodam nela, nada a fazer"; return 0
    fi
    local vars f nome destino achou=0 app
    vars=$(jogos_vars)
    [ -n "$vars" ] || { log "  a placa dedicada deste PC não aceita escolher por programa"; return 0; }
    mkdir -p "$HOME/.local/share/applications"
    for nome in $JG_LANCADORES; do
        f="/usr/share/applications/$nome"
        [ -f "$f" ] || continue
        achou=1; destino="$HOME/.local/share/applications/$nome"
        if [ -f "$destino" ] && ! grep -q "$JG_MARCA" "$destino"; then
            log "  $nome: você já tem um atalho próprio; não mexi"; continue
        fi
        if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] criaria $destino abrindo com: $vars"; continue; fi
        { echo "$JG_MARCA"; sed -E "s#^Exec=#Exec=env $vars #" "$f"; } >"$destino"
        log "  $nome: os jogos abertos por ele vão para a placa dedicada (vale ao abrir pelo menu)"
    done
    if command -v flatpak >/dev/null; then
        for app in $JG_FLATPAKS; do
            flatpak info "$app" >/dev/null 2>&1 || continue
            achou=1
            local env_args=(); for v in $vars; do env_args+=("--env=$v"); done
            run flatpak override --user "${env_args[@]}" "$app"
            log "  $app (Flatpak): placa dedicada"
        done
    fi
    [ "$achou" -eq 1 ] || log "  nenhum lançador de jogos (Steam, Lutris, Heroic) encontrado. Para outro jogo: env $vars <comando>"
    return 0
}
otim_jogosgpuoff() {
    local f app v
    grep -qs "$JG_MARCA" "$HOME"/.local/share/applications/*.desktop \
        || grep -qsE '__NV_PRIME_RENDER_OFFLOAD|DRI_PRIME' "$HOME"/.local/share/flatpak/overrides/* || return 0
    titulo "Jogos de volta à placa padrão"
    for f in "$HOME"/.local/share/applications/*.desktop; do
        grep -q "$JG_MARCA" "$f" 2>/dev/null && run rm -f "$f"
    done
    if command -v flatpak >/dev/null; then
        for app in $JG_FLATPAKS; do
            flatpak info "$app" >/dev/null 2>&1 || continue
            for v in __NV_PRIME_RENDER_OFFLOAD __GLX_VENDOR_LIBRARY_NAME __VK_LAYER_NV_optimus DRI_PRIME; do
                run flatpak override --user --unset-env="$v" "$app"
            done
        done
    fi
}

otim_aptrapido() {
    titulo "Deixando o apt update mais rápido (sem baixar traduções das descrições)"
    grava_root "$APT_FILE" <<EOF
// Gerado pelo $APP: não baixa traduções das descrições dos pacotes
Acquire::Languages "none";
EOF
}

otim_grub() {
    local atual
    atual=$(awk -F= '/^GRUB_TIMEOUT=/ {gsub(/"/,"",$2); print $2}' /etc/default/grub)
    if [ -n "$atual" ] && [ "$atual" -le 2 ] 2>/dev/null; then
        titulo "Menu do GRUB já espera ${atual}s: nada a mudar"; return
    fi
    titulo "Reduzindo a espera do menu de boot (GRUB) de ${atual:-?}s para 2s"
    backup /etc/default/grub
    root sed -i 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=2/' /etc/default/grub
    root update-grub
}

otim_atualizar() {
    titulo "Atualizando o sistema (APT e Flatpak)"
    apt_update
    root apt-get full-upgrade -y
    command -v flatpak >/dev/null && run flatpak update -y
}

apps_extras() {
    titulo "Instalando ferramentas úteis: btop (monitor), BleachBit (limpeza gráfica)"
    apt_update
    instalar btop bleachbit
}

# ======================= RELATÓRIO / REVERTER =======================
s() { systemctl is-active "$1" 2>/dev/null || true; }
relatorio() {
    local zram="desligado"; zramctl --noheadings 2>/dev/null | grep -q zram && zram="ligado"
    local comp; comp=$(xfconf-query -c xfwm4 -p /general/use_compositing 2>/dev/null || echo "?")
    whiptail --title "$APP - Relatório" --scrolltext --msgbox "\
Sistema:        $DISTRO
RAM:            ${MEM_GB} GB  (perfil em uso: $PERFIL)
Disco do /:     $TIPO_DISCO ($DISCO_RAIZ)  -  livre: $(df -h / | awk 'NR==2{print $4}')
Notebook:       $([ $TEM_BATERIA -eq 1 ] && echo sim || echo não)

Memória agora:
$(free -h)

swappiness:     $(cat /proc/sys/vm/swappiness)
zram:           $zram
earlyoom:       $(s earlyoom)
preload:        $(s preload)
tlp:            $(s tlp)
compositor:     $comp

Cache APT:      $(du -sh /var/cache/apt 2>/dev/null | cut -f1)
Logs (journal): $(journalctl --disk-usage 2>/dev/null | grep -oE '[0-9.]+[KMGT]?B?' | head -1)
Cache usuário:  $(tamanho "$HOME/.cache")
Lixeira:        $(tamanho "$HOME/.local/share/Trash")
" 30 78
}

reverter() {
    [ "$SEM_MENU" -eq 1 ] || [ "$CONFIRMADO" -eq 1 ] || whiptail --title "Reverter" --yesno "Isso desfaz os ajustes do $APP:\n\n- remove as configs de memória, journal e disco\n- restaura o GRUB original (se foi alterado)\n- religa o compositor\n- desliga zram, earlyoom, preload e TLP\n\nOs arquivos apagados na limpeza NÃO voltam.\n\nContinuar?" 18 70 || return
    titulo "Revertendo ajustes"
    root rm -f "$SYSCTL_FILE" "$SYSCTL_ANTIGO" "$UDEV_FILE" "$MODULO_FILE" "$REDE_FILE" "$REDE_MOD" "$APT_FILE" /etc/systemd/journald.conf.d/99-otimizador-mint.conf
    restaurar_sysctl_de_fora
    root sysctl --system
    root systemctl restart systemd-journald
    [ -f "$BACKUP_DIR/grub.orig" ] && otim_gruboff
    command -v xfconf-query >/dev/null && run xfconf-query -c xfwm4 -p /general/use_compositing -s true
    if [ -s "$ESTADO_SERVICOS" ]; then
        local religar=""; while read -r k; do religar+=" ligar:$k"; done <"$ESTADO_SERVICOS"
        servicos "$religar"
    fi
    otim_firefoxoff
    otim_lazytimeoff
    otim_cpuoff
    otim_cpubatoff
    otim_bateria80off
    otim_wifioff
    otim_dnsoff
    if systemctl --user is-enabled psd.service >/dev/null 2>&1; then
        if navegador_aberto; then aviso "Perfil na RAM continua ligado: feche o navegador e desligue na aba Navegador."
        else otim_psdoff; fi
    fi
    if [ -f "$HOME/.config/systemd/user/otimizador-mint-limpeza.timer" ]; then
        log "  desligando a limpeza automática semanal"
        run systemctl --user disable --now otimizador-mint-limpeza.timer
        run rm -f "$HOME/.config/systemd/user/otimizador-mint-limpeza.timer" "$HOME/.config/systemd/user/otimizador-mint-limpeza.service"
    fi
    [ -f "$DESFRAG_UNIT.timer" ] && disco_desfrag_auto_off
    cpu_fixo_off
    otim_nvmeapstoff
    otim_initramfsoff
    otim_bootlimpooff
    otim_manutencaooff
    otim_hwpboostoff
    otim_mglruoff
    otim_memfluidaoff
    otim_ksmoff
    otim_preemptoff
    otim_guardiaooff
    rm -f "$SEM_GUARDIAO"
    otim_zswapoff
    otim_animacoesoff
    otim_videogpuoff
    otim_gamemodeoff
    otim_shadercacheoff
    otim_ntsyncoff
    otim_jogosgpuoff
    otim_mangohudoff
    otim_temphistoff
    otim_headsetoff
    otim_ddcnvidiaoff
    [ -f "$DDC_I2C" ] && root rm -f "$DDC_I2C"
    otim_gpuoff
    otim_regrasoff
    otim_bandejaoff
    otim_tarefasjogooff
    otim_atalhojogooff
    otim_atalhoxrayoff
    ram_tmp_off
    ram_cache_off
    ram_apps_off
    otim_harpyramoff
    otim_ventoinhasoff
    otim_rgbenergiaoff
    rede_pacotes_off
    rede_eth_reverter
    root rm -f "$DISPATCHER"
    root rm -rf "$ESCOLHAS"
    esquecer_ajustes
    for svc in zramswap earlyoom preload tlp; do
        systemctl list-unit-files "$svc.service" >/dev/null 2>&1 && root systemctl disable --now "$svc"
    done
    if [ "$PURGAR" -eq 1 ] || { [ "$SEM_MENU" -eq 0 ] && whiptail --yesno "Desinstalar também os pacotes zram-tools, earlyoom, preload e tlp?" 10 60; }; then
        local pacotes=(zram-tools earlyoom preload tlp tlp-rdw profile-sync-daemon)
        if systemctl --user is-active psd.service >/dev/null 2>&1; then
            pacotes=("${pacotes[@]:0:5}")
            aviso "profile-sync-daemon mantido: o perfil do navegador ainda está na RAM."
        fi
        root apt-get purge -y "${pacotes[@]}"
    fi
    log "Pronto. Reinicie o computador para a memória e o boot voltarem ao padrão."
}

# ======================= DESINSTALAR =======================
# Remove o app do computador. Por padrão também desfaz as otimizações;
# com --manter-ajustes deixa o sistema como está e só tira o programa.
desinstalar() {
    titulo "Desinstalando o $APP"
    if [ "$MANTER_AJUSTES" -eq 0 ] && systemctl --user is-enabled psd.service >/dev/null 2>&1 && navegador_aberto; then
        echo "@@ERRO Feche o navegador antes de desinstalar (o perfil dele está na RAM)."
        falhou "navegador aberto com o perfil na RAM: feche o navegador e tente de novo"
        return 1
    fi
    if [ "$MANTER_AJUSTES" -eq 0 ]; then
        CONFIRMADO=1 reverter
        root rm -rf "$BACKUP_DIR"
    else
        log "  as otimizações continuam aplicadas (backups ficam em $BACKUP_DIR)"
        # a limpeza semanal chama este programa, então ela sai junto
        if [ -f "$HOME/.config/systemd/user/otimizador-mint-limpeza.timer" ]; then
            run systemctl --user disable --now otimizador-mint-limpeza.timer
            run rm -f "$HOME/.config/systemd/user/otimizador-mint-limpeza.timer" "$HOME/.config/systemd/user/otimizador-mint-limpeza.service"
            run systemctl --user daemon-reload
        fi
    fi
    otim_harpyramoff      # o serviço roda de dentro da pasta do app, que vai ser apagada
    otim_ventoinhasoff
    otim_openrgboff
    otim_guardiaooff
    # a regra que lembra a senha por 30 minutos sai junto
    [ -f "$SUDO_REGRA" ] && { log "  removendo $SUDO_REGRA"; root rm -f "$SUDO_REGRA"; }
    titulo "Removendo os arquivos do programa"
    local alvos=(
        "$HOME/.local/bin/otimizador-mint"
        "$HOME/.local/bin/otimizador-mint-gui"
        "$HOME/.local/share/applications/otimizador-mint.desktop"
        "$HOME/.local/share/applications/otimizador-mint-4gb.desktop"
        "$HOME/.local/share/applications/otimizador-mint-8gb.desktop"
        "$HOME/.local/share/icons/hicolor/scalable/apps/otimizador-mint.svg"
        "$HOME/.config/autostart/otimizador-mint-verificar.desktop"
    )
    local a
    for a in "${alvos[@]}"; do
        if [ -e "$a" ] || [ -L "$a" ]; then log "  removendo $a"; run rm -f "$a"; fi
    done
    command -v update-desktop-database >/dev/null && run update-desktop-database "$HOME/.local/share/applications"
    command -v gtk-update-icon-cache >/dev/null && [ -d "$HOME/.local/share/icons/hicolor" ] && run gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor"
    # por último: a pasta do app (onde este script está) e os logs.
    # O Linux mantém o script rodando mesmo depois de apagado.
    log "  removendo $LOG_DIR (programa, logs e histórico)"
    if [ "$SIMULAR" -eq 1 ]; then log "  [simulação] rm -rf $LOG_DIR"
    else rm -rf "$LOG_DIR" || falhou "rm -rf $LOG_DIR"; fi
    LOG=/dev/null
    echo "Pronto: o $APP foi removido do computador."
    [ "$MANTER_AJUSTES" -eq 0 ] && echo "Reinicie o PC para a memória e o boot voltarem ao padrão."
}

menu_desinstalar() {
    whiptail --title "Desinstalar" --yesno "Remover o $APP do computador?\n\nSai do menu de aplicativos, junto com os logs e o histórico." 11 66 || return
    if whiptail --title "Desinstalar" --yes-button "Desfazer" --no-button "Manter" --yesno \
        "O que fazer com as otimizações já aplicadas?\n\nDesfazer (recomendado): volta memória, disco, boot e serviços ao padrão do Mint.\nManter: o PC continua otimizado, só o programa sai." 13 72; then
        MANTER_AJUSTES=0
    else
        MANTER_AJUSTES=1
    fi
    clear
    desinstalar
    resumo_falhas
    read -rp "Enter para sair..." _
    exit 0
}

# ======================= EXECUÇÃO =======================
resumo_falhas() {
    [ ${#FALHAS[@]} -eq 0 ] && return 0
    titulo "Atenção: ${#FALHAS[@]} comando(s) falharam"
    local f
    for f in "${FALHAS[@]}"; do log "  - [${f%%|*}] ${f#*|}"; echo "@@FALHA $f"; done
    dpkg_interrompido && log "  O sistema tem uma atualização interrompida. Rode no terminal: sudo dpkg --configure -a"
}
executar() {
    local escolhas="$1" antes depois
    antes=$(espaco_livre_mb)
    log "$APP $VERSAO - $(date) - perfil $PERFIL - simulação=$SIMULAR"
    local precisa_root=0 i
    for i in $escolhas; do      # só pede a senha se algum item precisar de administrador
        case "$i" in
            cache|lixeira|navegadores|compositor|compositoroff|animacoes|animacoesoff|psdoff|firefox|firefoxoff) ;;
            videogpuoff|harpyram|harpyramoff|jogosgpu|jogosgpuoff|temphist|temphistoff|mangohudoff|appsramoff) ;;
            bandeja|bandejaoff|atalhojogo|atalhojogooff|atalhoxray|atalhoxrayoff) ;;
            videogpu) vainfo >/dev/null 2>&1 || precisa_root=1 ;;
            lazytime|lazytimeoff) [ -n "${OTIM_FSTAB:-}" ] || precisa_root=1 ;;
            appsram) command -v vmtouch >/dev/null || precisa_root=1 ;;
            mangohud|mangohud=*) command -v mangohud >/dev/null || precisa_root=1 ;;
            *) precisa_root=1 ;;
        esac
    done
    if [ "$SIMULAR" -eq 0 ] && [ "$precisa_root" -eq 1 ] && [ -z "${SUDO_VIVO:-}" ] && [ "$GUARDIAO" -eq 0 ]; then
        SUDO_VIVO=1
        pedir_senha || { echo "@@ERRO Senha não informada ou sem permissão de administrador."; exit 1; }
        # mantém o sudo vivo enquanto o script roda
        ( while kill -0 $$ 2>/dev/null; do sudo -n true; sleep 50; done ) >/dev/null 2>&1 </dev/null &
    fi
    if [ "$precisa_root" -eq 1 ] && dpkg_interrompido; then consertar_dpkg; fi
    local item n=0 total
    total=$(wc -w <<<"$escolhas")
    for item in $escolhas; do
        item=${item//\"/}
        n=$((n + 1)); echo "@@PROGRESSO $n $total $item"; ITEM_ATUAL="$item"
        local falhas_antes=${#FALHAS[@]}
        case "$item" in
            atualizar) otim_atualizar ;;
            apt) limpa_apt ;;
            journal) limpa_journal ;;
            cache) limpa_cache_usuario ;;
            lixeira) limpa_lixeira ;;
            profunda|profunda=*) c=${item#profunda}; otim_profunda "${c#=}" ;;
            flatpak) limpa_flatpak ;;
            temp) limpa_temporarios ;;
            kernels) limpa_kernels ;;
            timeshift) otim_timeshift ;;
            memoria) otim_memoria ;;
            zram) otim_zram ;;
            earlyoom) otim_earlyoom ;;
            preload) otim_preload ;;
            disco) otim_disco ;;
            tlp) otim_tlp ;;
            compositor) otim_compositor ;;
            animacoes) otim_animacoes ;;
            grub) otim_grub ;;
            apps) apps_extras ;;
            navegadores) limpa_navegadores ;;
            rede) otim_rede ;;
            aptrapido) otim_aptrapido ;;
            cpu) otim_cpu ;;
            cpubat) otim_cpubat ;;
            cpubatoff) otim_cpubatoff ;;
            bateria80) otim_bateria80 ;;
            bateria80off) otim_bateria80off ;;
            cpuoff) otim_cpuoff ;;
            wifi) otim_wifi ;;
            wifioff) otim_wifioff ;;
            dns) otim_dns ;;
            dnsoff) otim_dnsoff ;;
            lazytime) otim_lazytime ;;
            lazytimeoff) otim_lazytimeoff ;;
            psd) otim_psd ;;
            psd=*) otim_psd "${item#*=}" ;;
            psdoff) otim_psdoff ;;
            firefox) otim_firefox ;;
            firefoxoff) otim_firefoxoff ;;
            fraganalise) disco_analisar ;;
            desfrag) disco_desfrag ;;
            desfragsemanal) disco_desfrag_auto weekly ;;
            desfragmensal) disco_desfrag_auto monthly ;;
            desfragautooff) disco_desfrag_auto_off ;;
            trim) disco_trim ;;
            trimauto) disco_trim_auto ;;
            trimautooff) disco_trim_auto_off ;;
            cpumodo=*) cpu_modo "${item#*=}" ;;
            cpufixo=*) cpu_fixo "${item#*=}" ;;
            cpufixooff) cpu_fixo_off ;;
            zramoff) otim_zramoff ;;
            zswap) otim_zswap ;;
            guardiao) otim_guardiao ;;
            guardiaooff) otim_guardiaooff ;;
            zswapoff) otim_zswapoff ;;
            earlyoomoff) otim_earlyoomoff ;;
            preloadoff) otim_preloadoff ;;
            tlpoff) otim_tlpoff ;;
            memoriaoff) otim_memoriaoff ;;
            discooff) otim_discooff ;;
            compositoroff) otim_compositoroff ;;
            animacoesoff) otim_animacoesoff ;;
            gruboff) otim_gruboff ;;
            aptrapidooff) otim_aptrapidooff ;;
            initramfs) otim_initramfs ;;
            initramfsoff) otim_initramfsoff ;;
            bootlimpo) otim_bootlimpo ;;
            bootlimpooff) otim_bootlimpooff ;;
            manutencao) otim_manutencao ;;
            manutencaooff) otim_manutencaooff ;;
            hwpboost) otim_hwpboost ;;
            hwpboostoff) otim_hwpboostoff ;;
            mglru) otim_mglru ;;
            mglruoff) otim_mglruoff ;;
            memfluida) otim_memfluida ;;
            memfluidaoff) otim_memfluidaoff ;;
            ksmoff) otim_ksmoff ;;
            preempt) otim_preempt ;;
            preemptoff) otim_preemptoff ;;
            videogpu) otim_videogpu ;;
            videogpuoff) otim_videogpuoff ;;
            nvmeapst) otim_nvmeapst ;;
            nvmeapstoff) otim_nvmeapstoff ;;
            gamemode) otim_gamemode ;;
            gamemodeoff) otim_gamemodeoff ;;
            shadercache) otim_shadercache ;;
            shadercacheoff) otim_shadercacheoff ;;
            ntsync) otim_ntsync ;;
            ntsyncoff) otim_ntsyncoff ;;
            jogosgpu) otim_jogosgpu ;;
            jogosgpuoff) otim_jogosgpuoff ;;
            mangohud) otim_mangohud ;;
            mangohud=*) otim_mangohud "${item#*=}" ;;
            mangohudoff) otim_mangohudoff ;;
            temphist) otim_temphist ;;
            temphistoff) otim_temphistoff ;;
            headset) otim_headset ;;
            headsetoff) otim_headsetoff ;;
            ddc) otim_ddc ;;
            ddcnvidia) otim_ddcnvidia ;;
            ddcnvidiaoff) otim_ddcnvidiaoff ;;
            benchgpu) otim_benchgpu ;;
            gpu) otim_gpu ;;
            gpuoff) otim_gpuoff ;;
            regras) otim_regras ;;
            regrasoff) otim_regrasoff ;;
            priojogo) otim_priojogo ;;
            priojogooff) otim_priojogooff ;;
            firewall) otim_firewall ;;
            firewalloff) otim_firewalloff ;;
            nethogs) otim_nethogs ;;
            pontorestauracao) otim_pontorestauracao ;;
            atualizarapt) otim_atualizarapt ;;
            atualizarflatpak) otim_atualizarflatpak ;;
            atualizarfirmware) otim_atualizarfirmware ;;
            bandeja) otim_bandeja ;;
            bandejaoff) otim_bandejaoff ;;
            tarefasjogo) otim_tarefasjogo ;;
            tarefasjogooff) otim_tarefasjogooff ;;
            atalhojogo) otim_atalhojogo ;;
            atalhojogooff) otim_atalhojogooff ;;
            clipes) otim_clipes ;;
            clipesoff) otim_clipesoff ;;
            atalhoxray) otim_atalhoxray ;;
            atalhoxrayoff) otim_atalhoxrayoff ;;
            tmpram) ram_tmp ;;
            tmpramoff) ram_tmp_off ;;
            cacheram) ram_cache ;;
            cacheramoff) ram_cache_off ;;
            appsram) ram_apps ;;
            appsramoff) ram_apps_off ;;
            harpyram) otim_harpyram ;;
            harpyramoff) otim_harpyramoff ;;
            ventoinhas) otim_ventoinhas ;;
            ventoinhasoff) otim_ventoinhasoff ;;
            it87) otim_it87 ;;
            it87off) otim_it87off ;;
            it87manter) otim_it87manter ;;
            openrgb) otim_openrgb ;;
            openrgboff) otim_openrgboff ;;
            rgbenergia) otim_rgbenergia ;;
            rgbenergiaoff) otim_rgbenergiaoff ;;
            openrgbsmbus) otim_openrgbsmbus ;;
            openrgbsmbusoff) otim_openrgbsmbusoff ;;
            redeoff) otim_redeoff ;;
            redeplus) rede_pacotes ;;
            redeplusoff) rede_pacotes_off ;;
            dnsusar=*) dns_usar "${item#*=}" ;;
            eth=*) rede_eth "${item#*=}" ;;
            *) falhou "ajuste desconhecido: $item" ;;
        esac
        [ ${#FALHAS[@]} -eq "$falhas_antes" ] && registrar_item "$item"
    done
    # com a senha já digitada, instala/atualiza o guardião (a não ser que você tenha desligado)
    if [ "$precisa_root" -eq 1 ] && [ "$GUARDIAO" -eq 0 ] && [ ! -f "$SEM_GUARDIAO" ] \
       && [[ " $escolhas " != *" guardiaooff "* ]] && [[ " $escolhas " != *" guardiao "* ]]; then
        guardiao_instalar silencioso
    fi
    [ "$GUARDIAO" -eq 1 ] && [ -f "$LOG" ] && chown --reference="$LOG_DIR" "$LOG" 2>/dev/null
    depois=$(espaco_livre_mb)
    resumo_falhas
    titulo "Concluído"
    if [ $(( depois - antes )) -eq 0 ]; then :    # nada mudou no disco (ex.: só ajustes): não polui o resumo
    elif [ $(( depois - antes )) -gt 0 ]; then log "  Espaço liberado no disco: $(( depois - antes )) MB"
    else log "  Os programas instalados ocuparam $(( antes - depois )) MB (a limpeza compensou parte disso)"; fi
    log "  Log completo: $LOG"
    echo "@@LIBERADO $(( depois - antes ))"
    if [ "$AUTOMATICO" -eq 1 ] && command -v notify-send >/dev/null; then
        notify-send -i otimizador-mint "Control Center" \
            "Limpeza automática feita: $(( depois - antes > 0 ? depois - antes : 0 )) MB liberados."
    fi
    [ "$SEM_MENU" -eq 1 ] && return
    echo
    read -rp "Pressione Enter para voltar ao menu..." _
}

menu_otimizar() {
    # padrões ON/OFF conforme o perfil e o hardware
    local p4=$(pouca_ram && echo ON || echo OFF)
    local p8=$(pouca_ram || echo ON; pouca_ram && echo OFF)
    local opcoes=(
        timeshift  "Criar ponto de restauração (Timeshift) antes"         OFF
        apt        "Limpar cache do APT, pacotes órfãos e resíduos"        ON
        journal    "Reduzir e limitar os logs do sistema"                  ON
        cache      "Limpar só cache velho (30+ dias sem uso)"              ON
        lixeira    "Esvaziar a lixeira (permanente)"                       OFF
        flatpak    "Remover runtimes Flatpak sem uso"                      ON
        temp       "Apagar crash reports e temporários antigos"            ON
        kernels    "Remover kernels antigos (mantém atual + anterior)"     OFF
        navegadores "Compactar bancos dos navegadores (fechados)"          ON
        memoria    "Ajustar memória virtual (swappiness etc.)"             ON
        zram       "Ativar zram - swap comprimido na RAM"                  ON
        earlyoom   "earlyoom - evita travamento com RAM cheia"             ON
        preload    "preload - pré-carrega apps mais usados"                "$p8"
        disco      "Otimizar o disco ($TIPO_DISCO detectado)"              ON
        lazytime   "Menos gravações no disco (lazytime, confere o fstab)"  ON
        compositor "Desligar compositor do XFCE (sem efeitos visuais)"     "$p4"
        grub       "Boot mais rápido (espera do GRUB = 2s)"                ON
        rede       "Internet: ativar BBR (mais estável no Wi-Fi)"          ON
        wifi       "Wi-Fi sem economia de energia (menos latência)"       ON
        cpu        "Processador em modo desempenho (na tomada)"           ON
        cpubat     "Desempenho máximo também na bateria (dura menos)"     OFF
        dns        "DNS rápido (1.1.1.1 / 9.9.9.9) na conexão atual"      ON
        aptrapido  "apt update mais rápido (sem traduções)"                OFF
        apps       "Instalar btop e BleachBit"                             OFF
    )
    [ $TEM_BATERIA -eq 1 ] && opcoes+=(tlp "TLP - economia de bateria (notebook)" ON)
    ls /sys/block/nvme* >/dev/null 2>&1 && opcoes+=(nvmeapst "NVMe sem economia de energia (APST, vale no boot)" OFF)
    # jogos: marcados só se houver um lançador de jogos instalado
    local pj=OFF
    { command -v steam || command -v lutris || command -v heroic; } >/dev/null 2>&1 && pj=ON
    opcoes+=(gamemode "Jogos: GameMode sob medida para a sua placa ($JG_FAB)" "$pj"
             shadercache "Jogos: cache de shaders maior (menos travadas)" "$pj")
    modinfo ntsync >/dev/null 2>&1 && opcoes+=(ntsync "Jogos do Windows: ntsync (Proton/Wine)" "$pj")
    [ "$JG_HIBRIDO" -eq 1 ] && [ "$JG_PRINCIPAL" -eq 0 ] && \
        opcoes+=(jogosgpu "Jogos na placa dedicada (Steam, Lutris, Heroic)" "$pj")

    [ -x "$HARPY_PASTA/app/navegador-leve" ] && [ "$MEM_KB" -gt 6000000 ] && opcoes+=(harpyram "Programa do Harpy na RAM (abre sem ler o disco)" OFF)

    local escolhas
    escolhas=$(whiptail --title "$APP - perfil $PERFIL" --separate-output --checklist \
        "Espaço = marcar/desmarcar, Enter = confirmar.\nJá vem marcado o recomendado para ${PERFIL^^} de RAM." \
        37 78 26 "${opcoes[@]}" 3>&1 1>&2 2>&3) || return
    [ -z "$escolhas" ] && return
    clear
    executar "$(echo "$escolhas" | tr '\n' ' ')"
}

menu_limpeza() {
    clear
    executar "apt journal cache flatpak temp"
}

trocar_perfil() {
    local novo
    novo=$(whiptail --title "Perfil" --default-item "$PERFIL" --menu \
        "Seu PC tem ${MEM_GB} GB de RAM. O perfil muda:\n\n 2gb: zram 150%, swappiness 180, escrita em blocos pequenos, earlyoom bem cedo\n 4gb: zram 100%, swappiness 180, sem preload, compositor desligado, earlyoom mais cedo\n 8gb: zram 50%, swappiness 100, com preload, mantém os efeitos visuais\n 16gb: zram 25%, swappiness 80, escrita em disco em blocos de MB, mais cache\n 32gb: zram 12%, swappiness 60, blocos de escrita maiores, cache de 4 GB" \
        21 78 5 2gb "PC com 2 GB (ou menos)" 4gb "PC com 4 GB" 8gb "PC com 8 GB" 16gb "PC com 16 GB" 32gb "PC com 32 GB ou mais" 3>&1 1>&2 2>&3) || return
    PERFIL="$novo"
}

# desinstalação completa de programas (o plano vem da janela, já revisado pela pessoa)
if [ -n "$PLANO_APPS" ]; then
    LOG=/dev/null          # não deixa no histórico do app o nome do que foi removido
    motor="$(dirname "$(readlink -f "$0")")/desinstalador.py"
    [ -f "$motor" ] || { echo "@@ERRO Não achei o desinstalador.py ao lado do script."; exit 1; }
    opcoes=(); [ "$SIMULAR" -eq 1 ] && opcoes=(--simular)
    python3 "$motor" executar "$PLANO_APPS" "${opcoes[@]}"; codigo=$?
    # o Harpy saiu: o ajuste dele não existe mais
    [ -x "$HARPY_PASTA/app/navegador-leve" ] || { grep -q '^harpyram|' "$ATIVADOS" 2>/dev/null && registrar_item harpyramoff; }
    echo "@@FIM"
    exit "$codigo"
fi

# modo sem menu (interface gráfica)
if [ "$SEM_MENU" -eq 1 ]; then
    if [ "$REVERTER" -eq 1 ] || [ "$DESINSTALAR" -eq 1 ] || [ -n "$SERVICOS" ]; then
        precisa_senha=1
        [ "$DESINSTALAR" -eq 1 ] && [ "$MANTER_AJUSTES" -eq 1 ] && precisa_senha=0
        if [ "$SIMULAR" -eq 0 ] && [ "$precisa_senha" -eq 1 ]; then pedir_senha || { echo "@@ERRO Senha não informada."; exit 1; }; fi
        if [ "$DESINSTALAR" -eq 1 ]; then desinstalar
        elif [ "$REVERTER" -eq 1 ]; then reverter
        else servicos "$SERVICOS"; fi
        resumo_falhas
    else
        executar "$EXECUTAR"
    fi
    echo "@@FIM"
    [ ${#FALHAS[@]} -eq 0 ] && exit 0 || exit 2
fi

while true; do
    titulo_sim=""; [ "$SIMULAR" -eq 1 ] && titulo_sim=" [SIMULAÇÃO]"
    opcao=$(whiptail --title "$APP $VERSAO$titulo_sim" --menu \
        "$DISTRO  |  RAM: ${MEM_GB} GB  |  Disco: $TIPO_DISCO\nPerfil atual: $PERFIL" 20 72 9 \
        1 "Otimização completa (escolher itens)" \
        2 "Limpeza rápida (só lixo e cache)" \
        3 "Relatório do sistema" \
        4 "Trocar perfil (atual: $PERFIL)" \
        5 "Disco: desfragmentar HD / TRIM no SSD" \
        6 "Desfazer otimizações" \
        7 "Desinstalar o Control Center" \
        8 "Sair" 3>&1 1>&2 2>&3) || exit 0
    case "$opcao" in
        1) menu_otimizar ;;
        2) menu_limpeza ;;
        3) relatorio ;;
        4) trocar_perfil ;;
        5) menu_disco ;;
        6) clear; reverter; read -rp "Enter para voltar..." _ ;;
        7) menu_desinstalar ;;
        8) exit 0 ;;
    esac
done
