#!/usr/bin/env python3
"""Saúde dos discos do Control Center FH: HD, SSD SATA e SSD NVMe.

Tudo sem senha: SMART pelo UDisks2 (o mesmo que o app Discos usa), conexão pelo /sys,
partições pelo lsblk e erros do kernel pelo journal. Só o autoteste do próprio disco
precisa de administrador (quem chama resolve a senha antes).

Uso pela janela:  ler()                → lista de discos, cada um já avaliado
                  registrar(discos)    → guarda um retrato para calcular o ritmo de uso
                  teste_velocidade()   → MB/s de leitura e gravação
                  alertas_novos()      → problemas que ainda não foram avisados (login)
"""
import json
import mmap
import os
import random
import re
import shutil
import subprocess
import time

try:                    # sem o PyGObject (algumas distros mínimas) os discos vêm só do /sys
    from gi.repository import Gio, GLib
    TEM_GI = True
except ImportError:
    TEM_GI = False

# Para testar com o /sys de outro PC: CCFH_RAIZ=/pasta/com/sys-e-proc (os caminhos absolutos são lidos lá dentro)
RAIZ = os.environ.get("CCFH_RAIZ", "").rstrip("/")
SEM_UDISKS = bool(RAIZ) or os.environ.get("CCFH_SEM_UDISKS") == "1"


def _r(caminho):
    """Caminho do sistema dentro de CCFH_RAIZ (só nos testes)."""
    if not RAIZ or not caminho.startswith("/") or caminho.startswith(RAIZ + "/"):
        return caminho
    return RAIZ + caminho

UD = "org.freedesktop.UDisks2"
I_DRIVE = UD + ".Drive"
I_ATA = UD + ".Drive.Ata"
I_NVME = UD + ".NVMe.Controller"
I_BLOCK = UD + ".Block"
CASA = os.path.expanduser("~")
HIST = os.path.join(CASA, ".local/share/otimizador-mint/saude-discos.json")

# níveis, do melhor ao pior
OK, INFO, ATENCAO, CRITICO = "ok", "info", "atencao", "critico"
ORDEM = {OK: 0, INFO: 1, ATENCAO: 2, CRITICO: 3}
NOME_NIVEL = {OK: "Saudável", INFO: "Saudável", ATENCAO: "Atenção", CRITICO: "Crítico"}


# ================================================================ utilidades
def _bus():
    return Gio.bus_get_sync(Gio.BusType.SYSTEM)


def _chamar(caminho, iface, metodo, args=None, tipo=None, tempo=20000):
    if not TEM_GI or SEM_UDISKS:
        return None
    try:
        r = _bus().call_sync(UD, caminho, iface, metodo, args, GLib.VariantType(tipo) if tipo else None,
                             Gio.DBusCallFlags.NONE, tempo, None)
        return r.unpack() if r is not None else None
    except GLib.Error:
        return None


def _atualizar_smart(caminho, iface):
    """Pede ao disco um relatório novo (o UDisks guarda o último e só renova a cada uns 10 minutos).
    Com nowakeup, um HD parado não é acordado só para isso."""
    _chamar(caminho, iface, "SmartUpdate", GLib.Variant("(a{sv})", ({"nowakeup": GLib.Variant("b", True)},)),
            tempo=8000)


def _objetos():
    r = _chamar("/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                tipo="(a{oa{sa{sv}}})")
    return r[0] if r else {}


def _ler(caminho, padrao=""):
    try:
        with open(_r(caminho), errors="replace") as f:
            return f.read().strip()
    except OSError:
        return padrao


def _bytes_texto(v):
    if isinstance(v, (list, tuple)):
        v = bytes(v)
    return v.rstrip(b"\0").decode(errors="ignore") if isinstance(v, bytes) else str(v or "")


def kelvin(k):
    return round(k - 273.15) if k and k > 200 else None


def humano(b):
    """Tamanho em potências de 1000, como os fabricantes de disco usam."""
    for un in ("B", "KB", "MB", "GB", "TB", "PB"):
        if b < 1000 or un == "PB":
            return (f"{b:.0f} {un}" if un in ("B", "KB") or b >= 100 else f"{b:.1f} {un}").replace(".", ",")
        b /= 1000
    return ""


def milhar(n):
    return f"{int(n):,}".replace(",", ".")


def duracao_horas(h):
    """1991 → '1.991 h (83 dias ligado)'"""
    if h < 48:
        return f"{milhar(h)} h"
    dias = h / 24
    if dias < 730:
        return f"{milhar(h)} h ({milhar(dias)} dias ligado)"
    anos = f"{dias / 365:.1f}".replace(".", ",")
    return f"{milhar(h)} h ({anos} anos ligado)"


# ================================================================ conexão (PCIe / SATA)
GERACAO_PCIE = {"2.5": 1, "5.0": 2, "5": 2, "8.0": 3, "8": 3, "16.0": 4, "16": 4, "32.0": 5, "32": 5, "64.0": 6, "64": 6}
MBS_POR_LINHA = {1: 250, 2: 500, 3: 985, 4: 1969, 5: 3938, 6: 7877}


def _pcie(dev):
    """(geração atual, linhas, geração máxima, linhas máximas) do link PCIe de um NVMe."""
    ctrl = re.sub(r"n\d+$", "", dev)
    base = f"/sys/class/nvme/{ctrl}/device"

    def ger(arq):
        v = _ler(f"{base}/{arq}").split(" ")[0]
        return GERACAO_PCIE.get(v)
    try:
        return ger("current_link_speed"), int(_ler(f"{base}/current_link_width", "0")), \
            ger("max_link_speed"), int(_ler(f"{base}/max_link_width", "0"))
    except ValueError:
        return None, 0, None, 0


def _sata(dev):
    """(velocidade atual, limite) do link SATA, como '6.0 Gbps'."""
    try:
        real = os.path.realpath(_r(f"/sys/block/{dev}"))
    except OSError:
        return None, None
    m = re.search(r"/ata(\d+)/", real)
    if not m:
        return None, None
    for link in (f"/sys/class/ata_link/link{m.group(1)}", f"/sys/class/ata_link/link{m.group(1)}.0"):
        if os.path.isdir(_r(link)):
            return _ler(f"{link}/sata_spd") or None, _ler(f"{link}/hw_sata_spd_limit") or None
    return None, None


# ================================================================ partições e erros do kernel
def _montagens():
    """{/dev/x: (ponto, fs, opções)} de /proc/mounts."""
    r = {}
    for linha in _ler("/proc/mounts").splitlines():
        p = linha.split()
        if len(p) >= 4 and p[0].startswith("/dev/"):
            r.setdefault(os.path.realpath(p[0]) if not RAIZ else p[0], (p[1].replace("\\040", " "), p[2], p[3]))
    return r


def _particoes_sysfs(dev):
    """Partições lidas do /sys e do /proc/mounts (quando o lsblk não existe)."""
    base = _r(f"/sys/block/{dev}")
    nomes = sorted(n for n in os.listdir(base) if n.startswith(dev) and os.path.isfile(f"{base}/{n}/partition")) \
        if os.path.isdir(base) else []
    mont = _montagens()
    res = []
    for nome in nomes or [dev]:
        ponto, fs, opc = mont.get(f"/dev/{nome}", ("", "", ""))
        if not ponto:
            continue
        tam = int(_ler(f"/sys/block/{dev}/{nome}/size", "0") or 0) * 512 if nome != dev else 0
        livre = uso = None
        if ponto and not RAIZ:
            try:
                st = os.statvfs(ponto)
                total = st.f_blocks * st.f_frsize
                livre = st.f_bavail * st.f_frsize
                uso = round(100 * (total - st.f_bfree * st.f_frsize) / total) if total else None
            except OSError:
                pass
        erros = _ler(f"/sys/fs/ext4/{nome}/errors_count")
        res.append({"dev": nome, "fs": fs, "ponto": ponto, "rotulo": "", "tamanho": tam, "livre": livre, "uso": uso,
                    "erros": int(erros) if erros.isdigit() else None,
                    "ultimo_erro": int(_ler(f"/sys/fs/ext4/{nome}/last_error_time", "0") or 0),
                    "so_leitura": bool(ponto) and opc.split(",")[0] == "ro" and fs not in ("iso9660", "squashfs")})
    return res


def _particoes(dev):
    if RAIZ or not shutil.which("lsblk"):
        return _particoes_sysfs(dev)
    try:
        saida = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,FSTYPE,MOUNTPOINTS,SIZE,FSAVAIL,FSUSE%,LABEL",
                                f"/dev/{dev}"], capture_output=True, text=True, timeout=10).stdout
        arvore = json.loads(saida)["blockdevices"]
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return []
    montagens = {}
    for linha in _ler("/proc/mounts").splitlines():
        p = linha.split()
        if len(p) >= 4:
            montagens[p[1].replace("\\040", " ")] = p[3]
    res = []

    def visitar(nos):
        for n in nos:
            pontos = [m for m in (n.get("mountpoints") or []) if m]
            if n.get("fstype") or pontos:
                nome = n["name"]
                ponto = pontos[0] if pontos else ""
                uso = n.get("fsuse%")
                erros = _ler(f"/sys/fs/ext4/{nome}/errors_count")
                res.append({
                    "dev": nome, "fs": n.get("fstype") or "", "ponto": ponto, "rotulo": n.get("label") or "",
                    "tamanho": int(n.get("size") or 0), "livre": int(n["fsavail"]) if n.get("fsavail") else None,
                    "uso": int(uso.rstrip("%")) if uso else None,
                    "erros": int(erros) if erros.isdigit() else None,
                    "ultimo_erro": int(_ler(f"/sys/fs/ext4/{nome}/last_error_time", "0") or 0),
                    "so_leitura": bool(ponto) and montagens.get(ponto, "").split(",")[0] == "ro"
                    and n.get("fstype") not in ("iso9660", "squashfs"),
                })
            visitar(n.get("children") or [])
    visitar(arvore)
    return res


