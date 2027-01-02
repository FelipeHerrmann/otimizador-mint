# Novidades do Control Center FH

## 1.69
- **Som no headset quando ele ligar** (Configurações > Controle rápido): o som vai para o headset sem fio assim que você liga ele, e volta para a saída de antes quando desliga. Se você trocar na mão, fica a sua escolha.
  - Não usa o microfone: pergunta ao receptor USB. Por enquanto só conhece o HG9076W, e a opção só aparece com ele conectado.

## 1.68
- **O relatório do XRay vem logo que o processo do jogo fecha**, em poucos segundos (antes levava até 17).
- Corrigido: se o launcher ou outro programa do jogo continuasse aberto, o XRay achava que o jogo não tinha fechado, e o relatório não aparecia.

## 1.67
- **O relatório do XRay aparece sozinho** quando você fecha o jogo ou desliga o modo jogo.
  - Vale mesmo com o XRay fechado: com um jogo aberto, fechar o XRay só o esconde, e ele continua gravando. Ligar o modo jogo também começa a gravação, e com o ícone na bandeja ligado ela começa em qualquer jogo.
  - Para desligar: Jogos > Relatório quando o jogo fechar. Sessões com menos de 1 minuto não têm relatório.
- **Perfil por jogo:** em Personalizar, escolha um jogo e monte o modo jogo só dele. Troca sozinho quando o jogo abre.
- **Limite de FPS** no modo jogo, para um jogo mais constante, com menos calor e barulho. Só vale em jogo aberto com o MangoHud.
- **Parar a carga da bateria em 80%** (Processador e energia), nos notebooks que têm esse controle.
- **Teste de velocidade** com ping, histórico e comparação com o seu plano. Ele diz se o gargalo é o Wi-Fi, o cabo ou a operadora.
- **Exportar e importar os ajustes** (Configurações), para depois de formatar ou para outro PC.
- **Arquivos duplicados** (Espaço em disco): compara o conteúdo inteiro e manda as cópias para a lixeira.

## 1.66
- **XRay: FPS e frametime sem o MangoHud.** O XRay mede sozinho, de fora do jogo, sem nenhum comando na Steam. Serve para Vulkan, OpenGL e Proton.
  - **Cartão FPS:** média, 1% low, 0,1% low e frametime, com o gráfico de cada quadro dos últimos 10 segundos (as travadinhas ficam marcadas) ou o FPS dos últimos 2 minutos. **Zerar** recomeça a conta, para medir só um trecho.
  - **O botão FPS**, no topo, mostra ou esconde tudo isso. O relatório continua medindo.
- O MangoHud agora é só para quem quer ver os números por cima do jogo.

## 1.65
- **Ctrl+Alt+K fecha o jogo travado**, só pelo teclado. Aperte duas vezes em até 3 segundos. Evita reiniciar o PC no botão.
  - Fecha só o jogo e o que o Proton abriu com ele. A Steam e os outros programas continuam abertos.
  - Quem já usava os atalhos do XRay deve clicar em **Corrigir**, na página Jogos, para ganhar o novo.

## 1.64
- **Desenho do teclado:** começa sempre no formato completo (100%). Os outros continuam na lista, e a sua escolha fica guardada.

## 1.63
- **Saúde > Teclado, mouse e controles: desenho do teclado e do mouse ao vivo.** A tecla acende enquanto está apertada e fica marcada depois que respondeu, então dá para achar a que não funciona. O mouse mostra os botões, os laterais e a rodinha; no notebook, também o touchpad.
  - As teclas seguem o seu layout (ABNT2, internacional, português...). Dá para escolher o formato: completo, sem numérico ou notebook.
  - Só funciona com o Control Center na frente, e nada do que você digita é gravado.

## 1.62
- **Modo jogo: segurar as tarefas de fundo** (em **Personalizar**, desligado de início). Com um jogo aberto, as atualizações automáticas, o índice de arquivos, o TRIM, a desfragmentação e a manutenção do sistema esperam. Evita engasgos do nada, principalmente em HD.
  - Quando o modo jogo desliga, tudo volta em alguns segundos, sem pedir senha, e o que perdeu a hora roda depois. Se o PC reiniciar ou o modo jogo ficar ligado por mais de 12 horas, também volta.
  - O que já tinha começado termina: nenhuma atualização é cortada no meio.

## 1.61
**XRay**
- **Ctrl+Alt+M leva o mouse do jogo para o XRay**, e de novo volta para o jogo.
- **Som por programa:** volume e mudo do jogo, do Discord e da música, e o mudo do microfone.
- **Clipes:** com o botão ligado, Ctrl+Alt+G salva os últimos 30 segundos do jogo em Vídeos/XRay. O gravador é instalado na primeira vez.
- **Montar a tela:** escolha os cartões e a ordem deles. Há também um gráfico do FPS e o ping ao vivo.
- **Alertas** quando temperatura, memória de vídeo, RAM ou internet ficam no limite por 10 segundos.

**Relatório**
- **Momentos ruins:** quando o jogo engasgou e o que estava no limite na hora. Ctrl+Alt+N marca "travou aqui" enquanto você joga.
- **Antes e depois:** marque uma sessão como "antes", mude algo e jogue de novo. O relatório diz se melhorou de verdade ou se é a variação normal.
- **Evolução** de cada jogo, com aviso se o FPS caiu depois de trocar o driver ou o kernel, e o **tempo jogado**.
- **Copiar como imagem**, para colar no Discord.
- O FPS agora é medido quadro a quadro. Quem já usava o MangoHud deve escolher o estilo de novo, na página Jogos.

Quem já tinha os atalhos do XRay ligados deve clicar em Corrigir para ganhar os novos.

