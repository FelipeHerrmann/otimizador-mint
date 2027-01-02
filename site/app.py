"""Site de apresentação e download do Control Center.

Rodar localmente:   python site/app.py              (abre em http://localhost:5000)
Produção:           gunicorn --chdir site app:app
"""
import hashlib
import io
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path

from flask import Flask, Response, abort, render_template, request, send_file

AQUI = Path(__file__).resolve().parent
# Pasta com os arquivos do app que o site distribui (no repositório: ../otimizador-mint)
ARQUIVOS = Path(os.environ.get("ARQUIVOS_APP", AQUI.parent / "otimizador-mint")).resolve()
PASTA_NO_ZIP = "otimizador-mint"
NOME_ZIP = "control-center.zip"
NOME_ZIP_ANTIGO = "otimizador-mint.zip"      # links de antes da troca de nome: continuam valendo
GITHUB = "https://github.com/FelipeHerrmann/otimizador-mint"
ZIP_GITHUB = f"{GITHUB}/archive/refs/heads/main.zip"      # reserva, se o site não responder

# Só esses arquivos podem ser baixados (nada de caminhos arbitrários)
PERMITIDOS = {
    "otimizador-mint.sh": "Versão de terminal",
    "otimizador-mint-gui.py": "Janela gráfica (GTK)",
    "harpy-ram.py": "Mantém o Harpy na RAM",
    "desinstalador.py": "Desinstalação completa de programas",
    "saude_discos.py": "Saúde dos discos (SMART, autoteste e velocidade)",
    "saude_componentes.py": "Saúde dos componentes (processador, placa de vídeo, RAM, placa-mãe, bateria)",
    "ventoinhas.py": "Controle das ventoinhas (curvas e serviço)",
    "rgb.py": "RGB pelo OpenRGB embutido",
    "ferramentas.py": "Ferramentas e testes (histórico, benchmark, brilho)",
    "ferramentas_gui.py": "Janelas das ferramentas e dos testes",
    "controle.py": "Placa de vídeo, processos, atualizações, firewall e relatório",
    "controle_gui.py": "Páginas do controle",
    "bandeja.py": "Ícone na bandeja e modo jogo",
    "painel_jogo.py": "XRay: a tela do modo de jogo",
    "sessao.py": "XRay: gravação e análise das sessões",
    "xray_relatorio.py": "XRay: relatório da sessão",
    "xray_extras.py": "XRay: som, ping, alertas e clipes",
    "navegador_mini.py": "XRay: navegador numa telinha",
    "modo_jogo_gui.py": "Personalizar o modo jogo",
    "inicio_gui.py": "Atalhos rápidos do Início",
    "headset.py": "Som no headset sem fio quando ele liga",
    "fps_nativo.py": "XRay: FPS e frametime medidos de fora do jogo",
    "teclado_mouse.py": "Desenho do teclado e do mouse ao vivo",
    "extras_gui.py": "Telas de velocidade, duplicados e ajustes em arquivo",
    "internet.py": "Teste de velocidade com histórico",
    "duplicados.py": "Arquivos duplicados",
    "ajustes_arquivo.py": "Exportar e importar os ajustes",
    "tema.py": "Cores e aparência",
    "limpeza_profunda.py": "Limpeza profunda (todo o lixo, de qualquer idade)",
    "openrgb-usb.rules": "Permissões do OpenRGB só pelo USB (derivadas das regras oficiais, GPL-2.0)",
    "instalar.sh": "Instalador (coloca no menu)",
    "otimizador-mint.svg": "Ícone",
    "LEIAME.md": "Manual",
    "NOVIDADES.md": "O que mudou em cada versão",
}
EXECUTAVEIS = {n for n in PERMITIDOS if n.endswith((".py", ".sh"))}

app = Flask(__name__)


# ------------------------------------------------------------------ pacote
class Pacote:
    """Monta o .zip em memória e só refaz quando algum arquivo muda."""

    def __init__(self):
        self._assinatura = None
        self.dados = b""
        self.sha256 = ""
        self.versao = "?"
        self.atualizado = None

    def _arquivos(self):
        return [ARQUIVOS / n for n in PERMITIDOS if (ARQUIVOS / n).is_file()]

    def atualizar(self):
        arquivos = self._arquivos()
        assinatura = tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in arquivos)
        if assinatura == self._assinatura:
            return self

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
            for p in arquivos:
                info = zipfile.ZipInfo(f"{PASTA_NO_ZIP}/{p.name}",
                                       datetime.fromtimestamp(p.stat().st_mtime).timetuple()[:6])
                info.compress_type = zipfile.ZIP_DEFLATED
                modo = 0o755 if p.name in EXECUTAVEIS else 0o644
                info.external_attr = (0o100000 | modo) << 16   # mantém permissão de execução
                z.writestr(info, p.read_bytes())

        self.dados = buffer.getvalue()
        self.sha256 = hashlib.sha256(self.dados).hexdigest()
        self.atualizado = datetime.fromtimestamp(max(p.stat().st_mtime for p in arquivos)) if arquivos else None
        script = ARQUIVOS / "otimizador-mint.sh"
        if script.is_file():
            achou = re.search(r'^VERSAO="([^"]+)"', script.read_text(errors="ignore"), re.M)
            self.versao = achou.group(1) if achou else "?"
        self._assinatura = assinatura
        return self

    @property
    def tamanho(self):
        kb = len(self.dados) / 1024
        return f"{kb:.0f} KB" if kb < 1024 else f"{kb / 1024:.1f} MB"


