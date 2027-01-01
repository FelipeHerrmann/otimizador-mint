# Control Center

Central de controle do **Linux Mint 22.x XFCE**: otimiza o sistema e cuida da saúde do PC, das ventoinhas e do RGB,
com segurança e botão de desfazer. (Antes se chamava Otimizador Mint.)

🌐 **Site e download:** https://otimizador-mint.onrender.com

![Janela do Control Center](site/static/tela.png)

- **Limpeza segura:** APT, Flatpak, logs, temporários e kernels antigos. Do cache, só sai o que está sem uso há 30 dias ou mais.
- **Limpeza profunda:** todo o lixo, de qualquer idade (caches de todos os programas, relatórios de travamento, logs antigos, lixeiras, caches de programação e da Steam), com a lista do que sai e o tamanho antes de apagar. Shaders, senhas, histórico e programas abertos ficam.
- **Desempenho:** zram ou zswap (memória comprimida), ajuste de memória virtual, earlyoom contra travamentos, preload e o agendador de disco certo para HD ou SSD.
- **Perfis de RAM:** 2, 4, 8, 16 e 32 GB ou mais, detectados automaticamente.
- **Boot e kernel:** boot sem serviços inúteis, manutenção fora do boot, initramfs enxuto, proteção contra
  travamento (MGLRU), HWP boost, preempção completa e vídeo pela GPU.
- **HD, SSD e NVMe:** agendador certo para cada tipo, TRIM, NVMe sem economia de energia (APST) e a saúde do
  disco (vida útil restante, quanto já gravou, horas e temperatura).
- **Disco:** desfragmentação para HD (ext4, XFS, Btrfs) e TRIM para SSD, com explicações e modo automático.
- **CPU e RAM:** modo do processador (governor, EPP e turbo) na hora ou fixo; /tmp, cache e apps direto na RAM.
- **Jogos:** detecta as placas de vídeo e ajusta para elas o GameMode (processador e placa no máximo só durante o
  jogo), um cache de shaders maior, o ntsync para o Proton, o MangoHud (FPS por cima do jogo; o XRay mede sem ele) e, em notebook com
  duas placas, os jogos na dedicada.
- **Saúde dos componentes:** processador, placa de vídeo, memória RAM, placa-mãe, bateria e discos, com temperatura
  ao vivo, erros de hardware, cada pente de RAM e o canal, teste de carga do processador, teste completo da memória,
  SMART explicado, autoteste e velocidade do disco e aviso no login quando surge um problema.
- **Ferramentas e testes:** monitores, som, teclado, mouse e controles com bateria; histórico de temperaturas com
  aviso de calor, benchmark rápido com comparação, brilho do monitor pelo cabo (DDC/CI), testes de teclado
  (antighosting), clique, tela, caixas de som, microfone, webcam e controle de jogo (com drift), e autonomia da bateria.
- **Controle:** ícone na bandeja com as temperaturas e trocas rápidas, modo jogo (Ctrl+Alt+J), limite de energia e
  overclock leve da placa de vídeo com teste de estabilidade, processos com regras durante os jogos, central de
  atualizações com ponto de restauração do Timeshift, firewall e conexões, e o relatório do PC em PDF.
- **XRay, a tela do modo de jogo:** no segundo monitor, com FPS, uso, temperaturas e ventoinhas ao vivo (curva editável na
  hora), o seu navegador numa telinha e, quando o jogo fecha, o resumo da sessão com o que dá para melhorar.
- **Ventoinhas e RGB:** perfis prontos (silencioso, equilibrado, desempenho, máximo) ou a curva de cada ventoinha,
  arrastando os pontos, para a placa-mãe e as placas de vídeo NVIDIA e AMD, com travas de segurança. Instala o driver
  das ventoinhas das placas Gigabyte que o kernel não reconhece e controla o RGB pelo OpenRGB embutido no app
  (cor, efeito, brilho), só pelo USB por padrão.
- **Central de rede:** latência, perda, MTU, DNS mais rápido, teste de velocidade, pacotes TCP e duplex da placa.
- **Status real:** cada ajuste mostra se está ativo agora e desde quando, e é conferido depois de aplicar.
- **Permanente:** tudo continua depois de reiniciar, até você desligar. O DNS vale em redes novas, e 1 minuto
  depois do login o app confere os ajustes e avisa se algum parou de valer.
- **Interface organizada:** menu lateral com 20 páginas em 6 grupos: Visão geral, Desempenho (processador, placa de
  vídeo, memória, disco, rede, navegador, jogos, inicialização), Hardware (saúde dos componentes, ventoinhas e RGB, uso
  agora), Programas e espaço (processos, desinstalar, limpeza, espaço em disco), Sistema (atualizações, firewall,
  relatório do PC) e Control Center (configurações do app). Os interruptores mostram o estado real;
  mudar marca para aplicar, e a barra “Aplicar” faz tudo de uma vez.
- **Desfazer:** backups em `/var/backups/otimizador-mint` e modo `--simular`, que mostra o que seria feito sem mudar nada.
- **Desinstalar com um clique:** na aba Sistema. Você escolhe se as otimizações ficam ou são desfeitas.

## Instalar
Abra o terminal (<kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>T</kbd>) e cole:
```bash
wget -qO- https://otimizador-mint.onrender.com/instalar | bash
```
Ou baixe o [.zip pelo site](https://otimizador-mint.onrender.com/baixar), extraia e rode `bash instalar.sh` dentro da pasta.
Se o site não responder, o mesmo app está no [.zip do GitHub](https://github.com/FelipeHerrmann/otimizador-mint/archive/refs/heads/main.zip), na pasta `otimizador-mint`.

Depois procure **Control Center** no menu. Rode como seu usuário (sem sudo): a senha é pedida quando precisa.

## Atualizar
O app procura a versão nova ao abrir e mostra uma faixa com **Ver novidades** e **Atualizar agora**
(também em Configurações → Atualização do Control Center, ou no menu ☰). O download é conferido pelo SHA-256 e não precisa de senha.
Pelo terminal:
```bash
otimizador-mint --atualizar
```

## Desinstalar
Na janela: **Configurações → Desinstalar**, no fim da página. Pelo terminal:
```bash
otimizador-mint --desinstalar                    # desfaz as otimizações e remove o app
otimizador-mint --desinstalar --purgar           # ...e remove também zram, earlyoom, preload e TLP
otimizador-mint --desinstalar --manter-ajustes   # remove só o app, o PC continua otimizado
```

Manual completo: [otimizador-mint/LEIAME.md](otimizador-mint/LEIAME.md)

## Aviso
Projeto independente, sem ligação oficial com o Linux Mint. Use por sua conta e risco.
Recomendamos criar um ponto de restauração no Timeshift antes.

## Licença
[MIT](LICENSE)