RE_ERRO_KERNEL = re.compile(r"I/O error|critical medium error|Medium Error|(?-i:\bUNC\b)|failed command|timeout|"
                            r"Unrecovered read error|auto reallocate failed|hard resetting link|"
                            r"reset controller|controller is down|EXT4-fs error|Buffer I/O error|"
                            r"blk_update_request|uncorrect", re.I)


def _erros_kernel(dev):
    """Mensagens de erro do kernel sobre este disco nos últimos 30 dias (None = sem permissão para ler)."""
    if RAIZ:
        if not os.path.exists(RAIZ + "/journal.txt"):
            return None
        saida = _ler("/journal.txt")
    elif not shutil.which("journalctl"):
        return None
    else:
        try:
            r = subprocess.run(["journalctl", "-k", "-p", "warning", "--since", "-30d", "-o", "short-iso",
                                "--no-pager", "-q"], capture_output=True, text=True, timeout=25)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if r.returncode != 0 and not r.stdout:
            return None
        saida = r.stdout
    ctrl = re.sub(r"n\d+$", "", dev)
    m = re.search(r"/ata(\d+)/", os.path.realpath(_r(f"/sys/block/{dev}")))
    porta = rf"|ata{m.group(1)}(\.\d+)?" if m else ""        # erros de SATA vêm com o nome da porta (ata1.00)
    nomes = re.compile(rf"\b({re.escape(dev)}p?\d*|{re.escape(ctrl)}{porta})\b")
    return [l for l in saida.splitlines() if nomes.search(l) and RE_ERRO_KERNEL.search(l)][-50:]


# ================================================================ leitura do SMART
# ATA: id → (nome amigável, explicação)
ATA_VIDA = {0xb1: "wear-leveling-count", 0xe7: "ssd-life-left", 0xe9: "media-wearout-indicator",
            0xca: "percent-lifetime-remain", 0xa9: "remaining-lifetime-perc"}


def _item(chave, titulo, valor, nivel, explicacao):
    return {"chave": chave, "titulo": titulo, "valor": valor, "nivel": nivel, "explicacao": explicacao}