pacote = Pacote()


def url_base():
    """Endereço público do site (respeita proxy/HTTPS em produção)."""
    base = os.environ.get("SITE_URL")
    if base:
        return base.rstrip("/")
    proto = request.headers.get("X-Forwarded-Proto", request.scheme)
    return f"{proto}://{request.host}"


# ------------------------------------------------------------------ conteúdo
# Os mesmos grupos do menu do app: (grupo, frase, [(título, texto)])
RECURSOS = [
    ("Desempenho", "Mais leve no dia a dia, mais estável no jogo.", [
        ("Memória", "zram ou zswap (memória comprimida), ajuste de memória virtual, earlyoom contra travamentos e "
                    "apps pré-carregados na RAM."),
        ("Processador", "Desempenho, equilibrado, economia ou automático, na hora ou fixo depois de reiniciar."),
        ("Placa de vídeo", "Limite de energia e overclock leve com teste de estabilidade, que volta ao padrão se der "
                           "erro."),
        ("Jogos", "GameMode, cache de shaders maior, ntsync para o Proton, MangoHud e, em notebook com duas placas, "
                  "os jogos na dedicada."),
        ("Disco", "Agendador certo para HD, SSD e NVMe, TRIM no SSD e desfragmentação no HD, na hora ou automáticos."),
        ("Rede", "Mede latência, perda e MTU, acha o DNS mais rápido daqui e testa a velocidade."),
        ("Navegador", "Perfil do Chrome ou Firefox na RAM e menos gravações no disco."),
        ("Inicialização", "Boot sem serviços inúteis, initramfs enxuto e o que mais atrasa o seu PC ao ligar."),
    ]),
    ("Hardware", "O estado de cada peça, lido direto dos sensores.", [
        ("Saúde dos componentes", "Processador, placa de vídeo, cada pente de RAM, placa-mãe, bateria e discos, com "
                                  "erros de hardware, SMART explicado e aviso no login quando surge um problema."),
        ("Ventoinhas e RGB", "Curva de cada ventoinha com travas de segurança, e o OpenRGB embutido para cor, efeito e "
                             "brilho."),
        ("XRay", "A tela do modo de jogo no segundo monitor: FPS, temperaturas, ventoinhas, o navegador numa telinha e o "
                 "resumo da jogatina com o que dá para melhorar."),
        ("Ferramentas e testes", "Benchmark, histórico de temperaturas e testes de teclado, tela, som, microfone, "
                                 "webcam e controle."),
    ]),
    ("Programas e espaço", "Só sai o que é lixo de verdade.", [
        ("Limpeza segura", "APT, Flatpak, logs, temporários e kernels antigos. Do cache, só o que está sem uso há 30 "
                           "dias ou mais."),
        ("Desinstalar programas", "Remove o programa e o que ele deixou, sem mexer no que os outros usam."),
        ("Processos", "O que está pesando agora, somado por programa, com regras durante os jogos."),
        ("Espaço em disco", "Maiores pastas, arquivos grandes, cache de cada programa e kernels instalados."),
    ]),
    ("Sistema", "Atualizar e proteger sem abrir cinco janelas.", [
        ("Atualizações", "Sistema, Flatpaks, driver e firmware numa tela, com ponto de restauração do Timeshift."),
        ("Firewall e conexões", "O firewall num botão e quais programas aceitam conexões de fora."),
        ("Relatório do PC", "Um PDF com peças, saúde e benchmarks, com os números de série escondidos."),
        ("Ícone na bandeja", "A temperatura perto do relógio, trocas rápidas e o modo jogo no Ctrl+Alt+J."),
    ]),
]

# Páginas do app mostradas em "Por dentro": (arquivo em static/telas, nome, legenda)
TELAS = [
    ("memoria", "Memória", "Cada ajuste explica o que faz e mostra desde quando está valendo."),
    ("limpeza", "Limpeza", "Você marca o que sai. O que apaga de vez vem avisado e desmarcado."),
    ("jogos", "Jogos", "O app detecta a placa de vídeo e só oferece o que serve para ela."),
    ("inicializacao", "Inicialização", "O que mais atrasa o boot, medido no seu PC."),
]

