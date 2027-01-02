# Control Center

Limpa lixo/cache e otimiza o Linux Mint 22.x XFCE, com perfis para **2 GB**, **4 GB**, **8 GB**, **16 GB** e **32 GB** de RAM,
e ajustes próprios para **HD**, **SSD SATA** e **SSD NVMe**.

## Como usar
```
bash instalar.sh                         # coloca "Control Center" no menu
./otimizador-mint-gui.py                 # janela gráfica
./otimizador-mint-gui.py --simular       # janela gráfica sem mudar nada
./otimizador-mint.sh --perfil 8gb        # versão de terminal (ou 4gb)
```
Na janela, o perfil (2 / 4 / 8 / 16 / 32 GB ou mais) fica na página Início e já vem no recomendado.
Se você trocar o perfil, os ajustes de memória feitos com o outro aparecem com "Corrigir".
Rode como seu usuário (sem sudo): a senha de administrador é pedida numa janelinha e fica valendo por 30 minutos
(regra em `/etc/sudoers.d/otimizador-mint`, removida na desinstalação). Com sudo sem senha, ela nunca é pedida.

## O que muda entre os perfis
| Ajuste | 2 GB | 4 GB | 8 GB | 16 GB | 32 GB ou mais |
|---|---|---|---|---|---|
| Memória comprimida (zram) | 150% da RAM | 100% | 50% (ou zswap) | 25% (ou zswap) | 12% (ou zswap) |
| vm.swappiness | 180 | 180 | 100 | 80 | 60 |
| vm.vfs_cache_pressure | 100 | 100 | 50 | 50 | 50 |
| Escrita acumulada antes de gravar | 32–128 MB | 5–10% da RAM | 5–10% da RAM | 128–512 MB | 256 MB–1 GB |
| preload | desligado | desligado | ligado (HD) | ligado (HD) | ligado (HD) |
| Compositor XFCE (efeitos) | desligado | desligado | mantido | mantido | mantido |
| earlyoom age quando a RAM livre cai a | 10% | 8% | 5% | 3% | 2% |
| Cache e apps na RAM | não | não | cache até 1,5 GB | cache até 2 GB | cache até 4 GB |
| /tmp na RAM | até 15% | até 20% | até 25% | até 25% | até 25% |
| Logs do sistema | 50 MB | 100 MB | 200 MB | 200 MB | 200 MB |

Iguais em todos: limpeza do APT/Flatpak/caches/temporários, agendador de disco, TRIM, GRUB 2s, TLP em notebook.

## HD, SSD e NVMe
- **Otimizar o disco** usa o agendador certo para cada tipo: BFQ no HD (prioriza o que você usa),
  mq-deadline no SSD SATA e "none" no NVMe (o próprio SSD tem dezenas de filas). O TRIM semanal tem um interruptor só dele.
- **NVMe sem economia de energia (APST)**: o SSD não "cochila" entre acessos; acaba com travadinhas de meio
  segundo de alguns modelos. Vale no próximo boot (refaz o initramfs) e gasta um pouco mais de bateria.
- **Desempenho máximo na bateria** também deixa o link PCIe/SATA do SSD sem economia.
- **Saúde e vida útil** (página Disco): vida útil restante e quanto o SSD já gravou (SMART do SATA ou do NVMe),
  horas ligado, temperatura e setores ruins do HD. Sem senha, pelo UDisks.
- Para o SSD durar mais: lazytime, /tmp e cache na RAM e logs limitados reduzem as gravações.

## Saúde dos componentes (versão 1.20)
Página **Hardware → Saúde dos componentes**, sem senha. Um cartão por componente, com a situação geral e os números
principais atualizando a cada 2 segundos enquanto a página está aberta:
- **Processador:** temperatura (com o limite em que ele freia), uso, clock, núcleos, turbo, controle de frequência, erros
  de hardware (Machine Check) e avisos de calor dos últimos 30 dias. **Teste de carga (1 minuto):** todos os núcleos a
  100 %, mostra a temperatura máxima, o clock com carga e se ele freou.
- **Placa de vídeo** (cada uma, dedicada ou integrada): temperatura, uso e memória de vídeo, clock, energia e ventoinha.
  NVIDIA (pelo nvidia-smi): tempo freando por calor ou por falta de energia da fonte, conexão PCIe, tempo de uso total e
  erros Xid. AMD e Intel: erros do driver.
- **Memória RAM:** cada pente pelo DMI (slot, canal, tamanho, tipo, velocidade, fabricante e modelo), canal único ou
  pentes no mesmo canal, velocidade abaixo do que o pente aceita (XMP/DOCP/EXPO), quanto a placa aceita, erros de
  memória, programas fechados por falta de RAM e pressão de memória. **Teste completo da memória:** instala o
  memtest86+ (pede senha) e explica como abrir pelo menu de boot.
- **Placa-mãe:** modelo, idade do BIOS, sensores de temperatura, ventoinhas e tensões (quando o chip da placa tem driver
  no Linux) e erros no barramento PCIe.
- **Bateria** (notebook): saúde, carga, ciclos e limite de carga.
- No login, a notificação também avisa de erros novos do processador, da placa de vídeo e da memória e de bateria gasta.
- Pelo terminal: `python3 ~/.local/share/otimizador-mint/app/saude_componentes.py`. O último teste de carga fica em
  `~/.local/share/otimizador-mint/saude-componentes.json`.