def _ler_nvme(d, props, caminho):
    nv = props.get(I_NVME, {})
    _atualizar_smart(caminho, I_NVME)
    nv = (_chamar(caminho, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (I_NVME,)),
                  "(a{sv})") or [nv])[0] or nv           # temperatura e horas já da leitura nova
    a = _chamar(caminho, I_NVME, "SmartGetAttributes", GLib.Variant("(a{sv})", ({},)), "(a{sv})")
    a = a[0] if a else {}
    usado = a.get("percent_used")
    reserva, limite = a.get("avail_spare"), a.get("spare_thresh")
    d.update(
        smart=bool(a), vida=max(0, 100 - usado) if usado is not None else None, usado=usado,
        reserva=reserva, reserva_min=limite,
        temp=kelvin(nv.get("SmartTemperature")) or kelvin((a.get("temp_sensors") or [0])[0]),
        temp_alerta=kelvin(a.get("wctemp")) or 70, temp_critica=kelvin(a.get("cctemp")) or 80,
        horas=int(nv.get("SmartPowerOnHours") or 0), ciclos=a.get("power_cycles"),
        bruscos=a.get("unsafe_shutdowns"), lido=a.get("total_data_read"), escrito=a.get("total_data_written"),
        erros_midia=a.get("media_errors"), avisos=list(nv.get("SmartCriticalWarning") or []),
        teste_status=nv.get("SmartSelftestStatus") or "", teste_restante=nv.get("SmartSelftestPercentRemaining", -1),
        iface_teste=I_NVME, atualizado=int(nv.get("SmartUpdated") or 0),
    )
    itens = d["itens"]
    if usado is not None:
        nivel = CRITICO if usado >= 90 else ATENCAO if usado >= 70 else OK
        itens.append(_item("desgaste", "Desgaste das células", f"{usado}% usado · resta {max(0, 100 - usado)}%", nivel,
                           "Quanto da vida útil prevista pelo fabricante já foi gasto. Cada célula do SSD aguenta um "
                           "número limitado de gravações; ao passar de 100% ele não para na hora, mas fica mais "
                           "sujeito a erros."))
    if reserva is not None:
        nivel = CRITICO if limite is not None and reserva <= limite else ATENCAO if reserva < 50 else OK
        itens.append(_item("reserva", "Blocos de reserva", f"{reserva}% disponível (mínimo {limite}%)", nivel,
                           "Células extras que substituem as que estragam. Enquanto estiver bem acima do mínimo, "
                           "o SSD está trocando as células ruins sem perder nada."))
    nomes_aviso = {"spare": "a reserva de blocos passou do mínimo", "temperature": "a temperatura está fora do limite",
                   "degraded": "a confiabilidade caiu por erros internos", "readonly": "o SSD entrou em modo só leitura",
                   "volatile_mem": "falhou o backup da memória interna",
                   "pmr_readonly": "a memória persistente ficou só leitura"}
    if d["avisos"]:
        itens.append(_item("aviso", "Aviso crítico do próprio SSD",
                           "; ".join(nomes_aviso.get(x, x) for x in d["avisos"]), CRITICO,
                           "O SSD avisou sozinho que tem um problema. Copie seus arquivos para outro lugar agora."))
    else:
        itens.append(_item("aviso", "Aviso crítico do próprio SSD", "nenhum", OK,
                           "O SSD tem um alarme interno para reserva baixa, calor, erros e modo só leitura. "
                           "Nenhum deles disparou."))
    if d["erros_midia"] is not None:
        n = d["erros_midia"]
        itens.append(_item("erros_midia", "Erros de dados (não corrigidos)", milhar(n),
                           CRITICO if n >= 10 else ATENCAO if n else OK,
                           "Vezes em que o SSD não conseguiu recuperar um dado. O normal é zero; se aparecer e "
                           "continuar subindo, o SSD está falhando."))
    if a.get("num_err_log_entries") is not None:
        n = a["num_err_log_entries"]
        itens.append(_item("log_erros", "Registros no log de erros", milhar(n), INFO if n else OK,
                           "Comandos que o SSD recusou ou não entendeu. Muitos modelos registram coisas inofensivas "
                           "aqui; só preocupa junto com erros de dados."))
    for chave, titulo, limite_t in (("warning_temp_time", "Tempo acima da temperatura de alerta", d["temp_alerta"]),
                                    ("critical_temp_time", "Tempo acima da temperatura crítica", d["temp_critica"])):
        if a.get(chave) is not None:
            m = a[chave]
            nivel = OK if not m else ATENCAO if chave == "critical_temp_time" or m > 60 else INFO
            itens.append(_item(chave, titulo, f"{milhar(m)} min" + (f" (acima de {limite_t} °C)" if limite_t else ""),
                               nivel, "Minutos, em toda a vida do SSD, passados quente demais. Calor acelera o desgaste e "
                               "faz o SSD reduzir a velocidade para se proteger."))
    if a.get("ctrl_busy_time") is not None:
        itens.append(_item("ocupado", "Tempo trabalhando", f"{milhar(a['ctrl_busy_time'])} min", INFO,
                           "Quanto tempo o controlador do SSD passou atendendo pedidos de leitura e gravação."))
    _conexao_nvme(d)

def _conexao_nvme(d):
    itens = d["itens"]
    g, l, gmax, lmax = _pcie(d["dev"])
    if g:
        txt = f"PCIe {g}.0 x{l}"
        banda = MBS_POR_LINHA.get(g, 0) * l
        if gmax and (gmax > g or lmax > l):
            txt += f" · o SSD aceita PCIe {gmax}.0 x{lmax}"
            expl = (f"O SSD está ligado mais devagar do que aceita: dá até ~{humano(banda * 1e6)}/s em vez de "
                    f"~{humano(MBS_POR_LINHA.get(gmax, 0) * lmax * 1e6)}/s. Costuma ser limite da placa-mãe ou do "
                    "processador (o slot ou o chip só tem PCIe mais antigo). Pode ser também economia de energia "
                    "com o disco parado. No uso do dia a dia a diferença quase não aparece.")
        else:
            txt += " (o máximo que o SSD aceita)"
            expl = f"O SSD está ligado na velocidade máxima dele: até ~{humano(banda * 1e6)}/s."
        d["conexao"] = txt
        itens.append(_item("conexao", "Conexão", txt, INFO if gmax and gmax > g else OK, expl))



