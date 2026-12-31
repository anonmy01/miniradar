"""Tratamento das observações, intervalo de consulta e reprodução."""
import bisect
import math
import re
import time
from email.utils import parsedate_to_datetime


def numero(v, minimo=-1e8, maximo=1e8):
    return type(v) in (int, float) and minimo <= v <= maximo and math.isfinite(v)


def normalizar(resposta, agora, sem_posicao=None):
    itens = resposta.get("ac") if isinstance(resposta, dict) else None
    if not isinstance(itens, list):
        raise ValueError("Resposta de posições incompleta")
    instante = resposta.get("now")
    if numero(instante, 1e12, 1e14):
        instante /= 1000
    if not numero(instante, 1e9, agora + 30):
        instante = agora
    validos = {}
    reconhecidos = False
    for bruto in itens:
        if not isinstance(bruto, dict):
            continue
        h = bruto.get("hex")
        if not isinstance(h, str) or not re.fullmatch(r"~?[A-Za-z0-9]{1,12}", h):
            continue
        coordenadas = (numero(bruto.get("lat"), -90, 90)
                       and numero(bruto.get("lon"), -180, 180))
        idade = bruto.get("seen_pos", bruto.get("seen", 0))
        sem_pos = not coordenadas or not numero(idade, 0, 86400) or agora-instante+idade > 60
        if sem_pos and sem_posicao is not None:
            idade = bruto.get("seen")
            if coordenadas or numero(idade, 0, 86400): reconhecidos = True
            if not numero(idade, 0, 60) or agora-instante+idade > 60:
                continue
        elif not coordenadas:
            continue
        if not numero(idade, 0, 86400):
            continue
        a = dict(bruto, hex=h.lower(), hora=min(agora, instante - idade))
        a["seen_pos"] = agora - a["hora"]
        for k in ("flight", "r", "t", "category"):
            a[k] = bruto[k].strip()[:48] if isinstance(bruto.get(k), str) else ""
        for k in ("gs", "track", "alt_geom", "alt_baro", "baro_rate", "dbFlags"):
            if k == "alt_baro" and a.get(k) == "ground":
                continue
            if not numero(a.get(k)) or (k in ("gs", "dbFlags") and a[k] < 0):
                a[k] = None
        if a["track"] is not None:
            a["track"] %= 360
        if sem_pos and sem_posicao is not None:
            sem_posicao.append({k:a.get(k) for k in
                ("hex","hora","flight","r","t","type","alt_baro","alt_geom","category")})
            continue
        if a["hora"] > validos.get(a["hex"], {}).get("hora", -1):
            validos[a["hex"]] = a
    if itens and not validos and not reconhecidos:
        raise ValueError("Nenhuma posição válida na resposta")
    return list(validos.values())


INTERVALOS = (20, 30, 60, 90, 120, 0)


def intervalo(limite, segundos=20):
    """Zero distribui as consultas durante o dia inteiro."""
    return max(20, math.ceil(86400 / limite)) if segundos == 0 else segundos


def aguardar(valor, agora, padrao):
    try:
        return max(1, int(valor))
    except (TypeError, ValueError):
        try:
            return max(1, math.ceil(parsedate_to_datetime(valor).timestamp() - agora))
        except (TypeError, ValueError, OverflowError, AttributeError):
            return padrao


def interpolar(pontos, progresso):
    hora = pontos[0][0] + progresso * (pontos[-1][0] - pontos[0][0])
    i = max(1, min(len(pontos)-1, bisect.bisect_right(pontos, hora, key=lambda p: p[0])))
    a, b = pontos[i-1], pontos[i]
    f = (hora-a[0]) / max(.001, b[0]-a[0])
    rumo = a[5] or 0
    delta = ((b[5] if b[5] is not None else rumo) - rumo + 180) % 360 - 180
    return hora, a[1]+(b[1]-a[1])*f, a[2]+(b[2]-a[2])*f, (rumo+delta*f) % 360


def simulacao(destino, segundos):
    agora = time.time()
    itens = []
    for i, modelo in enumerate(("A320", "R44", "B738", "E195")):
        x = ((segundos * .12 + 10*i) % 40) - 20
        y = (i-1.5)*4
        la, lo = destino(x, y)
        itens.append(dict(hex=f"de000{i}", flight=f"DEMO{i+1}", t=modelo, lat=la,
                          lon=lo, gs=233, track=90, alt_baro=(31000, 1800, 13000, 8000)[i]))
    return normalizar({"ac": itens}, agora)
