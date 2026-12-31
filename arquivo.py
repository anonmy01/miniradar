"""Persistência local, cópias verificadas e restauração em pasta independente."""
import json
import os
import re
import sqlite3
import tempfile
import time
import zipfile
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def gravar_seguro(caminho, texto, codificacao="utf-8"):
    caminho = Path(caminho)
    with tempfile.NamedTemporaryFile(mode="w", dir=caminho.parent, encoding=codificacao,
                                     delete=False, suffix=".tmp") as f:
        tmp = Path(f.name)
        try:
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())
        except Exception:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, caminho)
    finally:
        tmp.unlink(missing_ok=True)


def pasta_ativa(raiz):
    marcador = raiz / "perfil.txt"
    if marcador.exists():
        nome = marcador.read_text(encoding="utf8").strip()
        if re.fullmatch(r"restaurado-[a-z0-9_]+", nome) and (raiz / nome).is_dir():
            return raiz / nome
        raise ValueError("Perfil restaurado indisponível. Confira perfil.txt.")
    return raiz / "data"


class Arquivo:
    def __init__(self, pasta):
        self.pasta = Path(pasta)
        self.db = sqlite3.connect(self.pasta / "trajetos.sqlite")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS pontos (
                hex TEXT, hora REAL, lat REAL, lon REAL, alt REAL, velocidade REAL, rumo REAL,
                PRIMARY KEY(hex, hora));
            CREATE TABLE IF NOT EXISTS cobertura (dia TEXT, minuto INTEGER, PRIMARY KEY(dia,minuto));
        """)
        self.dia = None

    def registrar(self, lista, agora, dias=0):
        dia = time.strftime("%Y-%m-%d", time.localtime(agora))
        with self.db:
            if self.dia != dia:
                self.db.execute("DELETE FROM cobertura WHERE dia < date(?, '-31 days')", (dia,))
                if dias:
                    self.db.execute("DELETE FROM pontos WHERE hora < ?", (agora - dias*86400,))
            self.db.execute("INSERT OR IGNORE INTO cobertura VALUES (?,?)",
                            (dia, int(time.strftime("%H", time.localtime(agora)))*60 + time.localtime(agora).tm_min))
            self.db.executemany("INSERT OR IGNORE INTO pontos VALUES (?,?,?,?,?,?,?)",
                                [(a["hex"], a["hora"], a["lat"], a["lon"], a["alt_baro"]
                                  if isinstance(a.get("alt_baro"), (float,int)) else a.get("alt_geom"),
                                  (a.get("gs") or 0)*1.852, a.get("track")) for a in lista])
        self.dia = dia

    def cobertura(self):
        resultado = {}
        for dia, minuto in self.db.execute("SELECT dia, minuto FROM cobertura"):
            resultado.setdefault(dia, set()).add(minuto)
        return resultado

    def pontos(self, p):
        linhas = list(self.db.execute(
            "SELECT hora,lat,lon,alt,velocidade,rumo FROM pontos WHERE hex=? AND hora BETWEEN ? AND ? ORDER BY hora",
            (p["hex"], p["inicio"], p["fim"])))
        if len(linhas) >= 2:
            return linhas
        # Compatibilidade com as trajetórias ainda presentes nos arquivos antigos.
        for dia in {time.strftime("%Y-%m-%d", time.localtime(p[k])) for k in ("inicio", "fim")}:
            arq = self.pasta / f"historico-{dia}.json"
            if arq.is_file():
                pts = json.loads(arq.read_text(encoding="utf8")).get(p["hex"], {}).get("pos", [])
                linhas.extend(tuple(pt) for pt in pts if p["inicio"] <= pt[0] <= p["fim"]+60)
        return sorted({pt[0]:pt for pt in linhas}.values(), key=lambda pt: pt[0])


class Gravador:
    """Uma única fila para o SQLite, os arquivos de histórico e os backups."""
    def __init__(self, pasta, avisar):
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="historico")
        self.avisar = avisar
        self.erros = {}
        self.banco = self.executor.submit(Arquivo, pasta).result()
        self.minutos = self.executor.submit(self.banco.cobertura).result()
        self.dia = None
        self.historico_json = {}
        self.caminho_dia = None
        self.pendentes = []

    def _executar(self, grupo, funcao, args):
        try:
            funcao(*args)
        except Exception as erro:
            logging.exception("Falha na gravação de %s", grupo)
            self.erros[grupo] = str(erro)
        else:
            if grupo not in self.erros:
                return
            del self.erros[grupo]
        self.avisar(self.mensagem())

    def mensagem(self):
        return " · ".join(f"{k}: {v}" for k,v in self.erros.items())

    def enviar(self, grupo, funcao, *args):
        self.executor.submit(self._executar, grupo, funcao, args)

    def registrar(self, lista, agora, dias):
        hora = time.localtime(agora)
        dia = time.strftime("%Y-%m-%d",hora)
        if self.dia != dia:
            limite = time.strftime("%Y-%m-%d",time.localtime(agora-31*86400))
            self.minutos = {k:v for k,v in self.minutos.items() if k>=limite}
            self.dia = dia
        self.minutos.setdefault(dia,set()).add(hora.tm_hour*60+hora.tm_min)
        self.enviar("trajetórias",self.banco.registrar,[a.copy() for a in lista],agora,dias)

    def cobertura(self):
        return self.minutos

    def pontos(self, passagem):
        return self.executor.submit(self.banco.pontos,passagem).result()

    def historico(self, caminho, dados, alterados):
        # Copia só as posições alteradas. Os pontos antigos são imutáveis.
        if self.caminho_dia!=caminho:
            self.caminho_dia = caminho
            alterados = dados.keys()
            novo = True
        else:
            novo = False
        copia = {h:dict(dados[h],pos=dados[h]["pos"][:]) for h in alterados}
        self.enviar("histórico",self._historico,caminho,copia,novo)

    def _historico(self,caminho,copia,novo):
        if novo: self.historico_json.clear()
        for h,registro in copia.items():
            self.historico_json[h] = json.dumps(h)+":"+json.dumps(registro)
        gravar_seguro(caminho,"{"+",".join(self.historico_json.values())+"}")

    def passagens(self,fechadas,abertas,novas,texto):
        # Só substitui as abertas depois de confirmar as passagens encerradas.
        self.pendentes.extend(novas)
        if self.pendentes:
            with open(fechadas,"a",encoding="utf8") as f:
                f.writelines(self.pendentes)
            self.pendentes.clear()
        gravar_seguro(abertas,texto)

    def esperar(self):
        erro = self.executor.submit(self.mensagem).result()
        if erro: raise OSError(erro)

    def fechar(self):
        try:
            self.executor.submit(self.banco.db.close).result()
        finally:
            self.executor.shutdown()
        if self.erros: raise OSError(self.mensagem())


NOMES = re.compile(r"(?:config|cores|extras|casa|calor|passagens-abertas|historico-\d{4}-\d{2}-\d{2})\.json|passagens\.jsonl|trajetos\.sqlite")


def validar(caminho, destino=None):
    with zipfile.ZipFile(caminho) as z:
        nomes = z.namelist()
        if (not nomes or len(nomes) != len(set(nomes)) or
                any(not NOMES.fullmatch(n) for n in nomes) or
                not {"passagens.jsonl", "passagens-abertas.json"}.intersection(nomes)):
            raise ValueError("Conteúdo incompatível com o Mini Radar")
        for nome in nomes:
            if nome == "trajetos.sqlite":
                with z.open(nome) as entrada:
                    import shutil
                    with tempfile.TemporaryDirectory() as tmp:
                        local = (destino or Path(tmp)) / nome
                        with local.open("wb") as saida:
                            shutil.copyfileobj(entrada, saida)
                        db = sqlite3.connect(local.as_uri()+"?mode=ro", uri=True)
                        try:
                            db.execute("PRAGMA trusted_schema=OFF")
                            if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                                raise ValueError("Banco de trajetórias danificado")
                            db.execute("SELECT hex,hora,lat,lon,alt,velocidade,rumo FROM pontos LIMIT 0")
                            db.execute("SELECT dia,minuto FROM cobertura LIMIT 0")
                        finally:
                            db.close()
                continue
            conteudo = z.read(nome)
            if nome.endswith(".jsonl"):
                for linha in conteudo.splitlines():
                    if linha.strip():
                        validar_passagem(json.loads(linha))
            else:
                item = json.loads(conteudo)
                if nome == "casa.json":
                    if not isinstance(item,list) or len(item)!=2 or not (-90<=item[0]<=90 and -180<=item[1]<=180):
                        raise ValueError("Coordenadas inválidas")
                elif not isinstance(item, dict):
                    raise ValueError(f"Formato incorreto em {nome}")
                if nome == "passagens-abertas.json":
                    for p in item.values():
                        validar_passagem(p)
            if destino:
                (destino / nome).write_bytes(conteudo)


def validar_passagem(p):
    if not isinstance(p, dict) or not {"hex","inicio","fim","callsign","modelo","matricula",
                                       "km","h_km","alt_km","alt_min"}.issubset(p):
        raise ValueError("Passagem incompleta")
    if not all(isinstance(p[k],str) for k in ("hex","callsign","modelo","matricula")):
        raise ValueError("Identificação inválida")
    for campo in ("inicio","fim","h_km","km","alt_min","alt_km"):
        if campo.startswith("alt") and p[campo] is None:
            continue
        if not isinstance(p[campo],(int,float)) or not -1e5 < p[campo] < 1e11:
            raise ValueError("Valor inválido em " + campo)


def backup(pasta, raiz, manter=7):
    pasta, destino = Path(pasta), Path(raiz) / "backups"
    destino.mkdir(exist_ok=True)
    nome = destino / time.strftime("radar-%Y-%m-%d-%H%M%S.zip")
    # Executado entre transações na mesma thread que grava os registros.
    with tempfile.TemporaryDirectory(dir=destino) as tmp:
        local = Path(tmp) / nome.name
        with zipfile.ZipFile(local, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for f in pasta.iterdir():
                if f.is_file() and NOMES.fullmatch(f.name):
                    z.write(f, f.name)
        validar(local)
        os.replace(local, nome)
    # Preserva a última cópia de cada dia, além das mais recentes.
    dias = set()
    for i, arq in enumerate(sorted(destino.glob("radar-????-??-??-??????.zip"), reverse=True)):
        dia = arq.name[6:16]
        if i >= 4 and (dia in dias or len(dias) >= manter):
            arq.unlink()
        dias.add(dia)
    return nome


def restaurar(raiz, caminho):
    raiz = Path(raiz).resolve()
    destino = Path(tempfile.mkdtemp(prefix="restaurado-", dir=raiz))
    validar(caminho, destino)
    gravar_seguro(raiz / "perfil.txt", destino.name)
    return destino