### Periféricos e testes (versão 1.36)
- **Monitores:** nome e fabricante (EDID, também nas placas NVIDIA pelo `xrandr`), resolução, Hz atual e o máximo que o
  monitor aceita (avisa quando está abaixo), polegadas, saída e ano. **Teste de tela:** tela cheia em preto, branco,
  vermelho, verde, azul e cinza para achar pixel morto, preso ou vazamento de luz.
- **Som:** cada saída (placa-mãe, HDMI, fone USB, Bluetooth) com o que está ligado nela (saída de linha = caixas de
  som, fones, HDMI), volume, mudo e qual está em uso, e os microfones. **Teste:** tom de 1 s só na esquerda, só na
  direita e nos dois.
- **Teclado, mouse e controles:** cada aparelho agrupado, com fio, sem fio (receptor 2.4 GHz ou Logitech), Bluetooth ou
  embutido, e a bateria dos que informam (Logitech, Bluetooth, controles; receptores 2.4 GHz genéricos não informam).
  **Teste de teclado (antighosting):** quantas teclas ele registra ao mesmo tempo e quais já responderam. **Teste de
  clique:** cliques de cada botão e clique duplo sem querer (dois cliques em menos de 60 ms = chattering).
  **Desenho ao vivo** (`teclado_mouse.py`, versão 1.63): o teclado e o mouse ou touchpad, com o que está apertado aceso. Usa
  só os eventos da janela (nada de `/dev/input`), e a única coisa gravada é `formato_teclado`, no `otimizador-mint.json`.

### Headset sem fio (`headset.py`, versão 1.69)
O receptor responde, pelo hidraw, se o headset está ligado (`CONHECIDOS`: relatório, byte e valores de cada modelo). Um serviço do
usuário pergunta a cada 2 s e só mexe no som quando o estado muda. Uma regra do udev dá a permissão. Teste: `testes/headset.py`.

### Ferramentas (versão 1.37)
- **Histórico de temperaturas** (processador e placa de vídeo): gráfico de 1, 6, 24 ou 48 horas com a máxima e a média.
  Um serviço do seu usuário grava a cada 30 s (uns 300 KB em 48 h) e manda uma notificação se o processador passar de
  90 °C ou a placa de vídeo chegar a 5 °C do limite dela. Liga e desliga na própria janela, sem senha.
- **Benchmark rápido:** processador com 1 núcleo e com todos (SHA-256), cópia de memória e placa de vídeo pelo vkmark
  (Vulkan, a mesma API dos jogos, na placa dedicada). Guarda cada resultado com o modo do processador e os ajustes
  ligados, e compara com a última vez e com a primeira. Variação de até 3 % é normal.
- **Brilho e contraste do monitor pelo cabo (DDC/CI)**, com os modos Dia, Noite e Jogo (salve os seus). Na placa NVIDIA
  com o driver dela, o DDC/CI precisa da opção `RMUseSwI2c=0x01` do driver: o botão grava em
  `/etc/modprobe.d/otimizador-ddc-nvidia.conf` e vale depois de reiniciar.
- **Microfone:** volume ao vivo e gravação de 5 s para ouvir, com o veredito (mudo, baixo, bom ou estourando).
- **Webcam:** a imagem, a resolução, o formato e o FPS real (aparece só quando há câmera).
- **Controle de jogo:** cada botão acende e fica marcado, analógicos, gatilhos e direcional, e a medida do **drift** com a
  zona morta sugerida. Lê o controle direto do kernel (`/dev/input/event*`), sem instalar nada.
- **Autonomia da bateria** (notebook): consumo agora e a média de 2 minutos, com quanto dura na carga atual e cheia.
- **MangoHud** (página Jogos): FPS, frametime, uso e temperatura por cima do jogo. Shift direito + F12 mostra e esconde;
  Na Steam: `mangohud gamemoderun %command%`.

### Aparência (versão 1.47)
- **Cor de destaque** em Configurações > Aparência (oito prontas ou qualquer outra). Fica em `~/.config/otimizador-mint.json`
  (`destaque`) e é lida pelo `tema.py`: a janela recarrega o CSS na hora, o XRay e a bandeja usam ao abrir
  (a bandeja reabre sozinha), e o ícone instalado em `~/.local/share/icons` é redesenhado com a cor.

### Controle (versão 1.41)
- **Ícone na bandeja** (Configurações > Controle rápido): temperatura do processador no ícone; no menu, a da placa de vídeo,
  o modo do processador, o perfil das ventoinhas, o RGB, o brilho (modos Dia, Noite e Jogo) e o modo jogo. Abre sozinho
  no login (`~/.config/autostart/control-center-fh-bandeja.desktop`).
- **Modo jogo** (bandeja ou **Ctrl+Alt+J**, atalho do XFCE): processador em Desempenho máximo, ventoinhas em Desempenho e
  placa de vídeo no limite de energia máximo. O estado de antes fica em `~/.local/share/otimizador-mint/modo-jogo.json`
  e volta ao desligar.
