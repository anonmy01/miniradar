"""Distâncias em km, rumos em radianos e coordenadas em graus."""
import math

def posicao(latitude, longitude, lat, lon):
    """Distância (km, haversine) e direção (radianos, 0 = norte) a partir de casa."""
    lat1, lon1, lat2, lon2 = map(math.radians, (latitude, longitude, lat, lon))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
    km = 6371.0 * 2 * math.asin(math.sqrt(h))
    y = math.sin(dlon) * math.cos(lat2)
    x = math.cos(lat1)*math.sin(lat2) - math.sin(lat1)*math.cos(lat2)*math.cos(dlon)
    return km, math.atan2(y, x)

def destino(latitude, longitude, leste, norte):
    """lat/lon do ponto a (leste, norte) km de casa: o inverso de posicao()."""
    d, rumo = math.hypot(leste, norte) / 6371.0, math.atan2(leste, norte)
    la1, lo1 = math.radians(latitude), math.radians(longitude)
    la2 = math.asin(math.sin(la1)*math.cos(d) + math.cos(la1)*math.sin(d)*math.cos(rumo))
    lo2 = lo1 + math.atan2(math.sin(rumo)*math.sin(d)*math.cos(la1), math.cos(d) - math.sin(la1)*math.sin(la2))
    return math.degrees(la2), math.degrees(lo2)

def mais_perto_no_trecho(latitude, longitude, lat1, lon1, lat2, lon2):
    """Menor distância (km) de casa ao trecho entre duas leituras, e a fração (0 a 1) onde ocorre."""
    def plano(la, lo):
        return ((lo - longitude) * 111.195 * math.cos(math.radians(latitude)), (la - latitude) * 111.195)
    x1, y1 = plano(lat1, lon1)
    x2, y2 = plano(lat2, lon2)
    dx, dy = x2 - x1, y2 - y1
    d2 = dx*dx + dy*dy
    f = max(0.0, min(1.0, -(x1*dx + y1*dy) / d2)) if d2 else 0.0
    return math.hypot(x1 + dx*f, y1 + dy*f), f

def cpa(latitude, longitude, a):
    """Ponto de maior aproximação em km, tempo em segundos e indicador de imobilidade."""
    km, ang = posicao(latitude, longitude, a["lat"], a["lon"])
    if a.get("track") is None or a.get("gs") is None:
        return km, None, None, False
    vel = (a.get("gs") or 0) * 1.852 / 3600                  # km/s
    if vel < 0.0006:                                         # ~2 km/h: parado
        return km, None, None, True
    E, N = km * math.sin(ang), km * math.cos(ang)
    rumo = math.radians(a.get("track") or 0)
    vE, vN = vel * math.sin(rumo), vel * math.cos(rumo)
    t = -(E*vE + N*vN) / (vel*vel)
    if t <= 0:
        return km, km, 0, False                              # afastando
    return km, math.hypot(E + vE*t, N + vN*t), t, False
