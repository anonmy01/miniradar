"""Sinais sem localização e união das posições recentes pelo identificador ICAO."""
import re

from geometria import posicao

HEX = re.compile("[a-f0-9]{6}")
MATRICULA = re.compile("[A-Z0-9]{1,4}-[A-Z0-9]{1,6}|[A-Z][0-9][A-Z0-9]{1,5}")


def alvos(texto):
    resultado = set()
    for item in texto.upper().split(","):
        item = item.strip()
        if not item:
            continue
        if item in ("PR-URS", "PRURS"):
            item = "E48947"
        elif re.fullmatch(r"(?:PP|PR|PS|PT|PU)[A-Z]{3}",item):
            item = item[:2]+"-"+item[2:]
        if HEX.fullmatch(item.lower()):
            resultado.add(item.lower())
        elif MATRICULA.fullmatch(item):
            resultado.add(item)
        else:
            raise ValueError(f"Confira {item}. Use uma matrícula como PR-URS ou seis dígitos hexadecimais.")
    return resultado


def identificacao(a):
    return (a.get("flight") or "").strip() or a.get("r") or a["hex"]


class Monitor:
    def __init__(self):
        self.vistos = {}
        self.sem_posicao = {}
        self.extras = {}
        self.atuais = set()
        self.indice = 0
        self.ultimo_alerta = {}

    def consulta(self, texto, agora):
        """O raio não encontra alvos sem coordenadas. Consulta IDs conhecidos em rodízio."""
        ids = alvos(texto)
        ids.update(h for h,t in self.vistos.items() if agora-t <= 600 and HEX.fullmatch(h))
        codigos = sorted(h for h in ids if HEX.fullmatch(h) and h not in self.atuais)
        opcoes = ["hex/"+",".join(codigos[i:i+20]) for i in range(0,len(codigos),20)]
        opcoes.extend("registration/"+r for r in sorted(ids) if not HEX.fullmatch(r))
        if not opcoes: return None
        consulta = opcoes[self.indice % len(opcoes)]
        self.indice += 1
        return consulta

    def registrar_sinais(self, sinais, fonte, agora):
        for a in sinais:
            h = a["hex"]
            if agora-a["hora"] <= 60 and a["hora"] >= self.sem_posicao.get(h,{}).get("hora",0):
                self.sem_posicao[h] = dict(a, fonte=fonte)

    def incluir(self, posicoes, sinais, fonte, agora, lat, lon, raio):
        self.registrar_sinais(sinais, fonte, agora)
        for a in posicoes:
            h = a["hex"]
            if agora-a["hora"] > 60 or a["hora"] < self.extras.get(h,{}).get("hora",0):
                continue
            if posicao(lat,lon,a["lat"],a["lon"])[0] > raio*1.852:
                self.extras.pop(h,None)
                self.sem_posicao.pop(h,None)
                continue
            self.extras[h] = dict(a,fonte=fonte)

    def combinar(self, principais, sinais, fonte, agora):
        self.registrar_sinais(sinais, fonte, agora)
        self.extras = {h:a for h,a in self.extras.items() if agora-a["hora"] <= 60}
        self.sem_posicao = {h:a for h,a in self.sem_posicao.items() if agora-a["hora"] <= 60}
        self.vistos = {h:t for h,t in self.vistos.items() if agora-t <= 600}
        self.ultimo_alerta = {h:t for h,t in self.ultimo_alerta.items() if agora-t <= 300}
        mapa = dict(self.extras)
        for a in principais:
            h = a["hex"]
            if agora-a["hora"] <= 60 and a["hora"] >= mapa.get(h,{}).get("hora",0):
                mapa[h] = dict(a, fonte=fonte)
                self.extras.pop(h,None)
        self.atuais = set(mapa)
        for h,a in mapa.items():
            self.vistos[h] = a["hora"]
            anterior = self.sem_posicao.pop(h,None)
            if anterior:
                for k in ("r","t","flight"):
                    if not a.get(k): a[k] = anterior.get(k) or ""
                if h not in self.ultimo_alerta and a["hora"] >= anterior["hora"]-5:
                    a["localizado"] = True
                    self.ultimo_alerta[h] = agora
        # Não carregar o alerta para a próxima atualização de uma posição em cache.
        saida = [dict(a, seen_pos=max(0,agora-a["hora"])) for a in mapa.values()]
        for a in self.extras.values(): a.pop("localizado",None)
        return saida, sorted(self.sem_posicao.values(),key=lambda a:a["hora"],reverse=True)