## 1.60
Revisão geral: cada comando, cada botão e cada par ligar/desligar foi testado.
- Corrigido: desligar o tempo do **menu do GRUB** (ou "Desfazer tudo") trazia de volta o arquivo inteiro de antes e apagava outros ajustes do boot. Agora volta só a linha do tempo.
- Corrigido: desligar o **guardião** apagava os arquivos do serviço de prioridade dos jogos e do limite da placa de vídeo, que parariam no próximo boot.
- Corrigido: remover o **RGB** desligava também o brilho do monitor pelo PC.
- Corrigido: "Otimizar o disco" religava o **TRIM semanal** mesmo se você tivesse desligado no interruptor dele.
- Desligar o earlyoom devolve a configuração original dele.
- **Boot:** acender as luzes RGB não segura mais o boot (eram uns 3 segundos).

## 1.59
- **Modo jogo do seu jeito:** o botão **Personalizar**, na página Jogos e no XRay, liga e desliga cada parte. Cada uma avisa quando não mudaria nada no seu PC.
  - Já existiam: processador no máximo, ventoinhas (agora você escolhe o perfil) e placa de vídeo sem limite de energia.
  - Novas, desligadas de início: silenciar as notificações, brilho do monitor no ajuste Jogo e abrir o XRay.
- Ao desligar, volta só o que o modo jogo mudou. Se você mudar a escolha com ele ligado, vale na hora.
- Corrigido: com curvas próprias nas ventoinhas, o modo jogo e a bandeja não conseguiam trocar o perfil. O modo jogo agora devolve as suas curvas no fim.

## 1.58
- **Ventoinhas, modo Placa-mãe** (era o "Automático"): a configuração do seu BIOS, rodando no próprio chip da placa. É para onde voltar quando quiser desfazer qualquer mudança.
- **A curva do BIOS agora aparece no app**, com a temperatura que ela segue, na página Ventoinhas e RGB e no XRay. Ao mexer nela, você parte exatamente do que a placa já fazia, e o botão **Placa-mãe** no editor traz a cópia de volta.
- As curvas também podem seguir o sensor da placa-mãe que o BIOS usa.
- Corrigido: com o BIOS no comando, o app mostrava sempre a mesma velocidade em %. E ligar o controle sem nenhuma escolha salva não muda mais nada nas ventoinhas.

## 1.57
- **Prioridade máxima para o jogo** (página Jogos): assim que um jogo abre, ele passa na frente dos outros programas, e tudo volta quando fecha. Só faz diferença com o processador cheio. Num teste com um núcleo disputado por três programas, a parte do jogo foi de 25 % para 82 %.
- O serviço que cuida disso é o mesmo das regras durante os jogos, que ficou mais leve.

## 1.56
- **Relatório do XRay:** o próprio jogo aparecia como programa de fundo ("GameThread disputou o processador com o jogo"). Agora tudo que é do jogo, do Wine e do Proton fica fora dessa conta, e o nome do jogo sai certo (o Cyberpunk aparecia como "xalia.exe").
- **Processos:** o jogo aparece com o nome dele, com o aviso de que é normal ser o que mais usa.
- **Regras durante os jogos:** valem também com o nome que você conhece (Harpy, Google Chrome, VS Code) e nunca baixam a prioridade do próprio jogo.
- Corrigido: na 1.55, o ícone na bandeja, o histórico de temperaturas e as regras instaladas nela não percebiam mais o jogo aberto e podiam parar.

## 1.55
- **Muito mais leve durante o jogo.** O XRay gasta menos ao vivo e quase nada quando está minimizado, coberto por outra janela ou no relatório. A leitura dos sensores roda com prioridade baixa, então o jogo sempre passa na frente. Minimizado, ele continua gravando a sessão.
- **Control Center parado não gasta mais nada:** um ícone de "carregando" escondido se redesenhava 60 vezes por segundo o tempo todo. As páginas ao vivo param com a janela minimizada e vão mais devagar quando você está em outro programa.
- Corrigido: **Placa de vídeo** e **Processos** não se atualizavam sozinhas. A lista de processos agora se renova a cada 3 segundos e espera se o mouse estiver num botão.
- A conferência dos ajustes no login roda com a menor prioridade.
- O navegador aberto pela telinha do XRay não guarda mais o tamanho pequeno para a próxima vez.

## 1.54
- **XRay:** o monitor de jogo mudou de nome e virou a tela do modo de jogo. No topo ficam o jogo aberto, o FPS ao vivo e o **modo jogo**, que também pode ligar e desligar sozinho com o jogo.
- **Relatório da jogatina:** o XRay grava a sessão enquanto você joga e, quando o jogo fecha, mostra o resumo: FPS médio e piores momentos, temperaturas, energia, o que segurou o FPS, programas abertos junto e a comparação com a vez anterior.
  - **O que dá para melhorar:** cada sugestão diz o número que a justifica, e algumas têm um botão que já resolve.
  - Para ter o FPS, o jogo precisa abrir com o MangoHud (página Jogos). Quem já usava deve escolher o estilo de novo.
- **Navegador numa telinha** dentro do XRay, com o navegador que você já tem e os seus logins. **Ampliar** aumenta, **Soltar** devolve a janela.
- **Ctrl+Alt+X** abre e fecha o XRay e **Ctrl+Alt+B** mostra e esconde o navegador, até de dentro do jogo (ligue na página Jogos).
- **Atalhos rápidos no Início:** até 12, na ordem que você quiser, com a opção de usar os que você mais abre.

## 1.53
- **Limpeza profunda** (página Limpeza): apaga todo o lixo, de qualquer idade. Antes, **Ver o que sai** mostra cada parte com o tamanho, e você desmarca o que quiser manter.
  - Sai: cache de todos os programas e navegadores, cache de apps como Discord, VS Code e Spotify, miniaturas, cache dos Flatpaks, caches de programação (npm, Cargo, Yarn), restos da Steam, relatórios de travamento, logs antigos, lixeiras, pacotes do APT, kernels antigos e runtimes Flatpak sem uso.
  - Fica: shaders dos jogos, fontes, senhas, histórico, cookies, backups e os seus arquivos.
  - Programa aberto é pulado: o cache dele fica para a próxima vez.

