import json, math, os, queue, shutil, subprocess, sys, threading, time, urllib.request
import tkinter as tk
from tkinter import ttk, messagebox
import logging, tempfile
from logging.handlers import RotatingFileHandler
from pathlib import Path
from collections import Counter
import arquivo, dados, web, geometria, visual, cartografia
import voz, cores
from sinais import identificacao
from arquivo import gravar_seguro

DEMO = "--demo" in sys.argv
raiz = Path(__file__).resolve().parent
temporario = tempfile.TemporaryDirectory() if DEMO else None
pasta_script = temporario.name if DEMO else str(raiz)
pasta_dados = str(arquivo.pasta_ativa(Path(pasta_script)))
opcoes = {}
pendentes = set()
config_anterior = None
ultimo_txt = 0
txt_pendente = False
erro_disco = ""
banco = None
erro_gravacao = ""
replay_job = None


# ---------------- configuração ----------------
LAT, LON = -30.0, -51.0
centro_inicial = raiz / "centro.local.json"
if not DEMO and centro_inicial.is_file():
    LAT, LON = json.loads(centro_inicial.read_text(encoding="utf8"))
RAIO_NM = 55                        # raio de busca (milhas náuticas) ≈ 102 km
RASTRO_MAX = 30
MAX_POS = 240
FUNDO, GRADE, AVIAO, ALERTA, SOLO = visual.FUNDO, visual.BORDA, visual.OURO, "#ff6b6b", "#8a97a0"
RASTRO, TEXTO, EMERCOR, REPLAYCOR = "#2c5170", visual.TEXTO, "#ff922b", "#7fd8ff"
modo3d, foco = False, None
EMERGENCIA = {"7500": "sequestro", "7600": "falha de rádio", "7700": "emergência"}

# ---------------- estado ----------------
fila = queue.Queue()          # respostas da API de posições
fila_res = queue.Queue()      # respostas de rota/foto (threads auxiliares)
avioes, rastros, ultimaVez = [], {}, {}
sem_posicao = []
vistos, falaCooldown, sireneVistos = set(), {}, set()
anunciados = {}
ultima_notificacao = {}
selecionado, hover_hex = None, None
ultimo_ok, erro_dados = 0.0, ""

zoom = 1.0
cxG = cyG = rG = 0.0
rotaCache, fotoCache = {}, {}          # callsign -> rota | hex -> dict(url, bytes)
replay = None                          # {pontos, p, playing}
replayVel = 2                          # minutos de voo por segundo real
janela = None

# ---------------- histórico do dia (voos de hoje + replay) ----------------
data_local = lambda: time.strftime("%Y-%m-%d")
dia = data_local()
historico = {}                          # hex -> {primeiro, ultimo, callsign, modelo, matricula, minKm, maxAlt, maxVoz, pos}

def arquivo_historico(d): return os.path.join(pasta_dados, f"historico-{d}.json")

def carregar_historico():
    global historico
    try:
        with open(arquivo_historico(dia), encoding="utf-8") as f:
            historico = json.load(f)
    except FileNotFoundError:
        historico = {}
    except (OSError, ValueError):
        logging.exception("Falha ao ler o histórico diário")
        raise

def virar_o_dia_se_preciso():
    global dia, historico
    if data_local() != dia:
        dia = data_local()
        carregar_historico()

def registrar_avioes(lista):
    mudou = False
    for a in lista:
        agora = a["hora"]
        km = posicao(a["lat"], a["lon"])[0]
        v = (a.get("gs") or 0) * 1.852
        alt = a.get("alt_baro") if isinstance(a.get("alt_baro"), (int, float)) else a.get("alt_geom")
        rec = historico.setdefault(a["hex"], {"primeiro": agora, "minKm": km, "maxAlt": 0, "maxVoz": 0, "pos": []})
        rec["ultimo"] = agora
        rec["callsign"] = (a.get("flight") or "").strip() or rec.get("callsign") or a["hex"]
        rec["modelo"] = a.get("t") or rec.get("modelo") or ""
        rec["matricula"] = a.get("r") or rec.get("matricula") or ""
        rec["minKm"] = min(rec["minKm"], km)
        rec["maxAlt"] = max(rec["maxAlt"], alt or 0)
        rec["maxVoz"] = max(rec["maxVoz"], v)
        rec["pos"].append([agora, a["lat"], a["lon"], alt, round(v), a.get("track")])
        if len(rec["pos"]) > MAX_POS: rec["pos"].pop(0)
        mudou = True
    if mudou:
        caminho = arquivo_historico(dia)
        if banco is None: gravar_seguro(caminho,json.dumps(historico))
        else: banco.historico(caminho,historico,{a["hex"] for a in lista})

# ---------------- passagens (histórico permanente + .txt) ----------------
RAIO_HIST_KM = 100          # só entra no histórico quem chegar a menos disso
FIM_PASSAGEM = 600          # s sem ver o avião no raio = passagem encerrada

ARQ_TXT = os.path.join(pasta_script, "historico_radar.txt")
ARQ_FECHADAS = os.path.join(pasta_dados, "passagens.jsonl")
ARQ_ABERTAS = os.path.join(pasta_dados, "passagens-abertas.json")
fechadas, abertas = [], {}  # lista de passagens encerradas | hex -> passagem em andamento
anterior = {}               # hex -> (hora, lat, lon, alt_m) da última leitura
erro_hist = ""

modelos_registrados = set()
inicio_registros = float("inf")

def carregar_passagens():
    global abertas, inicio_registros
    modelos_registrados.clear()
    inicio_registros = float("inf")
    fechadas.clear()
    vistas = set()
    try:
        with open(ARQ_FECHADAS, encoding="utf-8") as f:
            for linha in f:
                try:
                    p = json.loads(linha)
                    arquivo.validar_passagem(p)
                    chave = (p["hex"], p["inicio"])
                except (ValueError, TypeError):
                    logging.warning("Registro inválido ignorado no histórico permanente")
                    continue                      # linha cortada: ignora só ela
                if chave not in vistas:
                    vistas.add(chave)
                    fechadas.append(p)
                    modelos_registrados.add(p["modelo"])
                    inicio_registros = min(inicio_registros, p["inicio"])
    except FileNotFoundError:
        pass
    try:
        with open(ARQ_ABERTAS, encoding="utf-8") as f:
            abertas = {h: p for h, p in json.load(f).items() if (h, p["inicio"]) not in vistas}
        for p in abertas.values(): arquivo.validar_passagem(p)
    except FileNotFoundError:
        abertas = {}

def altitude_m(a):
    """Altitude em metros. None se estiver no solo ou sem informação."""
    if a.get("alt_baro") == "ground": return None
    for campo in ("alt_baro", "alt_geom"):
        if isinstance(a.get(campo), (int, float)):
            return a[campo] * 0.3048
    return None

def mais_perto_no_trecho(lat1, lon1, lat2, lon2):
    return geometria.mais_perto_no_trecho(LAT, LON, lat1, lon1, lat2, lon2)

def fechar_antigas(agora):
    global inicio_registros
    for h, p in list(abertas.items()):
        if agora - p["fim"] <= FIM_PASSAGEM: continue
        if banco is None:
            with open(ARQ_FECHADAS, "a", encoding="utf-8") as f:
                f.write(json.dumps(p) + "\n")
        fechadas.append(abertas.pop(h))
        modelos_registrados.add(p["modelo"])
        inicio_registros = min(inicio_registros, p["inicio"])
        anterior.pop(h, None)