def _ler_ata(d, props, caminho):
    at = props.get(I_ATA, {})
    if not at.get("SmartSupported"):
        d["itens"].append(_item("smart", "SMART", "este disco não informa a saúde", INFO,
                                "Pendrives, cartões e muitos cases USB não repassam o SMART do disco."))
        return
    _atualizar_smart(caminho, I_ATA)
    at = (_chamar(caminho, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (I_ATA,)),
                  "(a{sv})") or [at])[0] or at
    r = _chamar(caminho, I_ATA, "SmartGetAttributes", GLib.Variant("(a{sv})", ({},)), "(a(ysqiiixia{sv}))")
    attrs = {}
    for (aid, nome, _flags, valor, pior, limite, bruto, unidade, _exp) in (r[0] if r else []):
        attrs[aid] = {"nome": nome, "valor": valor, "pior": pior, "limite": limite, "bruto": bruto, "unidade": unidade}

    def bruto(aid):
        return attrs[aid]["bruto"] if aid in attrs else None
    hd = d["tipo"] == "HD"
    temp = kelvin(at.get("SmartTemperature"))
    d.update(
        smart=True, temp=temp, temp_alerta=50 if hd else 65, temp_critica=60 if hd else 75,
        horas=int(at.get("SmartPowerOnSeconds") or 0) // 3600, ciclos=bruto(12),
        bruscos=bruto(174) if bruto(174) is not None else bruto(192),
        teste_status=at.get("SmartSelftestStatus") or "", teste_restante=at.get("SmartSelftestPercentRemaining", -1),
        iface_teste=I_ATA, atualizado=int(at.get("SmartUpdated") or 0),
        ruins=int(at.get("SmartNumBadSectors") or 0),
    )
    if 0xf1 in attrs and attrs[0xf1]["unidade"] == 3:
        d["escrito"] = attrs[0xf1]["bruto"] * 512
    if 0xf2 in attrs and attrs[0xf2]["unidade"] == 3:
        d["lido"] = attrs[0xf2]["bruto"] * 512
    if not hd:
        vidas = [attrs[i]["valor"] for i in ATA_VIDA if i in attrs and 0 < attrs[i]["valor"] <= 100]
        d["vida"] = min(vidas) if vidas else None
        d["usado"] = 100 - d["vida"] if d["vida"] is not None else None
    itens = d["itens"]
    if at.get("SmartFailing"):
        itens.append(_item("falhando", "Avaliação do próprio disco", "o disco diz que vai falhar", CRITICO,
                           "O próprio disco calculou que deve parar de funcionar em breve. Copie seus arquivos agora."))
    else:
        itens.append(_item("falhando", "Avaliação do próprio disco", "aprovado", OK,
                           "O disco compara os próprios sensores com os limites do fabricante e se aprovou."))
    if d["vida"] is not None:
        itens.append(_item("desgaste", "Vida útil restante", f"{d['vida']}%",
                           CRITICO if d["vida"] < 10 else ATENCAO if d["vida"] < 30 else OK,
                           "Quanto ainda resta das gravações previstas pelo fabricante para as células do SSD."))

    def contador(aid, chave, titulo, explicacao, atencao=1, critico=None):
        v = bruto(aid)
        if v is None:
            return
        v &= 0xFFFFFFFFFFFF    # alguns discos usam os bytes de cima para outra coisa
        nivel = CRITICO if critico is not None and v >= critico else ATENCAO if v >= atencao else OK
        itens.append(_item(chave, titulo, milhar(v), nivel, explicacao))
    contador(5, "realocados", "Setores trocados pela reserva",
             "Pedaços do disco que estragaram e foram trocados por outros de reserva. Alguns poucos e parados não "
             "são urgentes; se o número subir de uma semana para outra, o disco está piorando.", 1, 100)
    contador(197, "pendentes", "Setores com leitura instável",
             "Pedaços que o disco não conseguiu ler direito e que ainda vão ser testados. É o sinal mais comum "
             "de um HD começando a falhar.", 1, 10)
    contador(198, "incorrigiveis", "Setores ilegíveis",
             "Pedaços que não puderam ser lidos de jeito nenhum: o dado que estava ali se perdeu.", 1, 1)
    contador(187, "relatados", "Erros de leitura relatados",
             "Leituras que falharam e foram informadas ao sistema.", 1, 50)
    contador(199, "crc", "Erros de comunicação (cabo)",
             "Dados que chegaram corrompidos pelo cabo SATA e foram pedidos de novo. Não é defeito do disco: "
             "troque o cabo ou a porta SATA. O número nunca volta a zero, então só preocupa se continuar subindo.",
             1, None)
    if hd:
        contador(10, "rotacao", "Falhas para girar o disco",
                 "Vezes em que o motor precisou de mais de uma tentativa para chegar na velocidade. Pode ser "
                 "fonte fraca ou o motor gastando.", 1, 10)
        v = bruto(193)
        if v is not None:
            itens.append(_item("estacionamentos", "Vezes que a cabeça estacionou", milhar(v),
                               ATENCAO if v > 300000 else OK,
                               "A cabeça de leitura recolhe para economizar energia. Muitos HDs são feitos para "
                               "300 a 600 mil vezes."))
    falhos = [x["nome"] for i, x in attrs.items() if x["limite"] > 0 and x["valor"] <= x["limite"]]
    if falhos:
        itens.append(_item("abaixo", "Abaixo do limite do fabricante", ", ".join(falhos), CRITICO,
                           "Estes indicadores ficaram abaixo do mínimo que o fabricante considera seguro."))
    passado = int(at.get("SmartNumAttributesFailedInThePast") or 0)
    if passado:
        itens.append(_item("passado", "Já passou do limite alguma vez", f"{passado} indicador(es)", INFO,
                           "Algum indicador já ficou abaixo do limite no passado (por exemplo, calor), mas "
                           "voltou ao normal."))
    if 194 in attrs and attrs[194]["unidade"] == 4:
        maxima = (attrs[194]["bruto"] >> 32) & 0xFF if attrs[194]["bruto"] > 0xFFFFFFFF else None
        if maxima and 10 < maxima < 100:
            d["temp_max"] = maxima
    _conexao_sata(d)

def _conexao_sata(d):
    itens = d["itens"]
    v, limite = _sata(d["dev"])
    if v:
        d["conexao"] = f"SATA {v.replace('.', ',').replace('Gbps', 'Gb/s')}"
        lento = limite and limite[0].isdigit() and v[0].isdigit() and float(v.split()[0]) < float(limite.split()[0])
        itens.append(_item("conexao", "Conexão", d["conexao"], INFO if lento else OK,
                           "Velocidade do cabo SATA. 6 Gb/s é o máximo do SATA 3. Se estiver em 3 ou 1,5 Gb/s, "
                           "troque o cabo ou ligue em outra porta da placa-mãe." if lento else
                           "Velocidade do cabo SATA. 6 Gb/s é o máximo do SATA 3 (cerca de 550 MB/s)."))



def _novo_disco(caminho, dev, tipo, modelo, serial, firmware, tamanho, rpm=None, externo=False):
    return {
        "caminho": caminho, "dev": dev, "tipo": tipo, "modelo": (modelo or dev).strip(),
        "serial": (serial or "").strip(), "firmware": (firmware or "").strip(), "tamanho": int(tamanho or 0),
        "rpm": rpm, "externo": externo,
        "smart": False, "vida": None, "usado": None, "temp": None, "temp_max": None,
        "temp_alerta": None, "temp_critica": None, "horas": 0, "ciclos": None, "bruscos": None,
        "lido": None, "escrito": None, "ruins": 0, "erros_midia": None, "avisos": [],
        "reserva": None, "reserva_min": None, "conexao": "", "teste_status": "", "teste_restante": -1,
        "iface_teste": None, "atualizado": 0, "itens": [],
    }


IGNORAR = ("loop", "zram", "ram", "sr", "dm-", "md", "fd", "nbd", "zd")
VIRTUAL = re.compile(r"QEMU|VBOX|VIRTUAL|VMWARE|MSFT|XEN|RED HAT", re.I)


def _tipo_bloco(dev, girando=None, barramento=""):
    """NVMe, SSD, HD, eMMC, SD, USB (pendrive ou SSD externo) ou Virtual, pelo /sys."""
    if dev.startswith("nvme"):
        return "NVMe"
    if dev.startswith("mmcblk"):
        return "eMMC" if _ler(f"/sys/block/{dev}/device/type") == "MMC" else "SD"
    texto = f"{_ler(f'/sys/block/{dev}/device/vendor')} {_ler(f'/sys/block/{dev}/device/model')}"
    if dev.startswith(("vd", "xvd")) or VIRTUAL.search(texto):
        return "Virtual"
    if girando is None:
        girando = _ler(f"/sys/block/{dev}/queue/rotational") == "1"
    usb = barramento == "usb" or "/usb" in os.path.realpath(_r(f"/sys/block/{dev}"))
    if usb and not girando:
        return "USB"
    return "HD" if girando else "SSD"


