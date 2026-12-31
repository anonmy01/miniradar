"""Síntese e reprodução serial de avisos, fora da thread gráfica."""
import asyncio
import itertools
import logging
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

AVISOS = Path(__file__).with_name("avisos")
VOZ_NEURAL = "pt-BR-FranciscaNeural"
LIMITE_SINTESE = 5


async def sintetizar(txt, caminho):
    import edge_tts
    voz = edge_tts.Communicate(txt, VOZ_NEURAL)
    await asyncio.wait_for(voz.save(str(caminho)),timeout=LIMITE_SINTESE)


def tocar_mp3(caminho, cancelar):
    import ctypes
    def mci(cmd):
        resposta = ctypes.create_unicode_buffer(128)
        erro = ctypes.windll.winmm.mciSendStringW(cmd,resposta,len(resposta),None)
        if erro: raise OSError(f"Falha MCI {erro} em {cmd.split()[0]}")
        return resposta.value
    mci(f'open "{caminho}" type mpegvideo alias vozradar')
    try:
        if cancelar.is_set(): return
        mci("play vozradar")
        fim = time.monotonic()+35
        while not cancelar.wait(.08) and mci("status vozradar mode")=="playing":
            if time.monotonic()>fim: raise TimeoutError("Reprodução da voz neural travou")
    finally:
        mci("close vozradar")


def neural(txt, cancelar):
    with tempfile.TemporaryDirectory(prefix="mini-radar-voz-") as pasta:
        caminho = Path(pasta)/"fala.mp3"
        asyncio.run(sintetizar(txt,caminho))
        if cancelar.is_set(): return
        if not caminho.stat().st_size: raise ValueError("Áudio vazio")
        tocar_mp3(caminho,cancelar)


# O texto é passado como dado, sem interpolar conteúdo do voo no script.
SAPI = """
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$s=New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  $v=$s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'pt-BR' } | Select-Object -First 1
  if (!$v) {exit 3}
  $s.SelectVoice($v.VoiceInfo.Name)
  $s.Speak($env:MINI_RADAR_FALA)
} finally {$s.Dispose()}
"""


def local(txt, cancelar):
    env = os.environ.copy()
    if sys.platform=="win32":
        env["MINI_RADAR_FALA"]=txt
        cmd=["powershell.exe","-NoProfile","-NonInteractive","-Command",SAPI]
    elif sys.platform=="darwin":
        cmd=["say","-v","Luciana",txt]
    else:
        cmd=[shutil.which("espeak-ng") or "espeak","-v","pt-br","-s","145",txt]
    if cancelar.is_set(): return
    with subprocess.Popen(cmd,env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as p:
        limite = time.monotonic()+35
        while p.poll() is None:
            if cancelar.wait(.08):
                p.kill()
                return
            if time.monotonic()>limite:
                p.kill()
                raise TimeoutError("Tempo esgotado na voz local")
        if p.returncode==3: raise LookupError("Instale uma voz em português do Brasil no Windows.")
        if p.returncode: raise OSError(f"Voz local retornou {p.returncode}")


class Motor:
    """Só uma frase por vez. Desligar a voz invalida também os avisos já em espera."""
    def __init__(self, informar):
        self.informar = informar
        self.fila = queue.PriorityQueue()
        self.ordem = itertools.count()
        self.cancelar = threading.Event()
        self.pausa_neural = 0
        self.usar_neural = True
        self.offline = False
        self.silencio = lambda: False
        self.recentes = {}

    def interromper(self):
        self.cancelar.set()
        self.cancelar = threading.Event()
        self.recentes.clear()

    def agendar(self, texto, prioridade=1, teste=False):
        agora = time.monotonic()
        self.recentes = {k:t for k,t in self.recentes.items() if agora-t<15}
        if not teste and texto in self.recentes:
            return
        self.recentes[texto]=agora
        self.fila.put((prioridade,next(self.ordem),agora,texto,self.cancelar,teste))

    def reproduzir(self, item):
        prioridade,_,criado,txt,cancelar,teste = item
        if cancelar.is_set() or (not teste and self.silencio()): return
        agora = time.monotonic()
        if agora-criado>25:
            logging.info("Aviso de voz expirou na fila")
            return
        if sys.platform=="win32" and self.usar_neural:
            if not self.offline and (teste or agora>=self.pausa_neural):
                try:
                    self.informar("Francisca · preparando")
                    neural(txt,cancelar)
                    if not cancelar.is_set():
                        self.pausa_neural = 0
                        self.informar("Francisca · online")
                    return
                except Exception as erro:
                    logging.warning("Voz neural indisponível (%s), usando gravação da Francisca",type(erro).__name__)
                    self.pausa_neural = time.monotonic()+15
            if cancelar.is_set() or (not teste and self.silencio()): return
            nome = "teste" if teste else "proximidade" if prioridade==0 else "geral"
            try:
                self.informar("Francisca · aviso gravado")
                tocar_mp3(AVISOS/(nome+".mp3"),cancelar)
            except Exception:
                logging.exception("Falha ao reproduzir a gravação de voz")
                self.informar("Confira a pasta avisos e a saída de áudio.")
            return
        try:
            self.informar("Usando voz local")
            local(txt,cancelar)
            if not cancelar.is_set(): self.informar("Voz local · OK")
        except Exception as erro:
            logging.warning("Falha na voz local (%s)",type(erro).__name__)
            self.informar(str(erro) if isinstance(erro,LookupError) else "Falha na voz local. Confira a saída de áudio.")

    def executar(self):
        while True:
            item = self.fila.get()
            try:
                self.reproduzir(item)
            except Exception:
                logging.exception("Falha ao processar aviso de voz")
            finally:
                self.fila.task_done()