def registrar_passagens(lista, agora=None):
    global erro_hist, txt_pendente, ultimo_txt
    agora = agora or time.time()
    try:
        antes = len(fechadas)
        fechar_antigas(agora)
        for a in lista:
            idade = a.get("seen_pos") or 0
            if idade > 60: continue                # posição velha demais
            h, hora, alt = a["hex"], a["hora"], altitude_m(a)
            estimada = False
            ant = anterior.get(h)
            anterior[h] = (hora, a["lat"], a["lon"], alt)
            if a.get("alt_baro") == "ground": continue
            km, h_km, alt_km = posicao(a["lat"], a["lon"])[0], hora, alt
            if ant and 0 < hora - ant[0] <= 210 and ant[3] is not None:
                km_t, fr = mais_perto_no_trecho(ant[1], ant[2], a["lat"], a["lon"])
                if km_t < km and 0 < fr < 1:       # passou mais perto entre as duas leituras
                    km, h_km = km_t, ant[0] + (hora - ant[0]) * fr
                    estimada = True
                    if alt is not None: alt_km = ant[3] + (alt - ant[3]) * fr
            if km > RAIO_HIST_KM: continue
            p = abertas.get(h)
            if not p:
                p = abertas[h] = {"hex": h, "inicio": hora, "fim": hora, "callsign": h, "modelo": "",
                                  "matricula": "", "km": km, "h_km": h_km, "alt_km": alt_km,
                                  "alt_min": None, "h_alt": None, "estimada": estimada}
            p["fim"] = hora
            p["callsign"] = (a.get("flight") or "").strip() or p["callsign"]
            p["modelo"] = a.get("t") or p["modelo"]
            p["matricula"] = a.get("r") or p["matricula"]
            motivos = motivo_raro(a)
            p["mil"] = p.get("mil", False) or "militar" in motivos
            p["heli"] = p.get("heli", False) or "helicóptero" in motivos
            if km < p["km"]:
                p["estimada"] = estimada
                p["km"], p["h_km"], p["alt_km"] = km, h_km, alt_km
            if alt is not None and (p["alt_min"] is None or alt < p["alt_min"]):
                p["alt_min"], p["h_alt"] = alt, hora
        if lista or antes != len(fechadas) or erro_hist or erro_gravacao or not os.path.exists(ARQ_ABERTAS):
            if banco is None:
                gravar_seguro(ARQ_ABERTAS, json.dumps(abertas))
            else:
                novas = [json.dumps(p)+"\n" for p in fechadas[antes:]]
                banco.enviar("passagens",banco.passagens,ARQ_FECHADAS,ARQ_ABERTAS,novas,json.dumps(abertas))
            txt_pendente = True
        if txt_pendente and (agora - ultimo_txt >= 300 or antes != len(fechadas)):
            gravar_txt()
        erro_hist = ""
    except Exception as erro:
        logging.exception("Falha ao gravar passagens")
        erro_hist = str(erro)

def todas_passagens():
    return fechadas + list(abertas.values())

def fmt_km(v): return f"{v:.1f}".replace(".", ",") + " km"
def fmt_m(v): return "?" if v is None else f"{round(v):,}".replace(",", ".") + " m"
def dia_de(t): return time.strftime("%Y-%m-%d", time.localtime(t))
def fmt_data(t): return time.strftime("%d/%m/%Y", time.localtime(t))
def fmt_hora(t): return time.strftime("%H:%M", time.localtime(t))

def mais_proximas(lista): return sorted(lista, key=lambda p: p["km"])
def mais_baixas(lista):
    return sorted((p for p in lista if p["alt_min"] is not None), key=lambda p: p["alt_min"])

def linha_txt(p):
    return (f"{fmt_data(p['inicio']):<11} {fmt_hora(p['inicio'])}-{fmt_hora(p['fim'])}  "
            f"{p['callsign'][:9]:<9} {p['modelo'][:6]:<6} {p['matricula'][:9]:<9} "
            f"{fmt_km(p['km']):>9}  {fmt_m(p['alt_km']):>9}  {fmt_m(p['alt_min']):>9}")

def gravar_txt():
    global ultimo_txt, txt_pendente
    lista = fechadas + [p.copy() for p in abertas.values()]
    if banco is None: escrever_txt(lista)
    else: banco.enviar("relatório",escrever_txt,lista)
    ultimo_txt, txt_pendente = time.time(), False

def escrever_txt(lista):
    lista.sort(key=lambda p:p["inicio"])
    cab = (f"{'DATA':<11} {'HORÁRIO':<11}  {'VOO':<9} {'MODELO':<6} {'MATRÍCULA':<9} "
           f"{'MAIS PERTO':>9}  {'ALT. ALI':>9}  {'MAIS BAIXO':>9}")
    risco = "-" * len(cab)
    t = [f"HISTÓRICO DO MINI RADAR - raio de {RAIO_HIST_KM} km",
         f"Atualizado em {time.strftime('%d/%m/%Y %H:%M:%S')} - {len(lista)} passagens",
         "Altitude aproximada em relação ao nível do mar. ALT. ALI = altitude no ponto mais perto.", ""]
    for titulo, ranking in (("TOP 10 MAIS PRÓXIMOS", mais_proximas(lista)[:10]),
                            ("TOP 10 MAIS BAIXOS", mais_baixas(lista)[:10]),
                            ("TODAS AS PASSAGENS", lista)):
        t += [f"=== {titulo} ===", cab, risco] + [linha_txt(p) for p in ranking] + [""]
    gravar_seguro(ARQ_TXT, "\n".join(t), "utf-8-sig")   # -sig: acentos certos no Bloco de Notas

# ---------------- matemática ----------------
def posicao(lat, lon):
    return geometria.posicao(LAT, LON, lat, lon)

def cpa(a):
    return geometria.cpa(LAT, LON, a)

# ---------------- som / voz ----------------
def bip():
    try:
        if sys.platform == "win32":
            import winsound
            for _ in range(2):
                winsound.Beep(880, 130); time.sleep(0.04)
        else:
            janela.bell()
    except Exception:
        try: janela.bell()
        except Exception: pass

def sirene():
    try:
        if sys.platform == "win32":
            import winsound
            for _ in range(3):
                winsound.Beep(660, 160); winsound.Beep(990, 160)
        else:
            for _ in range(4): janela.bell(); time.sleep(0.15)
    except Exception:
        pass

CIAS = {"GLO": "Gol", "TAM": "Latam", "LAN": "Latam", "AZU": "Azul", "ARG": "Aerolíneas Argentinas",
        "CMP": "Copa", "TAP": "TAP", "PTB": "Voepass", "ARE": "Aerolitoral", "AAL": "American", "UAL": "United",
        "AFR": "Air France", "KLM": "KLM", "IBE": "Iberia", "SKU": "Sky", "JAT": "JetSmart", "TTL": "Total",
        "MWM": "Modern", "FBZ": "Flybondi", "UAE": "Emirates", "QTR": "Qatar", "DLH": "Lufthansa"}
MODELOS = {"A19N": "Airbus A319neo", "A20N": "Airbus A320neo", "A21N": "Airbus A321neo", "A319": "Airbus A319",
           "A320": "Airbus A320", "A321": "Airbus A321", "A332": "Airbus A330-200", "A333": "Airbus A330-300",
           "A359": "Airbus A350", "B737": "Boeing 737-700", "B738": "Boeing 737-800", "B38M": "Boeing 737 MAX 8",
           "B763": "Boeing 767", "B77W": "Boeing 777", "B788": "Boeing 787-8", "B789": "Boeing 787-9",
           "E190": "Embraer 190", "E195": "Embraer 195", "E295": "Embraer 195-E2", "AT72": "ATR 72",
           "AT76": "ATR 72-600", "C208": "Cessna Caravan", "C172": "Cessna 172", "PC12": "Pilatus PC-12",
           "C130": "Hércules C-130", "C30J": "Hércules C-130J", "E390": "Embraer KC-390", "C295": "Airbus C-295",
           "H60": "Helicóptero Black Hawk", "F5": "Caça F-5", "E314": "Super Tucano", "A124": "Antonov 124",
           "C17": "Boeing C-17", "B744": "Boeing 747-400", "B748": "Boeing 747-8", "A388": "Airbus A380",
           "A400": "Airbus A400M", "EC35": "Helicóptero EC135", "B06": "Helicóptero Bell 206",
           "A139": "Helicóptero AW139", "BE20": "King Air 200", "BE9L": "King Air 90", "AS50": "Helicóptero Esquilo", "R44": "Helicóptero R44"}