## 1.52
- Corrigido: o pacote do site saía **sem 7 arquivos do app**, então instalar ou atualizar por ele parava no meio e a janela não abria mais. Quem ficou com a instalação incompleta resolve instalando de novo pelo comando do site.

## 1.51
- **Menu reorganizado** em grupos pelo que você quer fazer:
  - **Desempenho:** Processador e energia, Placa de vídeo, Memória, Disco, Rede, Navegador, Jogos e Inicialização.
  - **Hardware:** Saúde dos componentes, Ventoinhas e RGB e **Uso agora** (o antigo "Monitor", para não confundir com a tela nem com o monitor de jogo).
  - **Programas e espaço:** Processos, Desinstalar programas, Limpeza e Espaço em disco.
  - **Sistema:** Atualizações, Firewall e conexões e Relatório do PC.
  - **Control Center:** **Configurações**, que substitui a antiga Manutenção e agora tem só o que é do próprio app: atualizar o app, aparência, ícone na bandeja, serviços do app, conferência automática, histórico e desinstalar.
- O que estava na Manutenção foi para a página do assunto: **o que mais atrasa o boot** em Inicialização, a **limpeza automática toda semana** em Limpeza, o **chaveiro** em Navegador e o **apt update mais rápido** em Atualizações.
- **Vídeo pela placa, animações e compositor** saíram de Processador e foram para Placa de vídeo.
- Nomes que se repetiam: "Serviços do sistema" (em Inicialização) e "Serviços do app em segundo plano" (em Configurações); "Atualização do Control Center" (em Configurações) e "Atualizações" do sistema.

## 1.50
- **Modo do processador depois de reiniciar:** o power-profiles-daemon do sistema gravava o perfil dele por cima do modo escolhido logo depois do boot, e o Automático (e os outros modos) parava de valer. Agora o app espera ele terminar e aplica o modo em seguida, sem atrasar o boot.

## 1.49
- Saiu a opção **"Desligar o KSM"**. O KSM só junta memória de máquinas virtuais; sem elas ele fica parado e desligar não mudava nada. Em quem tinha ligado, o app desfaz sozinho.

## 1.48
- Monitor de jogo: menu **"Atualiza"** no topo para escolher a velocidade: **tempo real** (5 vezes por segundo), 0,5 s, 1 s, 2 s ou 5 s. A escolha fica salva, os gráficos continuam mostrando os últimos 2 minutos em qualquer velocidade, e o topo mostra quanto o próprio monitor usa do processador (uns 3 % de um núcleo no tempo real)

## 1.47
- O app agora se chama **Control Center**
- **Cor de destaque escolhível** (Manutenção > Aparência): azul, verde-água, verde, âmbar, cobre, rosa, lavanda, grafite ou qualquer outra. Muda na hora a janela, as curvas e os gráficos, o monitor de jogo, o ícone da bandeja e o próprio ícone do app
- **Ícone novo:** três controles deslizantes sobre o grafite, com a cor de destaque, legível do tamanho grande até o painel

## 1.46
- **Visual novo, mais sóbrio:** fundo grafite, cartões um tom acima com bordas finas, uma cor de destaque só (azul) e nenhum gradiente. Verde, âmbar e vermelho aparecem só para o estado das peças. Vale para o app, o monitor de jogo, a bandeja, o ícone e o site
- **Ícone novo:** grafite, com o medidor fino em azul e o monograma FH
- As barras de uso ficam em azul e só passam para âmbar acima de 75 %; etiquetas informativas não aparecem mais em vermelho

## 1.45
- **Monitor de jogo**: tela cheia no segundo monitor, sempre escura, com o uso e a temperatura do processador e da placa de vídeo, a memória, a rede, o disco e cada ventoinha ao vivo, mais os gráficos dos últimos 2 minutos. A **curva de cada ventoinha** se edita ali mesmo e vale assim que você solta o ponto; os perfis prontos ficam a um clique
- Abre pela página Jogos, pelo menu da bandeja ou pelo menu de aplicativos ("Monitor de jogo"). Opção para ele **abrir sozinho** quando um jogo começa. Esc fecha, F11 alterna tela cheia e janela, e "Outro monitor" troca de tela

## 1.44
- Apps pré-carregados na RAM: se um app escolhido for desinstalado depois, o login pula ele em vez de tentar carregar uma pasta que não existe mais

## 1.43
- **Serviços em segundo plano** (Manutenção): o que o app deixa rodando, quanto cada um gasta de RAM e de processador, um botão **Desligar** em cada um e **Desligar todos os serviços de fundo**. Os ajustes continuam valendo; só o trabalho de fundo para
- **Pausar durante os jogos** (ligado por padrão): com um jogo aberto, o histórico de temperaturas, o ícone da bandeja e o guardião param sozinhos e voltam quando o jogo fecha. As ventoinhas continuam, porque são elas que esfriam o PC
- O ícone da bandeja lê a cada 5 segundos (era 3) e mostra um sinal de pausa durante o jogo

## 1.42
- O app nunca configura o Timeshift sozinho: o ponto de restauração antes das atualizações só aparece se você já configurou o Timeshift (escolhendo o disco dele). Antes, só abrir a página Atualizações já criava a configuração

