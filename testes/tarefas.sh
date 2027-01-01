#!/bin/bash
# Modo jogo > segurar as tarefas de fundo, no systemd DE VERDADE, com agendadores falsos do seu usuário (somem no fim).
# uso: testes/tarefas.sh      (uns 20 s, sem senha; não mexe nos agendadores do sistema)
set -u
AQUI=$(dirname "$(readlink -f "$0")"); SH=$(dirname "$AQUI")/otimizador-mint/otimizador-mint.sh
U=$XDG_RUNTIME_DIR/systemd/user; T=$(mktemp -d); N=ccteste; erros=0
J=$T/.local/share/otimizador-mint/modo-jogo.json; mkdir -p "$U" "$(dirname "$J")"
limpar() {
    rm -f "$J"; systemctl --user stop ${N}-jogo.service $N-{a,b,c}.timer $N-d.service 2>/dev/null
    systemctl --user disable --runtime $N-{a,b,c}.timer >/dev/null 2>&1
    rm -f "$U"/$N-*; rm -f ~/.local/share/systemd/timers/stamp-$N-*; systemctl --user daemon-reload; rm -rf "$T"
}
trap limpar EXIT
for x in a b c; do
    printf '[Service]\nType=oneshot\nExecStart=/bin/sh -c "echo %s >> %s/rodou"\n' $x "$T" > "$U/$N-$x.service"
    printf '[Timer]\nOnCalendar=*-*-* *:*:0/2\nAccuracySec=100ms\nPersistent=true\n[Install]\nWantedBy=timers.target\n' > "$U/$N-$x.timer"
done
printf '[Service]\nExecStart=/bin/sleep 60\n' > "$U/$N-d.service"      # uma tarefa que já estava rodando
systemctl --user daemon-reload
systemctl --user enable --runtime -q $N-{a,b,c}.timer; systemctl --user start $N-a.timer $N-b.timer $N-d.service    # o c fica parado
root() { "$@"; }; run() { "$@"; }; log() { :; }
eval "$(sed -n '/^segurar_timers() {/,/^}/p' "$SH")"
TAREFAS_JOGO_UNIT=$N-jogo; TAREFAS_JOGO_PASSO=1
ativo() { systemctl --user is-active --quiet "$1"; }
ok() { if "${@:2}"; then echo "ok    $1"; else echo "ERRO  $1"; erros=$((erros + 1)); fi; }
nao() { ! "$@"; }
vezes() { grep -c "$1" "$T/rodou" 2>/dev/null; true; }
segurar() { HOME=$T segurar_timers --user $N-a $N-b $N-c nao-existe; sleep 1.5; }

sleep 2.5; ok "antes, o agendador roda" [ "$(vezes a)" -gt 0 ]
echo '{"tarefas": true}' > "$J"; segurar
ok "o serviço está vigiando" ativo $N-jogo.service
ok "agendador a parou" nao ativo $N-a.timer
ok "a tarefa que já rodava continua" ativo $N-d.service
n=$(vezes a); sleep 3.5; ok "nada rodou durante o jogo" [ "$(vezes a)" = "$n" ]
systemctl --user disable --runtime -q $N-b.timer
echo '{"tarefas": true, "dnd": false}' > "$J.tmp"; mv "$J.tmp" "$J"; sleep 2
ok "o arquivo regravado não solta" nao ativo $N-a.timer
rm "$J"; sleep 2.5
ok "modo jogo desligado: o agendador voltou" ativo $N-a.timer
ok "o que perdeu a hora rodou" [ "$(vezes a)" -gt "$n" ]
ok "o que foi desabilitado no meio não volta" nao ativo $N-b.timer
ok "o que já estava parado continua parado" nao ativo $N-c.timer
ok "o serviço sumiu" nao ativo $N-jogo.service
echo '{"tarefas": true}' > "$J"; segurar; segurar
ok "ligar duas vezes continua segurando" nao ativo $N-a.timer
echo '{"dnd": false}' > "$J"; sleep 2.5
ok "tirar a parte no Personalizar solta" ativo $N-a.timer
echo '{"tarefas": true}' > "$J"; segurar
systemctl --user daemon-reload; systemctl --user daemon-reload      # o apt e o guardião fazem isto no meio do jogo
systemctl --user kill -s KILL $N-jogo.service; sleep 1.5
ok "serviço morto depois de recarregar o systemd: solta" ativo $N-a.timer
[ $erros = 0 ] && echo "tudo certo" || { echo "$erros erro(s)"; exit 1; }