MODELOS.update({"C150":"Cessna 150", "C152":"Cessna 152", "C182":"Cessna 182",
                "C206":"Cessna 206", "PA28":"Piper PA-28", "PA34":"Piper Seneca",
                "SR22":"Cirrus SR22", "BE58":"Beechcraft Baron", "R22":"Robinson R22"})

def companhia(cs): return CIAS.get(cs[:3].upper(), "") if cs[3:4].isdigit() else ""
def modelo_extenso(t): return MODELOS.get(t, t or "modelo desconhecido")
ALFABETO = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "á bê cê dê é éfe gê agá i jota cá éle ême ene ó pê quê érre ésse tê u vê dáblio xis ípsilon zê".split()))
motor_voz = voz.Motor(lambda mensagem:fila_res.put(("voz",mensagem)))
fila_voz = motor_voz.fila

def nome_falado(cs):
    """GLO1234 -> 'Gol 1 2 3 4'; PT-ABC -> 'avião pê, tê, á, bê, cê'."""
    cia = companhia(cs)
    resto = cs[3:] if cia else cs
    letras = ", ".join(ALFABETO.get(c, c) for c in resto.upper() if c.isalnum())
    return f"{cia or 'avião'} {letras}"

def falar(txt, cs=None, prioridade=1):
    # A rota só complementa a fala quando já estiver disponível.
    motor_voz.agendar(txt + frase_rota(cs),prioridade=prioridade)

# ---------------- mapa de fundo (OpenStreetMap) ----------------
MAPA_KM = 100               # km para cada lado da sua casa
MAPA_PX, MAPA_ZOOM = 1600, 10
ARQ_MAPA = os.path.join(pasta_dados, "mapa.png")
mapa_base, mapa_cache = None, (None, None)     # imagem escurecida | (chave, PhotoImage)

