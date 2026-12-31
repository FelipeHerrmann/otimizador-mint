#!/usr/bin/env python3
"""Control Center: as sessões de jogo que o XRay grava, e o resumo com melhorias de cada uma.

Enquanto o XRay está aberto e há um jogo rodando, cada leitura (no máximo uma por segundo) vira uma linha em
~/.local/share/otimizador-mint/sessoes/. Fica só neste PC. O FPS vem do registro do MangoHud, quando ele está ligado.

    python3 sessao.py              lista as sessões
    python3 sessao.py ARQUIVO      mostra a análise de uma (JSON)
"""
import glob
import json
import os
import re
import sys
import time

import controle

CASA = os.path.expanduser("~")
PASTA = os.path.join(CASA, ".local", "share", "otimizador-mint", "sessoes")
MANGOHUD_LOGS = os.path.join(CASA, "MangoHud")                                  # os que a pessoa grava com o atalho
FPS_LOGS = os.path.join(CASA, ".local", "share", "otimizador-mint", "fps")     # os automáticos: somem depois de lidos
HORAS = os.path.join(PASTA, "horas.json")          # tempo jogado, que fica mesmo quando a sessão antiga sai
ANTES = os.path.join(PASTA, "antes.json")          # {jogo: sessão marcada como "antes"}
INDICE = os.path.join(PASTA, "indice.json")        # os números principais de cada sessão, para a evolução
MANGOHUD_CONF = os.path.join(CASA, ".config", "MangoHud", "MangoHud.conf")
MINIMO = 60                      # sessões com menos que isto (s) não são guardadas
GUARDAR = 60                     # quantas sessões ficam
COLUNAS = ["t", "cpu", "cpu_pico", "cpu_t", "cpu_clk", "gpu", "gpu_t", "gpu_w", "gpu_w_lim", "gpu_clk", "vram", "ram",
           "swap", "rx", "tx", "lido", "gravado", "fps", "pior", "ping", "perda"]
NOMES_PROG = {"navegador-leve": "Harpy", "chrome": "Google Chrome", "firefox": "Firefox", "firefox-bin": "Firefox",
              "Isolated Web Co": "Firefox", "Web Content": "Firefox", "brave": "Brave", "Discord": "Discord",
              "steamwebhelper": "Steam (janela)", "steam": "Steam", "spotify": "Spotify", "obs": "OBS Studio",
              "python3": "Programas em Python", "Xorg": "Tela do sistema (Xorg)",
              "code": "VS Code", "claude": "Claude", "claude-desktop": "Claude"}
DO_JOGO = {"GameThread"}           # as sessões gravadas até a 1.55 contavam o próprio jogo como programa de fundo
NAVEGADORES = {"Harpy", "Google Chrome", "Firefox", "Brave"}


def _ler(caminho, bruto=False):
    try:
        with open(caminho, "rb") as f:
            d = f.read()
        return d if bruto else d.decode(errors="replace")
    except OSError:
        return b"" if bruto else ""


def inicio_processo(pid):
    """Instante em que o processo começou, em ticks desde o boot (com o pid, identifica o processo de verdade)."""
    try:
        return int(_ler(f"/proc/{pid}/stat").rsplit(")", 1)[1].split()[19])
    except (IndexError, ValueError):
        return 0


def ferramentas_do_jogo(pid):
    """(GameMode ligado?, MangoHud ligado?) olhando o que o processo do jogo carregou."""
    mapas = _ler(f"/proc/{pid}/maps")
    return "libgamemode" in mapas, "MangoHud" in mapas


# ================================================================ programas de fundo
class Programas:
    """Quem mais usou processador e memória além do jogo, medido entre uma chamada e a outra."""

    def __init__(self):
        self.antes, self.t = {}, 0.0
        self.hz = os.sysconf("SC_CLK_TCK")
        self.pagina = os.sysconf("SC_PAGE_SIZE")
        self.nucleos = os.cpu_count() or 1

    def ler(self, pid_jogo=0):
        agora, atual, grupos = time.monotonic(), {}, {}
        dt = agora - self.t
        for p in glob.glob("/proc/[0-9]*/stat"):
            linha = _ler(p)
            if not linha:
                continue
            pid = int(p.split("/")[2])
            nome = linha[linha.index("(") + 1:linha.rindex(")")]
            c = linha[linha.rindex(")") + 2:].split()
            ticks, rss = int(c[11]) + int(c[12]), int(c[21]) * self.pagina
            atual[pid] = ticks
            if not rss or pid in (pid_jogo, os.getpid()) or nome.lower().endswith(".exe") \
                    or nome.startswith(("wine", "pressure-vessel", "pv-", "reaper", "srt-bwrap")):
                continue
            if controle.do_jogo(pid, _exe(pid)):          # pelo processo, não pelo nome: o Wine põe "GameThread" e afins
                continue
            g = grupos.setdefault(NOMES_PROG.get(nome, nome), [0.0, 0])
            if dt < 600 and pid in self.antes:
                g[0] += max(0, ticks - self.antes[pid]) / self.hz / dt / self.nucleos * 100
            # a memória compartilhada entre os processos de um navegador contaria várias vezes
            g[1] += max(0, rss - _compartilhada(pid, self.pagina))
        primeira = not self.antes
        self.antes, self.t = atual, agora
        if primeira:
            for g in grupos.values():
                g[0] = 0.0
        por_cpu = sorted(grupos, key=lambda n: -grupos[n][0])[:5]
        por_mem = sorted(grupos, key=lambda n: -grupos[n][1])[:5]
        return [[n, round(grupos[n][0], 1), grupos[n][1]] for n in dict.fromkeys(por_cpu + por_mem)]


