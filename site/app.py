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
NOME_ZIP = "otimizador-mint.zip"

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
    "painel_jogo.py": "Monitor de jogo em tela cheia",
    "tema.py": "Cores e aparência",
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
RECURSOS = [
    ("heart", "Saúde dos componentes",
     "Processador, placa de vídeo, memória, placa-mãe, bateria e discos: temperatura ao vivo, erros de hardware, "
     "cada pente de RAM e o canal, teste de carga do processador, teste completo da memória, SMART explicado, "
     "autoteste e velocidade do disco e aviso no login quando surge um problema."),
    ("pulse", "Ferramentas e testes",
     "Histórico de temperaturas com aviso de calor, benchmark com comparação de antes e depois, brilho do monitor "
     "pelo PC e testes de teclado (antighosting), clique, tela, caixas de som, microfone, webcam e controle de jogo."),
    ("bolt", "Controle na bandeja",
     "A temperatura no ícone perto do relógio, o modo jogo no Ctrl+Alt+J e trocas rápidas de processador, "
     "ventoinhas, RGB e brilho. Mais: limite de energia e overclock leve da placa de vídeo, processos com regras "
     "durante os jogos, firewall, atualizações com ponto de restauração e o relatório do PC em PDF."),
    ("fan", "Ventoinhas",
     "Perfis prontos ou a curva de cada ventoinha, arrastando os pontos, para a placa-mãe e as placas de vídeo "
     "NVIDIA e AMD, com travas de segurança. Instala o driver das ventoinhas das placas Gigabyte em modo de teste."),
    ("palette", "RGB",
     "O OpenRGB embutido no app: efeito, cor, brilho e velocidade na hora, para placa-mãe, ventoinhas, fitas de "
     "LED e periféricos. Só pelo USB por padrão e reaplicado em cada login."),
    ("game", "Jogos",
     "Detecta a placa de vídeo e ajusta para ela: GameMode, cache de shaders maior, ntsync para o Proton, MangoHud "
     "(FPS e frametime na tela) e, em notebook com duas placas, os jogos na dedicada."),
    ("broom", "Limpeza segura",
     "APT, Flatpak, logs, temporários, lixeira e kernels antigos. Do cache, só sai o que não é usado há 30 dias ou "
     "mais."),
    ("bolt", "Desempenho",
     "zram ou zswap (memória comprimida), ajuste de memória virtual, earlyoom contra travamentos, preload e o "
     "agendador de disco certo para HD ou SSD."),
    ("globe", "Navegador",
     "Perfil do Chrome/Firefox na RAM, menos gravações no disco e atalhos para economizar memória."),
    ("pulse", "Monitor ao vivo",
     "CPU, temperatura, RAM, zram, saúde do disco (SMART) e os programas que mais usam memória."),
    ("rocket", "Inicialização",
     "Liga e desliga os programas que abrem com o sistema. Não pede senha."),
    ("gear", "Serviços",
     "Desliga Bluetooth, impressora e modem se você não usa, e mostra quanto cada um atrasa o boot."),
    ("disk", "Desfragmentação e TRIM",
     "Detecta se o disco é HD ou SSD. No HD mede e desfragmenta (ext4, XFS, Btrfs); no SSD roda o TRIM. "
     "Os dois podem ser automáticos."),
    ("chip", "CPU e RAM",
     "Modo do processador (desempenho, equilibrado, economia) na hora ou fixo. /tmp, cache e apps "
     "pré-carregados direto na RAM."),
    ("wifi", "Central de rede",
     "Mede latência, perda e MTU, acha o DNS mais rápido daqui, testa a velocidade e ajusta pacotes TCP "
     "e o duplex da placa cabeada."),
    ("rocket", "Boot e kernel",
     "Boot sem serviços inúteis, manutenção do sistema depois de ligar, initramfs enxuto e ajustes finos "
     "do kernel 7: proteção contra travamento, HWP boost e preempção completa."),
    ("disk", "SSD e NVMe",
     "Agendador certo para HD, SSD SATA e NVMe, TRIM semanal, NVMe sem economia de energia (APST) e a "
     "saúde do disco: vida útil restante, quanto já gravou, horas ligado e temperatura."),
    ("disk", "Espaço em disco",
     "Maiores pastas, arquivos grandes, cache de cada programa e kernels instalados."),
    ("shield", "Sistema",
     "Limpeza semanal, histórico e desinstalação. Cada ajuste mostra se está ativo agora e desde quando, "
     "e você aplica várias mudanças de uma vez, com uma senha só."),
]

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
        perfis=PERFIS,
        perguntas=PERGUNTAS,
        arquivos=[(n, d) for n, d in PERMITIDOS.items() if (ARQUIVOS / n).is_file()],
        ano=datetime.now().year,
    )


@app.route(f"/baixar/{NOME_ZIP}")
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
    """Script que o comando de uma linha executa: baixa o .zip, extrai e roda o instalar.sh."""
    base = url_base()
    script = f"""#!/usr/bin/env bash
# Instalador do Control Center - {base}
set -e
if [ "$(id -u)" -eq 0 ]; then echo "Rode sem sudo (como seu usuário)."; exit 1; fi
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
echo "Baixando o Control Center..."
wget -q -O "$TMP/{NOME_ZIP}" "{base}/baixar/{NOME_ZIP}"
python3 -m zipfile -e "$TMP/{NOME_ZIP}" "$TMP/"
chmod +x "$TMP/{PASTA_NO_ZIP}/"*.sh "$TMP/{PASTA_NO_ZIP}/"*.py
bash "$TMP/{PASTA_NO_ZIP}/instalar.sh"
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