## 1.41
- **Ícone na bandeja**, perto do relógio: a temperatura do processador no próprio ícone e, no menu, a da placa de vídeo e o consumo dela. Troca com um clique o modo do processador, o perfil das ventoinhas, o RGB e o brilho do monitor
- **Modo jogo** (no menu da bandeja ou pelo atalho **Ctrl+Alt+J**): processador no máximo, ventoinhas em Desempenho e placa de vídeo sem limite de energia. Desligando, tudo volta exatamente como estava
- Página **Placa de vídeo**: limite de energia (a placa fica mais fria e silenciosa perdendo pouco FPS) e **overclock leve** com teste de estabilidade, que volta ao padrão sozinho se der erro. Fica só até reiniciar, até você mandar manter
- Página **Processos**: o que está pesando agora, somado por programa e explicado, com botões para baixar a prioridade ou fechar. **Regras durante os jogos**: com um jogo aberto, os programas escolhidos (Discord, navegador, OBS) ficam com prioridade baixa e voltam ao normal quando o jogo fecha
- Página **Atualizações**: sistema, Flatpaks, driver da NVIDIA e firmware (fwupd) numa tela, com o histórico do que mudou e um **ponto de restauração do Timeshift** antes das atualizações grandes
- Página **Firewall e conexões**: o firewall num botão, quais programas aceitam conexões de fora e quanto cada programa usa de rede agora
- Página **Relatório do PC**: um PDF (ou página) com as peças, a saúde, os discos, as temperaturas e os benchmarks, com os números de série escondidos para postar em fórum ou anúncio
- Corrigido: comandos que pediam a senha podiam demorar até 50 segundos a mais para terminar

## 1.40
- Corrigido: o **guardião** parava com erro desde a 1.37 (a cópia dele não levava os módulos novos). Agora ele leva todos os arquivos do app, e a janela abre mesmo se faltar algum
- Corrigido: com o driver da NVIDIA, o **Initramfs enxuto** deixava o arquivo do boot maior (o firmware de todas as placas NVIDIA ia junto). Agora o app mede antes e depois e, se não ficar menor, volta ao completo sozinho e deixa de oferecer o ajuste neste PC

## 1.39
- Janela de novidades nova: cada versão num cartão (a mais nova aberta, as outras recolhidas), com rolagem, **X para fechar** e a opção **“Não mostrar mais as novidades sozinhas”**
- Ela abre sozinha uma vez quando o app muda de versão (pelo botão Atualizar, pelo git ou pelo instalar.sh) e antes de atualizar, no lugar do texto gigante de antes
- Na página Sistema, “Ver novidades” abre a mesma janela a qualquer hora

## 1.38
- Código revisado e limpo: funções e variáveis sem uso removidas, o pedido de senha num lugar só e linhas longas organizadas
- Corrigido: o histórico de temperaturas pedia a senha de administrador sem precisar (em PCs onde o sudo pede senha); mudar o estilo do MangoHud já instalado também não pede mais
- O site explica os cinco perfis de RAM na pergunta “Qual perfil escolher?”

## 1.37
- Ferramentas novas na Saúde dos componentes:
  - **Histórico de temperaturas** do processador e da placa de vídeo (1 a 48 horas), com notificação quando esquenta demais (jogando, por exemplo)
  - **Benchmark rápido:** processador, memória e placa de vídeo, comparando com as vezes anteriores (antes e depois de uma otimização)
  - **Brilho e contraste do monitor** pelo PC (DDC/CI), com os modos Dia, Noite e Jogo. Na NVIDIA, um botão libera o DDC/CI no driver
  - **Testes de microfone, webcam e controle de jogo** (botões, gatilhos, analógicos e drift com a zona morta sugerida)
  - **Autonomia da bateria** no notebook: consumo e quanto ela dura com o uso de agora
- Jogos: **MangoHud** (FPS e frametime na tela), em “Só o FPS” ou “Completo”, e a opção da Steam já com ele

## 1.36
- Perfis de RAM novos: **2 GB** (zram 150%, escrita em blocos pequenos, earlyoom bem cedo, logs de 50 MB) e **32 GB ou mais** (zram 12%, swappiness 60, blocos de escrita maiores, cache de 4 GB). O app detecta sozinho e dá para trocar na página Início
- Saúde dos componentes, cartões novos:
  - **Monitores:** nome, resolução, Hz atual e o máximo que o monitor aceita (avisa se ele está abaixo do máximo), tamanho, saída e ano, inclusive nos ligados na NVIDIA. Teste de tela para pixel morto, preso e vazamento de luz
  - **Som:** cada saída e o que está ligado nela (caixas de som na saída de linha, fones, HDMI, fone USB, Bluetooth), volume, mudo, qual está em uso e os microfones. Teste de esquerda e direita
  - **Teclado, mouse e controles:** cada aparelho, com fio, sem fio ou Bluetooth, e a bateria dos sem fio que informam. Teste de teclado (antighosting: quantas teclas ele pega ao mesmo tempo) e teste de clique (acusa clique duplo sem querer, o defeito do botão gasto)
- "Outros componentes" fica com rede, Bluetooth, câmeras e USB

## 1.35
- Navegador: o Harpy aparece em "Seus navegadores", com a RAM que está usando, o perfil e o cache
- "Perfil dos navegadores na RAM" agora leva também o Harpy e o Brave (o app cria a definição deles para o profile-sync-daemon) e você escolhe, em caixinhas com o tamanho de cada um, quais navegadores vão para a RAM. A linha mostra quais estão na RAM agora
- Com 8 GB ou mais, se os perfis escolhidos não couberem na pasta de memória do usuário (10% da RAM por padrão), ela passa para 20% (8 GB) ou 25% (16 GB); só ocupa o que os perfis usarem. Os perfis que já estão na RAM passam a ser medidos certo
- "Harpy sempre na RAM" virou "Programa do Harpy na RAM", logo abaixo do perfil, com a diferença explicada: um guarda os arquivos do programa (abre na hora), o outro o histórico e as abas; os dois podem ficar ligados
- "Feche o navegador antes" vale também para o Harpy