def _exe(pid):
    try:
        return os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return ""


def _compartilhada(pid, pagina):
    try:
        return int(_ler(f"/proc/{pid}/statm").split()[2]) * pagina
    except (IndexError, ValueError):
        return 0


# ================================================================ FPS (registro do MangoHud)
class LeitorFps:
    """Lê aos poucos o CSV que o MangoHud está gravando agora. Cada chamada devolve os quadros novos."""

    def __init__(self):
        self.arq, self.pos, self.col, self.resto = None, 0, None, ""

    def novos(self, desde):
        """[(fps, frametime em ms)] gravados desde a última chamada; desde = quando o jogo começou a ser visto."""
        arqs = [a for p in (FPS_LOGS, MANGOHUD_LOGS) for a in glob.glob(os.path.join(p, "*.csv"))
                if not a.endswith("_summary.csv")]
        try:
            novo = max(arqs, key=os.path.getmtime)
            if os.path.getmtime(novo) < max(desde - 5, time.time() - 30):
                return []
        except (ValueError, OSError):
            return []
        if novo != self.arq:
            self.arq, self.pos, self.col, self.resto = novo, 0, None, ""
            if os.path.getsize(novo) > 300_000:          # o XRay abriu no meio do jogo: só interessa daqui para a frente
                with open(novo, errors="replace") as f:
                    for l in f.read(4000).split("\n"):
                        c = l.split(",")
                        if "fps" in c and "frametime" in c:
                            self.col = (c.index("fps"), c.index("frametime"))
                self.pos = os.path.getsize(novo)
                return []
        try:
            with open(novo, errors="replace") as f:
                f.seek(self.pos)
                texto = self.resto + f.read(4_000_000)
                self.pos = f.tell()
        except OSError:
            return []
        linhas = texto.split("\n")
        self.resto = linhas.pop()
        r = []
        for l in linhas:
            c = l.split(",")
            if "fps" in c and "frametime" in c:
                self.col = (c.index("fps"), c.index("frametime"))
            elif self.col and len(c) > max(self.col):
                try:
                    fps, ft = float(c[self.col[0]]), float(c[self.col[1]])
                except ValueError:
                    continue
                if fps > 0 and ft > 0:
                    r.append((fps, ft))
        return r