def _temperatura_sysfs(d):
    """Temperatura pelo hwmon do próprio disco (NVMe sempre tem; SATA com o driver drivetemp)."""
    dev = d["dev"]
    lugares = [f"/sys/block/{dev}/device/hwmon/hwmon*", f"/sys/block/{dev}/device/hwmon*"]
    if dev.startswith("nvme"):
        ctrl = re.sub(r"n\d+$", "", dev)
        lugares = [f"/sys/class/nvme/{ctrl}/hwmon*", f"/sys/class/nvme/{ctrl}/device/hwmon/hwmon*"] + lugares
    import glob as _g
    for lugar in lugares:
        for h in sorted(_g.glob(_r(lugar))):
            t = _ler(f"{h}/temp1_input")
            if t.lstrip("-").isdigit():
                crit, alerta = _ler(f"{h}/temp1_crit"), _ler(f"{h}/temp1_max")
                d["temp"] = round(int(t) / 1000)
                d["temp_critica"] = round(int(crit) / 1000) if crit.isdigit() and int(crit) > 0 else \
                    (60 if d["tipo"] == "HD" else 80)
                d["temp_alerta"] = round(int(alerta) / 1000) if alerta.isdigit() and 0 < int(alerta) < 200000 else \
                    (50 if d["tipo"] == "HD" else 70)
                return


def _ler_sysfs():
    """Discos pelo /sys, sem o UDisks2: modelo, série, tamanho, tipo, temperatura e partições (sem SMART)."""
    discos = []
    base = _r("/sys/block")
    for dev in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        if dev.startswith(IGNORAR) or re.search(r"boot\d+$|rpmb$", dev):
            continue
        tam = int(_ler(f"/sys/block/{dev}/size", "0") or 0) * 512
        if not tam:
            continue
        tipo = _tipo_bloco(dev)
        dv = f"/sys/block/{dev}/device"
        if tipo == "NVMe":
            cb = f"/sys/class/nvme/{re.sub(r'n\d+$', '', dev)}"
            modelo, serial, fw = _ler(cb + "/model"), _ler(cb + "/serial"), _ler(cb + "/firmware_rev")
        elif tipo in ("eMMC", "SD"):
            modelo, serial, fw = _ler(dv + "/name"), _ler(dv + "/serial"), _ler(dv + "/fwrev") or _ler(dv + "/prv")
        else:
            fab = _ler(dv + "/vendor")
            modelo = " ".join(x for x in (fab if fab not in ("ATA", "") else "", _ler(dv + "/model")) if x)
            serial, fw = "", _ler(dv + "/rev")
        real = os.path.realpath(_r(f"/sys/block/{dev}"))
        externo = "/usb" in real or tipo == "SD" or (_ler(f"/sys/block/{dev}/removable") == "1" and tipo != "eMMC")
        girando = _ler(f"/sys/block/{dev}/queue/rotational") == "1"
        d = _novo_disco("", dev, tipo, modelo, serial, fw, tam, externo=externo)
        d["id"] = serial or _ler(dv + "/wwid") or dev
        d["sem_udisks"] = True
        _temperatura_sysfs(d)
        if tipo == "Virtual":
            d["itens"].append(_item("smart", "Saúde (SMART)", "disco virtual", INFO,
                                    "Disco de máquina virtual: a saúde é a do disco de verdade do computador que "
                                    "roda a máquina virtual."))
        elif tipo not in ("eMMC", "SD", "USB"):
            d["itens"].append(_item("smart", "Saúde (SMART)", "o UDisks2 não está rodando", INFO,
                                    "Sem o UDisks2 o Linux não deixa ler o SMART (desgaste, setores ruins, horas "
                                    "ligado) sem senha. Ele vem em quase toda distro com o nome udisks2: instale e "
                                    "ligue com 'sudo systemctl enable --now udisks2'. O resto desta página funciona "
                                    "mesmo sem ele."))
        if tipo == "NVMe":
            _conexao_nvme(d)
        elif tipo in ("SSD", "HD") and not externo:
            _conexao_sata(d)
        if girando and tipo == "HD":
            d["rpm"] = None
        _comum(d)
        avaliar(d)
        discos.append(d)
    return discos


def _emmc(d):
    """Desgaste que o próprio eMMC informa (notebooks baratos, Chromebooks e placas como o Raspberry Pi)."""
    dv = f"/sys/block/{d['dev']}/device"
    vida_txt, eol = _ler(dv + "/life_time"), _ler(dv + "/pre_eol_info")
    if not vida_txt and not eol:
        return
    partes = [int(x, 16) for x in vida_txt.split() if re.fullmatch(r"0x[0-9a-fA-F]+", x)]
    if partes and max(partes) > 0:
        nivel_uso = max(partes)              # 0x01 = 0-10% gasto ... 0x0A = 90-100%, 0x0B = passou do previsto
        usado = min(100, nivel_uso * 10)
        d["usado"], d["vida"] = usado, max(0, 100 - usado)
        d["itens"].append(_item("desgaste", "Desgaste das células", f"até {usado}% usado · resta {d['vida']}%",
                                CRITICO if nivel_uso >= 0x0A else ATENCAO if nivel_uso >= 0x08 else OK,
                                "O eMMC informa o desgaste em faixas de 10%. Ele é um SSD soldado na placa: quando "
                                "gasta, não dá para trocar, então mantenha o backup em dia."))
    if eol:
        e = int(eol, 16) if re.fullmatch(r"0x[0-9a-fA-F]+", eol) else 0
        nome = {1: "normal", 2: "atenção: 80% da reserva já usada", 3: "urgente: reserva quase acabando"}.get(e)
        if nome:
            d["itens"].append(_item("reserva", "Blocos de reserva", nome, OK if e == 1 else ATENCAO if e == 2 else CRITICO,
                                    "Células extras que substituem as que estragam."))