## 1.34
Revisão geral das funções e dos textos:
- Tempo de boot correto: o app contava até a última tarefa de manutenção terminar (o e2scrub e o fstrim, que a "Manutenção fora do boot" empurra para depois de propósito) e dizia "10 min, lento" num boot de 24 segundos. Agora conta até a área de trabalho ficar pronta, e a Manutenção mostra à parte o que rodou depois, em segundo plano
- "Lixo encontrado" mostra só o que a limpeza apaga de verdade (cache sem uso há 30+ dias, pacotes baixados e lixeira); antes somava o cache inteiro
- Disco: o TRIM semanal fica só no interruptor dele ("Otimizar o disco" não diz mais que liga o TRIM, para os dois não se contradizerem)
- Memória: cada função com um papel só. O MGLRU virou "Proteger o que você está usando" (quem fecha o app pesado quando a RAM acaba é o earlyoom); o preload explica que é automático e aponta para "Apps pré-carregados na RAM", onde você escolhe; o ajuste de memória virtual explica o que faz em vez de só "swappiness 80"
- Processador: o Equilibrado deixou de dizer "o padrão bom para o dia a dia", que era o papel do Automático
- Rede: o ajuste BBR tem o mesmo nome em todo lugar; a placa cabeada mostra a velocidade fixa quando a negociação automática está desligada (antes a lista dizia "Automático" mesmo assim) e avisa que, em gigabit, o certo é o automático
- Limpeza: com o ~/.cache na RAM, avisa que a limpeza do cache quase não encontra nada
- Atalho de login "Otimizador Mint: apps na RAM" renomeado para Control Center FH; "Google Chrome e Firefox passam" com o plural certo

## 1.33
- Processador: um lugar só para escolher o modo. O antigo "Processador em modo desempenho" virou o modo **Automático (recomendado)**, junto com os outros, e a explicação muda conforme o PC: no notebook, rápido na tomada e econômico na bateria; no PC de mesa, acelera na hora e descansa parado
- PC de mesa: "Desempenho máximo" agora é de verdade o clock sempre alto (antes ficava igual ao Automático); no notebook continua dinâmico, valendo também na bateria
- Corrigido: o modo do processador não ficava valendo em PCs com o power-profiles-daemon (o padrão do Mint), que voltava a preferência para "equilibrado" depois do boot, e o app mostrava como ativo. Agora o serviço roda depois dele, o perfil de energia do sistema acompanha o modo escolhido e o app só mostra "valendo" quando o processador está mesmo no modo
- O título da página mostra núcleos e threads separados (8 núcleos, 16 threads, em vez de "16 núcleos")

## 1.32
- RGB: novo interruptor "Apagar as luzes ao desligar e suspender". A placa-mãe continua alimentando a controladora RGB com o PC desligado, então as luzes das ventoinhas ficavam acesas. Agora elas apagam ao desligar, reiniciar ou suspender e acendem com a sua escolha logo no boot (antes do login) e ao voltar da suspensão
- Quem faz isso é um serviço do sistema com uma cópia própria do OpenRGB (extraída, 97 MB), conferida pelo sha256; remover o OpenRGB, desfazer tudo ou desinstalar tira o serviço junto

## 1.31
- Corrigido: a parte do RGB sumia da página Ventoinhas e RGB depois de escolher um efeito sem velocidade (como Cor fixa) e abrir o app de novo. A escolha salva fica como estava
- Se algum outro erro acontecer ao montar os controles do RGB, a página mostra uma mensagem em vez de a seção sumir

## 1.30
- Precisão conferida contra as ferramentas de referência (relatório SMART lido direto do SSD pelo protocolo NVMe, sensors, nvidia-smi, dmidecode e free): modelo, série, firmware, desgaste, reserva, temperaturas e limites, ciclos, desligamentos inesperados, erros, processador, placa de vídeo, ventoinhas, sensores e pentes de memória batem
- SSD e HD: o app pede ao disco um relatório novo antes de mostrar (o UDisks guardava o último por até uns 10 minutos, então horas ligado e total gravado vinham um pouco atrasados). HD parado não é acordado para isso
- Placa NVIDIA: a temperatura em que ela começa a frear agora vem da margem que o próprio driver informa (na RTX 50, 2 °C acima da máxima de operação); antes o app mostrava a máxima de operação
- Placa-mãe: o sensor que mede o processador (AMD SB-TSI ou Intel PECI) aparece com nome em vez de "sensor 3"

## 1.29
- Saúde dos componentes identifica o hardware de qualquer PC e notebook, em qualquer distro: sem o UDisks2 os discos vêm direto do /sys (modelo, série, tamanho, tipo, temperatura, conexão e partições); sem lspci os nomes saem da tabela pci.ids; sem journalctl, udevadm, lsblk ou nvidia-smi o app avisa o que não deu para ler em vez de mostrar "0 erros"
- Discos novos: eMMC (o SSD soldado de notebooks baratos e Chromebooks, com o desgaste que o próprio chip informa), cartão SD, pendrive ou SSD USB e disco de máquina virtual. eMMC interno não aparece mais como externo
- Notebooks: temperatura do processador em Intel de notebook (x86_pkg_temp), ThinkPad, Dell, ASUS, ARM e pela zona do ACPI; ventoinhas de notebook; nome comercial dos Lenovo (ThinkPad, IdeaPad…); qualquer bateria (BAT0, BAT1, CMB0…), em Wh ou em Ah
- Placas de vídeo: corrigido um erro que escondia todas as placas de vídeo em PCs com placa AMD dedicada; NVIDIA com o driver livre (nouveau); clock da AMD pela tabela do driver; ventoinha das placas AMD e nouveau
- Memória: temperatura dos pentes (DDR4 com jc42, DDR5 com spd5118) e aviso quando o sistema não informa os pentes
- Novo cartão "Outros componentes": placas de rede com cabo e Wi-Fi (e se o cabo conectou mais devagar do que a placa aceita), Bluetooth, monitores e a tela do notebook (marca, modelo, resolução e polegadas), placas de som, câmeras, touchpad e o que está nas portas USB
- Erros de disco SATA no registro também pelo nome da porta (ata1.00) e "Unrecovered read error"
- Testado com réplicas de um ThinkPad T14 com Intel, um notebook barato com eMMC e um PC de mesa com HD, SSD, pendrive, AMD RX 6600 e NVIDIA com nouveau (pasta testes/ do repositório)

