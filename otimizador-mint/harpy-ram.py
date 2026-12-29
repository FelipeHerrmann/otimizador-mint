#!/usr/bin/env python3
"""Mantém o navegador Harpy travado na RAM (mlock) e prova que ele está lá.

  harpy-ram.py segurar          trava os arquivos do programa e fica de olho em atualizações (serviço do usuário)
  harpy-ram.py conferir [--json] mede no kernel: quanto está na RAM, quanto está travado e se o Harpy aberto usa isso

Trava os arquivos originais, sem copiar: o Harpy continua na pasta dele e a atualização automática segue funcionando.
"""
import ctypes
import json
import mmap
import os
import signal
import socket
import subprocess
import sys

PASTA = os.path.realpath(os.environ.get("HARPY_PASTA") or os.path.expanduser("~/.local/opt/navegador-leve"))
PROGRAMA = os.path.join(PASTA, "app")
EXECUTAVEL = os.path.join(PROGRAMA, "navegador-leve")
PERFIL = os.path.expanduser("~/.config/navegador-leve")
SERVICO = "otimizador-harpy-ram.service"
INTERVALO = 15          # segundos entre as conferências de versão nova
PAGINA = mmap.PAGESIZE

libc = ctypes.CDLL(None, use_errno=True)
libc.mmap.restype = ctypes.c_void_p
libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
libc.mlock.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p]


def erro_do_sistema(oque):
    n = ctypes.get_errno()
    return OSError(n, f"{oque}: {os.strerror(n)}")


def arquivos():
    """[(caminho, stat)] dos arquivos de verdade do programa (atalhos e vazios ficam de fora)."""
    res = []
    for raiz, _d, nomes in os.walk(PROGRAMA):
        for nome in sorted(nomes):
            p = os.path.join(raiz, nome)
            try:
                if not os.path.islink(p) and os.path.isfile(p):
                    st = os.stat(p)
                    if st.st_size:
                        res.append((p, st))
            except OSError:
                pass            # sumiu no meio de uma atualização
    return res


def assinatura():
    """Muda quando o Harpy é atualizado, trocado ou removido."""
    if not os.path.isfile(EXECUTAVEL):
        return ()
    return tuple((p, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) for p, st in arquivos())


def mapear(caminho):
    fd = os.open(caminho, os.O_RDONLY | os.O_CLOEXEC)
    try:
        tam = os.fstat(fd).st_size
        if not tam:
            return None
        end = libc.mmap(None, tam, mmap.PROT_READ, mmap.MAP_SHARED, fd, 0)
        if end is None or end == ctypes.c_void_p(-1).value:
            raise erro_do_sistema(f"mmap {caminho}")
        return end, tam
    finally:
        os.close(fd)


def soltar(mapas):
    for end, tam in mapas:
        libc.munmap(end, tam)
    mapas.clear()


def travar(mapas):
    for p, _st in arquivos():
        m = mapear(p)
        if m is None:
            continue
        mapas.append(m)
        if libc.mlock(*m):          # lê do disco o que faltar e proíbe o kernel de tirar da RAM
            raise erro_do_sistema(f"mlock {p}")


def avisar_systemd(texto):
    destino = os.environ.get("NOTIFY_SOCKET")
    if destino:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect("\0" + destino[1:] if destino[0] == "@" else destino)
            s.sendall(texto.encode())


def segurar():
    parar = {signal.SIGTERM, signal.SIGINT}
    signal.pthread_sigmask(signal.SIG_BLOCK, parar)
    mapas, atual, pronto = [], None, False
    while True:
        nova = assinatura()
        if nova != atual:
            soltar(mapas)           # antes de travar a versão nova: nunca segura as duas
            try:
                travar(mapas)
            except FileNotFoundError:
                nova = None         # atualização no meio: tenta de novo na próxima volta
            except OSError as e:
                print(f"Não consegui travar o Harpy na RAM: {e}", file=sys.stderr, flush=True)
                return 1
            atual = nova
            total = sum(t for _e, t in mapas) / 2**20
            texto = (f"{len(mapas)} arquivos travados na RAM ({total:.0f} MB)" if mapas
                     else "Harpy não encontrado: esperando")
            print(texto, flush=True)
            avisar_systemd(f"STATUS={texto}\n" + ("" if pronto else "READY=1\n"))
            pronto = True
        if signal.sigtimedwait(parar, INTERVALO):
            return 0