def ler():
    """Todos os discos físicos, com os dados do SMART e a avaliação."""
    objs = _objetos()
    if not objs:
        return _ler_sysfs()
    blocos = {}
    for caminho, ifs in objs.items():
        b = ifs.get(I_BLOCK)
        if b and b.get("Drive", "/") != "/" and UD + ".Partition" not in ifs:
            blocos[b["Drive"]] = _bytes_texto(b.get("Device")).replace("/dev/", "")
    discos = []
    for caminho, ifs in sorted(objs.items(), key=lambda x: x[1].get(I_DRIVE, {}).get("SortKey", "")):
        dr = ifs.get(I_DRIVE)
        if dr is None or caminho not in blocos:
            continue
        dev = blocos[caminho]
        if dev.startswith(("loop", "zram", "sr", "ram")) or not dr.get("Size"):
            continue
        nvme = I_NVME in ifs or dev.startswith("nvme")
        rot = dr.get("RotationRate", -1)
        girando = rot > 0 or (rot == -1 and _ler(f"/sys/block/{dev}/queue/rotational") == "1")
        barramento = dr.get("ConnectionBus") or ""
        tipo = "NVMe" if nvme else _tipo_bloco(dev, girando, barramento)
        # eMMC soldado na placa usa o barramento "sdio" mas é interno; cartão SD e USB são externos
        externo = barramento in ("usb", "ieee1394") or tipo == "SD" or \
            (bool(dr.get("Removable")) and tipo not in ("eMMC",))
        d = _novo_disco(caminho, dev, tipo, dr.get("Model") or dr.get("Vendor") or dev, dr.get("Serial"),
                        dr.get("Revision"), dr.get("Size"), rot if rot and rot > 0 else None, externo)
        d["id"] = d["serial"] or caminho.rsplit("/", 1)[-1]
        if nvme:
            _ler_nvme(d, ifs, caminho)
        else:
            _ler_ata(d, ifs, caminho)
        if d["temp"] is None:
            _temperatura_sysfs(d)
        _comum(d)
        avaliar(d)
        discos.append(d)
    return discos


def _comum(d):
    itens = d["itens"]
    if d["tipo"] == "eMMC":
        _emmc(d)
    if d["temp"] is not None:
        t, al, cr = d["temp"], d["temp_alerta"], d["temp_critica"]
        nivel = CRITICO if cr and t >= cr else ATENCAO if al and t >= al else OK
        extra = f" (máxima já registrada {d['temp_max']} °C)" if d.get("temp_max") else ""
        ideal = "até 50 °C é o ideal para HD" if d["tipo"] == "HD" else "SSD trabalha bem até uns 70 °C"
        itens.insert(0, _item("temp", "Temperatura agora", f"{t} °C{extra}", nivel,
                              f"Alerta em {al} °C e limite em {cr} °C ({ideal}). Calor demais reduz a vida útil e "
                              "a velocidade. Ajuda: gabinete ventilado, sem poeira, dissipador no NVMe."))
    if d["horas"]:
        nivel = INFO if d["tipo"] == "HD" and d["horas"] > 40000 else OK
        itens.append(_item("horas", "Tempo ligado", duracao_horas(d["horas"]), nivel,
                           "Total de horas que o disco já passou ligado. HDs com mais de 40 mil horas (uns 4,5 anos "
                           "ligados direto) já são veteranos: mantenha o backup em dia." if d["tipo"] == "HD" else
                           "Total de horas que o disco já passou ligado."))
    if d["ciclos"] is not None:
        itens.append(_item("ciclos", "Vezes que foi ligado", milhar(d["ciclos"]), OK,
                           "Quantas vezes o disco recebeu energia (ligar o PC ou acordar da suspensão)."))
    if d["bruscos"] is not None:
        n, c = d["bruscos"], d["ciclos"] or 0
        nivel = ATENCAO if c and n > max(20, c * 0.2) else INFO if n else OK
        itens.append(_item("bruscos", "Desligamentos inesperados", milhar(n), nivel,
                           "Vezes em que a energia caiu sem o disco ser avisado: falta de luz, desligar no botão ou "
                           "travamento. Cada uma arrisca perder o que estava sendo gravado. Desligue sempre pelo "
                           "menu; um nobreak ajuda contra quedas de luz."))
    if d["escrito"]:
        itens.append(_item("escrito", "Total gravado", humano(d["escrito"]), OK,
                           "Tudo o que já foi gravado no disco na vida dele. É o que gasta um SSD."))
    if d["lido"]:
        itens.append(_item("lido", "Total lido", humano(d["lido"]), OK,
                           "Tudo o que já foi lido. Ler não gasta o SSD."))
    for p in _particoes(d["dev"]):
        nome = p["ponto"] or p["dev"]
        partes = [p["fs"] or "sem sistema de arquivos"]
        nivel, expl = OK, "Partição em ordem."
        if p["uso"] is not None:
            partes.append(f"{p['uso']}% usado" + (f", {humano(p['livre'])} livres" if p["livre"] is not None else ""))
            if p["uso"] >= 90 and p["fs"] not in ("vfat", "iso9660", "squashfs"):
                nivel = ATENCAO
                expl = ("Quase cheia. Com menos de 10% livre o SSD fica mais lento e gasta mais (tem menos espaço "
                        "para espalhar as gravações) e o HD fragmenta. A página Espaço em disco mostra o que ocupa.")
        if p["erros"]:
            partes.append(f"{p['erros']} erro(s) no sistema de arquivos")
            nivel = ATENCAO
            quando = time.strftime("%d/%m/%Y", time.localtime(p["ultimo_erro"])) if p["ultimo_erro"] else ""
            expl = (f"O ext4 encontrou dados inconsistentes{' (o último em ' + quando + ')' if quando else ''}. "
                    "Rode a verificação do disco: o Mint faz isso sozinho no próximo boot se você rodar "
                    "'sudo touch /forcefsck' e reiniciar.")
        elif p["erros"] == 0:
            partes.append("sem erros")
        if p["so_leitura"]:
            partes.append("montada só para leitura")
            nivel = CRITICO
            expl = ("O sistema travou a gravação nesta partição para não estragar mais nada, o que costuma "
                    "acontecer depois de erros no disco. Copie seus arquivos e reinicie.")
        p["nivel"] = nivel
        itens.append(_item("part:" + p["dev"], f"Partição {nome}", " · ".join(partes), nivel, expl))
        d.setdefault("particoes", []).append(p)
    erros = _erros_kernel(d["dev"])
    d["erros_kernel"] = erros or []
    if erros is None:
        itens.append(_item("kernel", "Erros do disco no sistema", "não deu para ler o registro do sistema", INFO,
                           "Para ver estes erros sem senha: no Mint e no Ubuntu o usuário precisa estar no grupo "
                           "adm; no Fedora, Arch e openSUSE, no grupo wheel ou systemd-journal. Distros sem "
                           "systemd não têm esse registro."))
    else:
        n = len(erros)
        itens.append(_item("kernel", "Erros do disco no sistema (30 dias)", "nenhum" if not n else f"{n} mensagem(ns)",
                           ATENCAO if n else OK,
                           "Erros de leitura, gravação ou travamentos que o Linux registrou sobre este disco. "
                           + ("Veja as últimas abaixo." if n else "Nenhum nos últimos 30 dias.")))


