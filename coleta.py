"""Consulta regional e acompanhamento de sinais com esperas independentes."""
import json
import logging
import os
import queue
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from arquivo import gravar_seguro
from dados import aguardar, intervalo, normalizar, simulacao
from sinais import Monitor


FONTES = ("adsb.fi", "adsb.lol")
INTERVALOS_FI = (5, 10, 15, 20, 30, 60, 90, 120)


class Coleta:
    def __init__(self, raiz, fila, demo=False, fonte="adsb.fi"):
        if fonte not in FONTES:
            raise ValueError("Fonte de posições desconhecida")
        self.fila, self.demo = fila, demo
        self.fonte = fonte
        self.chave = os.getenv("ADSB_LOL_API_KEY", "").strip() if fonte == "adsb.lol" else ""
        self.limite = 500 if fonte == "adsb.lol" else None
        self.caminho = Path(raiz) / ("consumo.json" if self.limite else "consumo-fi.json")
        self.dia = int(time.time() // 86400)
        self.segundos = 5 if fonte == "adsb.fi" else 20
        self.usado = self.ultima = self.pausa = 0
        self.parar = threading.Event()
        self.monitor = Monitor()
        self.matriculas = "PR-URS"
        self.apoio = None
        self.proxima_busca = 0
        self.erro_busca = ""
        self.erro_apoio = ""
        if not demo and self.caminho.is_file():
            try:
                salvo = json.loads(self.caminho.read_text(encoding="utf8"))
                if salvo["dia"] == self.dia:
                    self.usado = max(0, int(salvo["usado"]))
                self.ultima = float(salvo.get("ultima", 0))
                # Versões antigas não distinguiam o intervalo normal de Retry-After.
                self.pausa = float(salvo.get("pausa", salvo.get("proxima", 0)))
            except (KeyError, ValueError, TypeError, OverflowError):
                logging.exception("Contador local inválido")

    @property
    def intervalo(self):
        if self.demo: return 2
        if self.fonte == "adsb.fi": return max(5, self.segundos)
        return intervalo(self.limite, self.segundos)

    @property
    def consumo(self):
        return f"{self.usado}/{self.limite}" if self.limite else str(self.usado)

    @property
    def proxima(self):
        fim_cota = (self.dia+1)*86400 if self.limite and self.usado >= self.limite else 0
        return max(self.ultima + self.intervalo, self.pausa, fim_cota)

    def salvar(self):
        gravar_seguro(self.caminho, json.dumps(dict(dia=self.dia, usado=self.usado,
                      ultima=self.ultima, pausa=self.pausa, proxima=self.proxima)))

    def reservar(self, agora):
        dia = int(agora // 86400)
        if dia != self.dia:
            self.dia, self.usado = dia, 0
        if agora < self.proxima:
            return False
        self.usado += 1
        self.ultima = agora
        # Sem orçamento diário na adsb.fi, agrupa as gravações do contador.
        if self.limite or self.usado % 12 == 1:
            self.salvar()
        return True

    def requisicao(self, lat, lon, raio):
        headers = {"User-Agent":"mini-radar/2.0 (personal flight viewer)", "Accept":"application/json"}
        if self.fonte == "adsb.fi":
            url = f"https://opendata.adsb.fi/api/v3/lat/{lat}/lon/{lon}/dist/{raio}"
        else:
            url = f"https://api.adsb.lol/v2/point/{lat}/{lon}/{raio}"
            if self.chave:
                headers["x-api-key"] = self.chave
        return urllib.request.Request(url, headers=headers)

    def iniciar_apoio(self, raiz, lat, lon, raio):
        if self.demo or self.fonte != "adsb.fi": return
        self.apoio = Coleta(raiz, queue.Queue(), fonte="adsb.lol")
        self.apoio.parar = self.parar
        self.apoio.segundos = 180
        # Um centro aproximado basta para a consulta complementar.
        threading.Thread(target=self.apoio.executar,
                         args=(round(lat,1),round(lon,1),raio+5,None,True),daemon=True).start()

    def consultar_ids(self, lat, lon, raio):
        agora = time.time()
        self.proxima_busca = agora + 15
        caminho = self.monitor.consulta(self.matriculas,agora)
        if not caminho:
            self.erro_busca = ""
            return
        req = urllib.request.Request("https://opendata.adsb.fi/api/v2/"+caminho,
                                     headers={"User-Agent":"mini-radar/2.0 (personal flight viewer)"})
        self.usado += 1
        try:
            with urllib.request.urlopen(req,timeout=2) as r:
                resposta = json.load(r)
            sinais = []
            agora = time.time()
            posicoes = normalizar(resposta,agora,sinais)
            self.monitor.incluir(posicoes,sinais,self.fonte,agora,lat,lon,raio)
            self.erro_busca = ""
        except Exception as erro:
            self.erro_busca = f"Busca por identificação · {getattr(erro,'code',type(erro).__name__)}"
            logging.warning(self.erro_busca)
            self.proxima_busca = time.time()+120
            if isinstance(erro,urllib.error.HTTPError):
                with erro:
                    if erro.code == 429:
                        self.pausa = time.time()+aguardar((erro.headers or {}).get("Retry-After"),time.time(),60)
                        try: self.salvar()
                        except OSError: logging.exception("Erro ao salvar pausa")

    def complementar(self,lat,lon,raio):
        if not self.apoio: return
        while not self.apoio.fila.empty():
            item = self.apoio.fila.get_nowait()
            if isinstance(item,str):
                self.erro_apoio = "adsb.lol · "+item
                continue
            self.erro_apoio = ""
            _, posicoes, sinais = item
            self.monitor.incluir(posicoes,sinais,self.apoio.fonte,time.time(),lat,lon,raio)

    def executar(self, lat, lon, raio, destino, auxiliar=False):
        inicio, falhas = time.monotonic(), 0
        while not self.parar.is_set():
            try:
                sinais = []
                if self.demo:
                    self.ultima = time.time()
                    lista = simulacao(destino, time.monotonic()-inicio)
                    sinais = [dict(hex="de0010",hora=self.ultima,r="DEMO-5",t="C152",
                                   alt_baro=2800,type="mode_s")]
                elif self.reservar(time.time()):
                    req = self.requisicao(lat, lon, raio)
                    with urllib.request.urlopen(req, timeout=12) as r:
                        lista = normalizar(json.load(r), time.time(), sinais)
                else:
                    self.parar.wait(min(1, self.proxima-time.time()))
                    continue
                falhas = 0
                if not auxiliar:
                    self.complementar(lat,lon,raio)
                    lista,sinais = self.monitor.combinar(lista,sinais,self.fonte,time.time())
                self.fila.put((time.time(), lista, sinais))
            except Exception as erro:
                falhas = min(falhas+1, 6)
                codigo = getattr(erro, "code", None)
                espera = max(self.intervalo, min(900, 15*2**falhas))
                if isinstance(erro, urllib.error.HTTPError):
                    with erro:
                        if codigo == 429:
                            espera = aguardar((erro.headers or {}).get("Retry-After"), time.time(), espera)
                self.pausa = max(self.pausa, time.time()+espera)
                motivo = "limite temporário de consultas" if codigo == 429 else f"HTTP {codigo}" if codigo else type(erro).__name__
                logging.warning("Falha na consulta a %s: %s", self.fonte, motivo)
                self.fila.put(motivo)
                if not self.demo:
                    try:
                        self.salvar()
                    except OSError:
                        logging.exception("Erro ao salvar consumo")
            while not self.parar.is_set():
                agora = time.time()
                restante = self.proxima-agora
                if restante <= 0: break
                if (not self.demo and self.fonte == "adsb.fi" and not falhas
                        and agora >= max(self.ultima+1.2,self.proxima_busca,self.pausa)
                        and restante >= 2.2):
                    self.consultar_ids(lat,lon,raio)
                    continue
                self.parar.wait(min(.25 if agora < self.ultima+2 else 1, restante))