## 1.28
- Visual novo, com as cores do ícone: fundo azul-marinho, destaques em ciano e roxo e o gradiente verde-ciano-roxo nos botões principais, barras de progresso e seleção. Verde, amarelo e vermelho ficam só para o estado das coisas (saudável, atenção, crítico)
- "By Felipe Herrmann" no topo do menu lateral, ao lado do ícone, e na janela Sobre
- Site com o mesmo visual e a assinatura no topo e no rodapé

## 1.27
- Ícone novo para o Control Center FH: painel escuro com um medidor nas cores do RGB e o monograma FH, nítido do menu (16 px) ao tamanho grande
- Site renovado para o nome novo: texto principal, cartões de Saúde dos componentes, Ventoinhas, RGB e Jogos em destaque, dúvidas sobre ventoinhas, RGB e a troca de nome, e a foto da janela atualizada

## 1.26
- O Otimizador Mint agora se chama **Control Center FH**: ele já faz bem mais que otimizar (saúde dos componentes, ventoinhas, RGB, jogos)
- O nome novo aparece na janela, no menu de aplicativos, nas notificações, nos textos e no site. Também dá para abrir pelo comando `control-center-fh`
- Nada muda no que já está instalado: as pastas, os serviços e o comando `otimizador-mint` continuam com o nome antigo, para os ajustes ligados seguirem valendo

## 1.25
- RGB: a cor por zona agora manda as cores direto para o servidor do OpenRGB, esperando a entrega (pela linha de comando o modo trocava, mas as cores se perdiam)
- Na Gigabyte RGB Fusion 2 (IT5702), a cor por zona e o "Identificar" não aparecem mais: com as ventoinhas encadeadas num conector D_LED, esse modo só acende a primeira da corrente. Os efeitos da própria placa (cor fixa, respirando, ciclo de cores…) acendem todas e continuam lá

## 1.24
- A parte do RGB foi refeita: prévia da cor, efeitos em botões com ícone, paleta com 14 cores (e qualquer outra), brilho e velocidade, e o que cada efeito permite (a velocidade só aparece nos efeitos animados, a cor só nos que têm cor)
- Muda na hora: não precisa mais clicar em Aplicar
- Cor por zona: uma cor em cada conector e nas luzes da própria placa
- Identificar os conectores: acende cada zona de uma cor por 20 segundos, com a legenda (vermelho = D_LED1, verde = D_LED2…), para saber o que está ligado onde; depois volta ao que estava
- Desligado virou um efeito, junto com os outros

## 1.23
- RGB: as ventoinhas e fitas ligadas nos conectores endereçáveis da placa-mãe (D_LED/ARGB de 5 V) acendem. O OpenRGB começa esses conectores com 0 LED, e eles ficavam apagados; agora o app dá um tamanho a eles ao aplicar a cor (60 LEDs, ou o que você escolher no campo novo da página)
- Testado nas ventoinhas RGB ligadas no D_LED1 e no D_LED2 da Gigabyte B550M DS3H AC

## 1.22
- O OpenRGB agora fica embutido no Control Center FH: o app baixa a versão oficial (1.1, do Codeberg do projeto) para dentro da pasta dele e confere o arquivo pelo sha256. Não instala Flatpak, não aparece no menu e não abre janela
- Enquanto a página Ventoinhas e RGB está aberta, o OpenRGB roda escondido como servidor e cada mudança de cor ou efeito leva uns 0,2 segundo; ele fecha junto com o app
- Acesso só pelo USB por padrão: as regras de permissão são as oficiais menos o SMBus, o acesso direto ao Super I/O (o mesmo chip das ventoinhas) e os chmod de notebooks ASUS. Os detectores de SMBus também ficam desligados na configuração do OpenRGB
- RGB de memória e de placa de vídeo (SMBus) é uma opção separada, com aviso
- Testado no RGB Fusion 2 da Gigabyte B550M DS3H AC

## 1.21
- Nova página "Ventoinhas e RGB" (Ferramentas): perfis prontos (Silencioso, Equilibrado, Desempenho, Máximo) ou, para cada ventoinha, velocidade fixa ou uma curva temperatura → velocidade que você monta arrastando os pontos, com a temperatura de agora marcada no gráfico
- A curva pode seguir o processador, a placa de vídeo, a placa-mãe ou a mais quente; funciona com as ventoinhas da placa-mãe, das placas NVIDIA (sem precisar do Coolbits) e das AMD
- Travas de segurança: nunca abaixo do mínimo da ventoinha, 100 % na temperatura de emergência em qualquer modo, volta para o automático se a temperatura não puder ser lida ou se o serviço parar
- Placas Gigabyte cujo chip das ventoinhas o kernel não reconhece (IT8686E/IT8688E/IT8689E): botão para instalar o driver it87 (frankcrawford) pelo DKMS. Ele entra em teste, valendo só até reiniciar (se travar, reiniciar resolve), e só passa a carregar em todo boot quando você confirma que está tudo bem. Testado na Gigabyte B550M DS3H AC (chip IT8689E)
- RGB pelo OpenRGB: instala pelo Flathub com as permissões do USB e do SMBus, lista o que tem RGB e muda efeito, cor e brilho ou desliga as luzes; a escolha volta sozinha em cada login

