"""Site de apresentação e download do Otimizador Mint.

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
from markupsafe import Markup

AQUI = Path(__file__).resolve().parent
# Pasta com os arquivos do app que o site distribui (no repositório: ../otimizador-mint)
ARQUIVOS = Path(os.environ.get("ARQUIVOS_APP", AQUI.parent / "otimizador-mint")).resolve()
PASTA_NO_ZIP = "otimizador-mint"
NOME_ZIP = "otimizador-mint.zip"

# Só esses arquivos podem ser baixados (nada de caminhos arbitrários)
PERMITIDOS = {
    "otimizador-mint.sh": "Versão de terminal",
    "otimizador-mint-gui.py": "Janela gráfica (GTK)",
    "instalar.sh": "Instalador (coloca no menu)",
    "otimizador-mint.svg": "Ícone",
    "LEIAME.md": "Manual",
}
EXECUTAVEIS = {"otimizador-mint.sh", "otimizador-mint-gui.py", "instalar.sh"}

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
REPO = "https://github.com/FelipeHerrmann/otimizador-mint"

# (aba, o que faz) - texto curto, do jeito que eu explicaria pra alguém no fórum
RECURSOS = [
    ("Otimizar",
     "limpeza do APT, Flatpak, logs e temporários; zram, swappiness, earlyoom, preload, TLP no notebook. "
     "Do cache só sai o que não é usado há mais de 30 dias."),
    ("Monitor", "CPU, temperatura, RAM, zram, SMART do disco e quem está comendo memória."),
    ("Navegador", Markup("perfil do Chrome/Firefox na RAM (<code>profile-sync-daemon</code>) e menos escrita no disco.")),
    ("Inicialização", "liga e desliga o que abre junto com a sessão."),
    ("Serviços", "desliga Bluetooth, CUPS, ModemManager e afins, mostrando quanto cada um atrasa o boot."),
    ("Espaço", "maiores pastas, arquivos grandes, cache por programa e kernels instalados."),
    ("Disco", Markup("HD: mede e desfragmenta (<code>e4defrag</code>, <code>xfs_fsr</code>, <code>btrfs</code>). "
                     "SSD: <code>fstrim</code>. Os dois podem ficar automáticos.")),
    ("Sistema", "limpeza semanal via systemd timer, histórico com os logs e o desinstalar."),
]

PERFIS = [
    ("zram", "100% da RAM", "50% da RAM"),
    ("vm.swappiness", "180", "100"),
    ("vm.vfs_cache_pressure", "100", "50"),
    ("preload", "não", "sim"),
    ("compositor do xfwm4", "desligado", "ligado"),
    ("earlyoom age com RAM livre em", "8%", "5%"),
    ("journal", "100 MB", "200 MB"),
]

PERGUNTAS = [
    ("Funciona fora do Mint XFCE?",
     "Testei no Mint 22.x XFCE. No Cinnamon, no MATE ou no Ubuntu 24.04 a limpeza e quase todos os ajustes "
     "funcionam; só o que é do XFCE (compositor) não."),
    ("Dá pra voltar atrás?",
     Markup("Dá. “Desfazer otimizações” remove os arquivos que ele criou e restaura os originais, que ficam em "
            "<code>/var/backups/otimizador-mint</code>. O que foi apagado na limpeza não volta, claro.")),
    ("Mexe nos meus arquivos?",
     "Não. Só cache velho, logs, temporários e pacotes órfãos. Senha, histórico e cookie do navegador ficam "
     "como estão, e se o navegador estiver aberto ele é pulado. A lixeira só se você marcar."),
    ("Precisa desfragmentar ext4?",
     Markup("Quase nunca, mas num HD quase cheio ajuda. A aba Disco roda o <code>e4defrag -c</code> e mostra "
            "a pontuação antes. SSD não se desfragmenta: lá o que importa é o TRIM.")),
    ("Por que pede senha?",
     "APT, sysctl e systemd precisam de root. Ele usa sudo com o askpass do zenity, só quando precisa. "
     "Rode como usuário normal, sem sudo."),
    ("Quero só ver o que ele faria.",
     Markup("<code>otimizador-mint-gui --simular</code> (ou <code>otimizador-mint --simular</code> no terminal). "
            "Mostra tudo e não aplica nada.")),
    ("Como tiro?",
     Markup("Aba Sistema → Desinstalar, ou <code>otimizador-mint --desinstalar</code>. "
            "Dá pra escolher manter os ajustes.")),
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
        repo=REPO,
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
# Instalador do Otimizador Mint - {base}
set -e
if [ "$(id -u)" -eq 0 ]; then echo "Rode sem sudo (como seu usuário)."; exit 1; fi
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
echo "Baixando o Otimizador Mint..."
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


@app.errorhandler(404)
def nao_encontrado(_):
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("DEBUG") == "1")