# ================================================================ gravação
class Gravador:
    """Recebe as leituras do XRay e grava a sessão enquanto houver jogo aberto."""

    def __init__(self, ao_terminar=None):
        self.ao_terminar = ao_terminar or (lambda arq: None)
        self.arq = self.jogo = None
        self.pid = self.t0 = self.ultimo = self.visto = self.segundos = 0
        self.linhas, self.t_ferr = [], 0
        self.fps_agora, self.gamemode, self.mangohud = None, False, False

    # o XRay chama a cada leitura; d é o dicionário do Leitor
    def leitura(self, d, jogo, pid, modo_jogo=False):
        agora = time.time()
        if jogo:
            self.visto = agora
            if self.arq and jogo != self.jogo:
                self.terminar()
            if not self.arq:
                self._comecar(d, jogo, pid, agora)
        elif self.arq and agora - self.visto > 12:       # sumiu mesmo (não foi só uma troca de processo)
            self.terminar()
            return
        if not self.arq or not jogo or agora - self.ultimo < 0.95:
            return
        g = d.get("gpu") or {}
        quadros = self.leitor_fps.novos(self.t0)
        self.fps_agora = len(quadros) * 1000 / sum(ft for _f, ft in quadros) if quadros else \
            (self.fps_agora if agora - self.fps_t < 4 else None)
        if quadros:
            self.fps_t = agora
            for _f, ft in quadros:
                k = f"{min(ft, 2000):.{2 if ft < 10 else 1}f}"
                self.hist[k] = self.hist.get(k, 0) + 1
        self._linha([round(agora - self.t0, 1), _r(d.get("cpu_uso")), _r(max(d.get("nucleos") or [0])), _r(d.get("cpu_t")),
                     _r(d.get("cpu_clk")), g.get("uso"), g.get("temp"), _r(g.get("watts")), _r(g.get("watts_lim")),
                     g.get("clock"), g.get("vram"), d.get("mem"), d.get("swap"), _r(d.get("rx")), _r(d.get("tx")),
                     _r(d.get("lido")), _r(d.get("gravado")), _r(self.fps_agora) if quadros else None,
                     _r(max(ft for _f, ft in quadros)) if quadros else None, _r(d.get("ping")), _r(d.get("perda"))])
        self.segundos += min(agora - self.ultimo, 10) if self.ultimo else 0
        self.ultimo = agora
        if agora - self.t_ferr > 60:
            self.t_ferr = agora
            self.gamemode, self.mangohud = ferramentas_do_jogo(pid)
            self._linha({"ev": "estado", "t": round(agora - self.t0), "gamemode": self.gamemode,
                         "mangohud": self.mangohud, "modo_jogo": bool(modo_jogo)})
            self._linha({"ev": "programas", "t": round(agora - self.t0), "lista": self.programas.ler(pid)})
            if self.hist:
                self._linha({"ev": "quadros", "h": self.hist})
            self._despejar()
        elif len(self.linhas) >= 10:
            self._despejar()

    def _comecar(self, d, jogo, pid, agora):
        os.makedirs(PASTA, exist_ok=True)
        self.jogo, self.pid = jogo, pid
        self.leitor_fps, self.programas = LeitorFps(), Programas()
        self.hist, self.fps_agora, self.fps_t, self.t_ferr, self.ultimo, self.segundos = {}, None, 0, 0, 0, 0
        self.linhas = []
        self.programas.ler(pid)
        chave = [pid, inicio_processo(pid)]
        # o XRay foi fechado e aberto no meio do mesmo jogo: continua a mesma sessão
        for a in listar_arquivos()[:3]:
            s = carregar(a)
            if s and s["meta"].get("processo") == chave:
                self.arq, self.t0, self.hist = a, s["meta"]["inicio"], s["quadros"]
                self.segundos = duracao(s)
                return
        self.t0 = agora
        g = d.get("gpu") or {}
        nome = re.sub(r"[^\w-]+", "-", jogo).strip("-")[:40] or "jogo"
        self.arq = os.path.join(PASTA, time.strftime("%Y%m%d-%H%M%S", time.localtime(agora)) + f"-{nome}.jsonl")
        self._linha({"meta": {"jogo": jogo, "inicio": agora, "processo": chave, "cpu_lim": d.get("cpu_lim"),
                              "nucleos": len(d.get("nucleos") or []), "gpu": g.get("nome"), "gpu_lim": g.get("lim"),
                              "gpu_w_max": g.get("watts_max"), "vram_total": g.get("vram_total"),
                              "mem_total": d.get("mem_total"), "driver": versao_driver(),
                              "kernel": os.uname().release}, "colunas": COLUNAS})

    def marcar(self):
        """A pessoa apertou "travou aqui". Devolve False se não há sessão."""
        if not self.arq:
            return False
        self._linha({"ev": "marca", "t": round(time.time() - self.t0, 1)})
        self._despejar()
        return True

    def _linha(self, x):
        self.linhas.append(json.dumps(x, ensure_ascii=False))

    def _despejar(self):
        if self.linhas and self.arq:
            with open(self.arq, "a") as f:
                f.write("\n".join(self.linhas) + "\n")
        self.linhas = []

    def terminar(self, avisar=True):
        """Fecha a sessão. As curtas demais são descartadas."""
        if not self.arq:
            return None
        arq, seg = self.arq, self.segundos
        if self.hist:
            self._linha({"ev": "quadros", "h": self.hist})
        if self.ultimo and self.ultimo - self.t_ferr > 5:
            self._linha({"ev": "programas", "t": round(self.ultimo - self.t0), "lista": self.programas.ler(self.pid)})
        self._despejar()
        self.arq = self.jogo = self.fps_agora = None
        if seg < MINIMO:
            if avisar:                    # o jogo fechou; se foi o XRay que fechou, a sessão pode continuar depois
                _remover(arq)
            return None
        contar_horas(arq, seg)
        fixas = set(ler_antes().values())
        for velho in listar_arquivos()[GUARDAR:]:
            if os.path.basename(velho) not in fixas:
                _remover(velho)
        limpar_fps()
        if avisar:
            self.ao_terminar(arq)
        return arq


def versao_driver():
    m = re.search(r"(\d{3}\.\d+(?:\.\d+)?)", _ler("/proc/driver/nvidia/version"))
    return "NVIDIA " + m.group(1) if m else None


def limpar_fps():
    """Os registros automáticos do MangoHud têm uns 25 MB por hora: depois de lidos, saem."""
    for a in glob.glob(os.path.join(FPS_LOGS, "*.csv")):
        try:
            if time.time() - os.path.getmtime(a) > 3600:
                os.remove(a)
        except OSError:
            pass


def _json(caminho):
    try:
        with open(caminho) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _gravar_json(caminho, d):
    try:
        os.makedirs(PASTA, exist_ok=True)
        with open(caminho + ".tmp", "w") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(caminho + ".tmp", caminho)
    except OSError:
        pass


def contar_horas(arq, seg):
    s = carregar(arq)
    if s:
        h = _json(HORAS)
        h[os.path.basename(arq)] = [s["meta"]["jogo"], s["meta"]["inicio"], round(seg)]
        _gravar_json(HORAS, h)


def tempo_jogado():
    """{semana: segundos nos últimos 7 dias, total, jogos: [(jogo, segundos)]}, do que o XRay viu."""
    h = _json(HORAS)
    faltam = [a for a in listar_arquivos() if os.path.basename(a) not in h]
    for a in faltam:
        s = carregar(a)
        if s and duracao(s) >= MINIMO:
            h[os.path.basename(a)] = [s["meta"]["jogo"], s["meta"]["inicio"], round(duracao(s))]
    if faltam:
        _gravar_json(HORAS, h)
    jogos = {}
    for jogo, _i, seg in h.values():
        jogos[jogo] = jogos.get(jogo, 0) + seg
    return {"semana": sum(seg for _j, i, seg in h.values() if time.time() - i < 7 * 86400),
            "total": sum(jogos.values()), "jogos": sorted(jogos.items(), key=lambda x: -x[1])}