- **Placa de vídeo**: limite de energia (NVIDIA pelo NVML, AMD pelo `power1_cap`) e, na NVIDIA, overclock leve (até
  +150 MHz no clock e +1000 MHz na memória). "Testar estabilidade" aplica, roda o vkmark e confere os erros do driver
  (Xid): se der erro, volta ao padrão. "Manter em todo boot" grava `/etc/otimizador-mint/gpu.json` e o serviço
  `otimizador-mint-gpu`.
- **Processos**: somados por programa, com explicação, prioridade baixa e fechar (só os do seu usuário). **Regras
  durante os jogos**: o serviço `otimizador-mint-regras` (a cada 5 s) baixa a prioridade de processador (nice 15) e de
  disco (idle) dos programas escolhidos enquanto há um jogo aberto: executável em `steamapps/common` ou um `.exe` pelo
  Wine/Proton.
- **Atualizações**: apt (pelo `mintupdate-cli`), Flatpak, firmware (`fwupdmgr`) e a versão do driver da NVIDIA, com o
  histórico do apt e do Flatpak. Ponto de restauração do Timeshift antes, marcado sozinho quando a atualização é
  grande (kernel, driver ou 25 pacotes ou mais), só se o Timeshift já estiver configurado por você: o app nunca
  escolhe o disco dos pontos.
- **Firewall e conexões**: `ufw` (bloqueia o que chega, deixa sair tudo), os programas escutando portas (`ss`) e o uso de
  rede por programa (`nethogs`, instalado na primeira medida).
- **Relatório do PC**: HTML e PDF (pelo WebKit) em `~/Documentos`, com os números de série escondidos por padrão.
- **XRay** (`painel_jogo.py`, página Jogos, Início, bandeja ou menu de aplicativos): a tela do modo de jogo, em tela cheia
  no monitor que não é o principal. Mostra o jogo aberto, o FPS, processador, placa de vídeo (NVML),
  memória, rede, disco e ventoinhas, com gráficos de 2 minutos. A curva de cada ventoinha é editável ali e grava
  `/etc/otimizador-mint/ventoinhas.json` ao soltar o ponto. "Atualiza" vai do tempo real (0,2 s; ventoinhas a cada 2 s) a
  5 s. É uma janela só: chamar de novo manda o pedido para a aberta (`--alternar`, `--navegador`, `--relatorio`,
  `--sozinho`, `--monitor N`, `--janela`). Atalhos `atalhoxray`, com Ctrl+Alt: X abre e fecha, B navegador, M mouse, N marca, G clipe, K (duas vezes)
  fecha o jogo travado (`controle.py --fechar-jogo`, sem depender da janela do XRay; teste em `testes/fechar_jogo.sh`); dentro
  dele, Ctrl+B e Ctrl+R (relatórios).
  - **Gasto:** a leitura roda numa thread com nice 10. Minimizado ou coberto, o XRay não desenha e lê a cada 5 s (1 s se houver
    jogo para gravar); no relatório, a cada 1 s. As ventoinhas, a leitura mais cara, vão de 2 em 2 s.
  - **Personalizar o modo jogo** (`modo_jogo_gui.py`; a escolha fica em `modo_jogo` no `~/.config/otimizador-mint.json`): as
    partes são `MODO_PARTES`, no `controle.py`. O estado de antes de cada parte mudada é guardado antes de mudar a primeira.
    **Segurar as tarefas de fundo** (`tarefasjogo` no script): o serviço temporário `otimizador-mint-tarefas-jogo` para os
    agendadores ativos da lista `TAREFAS_JOGO` e os religa quando a marca `tarefas` some do `modo-jogo.json`, em até 10 s
    (ou depois de 12 h). Nada vai para o `/etc`. As cópias agendadas do Timeshift, que usam o cron, não esperam.
  - **Modo jogo** com um interruptor e "Ligar sozinho com o jogo" (só liga se não precisar pedir a senha, e só desliga o
    que ele mesmo ligou).
  - **Navegador numa telinha** (`navegador_mini.py`): encaixa a janela do navegador da pessoa, com os logins dela, num
    espaço do XRay (libwnck; precisa de X11). Quem aceita `--new-window` abre uma janela nova; o Harpy, que só tem uma,
    empresta a que estiver aberta e ela volta ao lugar ao fechar. O teclado continua no jogo.
  - **Relatório sozinho** (`relatorio_auto`, ligado de fábrica): `--gravar` abre o XRay escondido, só gravando (quem chama é o modo
    jogo ao ligar e a bandeja ao ver um jogo); `--encerrar` fecha a sessão (modo jogo desligado). Quando ela acaba, a janela
    aparece com o relatório. Fechar o XRay com um jogo aberto só o esconde. Teste em `testes/relatorio_auto.py`.
  - **Perfil por jogo** (`modo_jogo_jogos`) e **limite de FPS** (linhas marcadas no `MangoHud.conf`, que saem ao desligar): em
    Personalizar. Com o modo jogo já ligado, o perfil entra quando o jogo abre, se não precisar pedir a senha.
  - **Relatórios** (`sessao.py`, `xray_relatorio.py`): com o XRay aberto e um jogo rodando, uma linha por segundo vai para
    `~/.local/share/otimizador-mint/sessoes/` (ficam as 60 últimas, só neste PC; menos de 1 minuto é descartado). No fim do
    jogo o resumo abre sozinho: FPS médio e 1 % piores, temperaturas, energia, o que segurou o FPS, os programas abertos
    junto, a comparação com a sessão anterior do mesmo jogo e as melhorias, cada uma justificada por um número da sessão.
  - **FPS e frametime** (`fps_nativo.py`, teste em `testes/fps.py`): um processo à parte ouve a extensão DAMAGE do X na janela do
    jogo; cada troca da janela inteira é um quadro. Nada entra no jogo. Mede o que chega à tela, no X11. Se não der conta, vale o
    registro do MangoHud em `~/.local/share/otimizador-mint/fps` (uns 25 MB por hora, apagado depois de lido). O botão FPS
    esconde o cartão; a medição continua para o relatório.
  - **Momentos ruins** (`sessao.momentos`): segundos com quadro 3 vezes mais lento que o normal ou FPS abaixo de 60 % da
    mediana, com o que estava no limite em volta. **Antes e depois** (`sessao.comparar`): médias de trechos de 30 s; só é
    diferença se passar de 2 erros padrão e de 3 %. **Evolução** usa o `indice.json`; o tempo jogado, o `horas.json`.
  - **Mouse** (`--mouse`): dá o foco ao XRay, o que faz o jogo soltar o ponteiro, e só então o move. Volta pela janela do
    processo do jogo (ou `steam_app_*`).
  - **Som, ping, alertas e clipes** (`xray_extras.py`): `pactl` (só relê quando o servidor avisa), `ping` a 1.1.1.1 a cada
    2 s com o XRay à vista ou um jogo aberto, e o GPU Screen Recorder do Flathub (`clipes`, em modo replay de 30 s; uns 4 % de
    um núcleo e 330 MB de RAM, só com um jogo aberto). **Montar a tela** fica em `xray_tela`.