# As cores de destaque do app (OPCOES, em tema.py)
CORES = [("#5b8def", "Azul"), ("#3fb5a5", "Verde-água"), ("#4caf6e", "Verde"), ("#d6a23a", "Âmbar"),
         ("#e0704a", "Cobre"), ("#e05d6f", "Rosa"), ("#9b7be8", "Lavanda"), ("#b0b4bd", "Grafite")]

PERFIS = [
    ("Memória comprimida (zram)", "150%", "100%", "50%", "25%", "12%"),
    ("vm.swappiness", "180", "180", "100", "80", "60"),
    ("Escrita no disco acumulada", "32–128 MB", "5–10% da RAM", "5–10% da RAM", "128–512 MB", "256 MB–1 GB"),
    ("Efeitos do XFCE", "desligados", "desligados", "mantidos", "mantidos", "mantidos"),
    ("earlyoom age com RAM livre em", "10%", "8%", "5%", "3%", "2%"),
    ("Cache na RAM", "não", "não", "1,5 GB", "2 GB", "4 GB"),
]

PERGUNTAS = [
    ("Funciona em qual sistema?",
     "Foi feito e testado no Linux Mint 22.x XFCE. Em outras edições do Mint (Cinnamon, MATE) ou no Ubuntu 24.04, "
     "a limpeza e a maior parte dos ajustes funcionam, mas as opções visuais do XFCE não. A identificação de "
     "hardware (Saúde dos componentes) lê direto o kernel e funciona em qualquer distro, em PC de mesa e notebook."),
    ("Dá para desfazer?",
     "Sim. O botão “Desfazer otimizações” remove os ajustes e restaura os arquivos originais, "
     "que ficam guardados em /var/backups/otimizador-mint."),
    ("Ele apaga meus arquivos?",
     "Não. Ele só mexe em cache, logs, temporários e pacotes sem uso. Senhas, histórico e cookies do navegador "
     "não são tocados, e o navegador aberto é pulado. A lixeira só é esvaziada se você marcar essa opção."),
    ("Como desinstalar?",
     "Na página Configurações, no fim, clique em “Desinstalar”. Você escolhe se as otimizações são desfeitas "
     "ou continuam aplicadas. Pelo terminal: otimizador-mint --desinstalar."),
    ("Preciso desfragmentar o Linux?",
     "Num HD, às vezes: o ext4 evita a fragmentação, mas ela cresce com o disco cheio. A aba Disco mede e diz "
     "se vale a pena. Num SSD, nunca: ele usa o TRIM, que o app também mostra e deixa automático."),
    ("Os ajustes continuam depois de reiniciar?",
     "Sim. Tudo fica gravado no sistema (sysctl, systemd, TLP, NetworkManager) e vale até você desligar. "
     "O DNS escolhido vale até em redes Wi-Fi novas, e 1 minuto depois do login o app confere tudo e avisa "
     "se algum ajuste parou de valer."),
    ("Como sei se um ajuste está funcionando?",
     "Cada interruptor mostra se está ativo agora, desde quando e o valor real lido do sistema. Depois de "
     "aplicar, o app confere de novo e avisa se algo não ficou valendo."),
    ("Posso testar sem mudar nada?",
     "Pode. Rode otimizador-mint-gui --simular: a janela mostra tudo o que faria, sem aplicar nada."),
    ("Por que pede senha?",
     "Limpar o APT, ajustar o kernel e controlar as ventoinhas exigem administrador. A senha é pedida uma vez "
     "pela janela do próprio sistema, vale por 30 minutos e nunca é salva. Rode o programa como seu usuário, sem "
     "sudo."),
    ("Mexer nas ventoinhas é seguro?",
     "As travas não deixam a ventoinha abaixo do mínimo dela e põem tudo a 100 % se o processador chegar a 90 °C ou a "
     "placa de vídeo ficar perto do limite, em qualquer modo. Se a temperatura não puder ser lida ou o serviço parar, "
     "as ventoinhas voltam para o automático do BIOS e do driver."),
    ("O RGB funciona na minha placa?",
     "O app usa o OpenRGB, que conversa com placas-mãe Gigabyte, ASUS, MSI e ASRock, coolers, fitas de LED, teclados "
     "e mouses de várias marcas. Ventoinhas ligadas num hub do gabinete que não vai para a placa-mãe não têm como ser "
     "controladas por nenhum programa."),
    ("Por que o nome mudou?",
     "O app começou como Otimizador Mint e cresceu: hoje cuida da saúde do PC, das ventoinhas, do RGB e dos jogos. "
     "Quem já tinha instalado não precisa fazer nada: tudo continua valendo."),
    ("Qual perfil escolher?",
     "O app detecta a sua RAM e já marca o perfil recomendado: 2 e 4 GB para máquinas fracas, 8 GB para uso "
     "normal e 16 ou 32 GB para quem tem RAM de sobra."),
]