## 1.20
- A página "Saúde dos discos" virou "Saúde dos componentes": além dos discos, um cartão para o processador, cada placa de vídeo, a memória RAM, a placa-mãe e a bateria (em notebook), com situação geral e os números principais atualizando a cada 2 segundos
- Processador: temperatura com o limite em que ele freia, uso, clock, núcleos e cache, turbo, controle de frequência, erros de hardware (Machine Check) e avisos de calor dos últimos 30 dias
- Teste de carga do processador (1 minuto, todos os núcleos a 100 %): temperatura máxima, clock com carga e se ele freou por calor ou energia
- Placa de vídeo (NVIDIA, AMD e Intel, dedicada e integrada): temperatura, uso e memória de vídeo, clock, energia e ventoinha. Na NVIDIA também o tempo que freou por calor ou por falta de energia da fonte, a conexão PCIe, o tempo de uso total e os erros do driver (Xid)
- Memória RAM: cada pente (slot, canal, tamanho, tipo, velocidade, fabricante e modelo), aviso de canal único ou pentes no mesmo canal, memória abaixo da velocidade (XMP/DOCP/EXPO), quanto a placa aceita, erros de memória e programas fechados por falta de RAM
- Teste completo da memória: instala o memtest86+ no menu de boot e explica como rodar
- Placa-mãe: modelo, idade do BIOS, sensores de temperatura, ventoinhas e tensões (quando a placa informa) e erros no barramento PCIe
- Bateria: saúde (capacidade de agora contra a de nova), carga, ciclos e limite de carga
- O aviso do login agora também avisa de erros de hardware do processador, da placa de vídeo e da memória e de bateria gasta

## 1.19
- Nova página "Saúde dos discos" (Ferramentas), para HD, SSD SATA e NVMe, com um cartão por disco: situação geral (saudável, atenção ou crítico) com nota de 0 a 100, vida útil, temperatura com os limites do próprio disco, quanto já gravou e leu, e tempo ligado
- Tudo o que o disco informa, explicado em português: desgaste, blocos de reserva, avisos críticos do SSD, erros de dados, setores trocados, instáveis e ilegíveis do HD, erros de cabo SATA, desligamentos inesperados, tempo acima da temperatura, conexão PCIe ou SATA (avisa quando a placa-mãe limita o SSD), partições (cheias, com erros no ext4 ou travadas só para leitura) e erros do disco no registro do sistema nos últimos 30 dias
- Quanto o SSD ainda deve durar, no seu ritmo de gravação (fica mais preciso com o histórico que o app guarda a cada 12 h)
- Autoteste do próprio disco, rápido (uns 2 minutos) ou completo, com barra de progresso e botão para cancelar
- Teste de velocidade: leitura e gravação de arquivos grandes e de pedacinhos de 4 KB, direto no disco (sem a RAM), com a referência de cada tipo de disco
- Aviso no login: se um disco mostrar um problema novo, aparece uma notificação (cada problema é avisado uma vez só)
- Dicas para os discos durarem mais, de acordo com os discos do PC

## 1.18
- A senha de administrador não é mais pedida a cada ajuste: depois de digitada, vale por 30 minutos para todos os ajustes e para a desinstalação de programas. Em PCs com sudo sem senha, ela nunca é pedida
- Senha digitada errada: a janelinha pede de novo (até 3 vezes) em vez de cancelar tudo
- A regra que guarda a senha por 30 minutos (/etc/sudoers.d/otimizador-mint) sai junto quando o app é desinstalado

## 1.17
- Nova página Jogos: mostra o processador, cada placa de vídeo (qual roda os jogos, qual desenha a tela e os monitores ligados em cada uma) e avisa do que atrapalha, como monitor ligado na placa-mãe, driver nouveau, tela desenhada pelo processador, jogos num HD e pouca RAM
- GameMode sob medida: enquanto o jogo está aberto, processador no máximo, placa NVIDIA em desempenho máximo (PowerMizer) ou AMD no clock máximo, compositor desligado e tela sem apagar; tudo volta quando o jogo fecha. Não mexe na prioridade quando o ananicy está ligado
- Cache de shaders maior (NVIDIA e Mesa), do tamanho que o espaço livre permite: menos travadas por shader recompilado
- ntsync carregado no boot para os jogos do Windows (Proton/Wine), em kernels que têm o recurso
- Notebook com duas placas em que a integrada desenha a tela: Steam, Lutris e Heroic (também em Flatpak) abrem os jogos na dedicada
- O earlyoom evita fechar a Steam e jogos do Windows quando a memória aperta (vale ao aplicar o anti-travamento de novo)

## 1.16
- Nova página "Desinstalar programas": marque um ou vários e remova de uma vez o programa, as dependências que ninguém mais usa, configurações, cache, atalhos, serviços, repositório e registros. Vale para pacotes, Flatpak, Snap, apps da web e programas instalados à mão
- Uma dependência só sai se nenhum pacote que fica usa ela e nenhum programa de fora do apt (/opt, ~/.local) cita a biblioteca
- Tudo aparece para revisão antes; o que é só parecido vem desmarcado, e partes do sistema não podem ser removidas
- Depois de remover, o app lê o sistema de novo e confere se saiu tudo

## 1.15
- Nova opção "Harpy sempre na RAM" (página Navegador, só aparece com o Harpy instalado e mais de 6 GB de RAM): trava o programa inteiro na memória, então o sistema não pode tirar e ele abre sem ler o disco. Não pede senha
- O status é medido no kernel, página por página: mostra quanto está travado e se o Harpy aberto está usando
- A atualização automática do Harpy continua funcionando, e a versão nova é travada sozinha
- Corrigido: ao desligar um ajuste, ele continuava no registro de ajustes ligados