def avaliar(d):
    """Nível geral (o pior item), nota de 0 a 100 e um resumo em uma frase."""
    piores = [i for i in d["itens"] if i["nivel"] in (ATENCAO, CRITICO)]
    nivel = max((i["nivel"] for i in d["itens"]), key=lambda n: ORDEM[n], default=OK)
    nota = 100
    if d["vida"] is not None:
        nota = min(nota, d["vida"])
    if d.get("reserva") is not None and d.get("reserva_min") is not None:
        nota = min(nota, max(0, int(100 * (d["reserva"] - d["reserva_min"]) / max(1, 100 - d["reserva_min"]))))
    for i in d["itens"]:
        if i["nivel"] == CRITICO:
            nota = min(nota, 25)
        elif i["nivel"] == ATENCAO:
            nota = min(nota, 70) if i["chave"] not in ("temp",) and not i["chave"].startswith("part:") else min(nota, 85)
    if not d["smart"] and d["vida"] is None:
        nota = None
    sem_smart = not d["smart"] and d["vida"] is None
    d["nivel"], d["nota"] = nivel, nota
    if nivel == CRITICO:
        d["resumo"] = "Copie seus arquivos para outro lugar agora: " + "; ".join(
            f"{i['titulo'].lower()}: {i['valor']}" for i in piores if i["nivel"] == CRITICO)
    elif nivel == ATENCAO:
        d["resumo"] = "Funciona, mas fique de olho: " + "; ".join(
            f"{i['titulo'].lower()}: {i['valor']}" for i in piores)
    elif sem_smart and d.get("sem_udisks") and d["tipo"] in ("NVMe", "SSD", "HD"):
        d["resumo"] = ("Sem erros no sistema. A saúde completa (SMART) precisa do UDisks2, que não está rodando "
                       "nesta distro: veja abaixo como ligar.")
    elif sem_smart and d["tipo"] == "Virtual":
        d["resumo"] = "Disco de máquina virtual: sem erros no sistema."
    elif sem_smart:
        d["resumo"] = "Este disco não informa a saúde (comum em pendrives, cartões e cases USB)."
    elif d["tipo"] == "eMMC":
        d["resumo"] = "Tudo certo: sem erros e com vida útil de sobra." if (d["vida"] or 0) >= 50 else \
            "Sem erros, mas a vida útil já passou da metade."
    elif d["tipo"] == "HD":
        d["resumo"] = "Tudo certo: sem setores ruins e sem erros."
    else:
        d["resumo"] = "Tudo certo: sem erros e com vida útil de sobra." if (d["vida"] or 0) >= 50 else \
            "Sem erros, mas a vida útil já passou da metade."
    return d


# ================================================================ histórico e estimativa
def _historico():
    try:
        with open(HIST) as f:
            h = json.load(f)
        return h if isinstance(h, dict) else {}
    except (OSError, ValueError):
        return {}


def _salvar(h):
    os.makedirs(os.path.dirname(HIST), exist_ok=True)
    tmp = HIST + ".tmp"
    with open(tmp, "w") as f:
        json.dump(h, f)
    os.replace(tmp, HIST)


def registrar(discos):
    """Guarda um retrato por disco a cada 12 h (até ~1 ano), para medir o ritmo real de uso."""
    h = _historico()
    agora = int(time.time())
    mudou = False
    for d in discos:
        if not d["smart"]:
            continue
        reg = h.setdefault(d["id"], {})
        pontos = reg.setdefault("pontos", [])
        if pontos and agora - pontos[-1]["t"] < 12 * 3600:
            continue
        pontos.append({"t": agora, "horas": d["horas"], "escrito": d["escrito"], "lido": d["lido"],
                       "usado": d["usado"], "temp": d["temp"], "ruins": d["ruins"], "midia": d["erros_midia"],
                       "bruscos": d["bruscos"]})
        reg["pontos"] = pontos[-800:]
        reg["modelo"] = d["modelo"]
        mudou = True
    if mudou:
        try:
            _salvar(h)
        except OSError:
            pass


def estimativa(d):
    """Ritmo de uso e quanto o SSD ainda deve durar. {gb_dia, horas_dia, dias, tb_restante, anos} ou None."""
    pontos = _historico().get(d["id"], {}).get("pontos", [])
    res = {}
    if len(pontos) >= 2 and pontos[-1]["t"] - pontos[0]["t"] >= 2 * 86400:
        a, b = pontos[0], pontos[-1]
        dias = (b["t"] - a["t"]) / 86400
        res["dias"] = dias
        if a.get("escrito") and b.get("escrito"):
            res["gb_dia"] = max(0, (b["escrito"] - a["escrito"]) / 1e9 / dias)
        res["horas_dia"] = min(24, max(0, (b["horas"] - a["horas"]) / dias))
    usado, escrito = d.get("usado"), d.get("escrito")
    if d["tipo"] != "HD" and usado and escrito and usado >= 1:
        # cada 1% de desgaste custou mais ou menos isto de gravação
        por_ponto = escrito / usado
        res["tb_restante"] = max(0, (100 - usado) * por_ponto) / 1e12
        ritmo = res.get("gb_dia")
        if ritmo is None and d["horas"] >= 24:
            # sem histórico ainda: usa o ritmo por hora ligado, supondo 8 h por dia
            ritmo = escrito / 1e9 / d["horas"] * 8
            res["suposto"] = True
        if ritmo and ritmo > 0.05:
            res["gb_dia_usado"] = ritmo
            res["anos"] = res["tb_restante"] * 1000 / ritmo / 365
    return res or None


def ultimo_teste_velocidade(d):
    return _historico().get(d["id"], {}).get("velocidade")


# ================================================================ alertas para o login
def alertas_novos():
    """[(modelo, texto)] com problemas de atenção/críticos que ainda não foram avisados."""
    discos = ler()
    registrar(discos)
    h = _historico()
    novos = []
    for d in discos:
        reg = h.setdefault(d["id"], {})
        ja = set(reg.get("avisados", []))
        agora = {f"{i['chave']}={i['valor']}" for i in d["itens"] if i["nivel"] in (ATENCAO, CRITICO)}
        for i in d["itens"]:
            if i["nivel"] in (ATENCAO, CRITICO) and f"{i['chave']}={i['valor']}" not in ja:
                novos.append((d["modelo"], i["nivel"], f"{i['titulo']}: {i['valor']}"))
        reg["avisados"] = sorted(agora)
    try:
        _salvar(h)
    except OSError:
        pass
    return novos


# ================================================================ autoteste do próprio disco
NOME_TESTE = {"success": "passou", "inprogress": "rodando", "aborted": "cancelado", "interrupted": "interrompido",
              "fatal": "falhou", "fatal_error": "falhou", "error_unknown": "falhou", "error_electrical": "falha elétrica",
              "error_servo": "falha mecânica", "error_read": "erro de leitura", "error_handling": "falha (manuseio)",
              "known_seg_fail": "falhou (setor ruim)", "unknown_seg_fail": "falhou", "ctrl_reset": "interrompido",
              "ns_removed": "interrompido", "": "nunca rodou"}