# ------------------------------------------------------------------ rotas
@app.route("/")
def inicio():
    pacote.atualizar()
    base = url_base()
    return render_template(
        "index.html",
        pacote=pacote,
        comando=f"wget -qO- {base}/instalar | bash",
        recursos=RECURSOS,
        telas=TELAS,
        cores=CORES,
        novidades=ler_novidades(3),
        github=GITHUB,
        zip_github=ZIP_GITHUB,
        perfis=PERFIS,
        perguntas=PERGUNTAS,
        arquivos=[(n, d) for n, d in PERMITIDOS.items() if (ARQUIVOS / n).is_file()],
        ano=datetime.now().year,
    )


@app.route(f"/baixar/{NOME_ZIP}")
@app.route(f"/baixar/{NOME_ZIP_ANTIGO}")
@app.route("/baixar")
def baixar_zip():
    pacote.atualizar()
    resp = send_file(io.BytesIO(pacote.dados), mimetype="application/zip",
                     as_attachment=True, download_name=NOME_ZIP)
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/baixar/<nome>")
def baixar_arquivo(nome):
    if nome not in PERMITIDOS or not (ARQUIVOS / nome).is_file():
        abort(404)
    return send_file(ARQUIVOS / nome, as_attachment=True, download_name=nome)


@app.route("/instalar")
def script_instalacao():
    """Script que o comando de uma linha executa: baixa o .zip, confere, extrai e roda o instalar.sh.

    Se o site falhar no meio (ele dorme quando ninguém usa), baixa do GitHub."""
    pacote.atualizar()
    base = url_base()
    script = f"""#!/usr/bin/env bash
# Instalador do Control Center - {base}
set -e
if [ "$(id -u)" -eq 0 ]; then echo "Rode sem sudo (como seu usuário)."; exit 1; fi
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
baixar() {{ wget -q --tries=3 --timeout=60 -O "$TMP/app.zip" "$1"; }}
echo "Baixando o Control Center {pacote.versao}..."
if ! baixar "{base}/baixar/{NOME_ZIP}" || ! echo "{pacote.sha256}  $TMP/app.zip" | sha256sum -c --status; then
    echo "O site não entregou o arquivo certo; baixando do GitHub..."
    baixar "{ZIP_GITHUB}" || {{ echo "Não consegui baixar. Confira a internet e tente de novo."; exit 1; }}
fi
python3 -m zipfile -e "$TMP/app.zip" "$TMP/x"
INSTALADOR=$(find "$TMP/x" -path "*{PASTA_NO_ZIP}/instalar.sh" | head -n 1)
[ -n "$INSTALADOR" ] || {{ echo "O pacote veio incompleto. Nada foi instalado."; exit 1; }}
bash "$INSTALADOR"
"""
    return Response(script, mimetype="text/x-shellscript")


@app.route("/saude")
def saude():
    pacote.atualizar()
    return {"ok": True, "versao": pacote.versao, "sha256": pacote.sha256}


def ler_novidades(limite=12):
    """[{versao, itens, detalhes}] a partir do NOVIDADES.md (a mais nova primeiro).

    detalhes: [(texto, [subitens])], para a janela de novidades do app. itens: só texto, com os subitens juntos
    no fim, para as versões antigas do app que não conhecem "detalhes"."""
    arq = ARQUIVOS / "NOVIDADES.md"
    if not arq.is_file():
        return []
    novidades = []
    for linha in arq.read_text(errors="ignore").splitlines():
        if linha.startswith("## "):
            novidades.append({"versao": linha[3:].split()[0], "detalhes": []})
        elif not novidades:
            continue
        elif linha.startswith("- "):
            novidades[-1]["detalhes"].append((linha[2:].strip(), []))
        elif linha.startswith("  - ") and novidades[-1]["detalhes"]:
            novidades[-1]["detalhes"][-1][1].append(linha.strip()[2:].strip())
    for n in novidades:
        n["itens"] = [(t.rstrip(":") + ": " + "; ".join(s.replace("**", "") for s in sub)) if sub else t
                      for t, sub in n["detalhes"]]
        n["itens"] = [i.replace("**", "") for i in n["itens"]]
    return novidades[:limite]


@app.route("/versao")
def versao():
    """Usado pelo próprio app para procurar atualizações."""
    pacote.atualizar()
    base = url_base()
    resp = {"versao": pacote.versao, "sha256": pacote.sha256, "tamanho": len(pacote.dados),
            "zip": f"{base}/baixar/{NOME_ZIP}", "novidades": ler_novidades()}
    return resp, 200, {"Cache-Control": "no-cache"}


@app.errorhandler(404)
def nao_encontrado(_):
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("DEBUG") == "1")