## 1.14
- Guardião: confere no boot e a cada 20 minutos e reaplica sozinho, sem pedir senha, o que parou de valer (por exemplo depois de uma atualização do sistema ou de uma versão nova do app). É instalado na primeira vez que você aplica algo com senha e pode ser desligado em Manutenção
- No login, o que é do seu usuário (sem animações, vídeo pela GPU, Firefox, compositor) é reaplicado sozinho; a notificação só aparece se algo não puder ser reaplicado
- Adapta-se ao hardware: computador de mesa, notebook, máquina virtual, HD, SSD, NVMe e eMMC, e placa de vídeo Intel, AMD ou NVIDIA
- Máquina virtual: esconde TLP, modos do processador, preload, Wi-Fi e vídeo pela GPU, e deixa o disco sem fila extra
- Vídeo pela GPU instala o driver certo para Intel ou AMD, não é oferecido com o driver proprietário da NVIDIA e só fala de AV1 quando a placa não decodifica
- lazytime recomendado também em SSD (menos gravações, SSD dura mais)

## 1.13
- Nova opção "Sem animações e efeitos" (Processador e energia → Vídeo e aparência): tira as animações do GTK, as sombras e transparências das janelas e o esmaecer das notificações, sem mudar tema, ícones nem compositor. Não pede senha e o desligar volta tudo como estava
- Conflito corrigido: o HWP boost acelerava o processador mesmo no modo Economia. Agora escolher Economia desliga o boost, e o boost não liga com o Economia
- Conflito corrigido: no perfil 4 GB com zswap, o swappiness 180 (feito para o zram) mandava memória demais para o disco. Com zswap fica 100
- Conflito corrigido: se o systemd-oomd estiver ligado, o earlyoom desliga ele (os dois brigavam para fechar programas). Desligar o earlyoom religa o systemd-oomd
- "Desligar efeitos visuais" passa a se chamar "Desligar o compositor", que é o que ele faz

## 1.12
- zswap: memória comprimida na frente do swap do disco, agora a recomendada a partir de 8 GB (zram continua para 4 GB ou sem swap no disco). Ligar um desliga o outro: os dois juntos desperdiçam CPU e prendem páginas frias na RAM
- Quem já usa zram não é trocado sozinho: dá para mudar na página Memória
- Preload só é recomendado em HD (num SSD quase não ajuda)
- Aviso no Início quando o disco passa de 85% cheio (o ext4 fragmenta e fica lento)

## 1.11
- Wi-Fi sem economia de energia agora é forçado: um guarda leve confere a cada 15 s e desliga de novo se o driver, a suspensão, a bateria ou o pm-utils religarem
- Ao voltar da suspensão a economia é desligada na hora, e cada rede Wi-Fi salva (e as novas) guarda o "desligado" no próprio perfil
- Quem já tinha o ajuste ligado vê "Corrigir" no Início para passar a usar o guarda

## 1.10
- Modo do processador: instalações antigas mostravam o modo errado (ex.: "Equilibrado" no lugar de "Desempenho máximo") e diziam que estava valendo mesmo com ajustes antigos competindo. Agora aparece o modo certo, com "Corrigir"
- Monitor: as barras de memória ficam alinhadas em todas as linhas
- Navegador: o perfil na RAM e o ajuste do Firefox mostram o status (ativo ou inativo) como os outros ajustes
- Disco: mostra o nome do agendador em uso (ex.: BFQ) em vez do texto técnico do kernel
- Os logs antigos são apagados sozinhos (ficam os 40 mais recentes)
- Textos acertados: velocidade do Wi-Fi com vírgula, "sem setores ruins", tempo do menu de boot e resumo sem "0 MB liberados"

## 1.9
- Nova aba Boot (em Inicialização): boot sem serviços inúteis, manutenção do sistema 10 min depois de ligar e initramfs enxuto
- Vídeo pela GPU no Chrome, Chromium, Brave e Celluloid, com dica para vídeos em AV1 no YouTube
- Ajustes finos do kernel: aceleração depois de ler o disco (HWP boost), preempção completa, proteção contra travamento do MGLRU, memória sem travadinhas e KSM desligado

## 1.8
- Botão "Reiniciar agora" no Início: aplica de uma vez tudo o que não está valendo (e as mudanças da barra) e reinicia o PC, com 10 s para cancelar
- O "Corrigir" do modo do processador e da desfragmentação automática agora funciona

## 1.7
- Atualização pelo próprio app: procura versão nova ao abrir, mostra as novidades e se atualiza com um clique
- O download é conferido (SHA-256) antes de instalar; se o site estiver fora do ar, usa o GitHub
- No terminal: otimizador-mint --atualizar

## 1.6
- Perfil para 16 GB ou mais de RAM: zram 25%, swappiness 80 e gravação em disco sem travadas em cópias grandes
- Agendador certo para HD, SSD SATA e NVMe, e TRIM semanal em SSD
- NVMe sem economia de energia (APST)
- Saúde e vida útil de cada disco: desgaste do SSD, dados gravados, horas e temperatura

## 1.5
- Todas as opções conferidas para funcionar juntas, sem uma desfazer a outra
- "Desempenho máximo" deixa o processador descansar parado em Intel e AMD modernos
- O DNS só é trocado se o teste mostrar um mais rápido que o atual
- /tmp na RAM limitado a 25% e teto de RAM visível na página Memória

## 1.4
- Tudo continua valendo depois de reiniciar, até você desligar
- Interface nova com menu lateral e barra "Aplicar" (uma senha para várias mudanças)
- Aviso depois do login se algum ajuste parar de valer

## 1.3
- Status real de cada ajuste ("ativo desde...") e confirmação depois de aplicar
- Página de processador e RAM, e central de rede com teste de DNS e velocidade

## 1.2
- Desfragmentação para HD e TRIM para SSD, com modo automático

## 1.1
- Botão para desinstalar
