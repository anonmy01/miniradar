"""Testes locais sem acesso às APIs ou aos arquivos reais do radar."""
import base64
import http.client
import json
import queue
import tempfile
import threading
import time
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest.mock import patch, Mock

import arquivo
import coleta
import dados
import mini_radar as m
import web
import sinais
import voz
import extras
import cartografia
import cores


class Radar(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raiz = Path(tmp.name)
        self.pasta = self.raiz / "data"
        self.pasta.mkdir()
        self.agora = time.time()
        self.a = dict(hex="ABC123",lat=0,lon=0,alt_baro=1000,track=359,gs=200)

    def test_validacao(self):
        lista = dados.normalizar({"ac":[None, {},dict(self.a,lon=None),dict(self.a,lat=float("nan")),
                       dict(self.a,flight=33,track=None,seen_pos=7)]},self.agora)
        self.assertEqual(len(lista),1)
        self.assertEqual(lista[0]["hora"],self.agora-7)
        self.assertIn("previsão indisponível",m.info_aviao(lista[0]))
        self.assertRaises(ValueError,dados.normalizar,{"ac":[{"lat":1}]},self.agora)
        self.assertEqual(dados.normalizar({"ac":[]},self.agora),[])

    def test_mais_recente(self):
        resultado=dados.normalizar({"ac":[self.a,dict(self.a,seen_pos=12)]},self.agora)
        self.assertEqual(len(resultado),1)
        self.assertEqual(resultado[0]["hora"],self.agora)

    def test_sinal_mode_s(self):
        s=[]
        resposta={"ac":[dict(hex="E48947",r="PR-URS",t="BE9L",type="mode_s",seen=4.1,alt_baro=4050),
                        dict(hex="aa0001",seen=70),dict(hex="aa0002",lat=None,lon=None)]}
        self.assertFalse(dados.normalizar(resposta,self.agora,s))
        self.assertEqual(len(s),1)
        self.assertNotIn("lat",s[0])
        self.assertEqual(round(m.altitude_m(s[0])),1234)
        monitor=sinais.Monitor()
        mapa,lista=monitor.combinar([],s,"adsb.fi",self.agora)
        self.assertFalse(mapa)
        self.assertEqual(lista[0]["r"],"PR-URS")
        self.assertFalse(monitor.combinar([],[],"adsb.fi",self.agora+61)[1])

    def test_apoio_e_recuperacao(self):
        monitor=sinais.Monitor()
        a=dict(self.a,hex="abcdef",hora=self.agora,r="PT-ABC")
        monitor.incluir([], [a],"adsb.fi",self.agora,0,0,55)
        monitor.incluir([dict(a,lat=2)],[],"adsb.lol",self.agora,0,0,55)
        self.assertFalse(monitor.combinar([],[],"adsb.fi",self.agora)[0])
        monitor.incluir([], [a],"adsb.fi",self.agora,0,0,55)
        monitor.incluir([a],[],"adsb.lol",self.agora,0,0,55)
        mapa,lista=monitor.combinar([],[],"adsb.fi",self.agora)
        self.assertFalse(lista)
        self.assertTrue(mapa[0]["localizado"])
        self.assertEqual(mapa[0]["fonte"],"adsb.lol")
        mapa,_=monitor.combinar([dict(a,hora=self.agora+2)],[],"adsb.fi",self.agora+2)
        self.assertEqual(len(mapa),1)
        self.assertEqual(mapa[0]["fonte"],"adsb.fi")
        self.assertFalse(mapa[0].get("localizado"))
        monitor.combinar([],[],"adsb.fi",self.agora+3)
        self.assertEqual(monitor.consulta("",self.agora+10),"hex/abcdef")
        self.assertIsNone(monitor.consulta("",self.agora+610))

    def test_alvos(self):
        monitor=sinais.Monitor()
        self.assertEqual(monitor.consulta("PR-URS, E48947",self.agora),"hex/e48947")
        self.assertEqual(monitor.consulta("PT-ABC",self.agora),"registration/PT-ABC")
        self.assertRaises(ValueError,sinais.alvos,"../abc")
        self.assertEqual(sinais.alvos("ptabc"),{"PT-ABC"})

    def test_falha_apoio_nao_bloqueia_principal(self):
        c=coleta.Coleta(self.raiz,queue.Queue())
        c.apoio=coleta.Coleta(self.raiz,queue.Queue(),fonte="adsb.lol")
        c.apoio.fila.put("HTTP 429")
        c.complementar(0,0,55)
        self.assertIn("429",c.erro_apoio)
        self.assertEqual(c.pausa,0)
        c.apoio.fila.put((self.agora,[dict(self.a,hora=self.agora)],[]))
        c.complementar(0,0,55)
        self.assertFalse(c.erro_apoio)
        self.assertEqual(len(c.monitor.combinar([],[],"adsb.fi",self.agora)[0]),1)

    def test_busca_direta_mode_s(self):
        import io
        c=coleta.Coleta(self.raiz,queue.Queue())
        resposta={"ac":[dict(hex="e48947",t="BE9L",r="PR-URS",seen=4.1,type="mode_s",alt_baro=4050)]}
        with patch("urllib.request.urlopen",return_value=io.BytesIO(json.dumps(resposta).encode())) as get:
            c.consultar_ids(0,0,55)
        self.assertEqual(get.call_args.args[0].full_url,"https://opendata.adsb.fi/api/v2/hex/e48947")
        mapa,lista=c.monitor.combinar([],[],"adsb.fi",time.time())
        self.assertFalse(mapa)
        self.assertEqual(lista[0]["r"],"PR-URS")
        self.assertRaises(ValueError,dados.normalizar,{"ac":[{}]},self.agora,[])

    def test_posicao_velha_sinal_recente(self):
        s=[]
        pos=dados.normalizar({"ac":[dict(self.a,seen=2,seen_pos=90)]},self.agora,s)
        self.assertEqual(len(s),1)
        self.assertFalse(pos)
        self.assertNotIn("lat",s[0])

    def test_reagendar(self):
        fila=queue.Queue()
        fila.put((0,[]))
        with patch.multiple(m,janela=Mock(),status=Mock(),fila=fila,erro_dados="",create=True), \
             patch.object(m,"processar",side_effect=ValueError), self.assertLogs(level="ERROR"):
            m.atualizar()
            m.janela.after.assert_called_once()

    def test_posicao(self):
        la,lo=m.destino(0,8)
        self.assertAlmostEqual(m.posicao(la,lo)[0],8)
        self.assertAlmostEqual(m.altitude_m(self.a),304.8)
        self.assertIsNone(m.altitude_m(dict(self.a,alt_baro="ground")))
        self.assertGreater(m.cpa(dict(self.a,lat=la,lon=lo,track=180))[2],0)
        self.assertEqual(m.cpa(dict(self.a,lat=la,lon=lo,track=0))[2],0)

    def test_replay(self):
        pontos=[[0,1,1,0,0,359],[10,2,2,0,0,1],[40,3,3,0,0,5]]
        self.assertEqual(dados.interpolar(pontos,.125),(5,1.5,1.5,0))
        self.assertAlmostEqual(dados.interpolar(pontos,.625)[1],2.5)

    def test_cota(self):
        self.assertEqual(dados.intervalo(500),20)
        self.assertEqual(dados.intervalo(500,0),173)
        self.assertEqual(dados.aguardar("307",0,10),307)
        self.assertEqual(dados.aguardar("Thu, 01 Jan 1970 00:02:00 GMT",0,10),120)
        c=coleta.Coleta(self.raiz,queue.Queue(),fonte="adsb.lol")
        inicio=c.dia*86400
        c.usado=499
        self.assertTrue(c.reservar(inicio))
        c=coleta.Coleta(self.raiz,queue.Queue(),fonte="adsb.lol")
        self.assertFalse(c.reservar(inicio+200))
        self.assertTrue(c.reservar(inicio+86400))
        self.assertEqual(c.usado,1)

    def test_intervalo_rapido(self):
        c=coleta.Coleta(self.raiz,queue.Queue(),fonte="adsb.lol")
        inicio=c.dia*86400
        self.assertTrue(c.reservar(inicio))
        self.assertFalse(c.reservar(inicio+19))
        self.assertTrue(c.reservar(inicio+20))
        c.segundos=0
        self.assertFalse(c.reservar(inicio+40))
        c.segundos=20
        self.assertTrue(c.reservar(inicio+40))
        c.pausa=inicio+600
        c.salvar()
        c=coleta.Coleta(self.raiz,queue.Queue(),fonte="adsb.lol")
        self.assertFalse(c.reservar(inicio+60))
        self.assertTrue(c.reservar(inicio+600))

    def test_adsb_fi_padrao(self):
        antigo=coleta.Coleta(self.raiz,queue.Queue(),fonte="adsb.lol")
        inicio=antigo.dia*86400
        antigo.pausa=inicio+3600
        antigo.usado=500
        antigo.salvar()
        with patch.dict("os.environ",{"ADSB_LOL_API_KEY":"teste"}):
            c=coleta.Coleta(self.raiz,queue.Queue())
        req=c.requisicao(-30.0,-51.2,55)
        self.assertEqual(req.full_url,"https://opendata.adsb.fi/api/v3/lat/-30.0/lon/-51.2/dist/55")
        self.assertNotIn("x-api-key",dict((k.lower(),v) for k,v in req.header_items()))
        self.assertEqual(c.intervalo,5)
        self.assertTrue(c.reservar(inicio))
        self.assertFalse(c.reservar(inicio+4.99))
        c.usado=500
        self.assertTrue(c.reservar(inicio+5))
        self.assertEqual(antigo.caminho.name,"consumo.json")
        self.assertNotEqual(antigo.caminho,c.caminho)

    def test_cobertura(self):
        agora=time.mktime((2026,11,8,10,0,0,0,0,-1))
        passagens=[dict(hex="abc",callsign="XX1",km=4,inicio=agora-i*86400,h_km=agora-i*86400+600)
                   for i in (1,2,3)]
        prev=web.prever(passagens,agora,{"2026-11-04":{608},"2026-11-03":{220}})
        self.assertEqual(prev[0]["chance"],75)
        self.assertEqual(prev[0]["falta"],10)

    def test_429(self):
        fila=queue.Queue()
        c=coleta.Coleta(self.raiz,fila)
        instante=time.time()
        def falhar(*args,**kwargs):
            c.parar.set()
            raise urllib.error.HTTPError("https://example.invalid",429,"Cota",{"Retry-After":"600"},None)
        with patch("urllib.request.urlopen",side_effect=falhar), self.assertLogs(level="WARNING"):
            c.executar(0,0,55,None)
        self.assertGreaterEqual(c.proxima,instante+600)
        self.assertIn("limite",fila.get_nowait())
        self.assertEqual(coleta.Coleta(self.raiz,fila).proxima,c.proxima)

    def test_trecho_estimado(self):
        lat1,lon1=m.destino(-10,0)
        lat2,lon2=m.destino(10,0)
        lista=[dict(self.a,hora=self.agora,lat=lat1,lon=lon1),dict(self.a,hora=self.agora+173,lat=lat2,lon=lon2)]
        with patch.multiple(m,abertas={},fechadas=[],anterior={},erro_hist="",ultimo_txt=0,txt_pendente=False,
                            ARQ_ABERTAS=str(self.pasta/"passagens-abertas.json"),ARQ_TXT=str(self.pasta/"relatorio.txt")):
            for a in lista: m.registrar_passagens([a],a["hora"])
            self.assertFalse(m.erro_hist)
            self.assertTrue(m.abertas[self.a["hex"]]["estimada"])
            self.assertLess(m.abertas[self.a["hex"]]["km"],.1)

    def test_gravacao_sem_bloquear_e_fechamento(self):
        erros=[]
        gravador=arquivo.Gravador(self.pasta,erros.append)
        porta=threading.Event()
        try:
            # Força a cópia em memória a mudar antes da escrita efetiva.
            gravador.enviar("teste",porta.wait,5)
            caminho=self.pasta/"historico-2026-12-31.json"
            antigo=self.pasta/"historico-2026-12-30.json"
            dados_dia={"a":{"pos":[[1]]},"b":{"pos":[[2]]}}
            gravador.historico(antigo,dados_dia,{"a"})
            gravador.historico(caminho,dados_dia,{"a"})
            dados_dia["a"]["pos"].append([3])
            gravador.historico(caminho,dados_dia,{"a"})
            dados_dia["a"]["pos"].append([4])
            voo=dict(self.a,hora=self.agora)
            gravador.registrar([voo],self.agora,0)
            gravador.registrar([dict(voo,hora=self.agora+1)],self.agora+1,0)
            self.assertFalse(caminho.exists())
            self.assertTrue(gravador.cobertura())
        finally:
            porta.set()
            gravador.fechar()
        self.assertEqual(erros,[])
        self.assertEqual(json.loads(antigo.read_text())["a"]["pos"],[[1]])
        self.assertEqual(json.loads(caminho.read_text()),{"a":{"pos":[[1],[3]]},"b":{"pos":[[2]]}})
        db=arquivo.Arquivo(self.pasta)
        self.addCleanup(db.db.close)
        self.assertEqual(db.db.execute("SELECT count(*) FROM pontos").fetchone()[0],2)

    def test_recuperacao_de_gravacao(self):
        avisos=[]
        gravador=arquivo.Gravador(self.pasta,avisos.append)
        self.addCleanup(gravador.fechar)
        with self.assertLogs(level="ERROR"):
            gravador.enviar("teste",Mock(side_effect=OSError("falhou")))
            self.assertRaises(OSError,gravador.esperar)
        gravador.enviar("teste",lambda:None)
        gravador.esperar()
        self.assertIn("falhou",avisos[0])
        self.assertEqual(avisos[-1],"")

    def test_banco_backup_restauracao(self):
        db=arquivo.Arquivo(self.pasta)
        self.addCleanup(db.db.close)
        lista=dados.normalizar({"ac":[self.a]},self.agora)
        db.registrar(lista,self.agora)
        db.registrar(lista,self.agora)
        db.registrar([dict(lista[0],hora=self.agora+10)],self.agora+10)
        p=dict(hex="abc123",inicio=self.agora,fim=self.agora+10)
        self.assertEqual(len(db.pontos(p)),2)
        arquivo.gravar_seguro(self.pasta/"passagens-abertas.json","{}")
        copia=arquivo.backup(self.pasta,self.raiz)
        perfil=arquivo.restaurar(self.raiz,copia)
        self.assertEqual(arquivo.pasta_ativa(self.raiz),perfil)
        self.assertTrue((self.pasta/"trajetos.sqlite").is_file())
        outro=arquivo.Arquivo(perfil)
        self.addCleanup(outro.db.close)
        self.assertEqual(outro.pontos(p),db.pontos(p))

    def test_backup_invalido(self):
        caminho=self.raiz/"invalido.zip"
        with zipfile.ZipFile(caminho,"w") as z:
            z.writestr("passagens-abertas.json","{")
        self.assertRaises(ValueError,arquivo.restaurar,self.raiz,caminho)
        self.assertEqual(arquivo.pasta_ativa(self.raiz),self.pasta)

    def test_https_incompleto(self):
        with patch.object(web,"CERTIFICADOS",self.raiz), patch.dict(web.os.environ,RADAR_HTTPS_HOST=""):
            self.assertIsNone(web.contexto_https())
            (self.raiz/"radar.crt").write_text("invalido")
            self.assertRaises(OSError, web.contexto_https)
            (self.raiz/"radar.key").write_text("invalido")
            self.assertRaises(OSError, web.contexto_https)

    def test_voz_apos_silencio_e_entrada_no_raio(self):
        ligado = Mock()
        ligado.get.return_value=True
        desligado = Mock()
        desligado.get.return_value=False
        alerta = Mock()
        alerta.get.return_value=5
        with patch.multiple(m,avioes=[self.a],vistos=set(),vistos_baixos=set(),anunciados={},
                            falaCooldown={},var_voz=ligado,var_notif=desligado,var_baixo=desligado,
                            var_raros=desligado,alerta=alerta,create=True), \
             patch.object(m,"cpa",return_value=(12,3,120,False)) as cpa, \
             patch.object(m.motor_voz,"silencio",return_value=True) as silencio, \
             patch.object(m,"falar") as falar,patch.object(m,"bip"), \
             patch.object(m.time,"time",return_value=1000) as relogio:
            m.avisar()
            falar.assert_not_called()
            silencio.return_value=False
            m.avisar()
            m.avisar()
            falar.assert_called_once()
            self.assertIn("vai passar",falar.call_args.args[0])
            relogio.return_value+=90
            cpa.return_value=(4,3,30,False)
            m.avisar()
            self.assertEqual(falar.call_count,2)
            self.assertIn("está a 4 quilômetros",falar.call_args.args[0])

    def test_prioridade_e_cancelamento_voz(self):
        motor = voz.Motor(Mock())
        motor.usar_neural = False
        with patch.object(voz,"local") as falar, patch.object(voz.time,"monotonic",return_value=100) as relogio:
            motor.agendar("rotina")
            motor.agendar("rotina")
            motor.agendar("próximo",prioridade=0)
            self.assertEqual(motor.fila.qsize(),2)
            motor.reproduzir(motor.fila.get_nowait())
            self.assertEqual(falar.call_args.args[0],"próximo")
            relogio.return_value = 126
            motor.reproduzir(motor.fila.get_nowait())
            motor.agendar("outro")
            motor.interromper()
            motor.reproduzir(motor.fila.get_nowait())
            self.assertEqual(falar.call_count,1)
            motor.silencio = lambda: True
            motor.agendar("silêncio")
            motor.reproduzir(motor.fila.get_nowait())
            self.assertEqual(falar.call_count,1)

    def test_voz_reserva_e_rota(self):
        motor = voz.Motor(Mock())
        with patch.object(voz.sys,"platform","win32"), patch.object(voz,"local") as local, \
             patch.object(voz,"neural",side_effect=TimeoutError) as rede, \
             patch.object(voz,"tocar_mp3") as gravado, \
             patch.object(m,"obter_rota",side_effect=AssertionError("A voz não deve aguardar a rede")):
            self.assertEqual(m.frase_rota("TEST123"),"")
            with self.assertLogs(level="WARNING"):
                for txt in ("um","dois"):
                    motor.agendar(txt,prioridade=0 if txt=="um" else 1)
                    motor.reproduzir(motor.fila.get_nowait())
            rede.assert_called_once()
            local.assert_not_called()
            self.assertEqual([c.args[0].name for c in gravado.call_args_list],["proximidade.mp3","geral.mp3"])
            for c in gravado.call_args_list: self.assertGreater(c.args[0].stat().st_size,4096)
            motor.offline = True
            motor.agendar("Teste",teste=True)
            motor.reproduzir(motor.fila.get_nowait())
            self.assertEqual(gravado.call_args.args[0].name,"teste.mp3")
            local.assert_not_called()
            rede.assert_called_once()

    def test_encaminhamento_wifi(self):
        with patch.object(extras.shutil,"which",return_value=__file__),patch.object(extras.subprocess,"run") as chamar:
            chamar.return_value=Mock(returncode=0,stdout="celular\tdevice\n")
            extras.encaminhar_bussola()
            self.assertEqual(chamar.call_args.args[0][-3:],["--no-rebind","tcp:8080","tcp:8080"])
            chamar.return_value=Mock(returncode=0,stdout="um\tdevice\ndois\tdevice\n")
            self.assertRaises(OSError,extras.encaminhar_bussola)

    def test_direcao_pc(self):
        self.assertTrue(cartografia.na_mira(359,1))
        self.assertTrue(cartografia.na_mira(1,359))
        self.assertFalse(cartografia.na_mira(10,1))
        b = web.BussolaPC()
        with patch.object(web.time,"monotonic",return_value=100) as relogio:
            self.assertEqual(b.receber("a"*24,359,"giro"),204)
            self.assertEqual(b.ler(),(359,"giro"))
            self.assertEqual(b.receber("b"*24,5,"manual"),409)
            for graus in (-1,360,True,float("nan"),"oeste"):
                self.assertEqual(b.receber("a"*24,graus,"giro"),400)
            relogio.return_value = 104
            self.assertIsNone(b.ler())
            self.assertEqual(b.receber("b"*24,0,"sensor"),204)
            self.assertEqual(b.receber("b"*24,None,"sensor"),204)
            self.assertIsNone(b.ler())

    def test_post_bussola(self):
        with patch.object(web,"PORTA",0):
            srv=web.servir("127.0.0.1","demo")
        self.addCleanup(web.bussola_pc.limpar)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        cabecalho={"Content-Type":"application/json","X-Mini-Radar":"bussola",
                   "Origin":"http://127.0.0.1:"+str(srv.server_port)}
        def enviar():
            c=http.client.HTTPConnection(*srv.server_address,timeout=3)
            c.request("POST","/bussola",json.dumps(dict(sessao="a"*24,graus=90,modo="sensor")),cabecalho)
            status=c.getresponse().status
            c.close()
            return status
        self.assertEqual(enviar(),401)
        cabecalho["Authorization"]="Basic "+base64.b64encode(b"radar:demo").decode()
        self.assertEqual(enviar(),204)
        self.assertEqual(web.bussola_pc.ler(),(90,"sensor"))
        cabecalho["Origin"]="https://outro.example"
        self.assertEqual(enviar(),403)

    def test_web_local(self):
        with patch.object(web,"PORTA",0):
            srv=web.servir("127.0.0.1","demo")
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        for senha,status in [(None,401),("demo",200)]:
            conn=http.client.HTTPConnection(*srv.server_address,timeout=3)
            headers={} if not senha else {"Authorization":"Basic "+base64.b64encode(b"radar:demo").decode()}
            conn.request("GET","/dados",headers=headers)
            resp=conn.getresponse()
            self.assertEqual(resp.status,status)
            if status==200: self.assertIn("avioes",json.loads(resp.read()))
            conn.close()


class Cores(unittest.TestCase):
    def test_preferencias(self):
        with tempfile.TemporaryDirectory() as raiz:
            arq = Path(raiz)/"cores.json"
            self.assertEqual(cores.carregar(arq),cores.PADRAO)
            arq.write_text("{",encoding="utf8")
            self.assertEqual(cores.carregar(arq),cores.PADRAO)
            arq.write_text(json.dumps(dict(feixe="#AA0011",alerta="<script>",periodo=False,
                                           intensidade=101,abertura=23,extra=42)),encoding="utf8")
            self.assertEqual(cores.carregar(arq),dict(cores.PADRAO,feixe="#aa0011",abertura=23))

    def test_pagina(self):
        p = dict(cores.TEMAS["Ametista"],intensidade=0,feixe="#abcd12",periodo=14)
        pagina = web.pagina_tema(p)
        self.assertNotRegex(pagina,r"@[a-z_]+@")
        self.assertIn("#abcd1200",pagina)
        self.assertIn("varrer 14s",pagina)
        self.assertIn(p["baixo"],pagina)
        self.assertEqual(web.pagina_tema(cores.PADRAO),web.PAGINA)

    def test_transparencia(self):
        for ang in (0,1.5,3,4.5):
            img,x,y = cartografia.gradiente(320,ang,"#11ff22",17,18)
            self.assertEqual(img.getpixel((-x,-y))[3],0)
            self.assertEqual(img.getchannel("A").getextrema(),(0,43))
            self.assertGreater(len(img.getcolors()),20)
            self.assertLessEqual(max(img.size),321)


if __name__=="__main__":
    unittest.main()