- **Prioridade máxima para o jogo** (`priojogo`, no serviço `otimizador-mint-regras`, a cada 5 s): nice -10 em todas as
  threads do jogo e do Wine/Proton e, como o nice só vale dentro do mesmo grupo do systemd, também o `cpu.weight` do grupo
  dele (1000; 300 no topo). Não vai a -20 de propósito: com o processador cheio, o mouse e a tela ficariam sem vez. Os pesos
  de antes ficam em `/run/otimizador-mint-prioridade.json` e voltam quando o jogo fecha, mesmo se o serviço cair.
- **Modo Placa-mãe das ventoinhas** (perfil `auto`): devolve o canal ao chip (`pwmN_enable` = 2), e o driver it87 repõe a
  configuração exata do BIOS, com os pontos extras. A cópia para mostrar e editar vem dos registros `pwmN_auto_*` e fica em
  `/etc/otimizador-mint/ventoinhas-placa.json`, gravada pelo serviço antes de assumir as ventoinhas. O driver só mostra o
  trecho principal da curva; por isso, em outros PCs a cópia é aproximada (o modo em si é sempre exato).
- **Atalhos rápidos do Início** (`inicio_gui.py`): até 12, de qualquer página ou ação, na ordem que a pessoa quiser
  (`atalhos` no `~/.config/otimizador-mint.json`). "Os que eu mais uso" preenche pelo contador `uso`.
- **Serviços do app em segundo plano** (Configurações): ventoinhas, histórico de temperaturas, bandeja, guardião, regras, Wi-Fi e
  perfil dos navegadores, com a RAM e o processador de cada um e o botão de desligar. **Pausar durante os jogos**: o
  histórico (a cada 30 s) e a bandeja (a cada 15 s, se o histórico estiver desligado) procuram um jogo aberto e criam
  `/run/user/UID/ccfh-pausa-jogo`; com ele, o histórico não grava, a bandeja para de ler e o guardião e a verificação do
  login deixam para depois. As ventoinhas e as regras continuam.

### Em qualquer PC e distro (versão 1.29)
A identificação de hardware lê o `/sys` e o `/proc` do kernel, então funciona em qualquer distro, em PC de mesa e
em notebook. O que depende de ferramentas tem plano B:
- **Discos sem o UDisks2:** modelo, série, tamanho, tipo (NVMe, SSD, HD, eMMC, SD, USB, virtual), temperatura,
  conexão e partições vêm do `/sys`; só o SMART (desgaste, setores ruins, horas) precisa do `udisks2`.
- **Sem lspci:** nomes pela tabela `pci.ids`/`usb.ids` (pacote hwdata, pciutils ou usbutils).
- **Sem journalctl, ou sem permissão para ler o registro:** os erros aparecem como "não deu para ler o registro do
  sistema" (no Mint e no Ubuntu o usuário precisa estar no grupo adm; no Fedora, Arch e openSUSE, wheel ou
  systemd-journal).
- **Sem udevadm:** os pentes de memória não aparecem (o total e o uso, sim).
- Pelo terminal, em qualquer distro: `python3 saude_componentes.py` e `python3 saude_discos.py`.
- Testes: `python3 testes/replicas.py` monta réplicas do `/sys` de outros PCs e roda a detecção nelas
  (variável `CCFH_RAIZ`).

### Discos
Na mesma página, sem senha (SMART pelo UDisks, o mesmo do app Discos):
- Um cartão por disco com a situação geral e nota de 0 a 100, vida útil, temperatura (com os limites do próprio disco),
  total gravado e lido e tempo ligado.