def estado_teste(caminho, iface):
    """(status, % que falta) lido do UDisks (sem senha)."""
    _chamar(caminho, iface, "SmartUpdate", GLib.Variant("(a{sv})", ({},)))
    st = _chamar(caminho, "org.freedesktop.DBus.Properties", "Get",
                 GLib.Variant("(ss)", (iface, "SmartSelftestStatus")), "(v)")
    rest = _chamar(caminho, "org.freedesktop.DBus.Properties", "Get",
                   GLib.Variant("(ss)", (iface, "SmartSelftestPercentRemaining")), "(v)")
    return (st[0] if st else ""), (rest[0] if rest else -1)


def comando_teste(caminho, iface, tipo):
    """Linha de comando (para rodar com sudo) que inicia ou cancela o autoteste."""
    if tipo == "cancelar":
        return ["busctl", "call", UD, caminho, iface, "SmartSelftestAbort", "a{sv}", "0"]
    return ["busctl", "call", UD, caminho, iface, "SmartSelftestStart", "sa{sv}", tipo, "0"]


# ================================================================ teste de velocidade
def pasta_de_teste(d):
    """Uma pasta gravável que fica de verdade neste disco, com 2 GB livres (a casa, se estiver nele).
    Confere o dispositivo de cada pasta: ~/.cache e /tmp podem estar na RAM (tmpfs) por causa do app."""
    for p in d.get("particoes", []):
        if not p["ponto"] or p["so_leitura"] or p["fs"] in ("vfat", "iso9660", "squashfs", "swap") \
                or (p["livre"] or 0) < 2e9:
            continue
        try:
            alvo = os.stat(f"/dev/{p['dev']}").st_rdev
        except OSError:
            continue
        for pasta in (CASA, p["ponto"], os.path.join(p["ponto"], "home", os.environ.get("USER", ""))):
            try:
                if os.access(pasta, os.W_OK) and os.stat(pasta).st_dev == alvo:
                    return pasta
            except OSError:
                pass
    return None


def teste_velocidade(d, avisar=lambda etapa, frac: None, tamanho=512 * 1024 * 1024):
    """Grava e lê um arquivo de 512 MB direto no disco (sem o cache da RAM) e mede em MB/s."""
    pasta = pasta_de_teste(d)
    if not pasta:
        raise RuntimeError("Este disco não tem uma partição gravável com 2 GB livres para o teste.")
    os.makedirs(pasta, exist_ok=True)
    arq = os.path.join(pasta, f".otimizador-teste-velocidade-{os.getpid()}")
    bloco = 4 * 1024 * 1024
    buf = mmap.mmap(-1, bloco)
    buf.write(os.urandom(bloco))
    peq = mmap.mmap(-1, 4096)
    res = {}
    direto = getattr(os, "O_DIRECT", 0)
    try:
        # gravação sequencial
        avisar("Gravando 512 MB…", 0.05)
        fd = os.open(arq, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | direto, 0o600)
        try:
            t0 = time.monotonic()
            for i in range(tamanho // bloco):
                os.write(fd, buf)
                if i % 16 == 0:
                    avisar("Gravando 512 MB…", 0.05 + 0.3 * i / (tamanho // bloco))
            os.fsync(fd)
            res["grav_seq"] = tamanho / (time.monotonic() - t0) / 1e6
        finally:
            os.close(fd)
        # leitura sequencial
        avisar("Lendo 512 MB…", 0.4)
        fd = os.open(arq, os.O_RDONLY | direto)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            t0 = time.monotonic()
            lidos = 0
            while lidos < tamanho:
                n = os.readv(fd, [buf])
                if n <= 0:
                    break
                lidos += n
            res["leit_seq"] = lidos / (time.monotonic() - t0) / 1e6
        finally:
            os.close(fd)
        # leitura aleatória de 4 KB (o que mais pesa para abrir programas)
        avisar("Lendo pedacinhos espalhados (4 KB)…", 0.6)
        fd = os.open(arq, os.O_RDONLY | direto)
        try:
            n, t0 = 0, time.monotonic()
            while time.monotonic() - t0 < 3:
                os.preadv(fd, [peq], random.randrange(tamanho // 4096) * 4096)
                n += 1
            dt = time.monotonic() - t0
            res["leit_4k"], res["iops_leit"] = n * 4096 / dt / 1e6, n / dt
        finally:
            os.close(fd)
        # gravação aleatória de 4 KB
        avisar("Gravando pedacinhos espalhados (4 KB)…", 0.8)
        fd = os.open(arq, os.O_WRONLY | direto | getattr(os, "O_DSYNC", 0))
        try:
            n, t0 = 0, time.monotonic()
            while time.monotonic() - t0 < 2:
                os.pwritev(fd, [peq], random.randrange(tamanho // 4096) * 4096)
                n += 1
            dt = time.monotonic() - t0
            res["grav_4k"], res["iops_grav"] = n * 4096 / dt / 1e6, n / dt
        finally:
            os.close(fd)
    finally:
        try:
            os.unlink(arq)
        except OSError:
            pass
        buf.close()
        peq.close()
    res["t"] = int(time.time())
    res["direto"] = bool(direto)
    h = _historico()
    h.setdefault(d["id"], {})["velocidade"] = res
    try:
        _salvar(h)
    except OSError:
        pass
    avisar("Pronto", 1)
    return res


# referência de velocidade por tipo (leitura sequencial típica, mínimo esperado)
REFERENCIA = {"NVMe": ("NVMe: 1.500 a 7.000 MB/s, conforme o modelo e a conexão PCIe", 800, 15),
              "SSD": ("SSD SATA: 450 a 560 MB/s", 250, 8),
              "HD": ("HD: 80 a 250 MB/s", 50, 0.2)}


def veredito_velocidade(d, r):
    texto, minimo, minimo_4k = REFERENCIA.get(d["tipo"], ("", 0, 0))
    if d["externo"]:
        return texto + ". Disco externo: o cabo e a porta USB também limitam.", OK
    if r.get("leit_seq", 0) < minimo or r.get("leit_4k", 0) < minimo_4k:
        return (texto + ". Ficou abaixo do esperado: pode ser o disco quente, quase cheio, outro programa usando "
                "o disco agora ou o início de uma falha."), ATENCAO
    return texto + ". Dentro do esperado.", OK


if __name__ == "__main__":
    import sys
    if "--alertas" in sys.argv:
        for m, n, t in alertas_novos():
            print(n, m, t)
        sys.exit(0)
    for d in ler():
        print(f"== {d['modelo']} ({d['tipo']}, /dev/{d['dev']}): {NOME_NIVEL[d['nivel']]}, nota {d['nota']}")
        print("  ", d["resumo"])
        for i in d["itens"]:
            print(f"   [{i['nivel']:8}] {i['titulo']}: {i['valor']}")
        print("   estimativa:", estimativa(d))
