"""Control Center: teste de velocidade da internet, com histórico e o palpite de onde está o gargalo.

Mede contra o speed.cloudflare.com. O histórico fica só neste PC.
"""
import json
import os
import re
import subprocess
import threading
import time

ARQ = os.path.join(os.path.expanduser("~"), ".local", "share", "otimizador-mint", "velocidade.json")
GUARDAR = 100
SITE = "https://speed.cloudflare.com"


def historico():
    try:
        with open(ARQ) as f:
            h = json.load(f)
        return [x for x in h if isinstance(x, dict) and x.get("down")] if isinstance(h, list) else []
    except (OSError, ValueError):
        return []


def guardar(r):
    h = (historico() + [r])[-GUARDAR:]
    os.makedirs(os.path.dirname(ARQ), exist_ok=True)
    with open(ARQ + ".tmp", "w") as f:
        json.dump(h, f)
    os.replace(ARQ + ".tmp", ARQ)


def apagar_historico():
    try:
        os.remove(ARQ)
    except OSError:
        pass


def _baixar(n, mb=25):
    """Mb/s somados de n downloads ao mesmo tempo, ou None."""
    bytes_, erros = [], []

    def um():
        r = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{size_download} %{http_code}", "--max-time", "15",
                            f"{SITE}/__down?bytes={mb * 1000000}"], capture_output=True, text=True)
        p = r.stdout.split()
        (bytes_ if len(p) == 2 and p[1] == "200" else erros).append(float(p[0]) if p else 0)
    t0 = time.monotonic()
    ts = [threading.Thread(target=um) for _ in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return sum(bytes_) * 8 / 1e6 / max(time.monotonic() - t0, .05) if bytes_ else None


def _enviar(mb=5):
    r = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{speed_upload} %{http_code}", "--max-time", "20",
                        "--data-binary", "@-", f"{SITE}/__up"], input=os.urandom(mb * 1000000), capture_output=True)
    p = r.stdout.decode().split()
    return float(p[0]) * 8 / 1e6 if len(p) == 2 and p[1] == "200" else None


def medir(placa, gateway, ping, avisar=lambda t: None):
    """Faz o teste inteiro. placa: a que está em uso (de placas_rede); ping: a função ping_stats(host, n)."""
    avisar("Medindo o ping…")
    rot = ping(gateway, 10) if gateway else {}
    net = ping("1.1.1.1", 10)
    avisar("Medindo o download…")
    cheio = {}
    t = threading.Thread(target=lambda: cheio.update(ping("1.1.1.1", 12)))
    t.start()
    down = _baixar(1)
    if down and down > 120:          # uma conexão só não enche um link rápido
        down = max(down, _baixar(4) or 0)
    t.join()
    if not down:
        return None
    avisar("Medindo o upload…")
    up = _enviar()
    wifi = bool(placa.get("wifi"))
    link = placa.get("taxa") if wifi else placa.get("velocidade")
    return {"t": round(time.time()), "down": round(down, 1), "up": round(up, 1) if up else None,
            "ping": net.get("media"), "perda": net.get("perda"), "ping_cheio": cheio.get("media"),
            "rot": rot.get("media"), "rot_var": rot.get("variacao"), "rot_perda": rot.get("perda"), "wifi": wifi,
            "link": float(link) if re.fullmatch(r"[\d.]+", str(link or "")) else None,
            "sinal": int(placa["sinal"]) if re.fullmatch(r"-?\d+", str(placa.get("sinal") or "")) else None,
            "freq": int(placa["freq"]) if str(placa.get("freq") or "").isdigit() else None}


def veredito(r, plano=0, anteriores=()):
    """[(nível, frase)]: o que o resultado diz. nível: ok, atencao ou info."""
    v = []
    onde = "no Wi-Fi" if r["wifi"] else "no cabo"
    rot_ruim = (r.get("rot_perda") or 0) >= 5 and (r.get("rot_perda") or 0) < 100 or (r.get("rot") or 0) > 15
    lento = bool(plano) and r["down"] < plano * .7
    if r["wifi"]:
        perto_do_link = r.get("link") and r["down"] > r["link"] * .45       # o Wi-Fi entrega metade do que anuncia
        fraco = r.get("sinal") is not None and r["sinal"] < -70
        if fraco or rot_ruim:
            v.append(("atencao", "O trecho ruim é o Wi-Fi, entre este PC e o roteador"
                      + (f": o sinal está fraco ({r['sinal']} dBm)" if fraco else
                         ": até ele a resposta já demora ou se perde") + ". Chegue mais perto ou use o cabo."))
        elif perto_do_link and (lento or not plano):
            v.append(("atencao" if lento else "info", f"Você está perto do máximo que este Wi-Fi entrega (ligação de "
                      f"{r['link']:.0f} Mb/s)." + (" A rede de 5 GHz costuma ser bem mais rápida."
                                                   if (r.get("freq") or 9999) < 3000 else "")))
        elif lento:
            v.append(("atencao", f"Chegaram {r['down'] / plano * 100:.0f} % do seu plano com o Wi-Fi bom. Teste no cabo antes "
                      "de reclamar: se der igual, é a operadora."))
    else:
        if r.get("link") and r["link"] <= 100 and r["down"] > r["link"] * .85:
            v.append(("atencao", f"O cabo está ligado a {r['link']:.0f} Mb/s e é ele que limita. Um cabo Cat5e ou melhor, numa "
                      "porta gigabit, resolve."))
        elif rot_ruim:
            v.append(("atencao", "Até o roteador a resposta já demora ou se perde: confira o cabo e reinicie o roteador."))
        elif lento:
            v.append(("atencao", f"Chegaram {r['down'] / plano * 100:.0f} % do seu plano, {onde}: o problema está no roteador "
                      "ou na operadora. Repita em outro horário antes de ligar para ela."))
    if r.get("ping") and r.get("ping_cheio") and r["ping_cheio"] - r["ping"] > 80:
        v.append(("atencao", f"Com a internet ocupada o ping sobe de {r['ping']:.0f} para {r['ping_cheio']:.0f} ms: jogo e "
                  "chamada travam quando alguém baixa algo. Se o roteador tiver QoS ou SQM, ligue."))
    if (r.get("perda") or 0) >= 3 and not rot_ruim:
        v.append(("atencao", f"{r['perda']:.0f} % dos pacotes se perderam depois do roteador: é do lado da operadora."))
    iguais = sorted(a["down"] for a in anteriores if a.get("wifi") == r["wifi"])[-20:]
    if len(iguais) >= 4:
        meio = iguais[len(iguais) // 2]
        if r["down"] < meio * .6:
            v.append(("atencao", f"Bem abaixo do seu normal {onde}, que é {meio:.0f} Mb/s."))
    if not any(n == "atencao" for n, _t in v):
        v.insert(0, ("ok", f"Tudo certo: {r['down'] / plano * 100:.0f} % do seu plano." if plano else
                     "Nenhum problema encontrado. Informe a velocidade do seu plano para comparar."))
    return v