def mercator(lat, lon):
    n = 256 * 2**MAPA_ZOOM
    return ((lon + 180) / 360 * n,
            (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)

def destino(leste, norte):
    return geometria.destino(LAT, LON, leste, norte)

def baixar_tile(x, y):
    from io import BytesIO
    from PIL import Image
    req = urllib.request.Request(f"https://tile.openstreetmap.org/{MAPA_ZOOM}/{x}/{y}.png",
                                 headers={"User-Agent": "mini-radar/1.0 (uso pessoal)"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return Image.open(BytesIO(r.read())).convert("RGB")

def montar_mapa():
    """Baixa os pedaços uma única vez e monta a imagem na mesma projeção do radar."""
    from PIL import Image
    n = 32                                   # malha de 32x32 para corrigir a projeção
    passo = MAPA_PX // n
    km = lambda px: px / MAPA_PX * 2 * MAPA_KM - MAPA_KM
    nos = {(i, j): mercator(*destino(km(i*passo), -km(j*passo))) for i in range(n+1) for j in range(n+1)}
    x0 = int(min(p[0] for p in nos.values()) // 256); x1 = int(max(p[0] for p in nos.values()) // 256)
    y0 = int(min(p[1] for p in nos.values()) // 256); y1 = int(max(p[1] for p in nos.values()) // 256)
    mosaico = Image.new("RGB", ((x1-x0+1)*256, (y1-y0+1)*256))
    for x in range(x0, x1+1):
        for y in range(y0, y1+1):
            mosaico.paste(baixar_tile(x, y), ((x-x0)*256, (y-y0)*256))
            time.sleep(0.2)                  # sem pressa: respeita o servidor gratuito
    malha = []
    for i in range(n):
        for j in range(n):
            quad = []
            for no in ((i, j), (i, j+1), (i+1, j+1), (i+1, j)):
                quad += [nos[no][0] - x0*256, nos[no][1] - y0*256]
            malha.append(((i*passo, j*passo, (i+1)*passo, (j+1)*passo), quad))
    img = mosaico.transform((MAPA_PX, MAPA_PX), Image.MESH, malha, Image.BILINEAR)
    img.save(ARQ_MAPA + ".tmp", "PNG")
    os.replace(ARQ_MAPA + ".tmp", ARQ_MAPA)

def mapa_demo():
    """Usa o mapa já disponível, deslocado para o centro fictício, sem baixar nada."""
    from PIL import Image
    pasta = arquivo.pasta_ativa(raiz)
    caminho = pasta / "mapa.png"
    centro = pasta / "casa.json"
    if not centro.exists(): centro = centro_inicial
    if not caminho.is_file() or not centro.is_file(): return None
    origem = json.loads(centro.read_text(encoding="utf8"))
    km,angulo = geometria.posicao(*origem,LAT,LON)
    if km>MAPA_KM*.7: return None
    fator = MAPA_PX/(2*MAPA_KM)
    dx,dy = fator*km*math.sin(angulo),-fator*km*math.cos(angulo)
    with Image.open(caminho) as img:
        return img.convert("RGB").transform((MAPA_PX,MAPA_PX),Image.EXTENT,
            (dx,dy,dx+MAPA_PX,dy+MAPA_PX),Image.BILINEAR,fillcolor=(242,239,233))


def preparar_mapa():
    try:
        from PIL import Image
    except ImportError:
        fila_res.put(("aviso", "Para ver o mapa instale o Pillow: abra pelo iniciar_radar.bat"))
        return
    try:
        if DEMO:
            img = mapa_demo()
            if img is None: return
        else:
            if not os.path.exists(ARQ_MAPA): montar_mapa()
            img = Image.open(ARQ_MAPA).convert("RGB")
        paleta = cores.mapa()
        fila_res.put(("mapa", paleta, cartografia.noturno(img, paleta)))
    except Exception as erro:
        fila_res.put(("aviso", f"não consegui carregar o mapa: {erro}"))

def desenhar_mapa(w, h, km_por_px):
    global mapa_cache
    if mapa_base is None or not var_mapa.get(): return
    from PIL import Image, ImageTk
    chave = (w,h,cxG,cyG,round(km_por_px,6),id(mapa_base))
    if mapa_cache[0] != chave:
        e = MAPA_PX / (2 * MAPA_KM)             # pixels da imagem por km
        passo = km_por_px * e
        x0, y0 = MAPA_PX/2 - cxG*passo, MAPA_PX/2 - cyG*passo
        recorte = mapa_base.transform((w, h), Image.EXTENT, (x0,y0,x0+w*passo,y0+h*passo),
                                      Image.BILINEAR, fillcolor=FUNDO)
        mapa_cache = (chave, ImageTk.PhotoImage(recorte))
    tela.create_image(0, 0, image=mapa_cache[1], anchor="nw")
    tela.create_text(w-6, h-6, anchor="se", fill=TEXTO, font=("TkDefaultFont", 8),
                     text="© OpenStreetMap contributors")

# ---------------- busca na API ----------------
CIDADES = {"POA": "Porto Alegre", "CGH": "São Paulo, Congonhas", "GRU": "São Paulo, Guarulhos", "VCP": "Campinas",
           "GIG": "Rio de Janeiro, Galeão", "SDU": "Rio de Janeiro, Santos Dumont", "BSB": "Brasília",
           "CWB": "Curitiba", "FLN": "Florianópolis", "CNF": "Belo Horizonte", "SSA": "Salvador", "REC": "Recife",
           "FOR": "Fortaleza", "BEL": "Belém", "MAO": "Manaus", "CXJ": "Caxias do Sul", "PFB": "Passo Fundo",
           "XAP": "Chapecó", "NVT": "Navegantes", "JOI": "Joinville", "IGU": "Foz do Iguaçu", "GYN": "Goiânia",
           "EZE": "Buenos Aires", "AEP": "Buenos Aires", "MVD": "Montevidéu", "SCL": "Santiago", "LIM": "Lima"}
rotaNomes = {}              # callsign -> (cód. origem, cidade, cód. destino, cidade) ou None

def obter_rota(cs):
    if DEMO: return None
    if cs in rotaNomes: return rotaNomes[cs]
    try:
        req = urllib.request.Request(f"https://api.adsbdb.com/v0/callsign/{cs}",
                                     headers={"User-Agent": "mini-radar", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            fr = (json.load(r).get("response") or {}).get("flightroute")
    except Exception as erro:
        if getattr(erro, "code", 0) == 404: rotaNomes[cs] = None      # rota desconhecida
        return None                                                   # outro erro: tenta depois
    rota = []
    for ponta in ("origin", "destination"):
        p = (fr or {}).get(ponta) or {}
        cod = p.get("iata_code")
        rota += [cod, CIDADES.get(cod) or p.get("municipality") or p.get("name") or cod]
    rotaNomes[cs] = tuple(rota) if rota[0] and rota[2] else None
    return rotaNomes[cs]

def frase_rota(cs):
    r = rotaNomes.get(cs) if cs else None
    return f" Rota: de {r[1]} para {r[3]}." if r else ""

def buscar_rota(cs):
    r = obter_rota(cs)
    if r:
        fila_res.put(("rota", cs, f"{r[0]} {r[1]}", f"{r[2]} {r[3]}"))
    else:
        fila_res.put(("rota", cs, "", ""))

def baixar(url):
    req = urllib.request.Request(url, headers={"User-Agent": "mini-radar/1.0 (uso pessoal)"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read()

def buscar_foto(hex_):
    """Tenta a adsbdb (fotos do airport-data.com) e, se não houver, a planespotters."""
    try:
        foto_ = json.loads(baixar(f"https://api.adsbdb.com/v0/aircraft/{hex_}"))["response"]["aircraft"]
        for campo in ("url_photo", "url_photo_thumbnail"):
            if foto_.get(campo):
                fila_res.put(("foto", hex_, baixar(foto_[campo]), "airport-data.com"))
                return
    except Exception:
        pass
    try:
        f = json.loads(baixar(f"https://api.planespotters.net/pub/photos/hex/{hex_}"))["photos"][0]
        img = f.get("thumbnail_large") or f.get("thumbnail")
        url = img["src"] if isinstance(img, dict) else img      # o endereço vem dentro de "src"
        fila_res.put(("foto", hex_, baixar(url), f"{f.get('photographer') or '?'}, planespotters.net"))
    except Exception:
        fila_res.put(("foto", hex_, None, ""))    # nenhuma fonte tem foto

# ---------------- interface ----------------
def construir_interface():
    global janela
    janela = tk.Tk()
    janela.title("Mini Radar" + ("  •  DEMONSTRAÇÃO" if DEMO else ""))
    janela.geometry(f"{min(1540, janela.winfo_screenwidth()-30)}x{min(920, janela.winfo_screenheight()-85)}")
    janela.report_callback_exception = erro_interface
    janela.configure(bg=FUNDO)
    visual.montar(sys.modules[__name__])

    # eventos
    tela.bind("<Button-1>", clicar)
    tela.bind("<Motion>", passar_mouse)
    tela.bind("<Leave>", sair_radar)
    tela.bind("<Double-Button-1>", lambda e: resetar_zoom())
    tela.bind("<Button-4>", lambda e: rolar_zoom(1.15))
    tela.bind("<Button-5>", lambda e: rolar_zoom(0.87))
    tela.bind("<MouseWheel>", lambda e: rolar_zoom(1.15 if e.delta > 0 else 0.87))
    janela.bind("<plus>", lambda e: dar_zoom(1.15))
    janela.bind("<minus>", lambda e: dar_zoom(0.87))
    janela.bind("<KP_Add>", lambda e: dar_zoom(1.15))
    janela.bind("<KP_Subtract>", lambda e: dar_zoom(0.87))
    janela.bind("<Escape>", lambda e: limpar_selecao())
    tela.bind("<Configure>", redimensionou, add="+")

# ---------------- zoom ----------------
def dar_zoom(fator):
    global zoom
    zoom = min(6.0, max(1.0, zoom * fator))
    desenhar()

def rolar_zoom(fator):
    # Agrupa os passos recebidos em sequência antes de reprojetar o mapa.
    tela.fator_zoom = getattr(tela,"fator_zoom",1)*fator
    if getattr(tela,"zoom_job",None): return
    def aplicar():
        f = tela.fator_zoom
        tela.fator_zoom, tela.zoom_job = 1,None
        dar_zoom(f)
    tela.zoom_job = janela.after(45,aplicar)

def resetar_zoom():
    global zoom, foco
    if getattr(tela,"zoom_job",None):
        janela.after_cancel(tela.zoom_job)
        tela.fator_zoom, tela.zoom_job = 1,None
    zoom, foco = 1.0, None
    atualizar_painel()
    if replay: desenhar()

def redimensionou(_):
    if getattr(tela,"resize_job",None): janela.after_cancel(tela.resize_job)
    tela.resize_job = janela.after(75,desenhar)

# ---------------- desenho ----------------
def desenhar():
    cartografia.desenhar(sys.modules[__name__])


def aviao_em(x, y):
    alvos = getattr(tela,"alvos",{})
    dist, chave = min(((math.hypot(x-px,y-py),k) for k,(px,py) in alvos.items()), default=(16,None))
    return chave if dist<=16 else None

def achar(hex_):
    return next((a for a in avioes if a["hex"] == hex_), None)

def clicar(e):
    tela.focus_set()
    if janela.ajustes.winfo_manager():
        janela.ajustes.place_forget()
        return
    chave = aviao_em(e.x,e.y)
    visual.selecionar(sys.modules[__name__],None if chave==selecionado else chave)

def passar_mouse(e):
    global hover_hex
    novo = aviao_em(e.x, e.y)
    if novo == hover_hex: return
    hover_hex = novo
    if hover_hex:
        a = achar(hover_hex)
        if a: status.config(text=info_aviao(a))
    else:
        status.config(text=texto_status())
    desenhar()

def sair_radar(_):
    global hover_hex
    hover_hex = None
    status.config(text=texto_status())
    desenhar()

def limpar_selecao():
    global selecionado, foco
    janela.ajustes.place_forget()
    selecionado = foco = None
    parar_replay()
    atualizar_painel()

def previsao_aproximacao(a):
    km, cpaKm, cpaT, estatico = cpa(a)
    if estatico: return "parado/pairando"
    if cpaKm is None: return "previsão indisponível"
    if cpaT == 0: return "afastando de você"
    return f"mín de {fmt_km(cpaKm)} em {max(1, round(cpaT/60))} min"

def info_aviao(a):
    km, _ = posicao(a["lat"],a["lon"])
    alt = "no solo" if a.get("alt_baro") == "ground" else "altitude " + fmt_m(altitude_m(a))
    vel = (a.get("gs") or 0) * 1.852
    taxa = a.get("baro_rate") or 0
    if altitude_m(a) is not None:
        alt += " (barométrica)" if isinstance(a.get("alt_baro"), (int,float)) else " (geométrica)"
    rumo = "?" if a.get("track") is None else f"{a['track']:.0f}°"
    prev = previsao_aproximacao(a)
    extra = f"  |  ⚠ {EMERGENCIA[str(a.get('squawk'))]}" if str(a.get("squawk")) in EMERGENCIA else ""
    return (f"{(a.get('flight') or a['hex']).strip()} ({a.get('r', '?')}, {a.get('t') or '?'})  |  "
            f"{fmt_km(km)}  |  {prev}  |  {alt}  |  {vel:.0f} km/h  |  rumo {rumo}  |  "
            f"{'subindo' if taxa > 100 else 'descendo' if taxa < -100 else 'nível'}{extra}")

def texto_status():
    global erro_dados
    idade = f"{time.time()-ultimo_ok:.0f} s atrás" if ultimo_ok else "..."
    avisos = [f"⚠ {(a.get('flight') or a['hex']).strip()}: {EMERGENCIA[str(a.get('squawk'))]}"
              for a in avioes if str(a.get("squawk")) in EMERGENCIA]
    base = f"{len(avioes)} na região   ·   Roda para zoom   ·   Duplo clique para voltar   ·   Esc para limpar"
    if erro_dados: return "⚠ sem dados: " + erro_dados
    if erro_disco or erro_gravacao: return "⚠ erro ao salvar: " + (erro_disco or erro_gravacao)
    if erro_hist: return "⚠ erro ao salvar o histórico: " + erro_hist
    return "  ||  ".join(avisos) if avisos else base

# ---------------- painel lateral ----------------
def atualizar_resumo():
    ar = sorted((a for a in avioes if a.get("alt_baro") != "ground"), key=lambda a: posicao(a["lat"], a["lon"])[0])
    nome = identificacao
    lbl_total.config(text=str(len(ar)))
    lbl_perto.config(text=fmt_km(posicao(ar[0]["lat"],ar[0]["lon"])[0]) if ar else "–")
    hoje = mais_proximas([p for p in todas_passagens() if fmt_data(p["inicio"]) == fmt_data(time.time())])
    lbl_hoje.config(text=str(len(hoje)))
    lbl_recorde.config(text=f"Recorde de hoje · {hoje[0]['callsign']} · {fmt_km(hoje[0]['km'])}" if hoje else "")
    termo = busca_atual.get().strip().casefold()
    ar = [a for a in ar if termo in " ".join(str(a.get(k) or "") for k in ("flight","hex","r","t")).casefold()
          or termo in modelo_extenso(a.get("t")).casefold()]
    if ordem_atual.get() == "Altitude":
        ar.sort(key=lambda a: (altitude_m(a) is None, altitude_m(a)))
    elif ordem_atual.get() == "Velocidade":
        ar.sort(key=lambda a: -(a.get("gs") or 0))
    ids_lista[:] = [a["hex"] for a in ar]
    tv = lista_perto
    for chave in tv.get_children():
        if chave not in ids_lista: tv.delete(chave)
    if not ar:
        tv.insert("","end",iid="vazio",values=("Sem voos",),tags=("vazio",))
    for i,a in enumerate(ar):
        chave = a["hex"]
        valores = ("  "+nome(a),a.get("t") or "—",fmt_km(posicao(a["lat"],a["lon"])[0]),fmt_m(altitude_m(a)))
        if not tv.exists(chave): tv.insert("","end",iid=chave)
        tv.item(chave,values=valores,tags=("par" if i%2==0 else "impar",))
        tv.move(chave,"",i)
    marcar_lista()


def marcar_lista():
    chave = (selecionado,) if selecionado in ids_lista else ()
    if lista_perto.selection()!=chave:
        lista_perto.selection_set(*chave)
        if chave: lista_perto.see(selecionado)


def atualizar_painel():
    if replay: return
    a = achar(selecionado) if selecionado else None
    marcar_lista()
    visual.detalhes(sys.modules[__name__],a)
    if a and not DEMO:
        cs = (a.get("flight") or "").strip()
        if cs and cs not in rotaCache and ("rota",cs) not in pendentes:
            pendentes.add(("rota",cs))
            threading.Thread(target=buscar_rota,args=(cs,),daemon=True).start()
        mostrar_foto(a["hex"])
    desenhar()


def mostrar_foto(hex_):
    if hex_ not in fotoCache and ("foto",hex_) not in pendentes:
        pendentes.add(("foto",hex_))
        threading.Thread(target=buscar_foto,args=(hex_,),daemon=True).start()
    visual.foto(sys.modules[__name__])

# ---------------- alertas inteligentes ----------------
def notificar(titulo, msg):
    """Aviso no canto da tela do Windows (aparece mesmo com o radar minimizado)."""
    if DEMO or sys.platform != "win32": return
    t, m = titulo.replace("'", "''"), msg.replace("'", "''")
    cmd = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
           "$n = New-Object System.Windows.Forms.NotifyIcon; $n.Icon = [System.Drawing.SystemIcons]::Information; "
           f"$n.Visible = $true; $n.ShowBalloonTip(8000, '{t}', '{m}', 'Info'); Start-Sleep 9; $n.Dispose()")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-Command", cmd], creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception:
        logging.exception("Falha ao mostrar notificação")

vistos_baixos = set()

GIGANTES = {"A124", "A225", "C5M", "C17", "A400", "IL76", "B741", "B742", "B743", "B744", "B748", "BLCF",
            "A3ST", "A337", "A388", "MD11"}
HELICOPTEROS = {"AS50", "AS55", "AS65", "EC20", "EC30", "EC35", "EC45", "EC55", "EC25", "H60", "A109", "A119",
                "A139", "R22", "R44", "R66", "B06", "B407", "B412", "B429", "S76", "UH1"}
raros_avisados = set()

def motivo_raro(a):
    """Lista do que torna esta aeronave especial (vazia = comum)."""
    t, motivos = a.get("t") or "", []
    if int(a.get("dbFlags") or 0) & 1: motivos.append("militar")
    if a.get("category") == "A7" or t in HELICOPTEROS: motivos.append("helicóptero")
    if t in GIGANTES: motivos.append("avião gigante")
    # modelo inédito: só depois de 3 dias de histórico, senão tudo seria novidade
    if t and fechadas and time.time() - inicio_registros > 3 * 86400:
        if t not in modelos_registrados and \
           not any(p["modelo"] == t and h != a["hex"] for h, p in abertas.items()):
            motivos.append("modelo inédito")
    return motivos

def avisar_com_rota(titulo, msg, cs):
    def tarefa():
        r = obter_rota(cs) if cs else None
        fila_res.put(("notificar", titulo, msg + (f". {r[1]} ➜ {r[3]}" if r else "")))
    threading.Thread(target=tarefa, daemon=True).start()

def avisar_raros():
    if not var_raros.get(): return
    for a in avioes:
        if a.get("alt_baro") == "ground": continue
        km, ang = posicao(a["lat"], a["lon"])
        if km > RAIO_HIST_KM: continue
        novos = [m for m in motivo_raro(a) if (a["hex"], m) not in raros_avisados]
        if not novos: continue
        raros_avisados.update((a["hex"], m) for m in novos)
        cs = (a.get("flight") or "").strip()
        tipo, modelo = ", ".join(novos), modelo_extenso(a.get("t"))
        if var_notif.get():
            avisar_com_rota(f"★ Raro: {tipo}", f"{modelo} {cs} a {fmt_km(km)}", cs)
        if var_voz.get():
            falar(f"Atenção, aeronave especial: {tipo}. {modelo}, a {round(km)} quilômetros.", cs)

def avisar():
    global vistos, vistos_baixos, anunciados
    agora = time.time()
    perto, baixos, detalhes = set(), set(), {}
    for a in avioes:
        if a.get("alt_baro") == "ground": continue
        km, cpaKm, cpaT, estatico = cpa(a)
        dentro = km <= alerta.get()
        vai_chegar = (not estatico and cpaKm is not None and cpaT > 0
                      and cpaKm <= alerta.get() and cpaT <= 900)
        if not (dentro or vai_chegar): continue
        perto.add(a["hex"])
        detalhes[a["hex"]] = (km, 0) if dentro else (cpaKm, cpaT)
        alt = altitude_m(a)
        if var_baixo.get() and alt is not None and alt <= altura.get():
            baixos.add(a["hex"])
    novos_baixos = baixos - vistos_baixos
    novos = (perto - vistos) | novos_baixos
    if novos:
        if sys.platform=="win32": threading.Thread(target=bip,daemon=True).start()
        else: bip()
    # O sinal de entrada no raio é distinto da previsão. Um alerta durante o
    # silêncio ou com a voz desligada não deve consumir a vez da fala.
    habilitado = var_voz.get() and not motor_voz.silencio()
    atuais = {h:(h in baixos,detalhes[h][1]==0) for h in perto} if habilitado else {}
    falar_agora = set()
    for h,(baixo,dentro) in atuais.items():
        anterior = anunciados.get(h)
        entrou = dentro and anterior is not None and not anterior[1]
        if anterior is None or (baixo and not anterior[0]) or entrou:
            intervalo = 45 if entrou else 300
            if agora-falaCooldown.get((h,baixo),0)>intervalo:
                falar_agora.add(h)
    anunciados = atuais
    for hex_ in sorted(novos|falar_agora,key=lambda h:(h not in baixos,detalhes[h][0])):
        a = achar(hex_)
        if not a: continue
        baixo = hex_ in baixos
        cs = identificacao(a)
        dist, t = detalhes[hex_]
        onde = f"vai passar a {fmt_km(dist)} em {max(1, round(t/60))} min" if t else f"está a {fmt_km(dist)}"
        titulo = "Avião baixo" if baixo else "Avião perto"
        if hex_ in novos and var_notif.get() and agora-ultima_notificacao.get((hex_,baixo),0)>300:
            ultima_notificacao[(hex_,baixo)] = agora
            avisar_com_rota(titulo, f"{companhia(cs)} {cs} {onde}, altitude {fmt_m(altitude_m(a))}".strip(), cs)
        if hex_ in falar_agora:
            falaCooldown[(hex_,baixo)] = agora
            km_txt = (f"{round(dist*1000)} metros" if dist<1 else
                      f"{dist:.1f}".replace(".",",").removesuffix(",0") +
                      (" quilômetro" if round(dist,1)==1 else " quilômetros"))
            minutos = max(1, round(t/60)) if t else 0
            falado = (f"vai passar a {km_txt}, em {minutos} minuto{'s' if minutos > 1 else ''}"
                      if t else f"está a {km_txt}")
            falar(f"{titulo}. {nome_falado(cs)}, {falado}.", cs, prioridade=0)
    avisar_raros()
    for a in avioes:                     # sirene só para emergência nova
        if str(a.get("squawk")) in EMERGENCIA and a["hex"] not in sireneVistos:
            sireneVistos.add(a["hex"])
            if sys.platform=="win32": threading.Thread(target=sirene,daemon=True).start()
            else: sirene()
            aviso = f"{(a.get('flight') or a['hex']).strip()}: {EMERGENCIA[str(a.get('squawk'))]}"
            status.config(text="⚠ EMERGÊNCIA: " + aviso)
            if var_notif.get(): notificar("Emergência", aviso)
    sireneVistos.intersection_update({a["hex"] for a in avioes if str(a.get("squawk")) in EMERGENCIA})
    vistos, vistos_baixos = perto, baixos

# ---------------- replay ----------------
def iniciar_replay(passagem=None):
    global replay, t_replay_ant
    if passagem:
        pts = banco.pontos(passagem)
        nome = passagem["callsign"] + " " + fmt_data(passagem["inicio"])
    else:
        if not selecionado: return
        pts = list((historico.get(selecionado) or {}).get("pos") or [])
        nome = (historico.get(selecionado) or {}).get("callsign", selecionado)
        for i in range(len(pts)-1,0,-1):
            if pts[i][0]-pts[i-1][0] > FIM_PASSAGEM:
                pts = pts[i:]
                break
    if len(pts) < 2:
        messagebox.showinfo("Replay", "Esta passagem ainda não tem dois pontos disponíveis.")
        return
    if replay: parar_replay()
    replay = {"pontos": pts, "p": 0.0, "playing": True, "nome": nome}
    global foco
    foco = None
    visual.detalhes(sys.modules[__name__],None)
    janela.resumo.place_forget()
    frame_replay.pack(side="left",after=b_replay)
    b_replay.config(state="disabled")
    b_replay_play.config(text="⏸")
    t_replay_ant = time.monotonic()
    laco_replay()
    janela.lift()

def replay_play_pause():
    if replay:
        replay["playing"] = not replay["playing"]
        b_replay_play.config(text="⏸" if replay["playing"] else "▶")

def replay_vel_troca():
    global replayVel
    replayVel = {1: 2, 2: 4, 4: 8, 8: 1}.get(replayVel, 2)
    b_replay_vel.config(text=f"×{replayVel} min/s")

def parar_replay():
    global replay, replay_job
    if replay_job: janela.after_cancel(replay_job)
    replay_job = None
    replay = None
    frame_replay.pack_forget()
    if tela.winfo_width()>=535: janela.resumo.place(relx=.5,rely=1,y=-32,anchor="s")
    b_replay.config(state="normal")
    atualizar_painel()
    desenhar()

def laco_replay():
    global t_replay_ant, replay_job
    if not replay: return
    agora = time.monotonic()
    dt = agora - t_replay_ant
    t_replay_ant = agora
    if replay["playing"] and len(replay["pontos"]) > 1:
        dur_min = max((replay["pontos"][-1][0] - replay["pontos"][0][0]) / 60, 0.1)
        replay["p"] = (replay["p"] + dt * replayVel / dur_min) % 1.0
        desenhar()
    replay_job = janela.after(180 if opcoes.get("economia") else 80, laco_replay)

# ---------------- janela de histórico ----------------
def abrir_txt():
    try:
        if txt_pendente or not os.path.exists(ARQ_TXT): gravar_txt()
        banco.esperar()
        if sys.platform == "win32": os.startfile(ARQ_TXT)
        else: subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", ARQ_TXT])
    except Exception as erro:
        status.config(text=f"não consegui abrir o .txt: {erro}")

def abrir_hoje():
    win = tk.Toplevel(janela)
    win.title("📊 Histórico de passagens")
    win.geometry("900x520")
    win.configure(bg=FUNDO)

    topo = tk.Frame(win, bg=FUNDO); topo.pack(fill="x", padx=8, pady=8)
    tk.Label(topo, text="🔎 voo, modelo ou matrícula:", bg=FUNDO, fg=TEXTO).pack(side="left")
    busca = tk.StringVar()
    tk.Entry(topo, textvariable=busca, width=18).pack(side="left", padx=6)
    import painel
    inicio, fim = painel.periodo(win, preencher_callback=lambda: preencher())
    def reproduzir():
        tabela = tabelas[abas.index("current")][0]
        if tabela.selection():
            iniciar_replay(tabela.registros[tabela.selection()[0]])
        else:
            messagebox.showinfo("Replay", "Escolha uma passagem na tabela.", parent=win)
    tk.Button(topo, text="▶ Replay", command=reproduzir).pack(side="left", padx=4)
    tk.Button(topo, text="CSV", command=lambda: exportar(filtradas())).pack(side="left")
    tk.Button(topo, text="📄 abrir .txt", bg=visual.CAMPO, fg=TEXTO, relief="flat",
              command=abrir_txt).pack(side="right")
    resumo = tk.Label(win, bg=FUNDO, fg=AVIAO, anchor="w", font=("TkDefaultFont", 10, "bold"))
    resumo.pack(fill="x", padx=8)

    abas = ttk.Notebook(win); abas.pack(fill="both", expand=True, padx=8, pady=8)
    cols = ("data", "horário", "voo", "modelo", "matrícula", "mais perto", "alt. ali", "mais baixo")
    larguras = (85, 95, 80, 150, 80, 85, 75, 85)
    tabelas = []
    for nome, ordenar in (("🕒 Recentes", lambda l: sorted(l, key=lambda p: p["inicio"], reverse=True)),
                          ("📍 Mais próximos", mais_proximas), ("⬇ Mais baixos", mais_baixas)):
        f = tk.Frame(abas, bg=FUNDO); abas.add(f, text=nome)
        tv = ttk.Treeview(f, columns=cols, show="headings")
        for c, lg in zip(cols, larguras):
            tv.heading(c, text=c); tv.column(c, width=lg, anchor="center")
        sb = tk.Scrollbar(f, command=tv.yview); sb.pack(side="right", fill="y")
        tv.pack(side="left", fill="both", expand=True)
        tv.configure(yscrollcommand=sb.set)
        tv.tag_configure("top", foreground=AVIAO)
        tv.bind("<Double-Button-1>", lambda e: reproduzir())
        tabelas.append((tv, ordenar))

    def filtradas():
        termo = busca.get().strip().lower()
        return [p for p in todas_passagens()
                if (not inicio.get() or dia_de(p["inicio"]) >= inicio.get())
                and (not fim.get() or dia_de(p["inicio"]) <= fim.get())
                and termo in f"{p['callsign']} {p['modelo']} {p['matricula']}".lower()]

    def preencher(*_):
        lista = filtradas()
        for i, (tv, ordenar) in enumerate(tabelas):
            posicao_rolagem = tv.yview()[0]
            anterior_id = tv.selection()
            tv.delete(*tv.get_children())
            tv.registros = {}
            for n, p in enumerate(ordenar(lista)[:500]):
                chave = f"{p['hex']}-{p['inicio']}"
                tv.registros[chave] = p
                tv.insert("", "end", iid=chave, tags=("top",) if i and n < 3 else (), values=(
                    fmt_data(p["inicio"]), f"{fmt_hora(p['inicio'])}-{fmt_hora(p['fim'])}", p["callsign"],
                    modelo_extenso(p["modelo"]), p["matricula"], ("≈ " if p.get("estimada") else "")+fmt_km(p["km"]), fmt_m(p["alt_km"]), fmt_m(p["alt_min"])))
            if anterior_id and tv.exists(anterior_id[0]): tv.selection_set(anterior_id[0])
            tv.yview_moveto(posicao_rolagem)
        texto = f"{len(lista)} passagens" + (" · exibindo 500 por aba" if len(lista)>500 else "")
        if lista: texto += f"  |  mais perto: {mais_proximas(lista)[0]['callsign']} ({fmt_km(mais_proximas(lista)[0]['km'])})"
        baixas = mais_baixas(lista)
        if baixas: texto += f"  |  mais baixo: {baixas[0]['callsign']} ({fmt_m(baixas[0]['alt_min'])})"
        resumo.config(text=texto)

    def auto():
        if not win.winfo_exists(): return
        preencher()
        win.after(10000, auto)

    busca.trace_add("write", preencher)

    auto()

# ---------------- estatísticas ----------------
def barras(pai, titulo, dados):
    tk.Label(pai, text=titulo, bg=FUNDO, fg=AVIAO, font=("TkDefaultFont", 10, "bold")).pack(anchor="w", padx=10)
    c = tk.Canvas(pai, height=120, bg=visual.PAINEL, highlightthickness=0); c.pack(fill="x", padx=10, pady=(2, 8))
    def pintar(_=None):
        c.delete("all")
        if not dados: return
        lg, maior = c.winfo_width() / len(dados), max(v for _, v in dados) or 1
        for i, (rotulo, v) in enumerate(dados):
            x, y = i*lg, 100 - 82*v/maior
            c.create_rectangle(x+2, y, x+lg-2, 100, fill=visual.CIANO, outline="")
            if v: c.create_text(x+lg/2, y-8, text=v, fill=TEXTO, font=("TkDefaultFont", 8))
            c.create_text(x+lg/2, 111, text=rotulo, fill=TEXTO, font=("TkDefaultFont", 8))
    c.bind("<Configure>", pintar)

def abrir_estatisticas():
    win = tk.Toplevel(janela)
    win.title("📈 Estatísticas"); win.geometry("820x640"); win.configure(bg=FUNDO)
    todas, agora = todas_passagens(), time.time()
    hoje = [p for p in todas if fmt_data(p["inicio"]) == fmt_data(agora)]
    horas = [time.localtime(p["inicio"]).tm_hour for p in hoje]
    barras(win, f"Passagens por hora hoje ({len(hoje)})", [(str(h), horas.count(h)) for h in range(24)])
    dias = [fmt_data(agora - 86400*i) for i in range(13, -1, -1)]
    datas = [fmt_data(p["inicio"]) for p in todas]
    barras(win, "Últimos 14 dias", [(d[:5], datas.count(d)) for d in dias])
    cias = [companhia(p["callsign"]) or "Outros" for p in todas]
    barras(win, "Companhias que mais passam", [(n[:14], v) for n,v in Counter(cias).most_common(8)])
    texto = f"Total registrado: {len(todas)} passagens"
    for titulo, lista, campo, fmt in (("Mais perto", mais_proximas(todas), "km", fmt_km),
                                      ("Mais baixo", mais_baixas(todas), "alt_min", fmt_m)):
        if lista:
            p = lista[0]
            texto += f"\n🏆 {titulo}: {p['callsign']} · {modelo_extenso(p['modelo'])} · {fmt(p[campo])} em {fmt_data(p['inicio'])}"
    tk.Label(win, text=texto, bg=FUNDO, fg=TEXTO, justify="left").pack(anchor="w", padx=10)

# ---------------- configurações e inicialização ----------------
ARQ_CONFIG = os.path.join(pasta_dados, "config.json")
CHAVE_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"

def ajustes():
    return {"alerta": alerta, "altura": altura, "escala": escala, "voz": var_voz, "neural": var_neural,
            "notif": var_notif, "baixo": var_baixo, "mapa": var_mapa, "raros": var_raros}

def carregar_config():
    try:
        with open(ARQ_CONFIG, encoding="utf-8") as f: dados = json.load(f)
        for k, v in ajustes().items():
            if k in dados: v.set(dados[k])
    except FileNotFoundError:
        pass
    except Exception:
        logging.exception("Falha ao carregar preferências")

def salvar_config():
    global config_anterior
    texto = json.dumps({k:v.get() for k,v in ajustes().items()})
    if texto != config_anterior:
        if banco is None: gravar_seguro(ARQ_CONFIG, texto)
        else: banco.enviar("configuração",gravar_seguro,ARQ_CONFIG,texto)
        config_anterior = texto

def inicia_com_windows():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHAVE_RUN) as k:
            winreg.QueryValueEx(k, "MiniRadar")
        return True
    except Exception:
        return False

def alternar_inicio():
    if DEMO:
        var_inicio.set(inicia_com_windows())
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHAVE_RUN, 0, winreg.KEY_SET_VALUE) as k:
            if var_inicio.get():
                exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                winreg.SetValueEx(k, "MiniRadar", 0, winreg.REG_SZ,
                                  f'"{exe}" "{os.path.abspath(__file__)}" --minimizado')
            else:
                winreg.DeleteValue(k, "MiniRadar")
    except Exception as erro:
        var_inicio.set(inicia_com_windows())
        status.config(text=f"não consegui alterar o início automático: {erro}")

trava = None
def ja_aberto():
    """Impede duas cópias ao mesmo tempo (elas estragariam o histórico uma da outra)."""
    global trava
    import socket
    trava = socket.socket()
    try:
        trava.bind(("127.0.0.1", 47654 if DEMO else 47653)); return False
    except OSError:
        return True

def erro_interface(tipo, erro, rastreio):
    logging.error("Falha na interface", exc_info=(tipo, erro, rastreio))
    if janela and janela.winfo_exists():
        status.config(text="⚠ " + str(erro)[:120])

def fechar():
    motor_voz.interromper()
    coleta.parar.set()
    try:
        salvar_config()
        salvar_calor()
        if txt_pendente: gravar_txt()
    except Exception:
        logging.exception("Falha ao salvar ao sair")
        messagebox.showwarning("Mini radar", "Falha ao salvar. Consulte radar.log.")
    try:
        banco.fechar()
    except Exception as erro:
        logging.exception("Falha ao concluir gravações")
        messagebox.showerror("Mini Radar",f"Alguns dados não foram salvos.\n{erro}")
    web.encerrar()
    trava.close()
    janela.destroy()

def processar(agora, lista, sinais=()):
    global avioes, ultimo_ok, erro_dados, erro_disco, sem_posicao
    sem_posicao = [a for a in sinais if agora-a["hora"] <= 60]
    bot_sinais.config(text=f"Sinais sem posição · {len(sem_posicao)}")
    virar_o_dia_se_preciso()
    novas, atuais = [], []
    for a in lista:
        if agora - a["hora"] > 60: continue
        h = a["hex"]
        anterior_hora = max(ultimaVez.get(h,0), historico.get(h,{}).get("ultimo",0))
        if a["hora"] < anterior_hora - 1: continue
        atuais.append(a)
        if a["hora"] <= anterior_hora + 1: continue
        novas.append(a)
        if a["hora"] - anterior_hora > FIM_PASSAGEM: rastros.pop(h,None)
        rastros.setdefault(h, []).append((a["lat"], a["lon"]))
        rastros[h] = rastros[h][-RASTRO_MAX:]
        ultimaVez[h] = a["hora"]
    for h in list(rastros):
        if agora - ultimaVez[h] > FIM_PASSAGEM:
            rastros.pop(h)
            ultimaVez.pop(h)
    avioes = atuais
    ultimo_ok, erro_dados, erro_disco = agora, "", ""
    if lista and not atuais: erro_dados = "apenas posições antigas"
    try:
        banco.registrar(novas, agora, opcoes.get("dias",0))
        registrar_avioes(novas)
        registrar_passagens(novas, agora)
        acumular_calor(novas)
    except Exception as e:
        erro_disco = str(e)
        logging.exception("Erro ao registrar posições")
    atualizar_painel()
    atualizar_resumo()
    if replay: desenhar()
    status.config(text=texto_status())
    if not DEMO: avisar()
    publicar(atuais, agora)

def atualizar():
    global erro_dados, avioes
    try:
        while not fila.empty():
            dado = fila.get_nowait()
            if isinstance(dado, str):
                erro_dados = dado
                status.config(text=texto_status())
                web.falha(dado)
            else:
                processar(*dado)
    except Exception as e:
        erro_dados = "falha de atualização · " + type(e).__name__
        logging.exception("Falha ao processar atualização")
        status.config(text=texto_status())
    finally:
        janela.after(300 if not opcoes.get("economia") else 900, atualizar)

def sinal():
    global avioes, sem_posicao
    janela.after(1000, sinal)
    agora = time.time()
    if any(agora-a["hora"]>60 for a in sem_posicao):
        sem_posicao = [a for a in sem_posicao if agora-a["hora"]<=60]
        bot_sinais.config(text=f"Sinais sem posição · {len(sem_posicao)}")
    atraso = int(agora-ultimo_ok) if ultimo_ok else None
    restante = max(0, math.ceil(coleta.proxima-agora))
    vencido = atraso is not None and atraso > coleta.intervalo+30
    if vencido and avioes:
        avioes = []
        atualizar_resumo()
        atualizar_painel()
        if replay: desenhar()
    cor, nome = (ALERTA,"Sem conexão") if erro_dados or vencido else (
        (AVIAO,"Aguardando") if atraso is None or atraso>60 else (cores.ativo["online"],"Conectado"))
    if coleta.limite and coleta.usado >= coleta.limite and restante:
        cor, nome = AVIAO, "Cota diária atingida"
    elif coleta.pausa > agora:
        cor, nome = AVIAO, "Consulta em pausa"
    if DEMO: nome = "DEMONSTRAÇÃO"
    idade = f"última leitura há {atraso} s" if atraso is not None else "aguardando dados"
    if atraso and atraso>60: idade += " · posições antigas"
    cota = "" if DEMO else f"  •  {coleta.consumo} consultas · {coleta.intervalo} s"
    estado = "Ao vivo" if nome=="Conectado" else "Demo" if DEMO else nome
    fonte = f"    {coleta.fonte}  ·  {coleta.intervalo} s" if not DEMO and janela.winfo_width()>=1020 else ""
    live.config(fg=cor,text=f"●  {estado}{fonte}")
    conexao.config(fg=cor, text=f"{idade}{cota}  •  Nova consulta em {restante}s"
                   + ("  •  Erro ao salvar" if erro_disco or erro_hist or erro_gravacao else ""))
    if not hover_hex: status.config(text=texto_status())

def receber_extras():
    global mapa_base, erro_gravacao
    janela.after(350, receber_extras)
    novo_mapa = False
    while not fila_res.empty():                    # rotas e fotos que chegaram
        tipo, chave, *resto = fila_res.get()
        pendentes.discard((tipo,chave))
        if tipo == "gravacao":
            erro_gravacao = chave
            status.config(text=texto_status())
            continue
        if tipo == "voz":
            janela.info_voz.config(text=chave)
            continue
        if tipo == "notificar":
            notificar(chave, resto[0])
            continue
        if tipo == "aviso":
            status.config(text="⚠ " + chave)
            continue
        if tipo == "mapa":
            if chave != cores.mapa():
                # A primeira imagem pode ter ficado pronta durante a troca de tema.
                if mapa_base is None:
                    threading.Thread(target=preparar_mapa,daemon=True).start()
                continue
            mapa_base = resto[0]
            novo_mapa = True
        elif tipo == "rota":
            origem, destino = resto
            rotaCache[chave] = f"{origem} ➜ {destino}" if origem and destino else "Rota indisponível"
            if not replay and selecionado and (achar(selecionado) or {}).get("flight", "").strip() == chave:
                painel_rota.config(text=rotaCache[chave])
        elif tipo == "foto":
            fotoCache[chave] = {"bytes": resto[0], "autor": resto[1]}
            if len(fotoCache)>80: fotoCache.pop(next(iter(fotoCache)))
            if not replay and selecionado == chave:
                mostrar_foto(chave)
    if novo_mapa: desenhar()

def main(loop=True):
    global banco, coleta
    if ja_aberto():
        aviso = tk.Tk(); aviso.withdraw()
        from tkinter import messagebox
        messagebox.showinfo("Mini radar", "O radar já está aberto (veja na barra de tarefas).")
        return
    os.makedirs(pasta_dados, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        handlers=[RotatingFileHandler(Path(pasta_script)/"radar.log", maxBytes=500000, backupCount=2, encoding="utf8")])
    banco = arquivo.Gravador(pasta_dados,lambda erro:fila_res.put(("gravacao",erro)))
    construir_interface()
    carregar_config()
    import extras
    extras.instalar(sys.modules[__name__])
    if not DEMO:
        import webbrowser
        fonte = tk.Label(conexao.master, text=coleta.fonte, bg=FUNDO, fg=REPLAYCOR, cursor="hand2")
        fonte.bind("<Button-1>", lambda _: webbrowser.open("https://" + coleta.fonte + "/"))
        fonte.pack(side="right", padx=8, before=conexao)
    cores.instalar(sys.modules[__name__])
    motor_voz.usar_neural = var_neural.get()
    motor_voz.offline = DEMO
    def controlar_voz(*_):
        if not var_voz.get():
            motor_voz.interromper()
            anunciados.clear()
            janela.info_voz.config(text="Avisos de voz desligados")
        else:
            janela.info_voz.config(text="Avisos de voz ligados")
    var_voz.trace_add("write",controlar_voz)
    janela.protocol("WM_DELETE_WINDOW", fechar)
    janela.bind("<Map>", lambda e: desenhar() if e.widget is janela else None)
    if "--minimizado" in sys.argv: janela.iconify()
    carregar_historico()
    carregar_passagens()
    atualizar_painel()
    atualizar_resumo()
    if opcoes["apoio"]: coleta.iniciar_apoio(pasta_script,LAT,LON,RAIO_NM)
    threading.Thread(target=coleta.executar, args=(LAT,LON,RAIO_NM,destino), daemon=True).start()
    threading.Thread(target=motor_voz.executar, daemon=True).start()
    threading.Thread(target=preparar_mapa, daemon=True).start()
    sinal()
    receber_extras()
    atualizar()          # tiro inicial: o ciclo se re-agenda sozinho a partir daqui
    if loop:
        janela.mainloop()
        logging.shutdown()

if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logging.exception("Falha ao iniciar")
        messagebox.showerror("Mini radar", f"Não foi possível iniciar o radar.\n{erro}\nConsulte radar.log.")
        raise