def ler_antes():
    return _json(ANTES)


def marcar_antes(arq, marcar=True):
    s = carregar(arq)
    if s:
        d = ler_antes()
        if marcar:
            d[s["meta"]["jogo"]] = os.path.basename(arq)
        else:
            d.pop(s["meta"]["jogo"], None)
        _gravar_json(ANTES, d)


def _r(x, casas=1):
    return round(x, casas) if isinstance(x, (int, float)) else None


def _remover(arq):
    try:
        os.remove(arq)
    except OSError:
        pass


# ================================================================ leitura e análise
def listar_arquivos():
    """Os arquivos das sessões, da mais nova para a mais velha."""
    return sorted(glob.glob(os.path.join(PASTA, "*.jsonl")), reverse=True)


def carregar(arq):
    """{meta, col: {nome: [valores]}, programas, estados, quadros} ou None. Linha cortada (queda de luz) é pulada."""
    s = {"arq": arq, "meta": None, "col": {c: [] for c in COLUNAS}, "programas": [], "estados": [], "quadros": {}, "marcas": [],
         "programas_t": []}
    colunas = COLUNAS
    try:
        with open(arq, errors="replace") as f:
            for l in f:
                try:
                    x = json.loads(l)
                except ValueError:
                    continue
                if isinstance(x, list):
                    if len(x) == len(colunas):
                        for c, v in zip(colunas, x):
                            s["col"].setdefault(c, []).append(v)
                elif "meta" in x:
                    s["meta"], colunas = x["meta"], x.get("colunas", COLUNAS)
                elif x.get("ev") == "programas":
                    s["programas"].append(x["lista"])
                    s["programas_t"].append((x.get("t", 0), x["lista"]))
                elif x.get("ev") == "marca":
                    s["marcas"].append(x["t"])
                elif x.get("ev") == "estado":
                    s["estados"].append(x)
                elif x.get("ev") == "quadros":
                    s["quadros"] = x["h"]
    except OSError:
        return None
    n = len(s["col"]["t"])
    for c, v in s["col"].items():
        if len(v) != n:                      # coluna criada depois desta sessão
            s["col"][c] = [None] * n
    return s if s["meta"] else None


def duracao(s):
    """Segundos jogados com o XRay aberto (os intervalos em que ele esteve fechado não contam)."""
    t = s["col"]["t"]
    return sum(min(b - a, 10) for a, b in zip(t, t[1:]))


def listar():
    """[{arq, jogo, inicio, segundos, fps}] da mais nova para a mais velha, só as que duraram o mínimo."""
    r = []
    for a in listar_arquivos():
        s = carregar(a)
        if s and duracao(s) >= MINIMO:
            fps = fps_resumo(s["quadros"])
            r.append({"arq": a, "jogo": s["meta"]["jogo"], "inicio": s["meta"]["inicio"], "segundos": duracao(s),
                      "fps": fps["media"] if fps else None})
    return r


def fps_resumo(h):
    """Média, 1 % e 0,1 % piores a partir do histograma de tempos de quadro {ms: quantos}."""
    pares = sorted(((float(k), n) for k, n in h.items()), reverse=True)
    total = sum(n for _k, n in pares)
    if total < 50:
        return None

    def pior(fracao):
        alvo, soma = total * fracao, 0
        for ft, n in pares:
            soma += n
            if soma >= alvo:
                return 1000 / ft
        return None
    # média harmônica: quadros ÷ tempo, como os jogos contam (a média simples dos FPS puxa para cima)
    media = total * 1000 / sum(k * n for k, n in pares)
    mediana = 1000 / pior(0.5)
    travadas = sum(n for k, n in pares if k > 3 * mediana and k > 25)
    return {"media": media, "low1": pior(0.01), "low01": pior(0.001) if total >= 3000 else None,
            "travadas": travadas, "travadas_pct": travadas / total * 100, "quadros": total}


def _nums(v):
    return [x for x in v if x is not None]


def _media(v):
    v = _nums(v)
    return sum(v) / len(v) if v else None


def _pct(v, cond):
    v = _nums(v)
    return sum(1 for x in v if cond(x)) / len(v) * 100 if v else 0.0