- "Tudo o que o disco informa, explicado": cada indicador do SMART em português, com o que é normal. NVMe: desgaste,
  reserva, avisos críticos, erros de dados, log de erros, tempo acima da temperatura, conexão PCIe. HD e SSD SATA:
  setores trocados, instáveis e ilegíveis, erros de cabo, falhas para girar, estacionamentos da cabeça, conexão SATA.
  Para todos: desligamentos inesperados, partições (cheias, erros no ext4, só leitura) e erros do disco no registro do
  sistema (30 dias; o usuário precisa estar no grupo adm).
- Quanto o SSD ainda deve durar no seu ritmo. O app guarda um retrato a cada 12 h em
  `~/.local/share/otimizador-mint/saude-discos.json`; sem histórico, supõe 8 h ligado por dia.
- Autoteste do disco (rápido ou completo): pede a senha de administrador (vale 30 minutos).
- Teste de velocidade: grava e lê 512 MB direto no disco (sem a RAM) e apaga no fim. Mede arquivos grandes e
  pedacinhos de 4 KB.
- No login, uma notificação avisa de problemas novos nos discos (cada um uma vez só).
- Pelo terminal: `python3 ~/.local/share/otimizador-mint/app/saude_discos.py`.

## Ventoinhas e RGB (versão 1.21)
Página **Hardware → Ventoinhas e RGB**:
- **Perfis:** Automático (o BIOS e o driver decidem, como sem o app), Silencioso, Equilibrado, Desempenho, Máximo e
  Personalizado.
- **Por ventoinha:** automático, velocidade fixa ou curva. A curva segue a temperatura do processador, da placa de vídeo,
  da placa-mãe ou da mais quente; os pontos se arrastam com o mouse (clique duplo põe um ponto, botão direito tira) e a
  linha laranja mostra a temperatura de agora.
- **Quem aplica:** o serviço `otimizador-mint-ventoinhas` (root, uma cópia em `/usr/local/lib/otimizador-mint-ventoinhas`),
  a cada 2 segundos, com a configuração em `/etc/otimizador-mint/ventoinhas.json`. Ventoinhas da placa-mãe pelo hwmon
  (pwm), NVIDIA pelo NVML (sem Coolbits) e AMD pelo amdgpu.
- **Travas:** nunca abaixo do mínimo da ventoinha; processador a 90 °C ou placa de vídeo a 3 °C do limite: 100 % em
  qualquer modo; temperatura que não dá para ler: volta para o automático; para baixar, espera a temperatura cair 3 °C.
  Se o serviço parar ou cair, todas as ventoinhas voltam para o automático.
- **Placas Gigabyte (IT8686E/IT8688E/IT8689E):** o kernel não tem driver para o chip das ventoinhas. O botão "Instalar o
  driver da placa-mãe" baixa o it87 do projeto frankcrawford, compila com o DKMS e carrega o driver sem
  `ignore_resource_conflict` (nas Gigabyte novas ele usa o acesso MMIO e não disputa o chip com o BIOS). É um driver
  de terceiros, então entra **em teste**: vale só até reiniciar. Se o PC travar, reiniciar tira o driver. Se estiver
  tudo bem, "Está funcionando, manter" faz ele carregar em todo boot (`/etc/modules-load.d/otimizador-it87.conf`).
  Para tirar: botão "Remover o driver" ou `otimizador-mint --executar it87off`.
