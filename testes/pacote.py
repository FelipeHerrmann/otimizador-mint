#!/usr/bin/env python3
"""Confere se o .zip que o site distribui está completo e instala de verdade.

Uso:  python3 testes/pacote.py        (precisa do Flask: pip install -r requirements.txt)

1. Todo módulo .py do app e todo arquivo que o instalar.sh copia têm de estar no zip.
2. O instalar.sh do zip roda até o fim numa pasta pessoal temporária (não mexe no app instalado neste PC).
3. Os arquivos instalados são iguais aos do repositório.
"""
import hashlib
import io
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
APP = RAIZ / "otimizador-mint"
sys.path.insert(0, str(RAIZ / "site"))
os.environ.pop("ARQUIVOS_APP", None)      # sempre os arquivos deste repositório
import app as site  # noqa: E402


def copiados_pelo_instalador():
    """Nomes que o instalar.sh passa ao comando install (de "install -m MODO" até o destino)."""
    nomes = set()
    for linha in (APP / "instalar.sh").read_text().splitlines():
        achou = re.search(r"\binstall -m \d+ (.+) \S+$", linha)
        if achou:
            nomes.update(achou.group(1).split())
    return nomes


def main():
    cliente = site.app.test_client()
    dados = cliente.get("/baixar").data
    info = cliente.get("/versao").get_json()
    assert hashlib.sha256(dados).hexdigest() == info["sha256"], "o SHA-256 de /versao não é o do zip"

    pacote = zipfile.ZipFile(io.BytesIO(dados))
    no_zip = {Path(n).name for n in pacote.namelist()}
    copiados = copiados_pelo_instalador()
    assert "otimizador-mint.sh" in copiados, "não entendi a lista de arquivos do instalar.sh"
    modulos = {p.name for p in APP.glob("*.py")}

    faltam = sorted((modulos | copiados | {"instalar.sh"}) - no_zip)
    assert not faltam, "faltam no zip (PERMITIDOS, em site/app.py): " + ", ".join(faltam)
    faltam = sorted(modulos - copiados)
    assert not faltam, "o instalar.sh não copia: " + ", ".join(faltam)
    print(f"ok  zip da versão {info['versao']} com {len(no_zip)} arquivos")

    with tempfile.TemporaryDirectory() as tmp:
        casa = Path(tmp, "casa")
        casa.mkdir()
        pacote.extractall(tmp)
        ambiente = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
        ambiente["HOME"] = str(casa)
        r = subprocess.run(["bash", str(Path(tmp, site.PASTA_NO_ZIP, "instalar.sh"))], env=ambiente,
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, "o instalar.sh falhou:\n" + r.stdout + r.stderr
        destino = casa / ".local/share/otimizador-mint/app"
        for nome in sorted(copiados):
            assert (destino / nome).read_bytes() == (APP / nome).read_bytes(), f"instalado diferente: {nome}"
    print("ok  instalação completa a partir do zip")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as erro:
        sys.exit(f"ERRO  {erro}")