def na_ram(caminho):
    """(páginas na RAM, páginas do arquivo), perguntado ao kernel (mincore)."""
    m = mapear(caminho)
    if m is None:
        return 0, 0
    try:
        n = (m[1] + PAGINA - 1) // PAGINA
        vetor = ctypes.create_string_buffer(n)
        if libc.mincore(m[0], m[1], vetor):
            raise erro_do_sistema(f"mincore {caminho}")
        return sum(b & 1 for b in vetor.raw), n
    finally:
        libc.munmap(*m)


def travado_por(pid):
    """{(dispositivo, inode): bytes travados} no processo que segura os arquivos.

    Usa a marca "lo" (VM_LOCKED) de cada mapa mais o Rss. O campo Locked não serve: ele é dividido
    entre os processos que usam o mesmo arquivo, então encolhe quando o Harpy está aberto.
    """
    res, chave, rss = {}, None, 0
    try:
        with open(f"/proc/{pid}/smaps") as f:
            for linha in f:
                campos = linha.split()
                if not campos[0].endswith(":"):
                    maior, menor = campos[3].split(":")
                    chave = (os.makedev(int(maior, 16), int(menor, 16)), int(campos[4]))
                elif campos[0] == "Rss:":
                    rss = int(campos[1]) * 1024
                elif campos[0] == "VmFlags:" and chave[1] and "lo" in campos:
                    res[chave] = res.get(chave, 0) + rss
    except OSError:
        pass
    return res


def pid_do_servico():
    r = subprocess.run(["systemctl", "--user", "show", "-p", "MainPID", "--value", SERVICO],
                       capture_output=True, text=True)
    return int(r.stdout.strip() or 0)


def harpy_aberto(st_exe):
    """(processos abertos, quantos usam exatamente o executável que está travado)."""
    abertos = iguais = 0
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            alvo = os.readlink(f"/proc/{pid}/exe")
            if os.path.basename(alvo.removesuffix(" (deleted)")) != "navegador-leve":
                continue
            st = os.stat(f"/proc/{pid}/exe")
        except OSError:
            continue
        abertos += 1
        iguais += (st.st_dev, st.st_ino) == (st_exe.st_dev, st_exe.st_ino)
    return abertos, iguais


def medir():
    d = {"instalado": os.path.isfile(EXECUTAVEL), "ok": False}
    if not d["instalado"]:
        return d
    pid = pid_do_servico()
    travados = travado_por(pid) if pid else {}
    paginas = total = travado = 0
    faltando = []
    for p, st in arquivos():
        r, n = na_ram(p)
        paginas, total = paginas + r, total + n
        t = min(travados.get((st.st_dev, st.st_ino), 0), n * PAGINA)
        travado += t
        if r < n or t < n * PAGINA:
            faltando.append(os.path.relpath(p, PROGRAMA))
    abertos, iguais = harpy_aberto(os.stat(EXECUTAVEL))
    cache = os.path.realpath(os.path.join(PERFIL, "Partitions/web/Cache"))
    d.update(servico=bool(pid), tamanho=total * PAGINA, na_ram=paginas * PAGINA, travado=travado, faltando=faltando,
             abertos=abertos, usando=iguais, cache_na_ram=cache.startswith("/dev/shm/"),
             ok=bool(total) and not faltando)
    return d


def conferir():
    d = medir()
    if "--json" in sys.argv:
        print(json.dumps(d))
    elif not d["instalado"]:
        print(f"Harpy não encontrado em {PASTA}")
    else:
        mb = lambda b: f"{b / 2**20:.1f} MB"  # noqa: E731
        print(f"  na RAM:   {mb(d['na_ram'])} de {mb(d['tamanho'])} ({100 * d['na_ram'] / d['tamanho']:.1f}%)")
        print(f"  travado:  {mb(d['travado'])} de {mb(d['tamanho'])} ({100 * d['travado'] / d['tamanho']:.1f}%)")
        if d["abertos"]:
            print(f"  aberto:   {d['usando']} de {d['abertos']} processos do Harpy usam exatamente estes arquivos")
        else:
            print("  aberto:   não (vai abrir direto da RAM)" if d["ok"] else "  aberto:   não")
        print(f"  cache das páginas: {'na RAM (/dev/shm)' if d['cache_na_ram'] else 'no disco (quem decide é o Harpy)'}")
        if d["faltando"]:
            print(f"  faltando: {len(d['faltando'])} arquivo(s), ex.: {', '.join(d['faltando'][:3])}")
    return 0 if d["ok"] else 1


if __name__ == "__main__":
    acao = sys.argv[1] if len(sys.argv) > 1 else ""
    if acao not in ("segurar", "conferir"):
        sys.exit(__doc__)
    sys.exit(segurar() if acao == "segurar" else conferir())