- **RGB:** pelo OpenRGB embutido (software livre, GPL-2.0, código em https://codeberg.org/OpenRGB/OpenRGB). "Ativar o
  RGB" baixa a versão oficial 1.1 (37 MB) para `~/.local/share/otimizador-mint/openrgb`, confere o sha256 e instala
  `/etc/udev/rules.d/60-otimizador-openrgb.rules`: as regras oficiais só de USB e HID, sem SMBus, sem acesso ao Super I/O
  (`/dev/port`) e sem os `chmod` de notebooks ASUS. O OpenRGB não aparece no menu; com a página aberta ele roda
  escondido como servidor (porta 6742, só no próprio PC) e fecha junto com o app. A página lista o que tem RGB, e você
  escolhe efeito, cor e brilho ou desliga as luzes. Ventoinhas e fitas nos conectores endereçáveis (D_LED/ARGB de 5 V)
  precisam saber quantos LEDs têm: o app usa 60 por conector ou o número do campo "LEDs em cada conector" (some os
  LEDs de tudo o que está encadeado; número maior que o real não faz mal). A escolha fica em
  `~/.config/otimizador-mint/rgb.json` e é aplicada de novo em cada login.
- **Na página:** efeito (botões), cor (paleta ou qualquer outra), brilho e velocidade, ou "Cor por zona" (uma cor em
  cada conector). Muda na hora. "Identificar os conectores" acende cada zona de uma cor por 20 segundos, com a
  legenda, e depois volta ao que estava. Na Gigabyte RGB Fusion 2 (IT5702) essas duas opções não aparecem: com
  ventoinhas encadeadas, o modo de cor por LED só acende a primeira da corrente.
- **Apagar ao desligar:** o interruptor "Apagar as luzes ao desligar e suspender" instala o serviço
  `otimizador-mint-rgb` (root, cópia do OpenRGB em `/usr/local/lib/otimizador-mint-rgb`): ao parar (desligar ou
  reiniciar) ele apaga as luzes, ao iniciar (boot) acende com a escolha de `~/.config/otimizador-mint/rgb.json`, e
  `/usr/lib/systemd/system-sleep/otimizador-mint-rgb` faz o mesmo ao suspender e voltar. Outra opção, pelo BIOS:
  ligar o "ErP" corta a energia de espera do RGB com o PC desligado.
- **RGB de memória e de placa de vídeo:** passa pelo SMBus. "Procurar RGB de memória e placa de vídeo" carrega o
  `i2c-dev` e libera o acesso (`61-otimizador-openrgb-smbus.rules`); a varredura do OpenRGB nesse barramento já fez,
  em casos raros, controladores de RGB pararem de responder, então só ligue se tem RGB nesses aparelhos.
- O "Desfazer tudo" e a desinstalação desligam o serviço (as ventoinhas voltam para o automático).

## Desfazer
Menu → "Desfazer otimizações". Backups ficam em `/var/backups/otimizador-mint`, logs em `~/.local/share/otimizador-mint`.

## Desinstalar
Aba **Sistema → Desinstalar** (ou menu do terminal → "Desinstalar o Control Center").
Você escolhe entre desfazer as otimizações (padrão) ou mantê-las. Também pelo terminal:
```
otimizador-mint --desinstalar [--purgar] [--manter-ajustes]
```
Saem o programa, o atalho do menu, o ícone, os logs, o histórico e a limpeza semanal.
Se o perfil do navegador estiver na RAM, feche o navegador antes.

## Jogos (versão 1.17)
Nenhum ajuste de sistema multiplica o FPS: o ganho real é frametime estável (menos travadinhas) e ter certeza de que
o jogo roda na placa certa. A página **Jogos** detecta as placas de vídeo e ajusta cada opção para elas:
- **Placa dos jogos**: a NVIDIA, se houver; senão a AMD com mais memória de vídeo; senão a Intel.
- **GameMode sob medida** (`/etc/gamemode.ini` e `/usr/local/bin/otimizador-mint-jogo`): enquanto o jogo está aberto,
  processador no máximo, NVIDIA em "Prefer Maximum Performance" ou AMD em `power_dpm_force_performance_level=high`,
  compositor desligado e tela sem apagar. Ao fechar, tudo volta como estava. Na Steam: `gamemoderun %command%` nas
  opções de inicialização. Com o ananicy ligado, o GameMode não mexe na prioridade.
- **Cache de shaders maior** (`/etc/profile.d/otimizador-jogos.sh`): 10 GB (4 GB com menos de 60 GB livres, 2 GB com
  menos de 20 GB), sem limpeza automática do driver NVIDIA. Vale no próximo login.
- **ntsync** (kernel 6.14 ou mais novo): o módulo carrega no boot e o `/dev/ntsync` fica acessível para o Proton/Wine.
- **Jogos na placa dedicada** (só aparece com duas placas e a integrada desenhando a tela): atalhos da Steam, Lutris e
  Heroic com as variáveis do PRIME, e `flatpak override` para as versões Flatpak.
- O GameMode, o ntsync e o cache são reaplicados pelo guardião; o "Desfazer tudo" remove os quatro.

## Otimizações de hardware (versão 1.9)
- **Inicialização → Boot**: "Boot sem serviços inúteis" (mascara o casper-md5check, que confere o pendrive de
  instalação e falha em todo boot, e desliga o switcheroo-control quando há só uma GPU); "Manutenção fora do boot"
  (apt, man-db, plocate, fwupd, dpkg-db-backup, e2scrub e logrotate esperam 10 min depois de ligar e rodam com
  prioridade mínima); "Initramfs enxuto" (MODULES=dep só no kernel atual, com conferência e volta automática se
  faltar o driver do disco; os kernels antigos ficam completos de reserva).
- **Processador**: "Acelerar depois de ler o disco" (hwp_dynamic_boost=1) e "Resposta com o processador cheio"
  (preempt=full no GRUB, vale no próximo boot).
- **Memória**: proteção contra travamento do MGLRU (min_ttl_ms=1000), memória sem travadinhas
  (watermark_scale_factor=125, compaction_proactiveness=0).
- **Vídeo pela GPU**: atalhos do Chrome/Chromium/Brave com a decodificação VA-API ligada e hwdec=auto-safe no
  mpv/Celluloid. GPUs Intel antes de 2020 não decodificam AV1: a extensão enhanced-h264ify resolve no YouTube.
- Tudo com status, confirmação e desligar individual; o "Desfazer tudo" remove junto.

## Atualizações (versão 1.7)
- Ao abrir, o app pergunta ao site (otimizador-mint.onrender.com/versao) qual é a versão mais nova. Se houver,
  aparece uma faixa verde no topo com **Ver novidades** e **Atualizar agora**. Dá para desligar essa busca em
  Configurações → Atualização do Control Center.
- Atualizar baixa o .zip, confere o SHA-256 com o do site, instala na sua pasta de usuário (sem senha) e reabre
  o app. Seus ajustes continuam como estão. Nunca instala uma versão mais antiga que a atual.
- Se o site estiver fora do ar, usa o GitHub (por HTTPS).
- Terminal: `otimizador-mint --atualizar`.
- O que mudou em cada versão fica em NOVIDADES.md.

## Opções que trabalham juntas (versão 1.5)
Tudo foi conferido para funcionar ligado ao mesmo tempo, sem um ajuste desfazer o outro:
- **Processador**: o "Modo do processador" é o único controle quando está fixo. "Processador em modo
  desempenho" fica travado e "Desempenho máximo na bateria" passa a cuidar só de HD, SATA e som.
  Em Intel/AMD modernos (HWP/EPP), "Desempenho máximo" usa governor powersave + preferência performance:
  sobe ao máximo na hora e descansa parado, sem esquentar (o governor performance prendia a frequência alta).
- **DNS**: a otimização recomendada só troca o DNS se o teste da página Rede mostrou um público pelo menos
  5 ms mais rápido que o atual. O DNS do roteador costuma ganhar por ter cache.
- **Memória**: se outro arquivo de sysctl mexe em swappiness e afins, ele é guardado e desativado enquanto
  o ajuste está ligado, e volta ao desligar (com aviso se o valor for baixo para quem usa zram).
- **RAM**: /tmp limitado a 25% da RAM (20% no perfil 4 GB). No perfil 4 GB não há cache nem apps na RAM.
  Com o cache na RAM, Chrome/Chromium/Brave têm o cache limitado a 400 MB (aparece "gerenciado pela
  organização" nas configurações do navegador). A página Memória mostra o teto que tudo junto pode ocupar.
- **Disco**: apps na RAM e desfragmentação usam prioridade mínima de disco, que só o BFQ respeita; desligar
  "Otimizar o disco" mostra um aviso.

## Como a janela funciona (versão 1.4)
- **Menu lateral** com 20 páginas, em 6 grupos: Visão geral (Início); Desempenho (Processador e energia, Placa de
  vídeo, Memória, Disco, Rede, Navegador, Jogos, Inicialização); Hardware (Saúde dos componentes, Ventoinhas e RGB,
  Uso agora); Programas e espaço (Processos, Desinstalar programas, Limpeza, Espaço em disco); Sistema
  (Atualizações, Firewall e conexões, Relatório do PC); e Control Center (Configurações: atualizar o app,
  aparência, bandeja, serviços do app, histórico e desinstalar).
  Um número amarelo no menu indica ajustes que precisam de atenção naquela página.
- **Início**: cartões de memória/disco/lixo/boot, a otimização recomendada (só liga o que ainda falta) e
  "Seus ajustes", com o botão **Corrigir** para o que estiver ligado mas sem efeito.
- **Interruptores = estado real.** Mudar um interruptor (ou o modo do processador) só marca a mudança; a barra
  de baixo mostra o que vai mudar, com **Descartar** e **Aplicar** (uma senha para tudo).
- **Permanência**: tudo fica valendo depois de reiniciar, até você desligar. O modo do processador é gravado no
  TLP (ou num serviço). O DNS vai para todas as redes salvas, e um dispatcher do NetworkManager aplica nas redes
  novas. O Wi-Fi sem economia de energia tem um guarda (`otimizador-wifi.service`) que confere a cada 15 s,
  um gancho que reaplica ao voltar da suspensão e o ajuste gravado em cada rede salva. Um minuto depois do login, `otimizador-mint-gui --verificar`
  confere tudo e mostra uma notificação se algum ajuste parou de valer.
- **Guardião** (`otimizador-mint-guardiao.timer`): confere no boot e a cada 20 min e reaplica sozinho o que parou
  de valer. Roda como root uma cópia do app em `/usr/local/lib/otimizador-mint` (dono root), atualizada sempre que
  você aplica algo com senha. Os ajustes do usuário são reaplicados no login, sem senha.
- Cada ajuste tem o seu "desligar" individual; "Desfazer todas as otimizações" fica no menu (☰).

## Abas da janela (versões anteriores)
- **Otimizar**: limpeza e ajustes de desempenho (perfil 4 GB / 8 GB), incluindo lazytime (menos gravações no disco, com cópia e verificação do fstab), BBR (internet), Wi-Fi sem economia de energia (menos picos de latência), DNS rápido na conexão atual, processador em modo desempenho na tomada, apt mais rápido e compactação dos bancos dos navegadores.
- **Navegador**: perfil do Chrome/Firefox na RAM (profile-sync-daemon), Firefox com menos gravações no disco, atalhos para a Economia de memória e lista das extensões.
- **Uso agora**: CPU, temperatura, RAM, zram, saúde do disco (SMART) e programas que mais usam memória, ao vivo.
- **Inicialização**: liga/desliga programas que abrem com o sistema (sem senha, vale no próximo login).
- **Serviços**: desliga serviços que você não usa (Bluetooth, impressora, modem...), mostrando quanto cada um atrasa o boot.
- **Espaço**: maiores pastas, arquivos grandes, cache de cada programa e kernels instalados.
- **Disco**: mostra cada disco (modelo, HD ou SSD, sistema de arquivos, uso).
  - HD: analisa a fragmentação (ext4: 0-30 ótimo, 31-55 pouco, 56+ vale desfragmentar), desfragmenta
    com prioridade mínima (e4defrag, xfs_fsr ou btrfs defragment) e tem desfragmentação automática
    semanal ou mensal, que só age se a pontuação passar de 30 e só com o PC na tomada.
  - SSD: nunca desfragmenta; roda o TRIM na hora e liga/desliga o TRIM automático semanal (fstrim.timer).
  - Discos externos (USB) e partições do Windows (NTFS) não são desfragmentados.
- **CPU/RAM**:
  - Processador: mostra governor, preferência de energia (EPP), turbo e frequência ao vivo. Três modos
    (desempenho, equilibrado, economia) que valem na hora, e "manter ao reiniciar" (via TLP ou serviço).
  - Pastas na RAM: /tmp (tmp.mount) e ~/.cache (unidade .mount do systemd, sem mexer no fstab). Valem no próximo boot.
  - Apps na RAM: escolha os apps; o vmtouch lê os arquivos deles para a RAM 45 s depois do login.
- **Desinstalar programas**: escolha um ou mais, clique em Analisar, revise e confirme.
  - Sai: o programa, dependências sem uso, configurações, cache, dados, atalhos, inicialização automática, serviços do
    usuário, repositório e chave que só serviam a ele, preferências no dconf, associações de arquivo e "recentes".
  - Fica: o que outro programa usa, a base do sistema, suas pastas pessoais (Documentos, Imagens...), senhas no
    chaveiro, pontos do Timeshift e os logs do Linux (/var/log/apt, /var/log/dpkg.log e o journal).
  - "Dependências em dúvida" vêm desmarcadas: o Mint marca quase todos os pacotes dele como instalados de propósito.
  - Pastas só com nome parecido também vêm desmarcadas. AppImages não são abertas para ver quais bibliotecas usam.
  - Para olhar sem mudar nada: `otimizador-mint-gui --simular`.
- **Harpy sempre na RAM** (página Navegador): um serviço do usuário (`otimizador-harpy-ram.service`) trava os arquivos
  do programa com `mlock`, cerca de 280 MB. Diferente de "Apps na RAM", o sistema não pode liberar essa memória.
  Precisa do Harpy instalado em `~/.local/opt/navegador-leve` e de mais de 6 GB de RAM. O perfil (histórico, senhas,
  logins) fica no disco. Para conferir: `~/.local/share/otimizador-mint/app/harpy-ram.py conferir`
- **Parar a carga em 80 %** (`bateria80`): serviço que grava `charge_control_end_threshold` no boot e na volta da suspensão.
- **Velocidade da internet** (`internet.py`): histórico em `velocidade.json` e o palpite de onde está o gargalo.
- **Arquivos duplicados** (`duplicados.py`, página Espaço em disco) e **exportar/importar** (`ajustes_arquivo.py`, página
  Configurações): telas em `extras_gui.py`, teste em `testes/extras.py`.
- **Rede**: placas (sinal, banda e taxa do Wi-Fi; velocidade, duplex e negociação do cabo), análise de
  latência/variação/perda até o roteador e a internet, MTU do caminho, teste de 5 DNS + o do roteador
  (com botão "Usar"), teste de velocidade (speed.cloudflare.com, ~30 MB), BBR, ajustes de pacotes TCP
  (Fast Open, MTU automático, buffers) e negociação/duplex da placa cabeada.
- **Status e confirmação**: cada ajuste mostra "ativo agora desde DD/MM", "configurado, vale depois de reiniciar"
  ou "configurado, mas não está valendo". Depois de aplicar, o app lê o sistema de novo e confirma item a item.
- **Sistema**: limpeza automática semanal (sem senha), diagnóstico do chaveiro (senha pedida ao abrir o navegador), o que mais atrasa o boot, atalhos, histórico das otimizações e o botão Desinstalar.

## Limpeza profunda
Na página Limpeza, **Ver o que sai** mede tudo que é lixo, de qualquer idade, e abre a lista com o tamanho de cada
parte para desmarcar o que quiser manter: cache de todos os programas (~/.cache) e navegadores, cache de apps como
Discord, VS Code e Spotify (~/.config/<app>/Cache, Code Cache, GPUCache, Service Worker), miniaturas, cache dos
Flatpaks, caches de programação (npm, Cargo, Yarn), restos da Steam (cache da loja, logs, dumps), logs antigos da
sessão e do app, lixeiras (a sua e as dos discos ligados), relatórios de travamento (/var/lib/systemd/coredump,
/var/crash), logs arquivados de /var/log, journal (fica o de 3 dias), pacotes do APT, kernels antigos, runtimes
Flatpak sem uso, /var/tmp e a compactação dos bancos dos navegadores.
Nunca saem: shaders da placa de vídeo (o jogo voltaria a travar compilando), fontes, ícones, sessões, histórico,
senhas, cookies, perfis, backups (pastas com "backup" no nome) e os seus arquivos. Programa aberto é pulado: o app
olha quais arquivos cada processo tem abertos e deixa o cache dele para a próxima vez. Links nunca são seguidos.
As pastas ficam no `limpeza_profunda.py` (`--medir`, `--apagar CAT,...`, `--sistema` para a parte de root).

## Limpeza de cache seletiva
O cache NUNCA é apagado inteiro. Só saem arquivos sem uso há mais de 30 dias
(npm: 60 dias; miniaturas: 90 dias ou de fotos que não existem mais).
Nunca são tocados: shaders da placa de vídeo, cache de fontes, GTK/XFCE, sessões,
índices e GPUCache dos navegadores. Navegador aberto é pulado.
O cache de memória do kernel (page cache) também nunca é esvaziado.