def analisar(arq, anterior=True):
    """O resumo da sessão: números, o que limitou o jogo, programas que pesaram e as melhorias."""
    s = carregar(arq)
    if not s or len(s["col"]["t"]) < 5:
        return None
    m, c = s["meta"], s["col"]
    r = {"arq": arq, "jogo": m["jogo"], "inicio": m["inicio"], "segundos": duracao(s), "meta": m,
         "fps": fps_resumo(s["quadros"])}
    tab = {}
    for k in COLUNAS[1:]:
        v = _nums(c[k])
        if v:
            tab[k] = {"min": min(v), "media": sum(v) / len(v), "max": max(v)}
    if "fps" in tab and r["fps"]:
        tab["fps"]["media"] = r["fps"]["media"]
    r["tabela"] = tab
    # energia da placa de vídeo na sessão
    r["wh_gpu"] = tab["gpu_w"]["media"] * r["segundos"] / 3600 if "gpu_w" in tab else None
    # quem segurou o jogo em cada momento
    placa = proc = folga = 0
    for g, p in zip(c["gpu"], c["cpu_pico"]):
        if g is None or p is None:
            continue
        if g >= 93:
            placa += 1
        elif p >= 88:
            proc += 1
        else:
            folga += 1
    n = placa + proc + folga
    r["limite"] = {"placa": placa / n * 100, "processador": proc / n * 100, "folga": folga / n * 100} if n else None
    est = s["estados"]
    r["gamemode"] = _pct([e["gamemode"] for e in est], bool) if est else None
    r["mangohud"] = any(e["mangohud"] for e in est)
    r["modo_jogo"] = _pct([e["modo_jogo"] for e in est], bool) if est else None
    # programas de fundo: média do processador e pico de memória
    prog = {}
    for lista in s["programas"]:
        for nome, cpu, mem in lista:
            if nome in DO_JOGO:
                continue
            p = prog.setdefault(nome, [0.0, 0])
            p[0] += cpu / len(s["programas"])
            p[1] = max(p[1], mem)
    r["programas"] = sorted(([n, round(v[0], 1), v[1]] for n, v in prog.items()), key=lambda x: (-x[1], -x[2]))
    r["antes"] = _anterior(arq, m["jogo"]) if anterior else None
    r["momentos"] = momentos(s, r["fps"]) if anterior else []
    r["marcas"] = len(s["marcas"])
    r["melhorias"] = melhorias(r, c)
    return r


def _mediana(v):
    v = sorted(_nums(v))
    return v[len(v) // 2] if v else None


def _causas(s, a, b):
    """O que estava no limite entre os índices a e b: [texto], da causa mais provável para a menos."""
    m, c, r = s["meta"], s["col"], []

    def pico(k):
        return max(_nums(c[k][a:b + 1]), default=None)
    vram, ram, lido, cpu, nucleo, gpu = (pico(k) for k in ("vram", "ram", "lido", "cpu", "cpu_pico", "gpu"))
    swap = _nums(c["swap"][max(0, a - 3):b + 1])
    if vram and m.get("vram_total") and vram >= m["vram_total"] * 0.94:
        r.append("a memória de vídeo estava cheia")
    if ram and m.get("mem_total") and (ram >= m["mem_total"] * 0.92 or (swap and max(swap) - min(swap) > 150 * 2**20)):
        r.append("a RAM estava no limite")
    for k, lim, nome in (("cpu_t", m.get("cpu_lim"), "o processador"), ("gpu_t", m.get("gpu_lim"), "a placa de vídeo")):
        t = pico(k)
        if t and lim and t >= lim - 4:
            r.append(f"{nome} estava no limite de temperatura ({t:.0f} °C)")
    if lido and lido >= 80 * 2**20:
        r.append(f"o jogo lia muito do disco ({lido / 2**20:.0f} MB/s): costuma ser carregamento")
    if cpu and cpu >= 90:
        r.append("o processador inteiro estava ocupado: costuma ser shader compilando")
    elif nucleo and nucleo >= 92 and (gpu or 0) < 90:
        r.append("um núcleo do processador estava no máximo e segurou a placa")
    perto = min(s["programas_t"], key=lambda x: abs(x[0] - c["t"][a]), default=None)
    if perto and abs(perto[0] - c["t"][a]) < 90:
        for nome, uso, _mem in perto[1]:
            if uso >= 6 and nome not in DO_JOGO:
                r.append(f"{nome} usava {uso:.0f} % do processador")
    if not r and gpu and gpu >= 97:
        r.append("a cena estava pesada para a placa de vídeo")
    return r


def momentos(s, fps, maximo=8):
    """[{t, dura, titulo, causas, marcado}] dos piores engasgos, na ordem em que aconteceram."""
    c, t = s["col"], s["col"]["t"]
    med = _mediana(c["fps"])
    achados = []
    if med:
        lim_ft = max(50, 3 * 1000 / med)
        ruins = [i for i in range(len(t)) if c["fps"][i] and ((c["pior"][i] or 0) >= lim_ft or c["fps"][i] < med * 0.6)]
        grupos = []
        for i in ruins:
            if grupos and t[i] - t[grupos[-1][-1]] <= 4:
                grupos[-1].append(i)
            else:
                grupos.append([i])
        for g in grupos:
            a, b = g[0], g[-1]
            menor, pior = min(c["fps"][i] for i in g), max((c["pior"][i] or 0) for i in g)
            titulo = f"O jogo parou por {pior / 1000:.1f} s".replace(".", ",") if pior >= 400 else \
                f"O FPS caiu para {menor:.0f}" if menor < med * 0.6 else f"Uma travadinha de {pior:.0f} ms"
            achados.append({"t": t[a], "dura": t[b] - t[a] + 1, "titulo": titulo, "a": a, "b": b, "marcado": False,
                            "peso": max(pior / lim_ft, med / max(menor, 1))})
    for marca in s["marcas"]:
        # a pessoa aperta um instante depois: vale o pior momento dos 8 segundos antes
        perto = [x for x in achados if marca - 8 <= x["t"] + x["dura"] and x["t"] <= marca + 1]
        if perto:
            max(perto, key=lambda x: x["peso"])["marcado"] = True
            continue
        idx = [i for i in range(len(t)) if marca - 6 <= t[i] <= marca + 1]
        if idx:
            f = min(_nums(c["fps"][idx[0]:idx[-1] + 1]), default=None)
            achados.append({"t": marca, "dura": 1, "titulo": "Você marcou uma travada" + (f" (FPS em {f:.0f})" if f else ""),
                            "a": idx[0], "b": idx[-1], "marcado": True, "peso": 0})
    achados.sort(key=lambda x: (not x["marcado"], -x["peso"]))
    r = sorted(achados[:maximo], key=lambda x: x["t"])
    for x in r:
        x["causas"] = _causas(s, max(0, x.pop("a") - 1), min(len(t) - 1, x.pop("b") + 1))
        x.pop("peso")
    return r


def _blocos(v, t, tam=30):
    """Médias de cada trecho de `tam` segundos: servem para saber quanto o número varia sozinho."""
    b = {}
    for x, y in zip(t, v):
        if y is not None:
            b.setdefault(int(x // tam), []).append(y)
    return [sum(x) / len(x) for x in b.values() if len(x) >= tam // 3]


def _variou(a, b):
    """(diferença em %, passa da variação normal?) entre dois conjuntos de trechos."""
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    va = sum((x - ma) ** 2 for x in a) / max(len(a) - 1, 1)
    vb = sum((x - mb) ** 2 for x in b) / max(len(b) - 1, 1)
    erro = (va / len(a) + vb / len(b)) ** 0.5
    dif = (mb - ma) / ma * 100 if ma else 0
    return dif, len(a) >= 4 and len(b) >= 4 and abs(mb - ma) > 2 * erro and abs(dif) >= 3


def comparar(arq_antes, arq_depois):
    """Antes e depois: {linhas: [(nome, antes, depois, texto, bom|ruim|igual)], veredito, detalhe} ou None."""
    a, b = carregar(arq_antes), carregar(arq_depois)
    if not a or not b:
        return None
    ca, cb, linhas = a["col"], b["col"], []
    veredito, detalhe = "Sem o FPS nas duas sessões, só dá para comparar temperaturas.", ""
    pares = [("FPS médio", "fps", None)] + ([("Piores momentos", "pior", lambda ms: 1000 / ms)])
    certeza = {}
    for nome, k, conv in pares:
        va, vb = ([conv(x) if x and conv else x for x in c[k]] for c in (ca, cb))
        x, y = _blocos(va, ca["t"]), _blocos(vb, cb["t"])
        if not x or not y:
            continue
        dif, real = _variou(x, y)
        certeza[k] = (dif, real, min(len(x), len(y)))
        linhas.append((nome, f"{sum(x) / len(x):.0f} FPS", f"{sum(y) / len(y):.0f} FPS",
                       (f"{dif:+.0f} %".replace("-", "−") if real else "dentro da variação normal"),
                       ("bom" if dif > 0 else "ruim") if real else "igual"))
    for nome, k, un in (("Processador", "cpu_t", "°C"), ("Placa de vídeo", "gpu_t", "°C"), ("Energia da placa", "gpu_w", "W")):
        x, y = _media(ca[k]), _media(cb[k])
        if x is not None and y is not None:
            d = y - x
            pouco = abs(d) < (2 if un == "°C" else 5)
            linhas.append((nome, f"{x:.0f} {un}", f"{y:.0f} {un}", "igual" if pouco else f"{d:+.0f} {un}".replace("-", "−"),
                           "igual" if pouco else "bom" if d < 0 else "ruim"))
    if "fps" in certeza:
        dif, real, n = certeza["fps"]
        dl, rl, _n = certeza.get("pior", (0, False, 0))
        if n < 4:
            veredito, detalhe = "Pouco tempo para comparar", "Jogue pelo menos 3 minutos em cada sessão."
        elif real:
            veredito = f"{'Melhorou' if dif > 0 else 'Piorou'} de verdade: {abs(dif):.0f} % {'a mais' if dif > 0 else 'a menos'} de FPS"
        elif rl:
            veredito = f"A média ficou igual, mas os piores momentos {'melhoraram' if dl > 0 else 'pioraram'} {abs(dl):.0f} %"
        else:
            veredito = "Não mudou: a diferença é a variação normal do jogo"
        detalhe = detalhe or ("Só vale se você jogou o mesmo trecho, com as mesmas opções gráficas: lugares diferentes do jogo "
                              "mudam o FPS mais que qualquer ajuste.")
    return {"linhas": linhas, "veredito": veredito, "detalhe": detalhe, "inicio": a["meta"]["inicio"]}


def evolucao(jogo):
    """(sessões do jogo da mais velha para a mais nova, aviso ou ''). Os números ficam guardados no índice."""
    ind, mudou, lista = _json(INDICE), False, []
    arqs = listar_arquivos()
    nomes = {os.path.basename(a) for a in arqs}
    for a in arqs:
        n = os.path.basename(a)
        chave = round(os.path.getmtime(a))
        if ind.get(n, {}).get("m") != chave:
            s = carregar(a)
            if not s or duracao(s) < MINIMO:
                continue
            f = fps_resumo(s["quadros"])
            ind[n] = {"m": chave, "jogo": s["meta"]["jogo"], "inicio": s["meta"]["inicio"], "seg": round(duracao(s)),
                      "fps": f and round(f["media"], 1), "low1": f and round(f["low1"], 1), "cpu_t": _r(_media(s["col"]["cpu_t"])),
                      "gpu_t": _r(_media(s["col"]["gpu_t"])), "driver": s["meta"].get("driver"),
                      "kernel": s["meta"].get("kernel")}
            mudou = True
        if ind[n]["jogo"] == jogo:
            lista.append(ind[n])
    if mudou or set(ind) - nomes:
        _gravar_json(INDICE, {k: v for k, v in ind.items() if k in nomes})
    lista.sort(key=lambda x: x["inicio"])
    aviso = ""
    com = [x for x in lista if x["fps"] and x["seg"] >= 300]
    if len(com) >= 3:
        ult = com[-1]
        for k, nome in (("driver", "driver de vídeo"), ("kernel", "kernel")):
            velhas = [x["fps"] for x in com[:-1] if x[k] and ult[k] and x[k] != ult[k]]
            novas = [x["fps"] for x in com if x[k] == ult[k]]
            if len(velhas) >= 2 and novas:
                v, n = sum(velhas) / len(velhas), sum(novas) / len(novas)
                if n < v * 0.92:
                    aviso = (f"Desde a troca do {nome} (agora {ult[k]}), o FPS caiu {100 - n / v * 100:.0f} %: a média era "
                             f"{v:.0f} e está em {n:.0f}.")
                    break
    return lista, aviso


def _anterior(arq, jogo):
    for a in listar_arquivos():
        if a < arq:
            s = carregar(a)
            if s and s["meta"]["jogo"] == jogo and duracao(s) >= MINIMO:
                x = analisar(a, anterior=False)
                return x and {k: x[k] for k in ("inicio", "segundos", "fps", "tabela")}
    return None


def _gb(b):
    return f"{b / 2**30:.1f}".replace(".", ",") + " GB"


def melhorias(r, c):
    """[{nivel: forte|media|dica|bom, titulo, texto, acao: (tipo, valor, rótulo) ou None}] em ordem de importância.

    Cada uma só aparece quando os números da sessão a justificam, e o texto diz qual número foi."""
    t, m, fps, lim = r["tabela"], r["meta"], r["fps"], r["limite"]
    out = []

    def add(nivel, titulo, texto, acao=None):
        out.append({"nivel": nivel, "titulo": titulo, "texto": texto, "acao": acao})

    # temperatura
    if "cpu_t" in t and m.get("cpu_lim"):
        q = _pct(c["cpu_t"], lambda x: x >= m["cpu_lim"] - 4)
        if q >= 3:
            add("forte", "O processador chegou no limite de temperatura",
                f"Ficou perto dos {m['cpu_lim']:.0f} °C em {q:.0f} % do tempo (máxima de {t['cpu_t']['max']:.0f} °C). "
                "Nessa temperatura ele baixa o clock e o jogo perde quadros. Suba a ventoinha dele e, se não bastar, "
                "limpe o cooler e troque a pasta térmica.", ("ventoinhas", "desempenho", "Ventoinhas em Desempenho"))
        elif t["cpu_t"]["max"] >= m["cpu_lim"] - 12:
            add("dica", "O processador esquentou bastante",
                f"Máxima de {t['cpu_t']['max']:.0f} °C; ele freia perto de {m['cpu_lim']:.0f} °C. Ainda não perdeu "
                "desempenho, mas num dia quente pode perder.", ("ventoinhas", "desempenho", "Ventoinhas em Desempenho"))
    placa_quente = False
    if "gpu_t" in t and m.get("gpu_lim"):
        q = _pct(c["gpu_t"], lambda x: x >= m["gpu_lim"] - 5)
        if q >= 3:
            placa_quente = True
            add("forte", "A placa de vídeo chegou no limite de temperatura",
                f"Ficou perto dos {m['gpu_lim']:.0f} °C em {q:.0f} % do tempo. Suba a curva da ventoinha dela ou baixe "
                "um pouco o limite de energia: costuma esfriar bem e custar pouco FPS.",
                ("pagina", "placavideo", "Limite de energia"))
    # memória de vídeo e RAM
    if m.get("vram_total") and "vram" in t:
        q = _pct(c["vram"], lambda x: x >= m["vram_total"] * 0.94)
        if q >= 10:
            add("forte", "A memória de vídeo encheu",
                f"Passou de 94 % em {q:.0f} % do tempo (pico de {_gb(t['vram']['max'])} de {_gb(m['vram_total'])}). "
                "Quando enche, as texturas vão e voltam pela RAM e o jogo dá travadinhas. Baixe a qualidade das "
                "texturas um nível: quase não muda a imagem.")
    if m.get("mem_total") and "ram" in t:
        q = _pct(c["ram"], lambda x: x >= m["mem_total"] * 0.9)
        cresceu = (t["swap"]["max"] - (_nums(c["swap"]) or [0])[0]) if "swap" in t else 0
        if q >= 5 or cresceu > 1.5 * 2**30:
            pesados = [p for p in sorted(r["programas"], key=lambda p: -p[2]) if p[2] > 400 * 2**20][:3]
            quem = ", ".join(f"{n} ({_gb(b)})" for n, _c, b in pesados)
            add("forte" if q >= 20 else "media", "A memória RAM ficou apertada",
                f"Pico de {_gb(t['ram']['max'])} de {_gb(m['mem_total'])}"
                + (f", e {_gb(cresceu)} foram para a memória comprimida durante o jogo" if cresceu > 2**29 else "")
                + (f". Além do jogo, o que mais ocupava: {quem}. Fechar antes de jogar ajuda." if quem else "."),
                ("pagina", "processos", "Ver os processos"))
    # programas de fundo
    for nome, cpu, _mem in r["programas"][:2]:
        if cpu >= 5:
            extra = " Um vídeo tocando pesa; deixar em 720p já alivia." if nome in NAVEGADORES else \
                " Uma regra durante os jogos baixa a prioridade dele sozinha."
            add("media", f"{nome} disputou o processador com o jogo",
                f"Usou {cpu:.0f} % do processador inteiro, em média, durante a sessão." + extra,
                ("pagina", "processos", "Criar uma regra"))
    # modo jogo
    if r["modo_jogo"] is not None and r["modo_jogo"] < 50 and lim and lim["processador"] >= 20:
        add("media", "O modo jogo estava desligado",
            f"O processador segurou o jogo em {lim['processador']:.0f} % do tempo. O modo jogo deixa o clock dele no "
            "máximo, sobe as ventoinhas e tira o limite de energia da placa; ao desligar, tudo volta.",
            ("modo_jogo", "", "Ligar o modo jogo"))
    # travadinhas
    if fps:
        rel = fps["low1"] / fps["media"]
        if rel < 0.5:
            add("media", "O FPS caiu bastante em alguns momentos",
                f"A média foi {fps['media']:.0f}, mas nos piores momentos (1 %) ficou em {fps['low1']:.0f}. Se foi a "
                "primeira vez no jogo ou depois de atualizar o driver, é a compilação dos shaders e passa sozinho. "
                "Se continuar, limite o FPS um pouco abaixo da média: fica bem mais liso.")
    # o que limitou
    if lim and lim["placa"] >= 60:
        no_limite = _pct([w / l for w, l in zip(c["gpu_w"], c["gpu_w_lim"]) if w and l], lambda x: x >= 0.96)
        wmax, wlim = m.get("gpu_w_max"), _media(c["gpu_w_lim"])
        if no_limite >= 40 and not placa_quente and wmax and wlim and wlim < wmax - 3:
            add("media", "O limite de energia segurou a placa de vídeo",
                f"Ela ficou no teto de {wlim:.0f} W em {no_limite:.0f} % do tempo, e aceita até {wmax:.0f} W.",
                ("pagina", "placavideo", "Limite de energia"))
        add("dica", "A placa de vídeo é quem define o FPS neste jogo",
            f"Trabalhou no máximo em {lim['placa']:.0f} % do tempo, que é o esperado. Para ganhar FPS, ligue o DLSS ou "
            "o FSR em Qualidade, e baixe primeiro sombras, reflexos e ray tracing: são o que mais pesa nela.")
    elif lim and lim["processador"] >= 35:
        add("dica", "O processador é quem define o FPS neste jogo",
            f"Segurou a placa de vídeo em {lim['processador']:.0f} % do tempo. Baixar a resolução não ajuda aqui: "
            "reduza densidade de pessoas, distância de visão e física, ou use a geração de quadros se o jogo tiver.")
    elif lim and lim["folga"] >= 70:
        add("bom", "Sobrou desempenho",
            f"Em {lim['folga']:.0f} % do tempo nem o processador nem a placa de vídeo estavam no limite: ou o FPS está "
            "limitado (VSync ou limite do jogo), ou dá para subir a qualidade gráfica.")
    grava = "autostart_log" in _ler(MANGOHUD_CONF)
    comando = ("mangohud " if grava else "") + "gamemoderun %command%"
    copiar = ("copiar", comando, "Copiar o comando")
    sem_gamemode = r["gamemode"] is not None and r["gamemode"] < 50 and (r["modo_jogo"] or 0) < 50
    if not fps and not grava:
        add("dica", "Falta o FPS neste relatório",
            "Ligue o MangoHud na página Jogos (se já estiver ligado, escolha o estilo de novo): ele passa a gravar o FPS "
            "sozinho, e o próximo relatório traz a média e as travadinhas.", ("pagina", "jogos", "Abrir a página Jogos"))
    elif not fps:
        add("dica", "Falta o FPS neste relatório",
            "O jogo abriu sem o MangoHud. Cole este comando nas opções de inicialização dele na Steam: o próximo relatório "
            "traz a média de FPS e as travadinhas" + (", e o GameMode liga junto." if sem_gamemode else "."), copiar)
    if sem_gamemode and (fps or not grava):
        add("dica", "O jogo abriu sem o GameMode",
            "Cole este comando nas opções de inicialização do jogo na Steam: ele liga sozinho os ajustes de desempenho "
            "enquanto o jogo está aberto.", copiar)
    if not any(x["nivel"] in ("forte", "media") for x in out):
        out.insert(0, {"nivel": "bom", "titulo": "Nada de errado nesta sessão",
                       "texto": "Temperaturas, memória e programas de fundo ficaram em ordem.", "acao": None})
    ordem = {"forte": 0, "media": 1, "bom": 2, "dica": 3}
    return sorted(out, key=lambda x: ordem[x["nivel"]])


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(json.dumps(analisar(sys.argv[1]), ensure_ascii=False, indent=1))
    else:
        for x in listar():
            print(time.strftime("%d/%m/%Y %H:%M", time.localtime(x["inicio"])), x["jogo"], f"{x['segundos'] / 60:.0f} min",
                  f"{x['fps']:.0f} FPS" if x["fps"] else "", x["arq"])
