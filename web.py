"""Painel web (mapa + 3D) e previsão de passagens do mini radar."""
import json, math, socket, threading, time, webbrowser, secrets, base64, ipaddress
import os, ssl, re
import cores
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from sinais import identificacao

PORTA = 8080
CERTIFICADOS = Path(__file__).with_name("certificados")
foto = b'{"avioes":[],"hoje":[],"previsao":[],"casa":[0,0]}'
servidor = None
compartilhado = None
senha = None


class BussolaPC:
    """Uma orientação recente em memória. As threads HTTP nunca acessam o Tk."""
    def __init__(self):
        self.lock = threading.Lock()
        self.limpar()

    def limpar(self):
        with self.lock:
            self.sessao = self.leitura = None
            self.expira = 0

    def receber(self, sessao, graus, modo):
        if not isinstance(sessao,str) or len(sessao)!=24 or not all(c in "0123456789abcdef" for c in sessao):
            return 400
        if modo not in ("sensor","giro","manual"):
            return 400
        if graus is not None and (type(graus) not in (int,float) or not 0 <= graus < 360):
            return 400
        with self.lock:
            agora = time.monotonic()
            if self.sessao != sessao and (agora < self.expira or graus is None):
                return 409
            if graus is None:
                self.leitura = None
                self.expira = 0
            else:
                if self.sessao == sessao and self.leitura is None:
                    return 409
                self.leitura = (graus,modo)
                self.expira = agora + 3
            self.sessao = sessao
        return 204

    def ler(self):
        with self.lock:
            return self.leitura if time.monotonic() < self.expira else None


bussola_pc = BussolaPC()

def prever(passagens, agora, cobertura=None):
    """Voos vistos em 3 dias ou mais (últimos 30), com horário parecido."""
    dia = lambda t: time.strftime("%Y-%m-%d", time.localtime(t))
    recentes = [p for p in passagens if agora - p["inicio"] < 30 * 86400 and dia(p["inicio"]) != dia(agora)]
    total = len({dia(p["inicio"]) for p in recentes})
    voos = {}
    for p in recentes:
        if p["callsign"] != p["hex"]:
            voos.setdefault(p["callsign"], {})[dia(p["inicio"])] = p     # uma por dia
    ja = {p["callsign"] for p in passagens if dia(p["inicio"]) == dia(agora)}
    atual = time.localtime(agora); minuto = atual.tm_hour * 60 + atual.tm_min
    saida = []
    for cs, dias in voos.items():
        if len(dias) < 3 or cs in ja: continue
        angs = []
        for p in dias.values():
            t = time.localtime(p["h_km"])
            angs.append((t.tm_hour * 60 + t.tm_min) / 1440 * 2 * math.pi)
        s, c = sum(map(math.sin, angs)) / len(angs), sum(map(math.cos, angs)) / len(angs)
        firmeza = math.hypot(s, c)
        if firmeza < 0.95: continue                    # horário muito espalhado (mais de ~1h10)
        media = round(math.atan2(s, c) / (2 * math.pi) * 1440) % 1440
        falta = (media - minuto) % 1440
        observados = set(dias)
        if cobertura is not None:
            for data, minutos in cobertura.items():
                if data < dia(agora) and data >= dia(agora-30*86400) and any(abs(t-media)<=15 for t in minutos):
                    observados.add(data)
            total = len(observados)
        if falta <= 360:
            saida.append({"voo": cs, "hora": f"{media//60:02d}:{media%60:02d}", "falta": falta,
                          "chance": round(100 * len(dias) / total), "dias": len(dias), "total": total,
                          "km": sorted(p["km"] for p in dias.values())[len(dias) // 2]})
    return sorted(saida, key=lambda x: x["falta"])

MODELO = r"""<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mini radar</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<style>body{margin:0;background:@fundo@;color:@texto@;font:14px system-ui}header{padding:10px;display:flex;gap:8px;align-items:center}
h1{font-size:18px;color:@selecao@;margin:0 auto 0 0}button{background:@campo@;color:@texto@;border:0;border-radius:6px;padding:8px 14px}
#mapa,#c3d{height:62vh;width:100%;display:block;touch-action:none}table{width:100%;border-collapse:collapse}td{padding:5px 8px;border-bottom:1px solid @borda@}
header{flex-wrap:wrap}section{overflow:auto;margin:0 8px}th{text-align:left;padding:8px;color:@suave@}td{white-space:nowrap}
#estado{padding:6px 10px;color:@online@}#estado.erro{color:@alerta@}button{cursor:pointer}
h3{color:@suave@;margin:14px 8px 4px}[hidden]{display:none!important}
header{gap:6px}header button,#guia button{min-height:42px;padding:8px 11px}
button[aria-pressed=true],#sensor{background:@bussola@;color:@fundo@;font-weight:650}
#guia{background:@painel@;border-block:1px solid @borda@;padding:12px}
#orientar{display:flex;align-items:center;gap:14px;max-width:620px;margin:auto}
#rosa{width:clamp(100px,29vw,142px);flex:none}
#leitura{font-size:22px;font-weight:650;font-variant-numeric:tabular-nums}
#instrucao{font-weight:600;color:@selecao@;margin-top:6px}
#detalhes{min-width:0;flex:1}#detalhes small,#ajuda{color:@suave@}
#alvo{margin:7px 0 0;width:100%;border:1px solid @borda@;padding:7px;background:@fundo@;color:@texto@;font-size:16px;border-radius:7px}
#acoes{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:10px}
#ajuda,#acoes,#manual{max-width:620px;margin-inline:auto}
#ajuda{margin-top:6px;font-size:13px;line-height:1.4}
#manual input{width:100%;accent-color:@bussola@;min-height:34px}
#guia:not([hidden])~#mapa,#guia:not([hidden])~#c3d{height:45vh}
.feixe{width:130px;height:130px;background:linear-gradient(@bussola@99,transparent 52%);clip-path:polygon(28% 0,72% 0,50% 50%);pointer-events:none}
.feixe:after{content:"";display:block;background:@bussola@;width:3px;height:50%;margin:auto}
@media(max-width:390px){header{padding:6px;gap:4px}header button{padding-inline:8px}h1{font-size:16px}#guia{padding:9px}}
body{background:@fundo@;color:@texto@;font:14px "Segoe UI",system-ui,sans-serif}
header{background:@painel@;border-bottom:1px solid @borda@;padding:10px 14px}
h1{color:@texto@;display:flex;align-items:center;gap:8px;font-size:21px}
.logo{position:relative;width:29px;height:29px;border:2px solid @destaque@;border-radius:50%;box-sizing:border-box;
 background:repeating-radial-gradient(circle,transparent 0 4px,@destaque@ 4px 5px)}
.logo:after{content:"";position:absolute;bottom:50%;left:50%;width:18px;height:2px;transform-origin:left;transform:rotate(-45deg);background:@destaque@}
button{background:@campo@;border:1px solid @borda@;font-weight:600;font-family:inherit;color:@texto@}
button[aria-pressed=true],#sensor{color:@destaque@;background:@campo@;border-color:@destaque@}
#guia{background:@painel@}
#controlePC{max-width:620px;margin:10px auto 0;display:flex;gap:10px;align-items:center}
#transmitir{flex-shrink:0;color:@bussola@;background:@campo@;border:1px solid @bussola@}
#transmitir[aria-pressed=true]{color:@texto@;background:@campo@}
#transmitir:disabled{opacity:.55;cursor:default}
#estadoPC{font-size:13px;color:@bussola@}
#mapa,#c3d{background:@fundo@;height:61vh}
#mapa .leaflet-tile-pane{filter:invert(1) hue-rotate(166deg) brightness(.79) saturate(.8)}
#mapa .leaflet-control-zoom a{background:@painel@;color:@texto@;border-color:@borda@}
#mapa .leaflet-tooltip{background:@fundo@f5;color:@texto@;border:1px solid @borda@;
 padding:2px 6px;box-shadow:none;font:bold 12px system-ui}
#mapa .leaflet-tooltip.ativo{border-color:@selecao@;color:@selecao@}
#mapa .leaflet-tooltip:before{display:none}
#mapa .casa{background:@painel@;border-radius:50%;border:2px solid @destaque@;
 text-align:center;font:700 21px/26px system-ui;color:@texto@;box-sizing:border-box}
#mapa .aviao{display:grid;place-items:center;filter:drop-shadow(0 1px 2px @fundo@)}
#mapa .selecionado{border:2px solid @selecao@;border-radius:50%;background:@fundo@bd;box-sizing:border-box}
#mapa .km{color:@destaque@;white-space:nowrap;font:600 12px system-ui;text-shadow:0 1px 3px black;text-align:center}
#mapa .varredura{width:100%;height:100%;border-radius:50%;background:conic-gradient(transparent @inicio@deg,@feixe@@alfa@ 359.6deg,@feixe@ 359.7deg 360deg);animation:varrer @periodo@s linear infinite}
@keyframes varrer{to{transform:rotate(360deg)}}
@media(prefers-reduced-motion:reduce){#mapa .varredura{animation:none}}
#estado{color:@online@;font-size:13px;padding:9px 12px}
#estado:not(.erro):before{content:"●  "}
#ficha{padding:12px 16px;background:@painel@;border-bottom:1px solid @borda@}
#ficha strong{font-size:20px;color:@selecao@;margin-right:9px}
#ficha small{color:@suave@;font-size:13px}
#ficha button{float:right;font-size:19px;padding:5px 12px}
#medidas{display:grid;grid-template-columns:repeat(4,1fr);border-block:1px solid @borda@;margin:10px 0}
#medidas b{font-size:16px;display:block}
#medidas div{padding:7px 0}
#localizar{color:@destaque@}
#busca{font:16px system-ui;color:@texto@;background:@campo@;border:1px solid @borda@;padding:9px 12px;
 border-radius:7px;box-sizing:border-box;width:min(calc(100% - 24px),400px);margin:12px 12px 0}
#busca::placeholder{color:@suave@}
h3{color:@texto@;margin:15px 12px 8px;font-size:17px}
section{margin:0 12px 14px;background:@painel@;border:1px solid @borda@;border-radius:7px}
th{color:@suave@;background:@campo@}
td{padding:10px 8px;border-color:@borda@}
#agora button{background:none;color:@destaque@;border:0;font-weight:bold;padding:5px 0}
#agora tr.ativo{background:@campo@}
#agora tr.ativo button{color:@selecao@}
@media(max-width:520px){
 header{padding:7px;gap:4px}h1{font-size:16px;gap:5px}.logo{width:22px;height:22px}
 header button{padding-inline:8px;font-size:13px}
 #estado,#fonte{font-size:12px}
 #mapa,#c3d{height:53svh}
 #medidas{grid-template-columns:repeat(2,1fr)}
 #medidas div:nth-child(n+3){border-top:1px solid @borda@}
 #ficha{padding:10px 13px}
}
@media(max-width:355px){.logo{display:none}header button{padding-inline:6px}}
</style>
<header><h1><span class="logo"></span>Mini Radar</h1><button id="bMapa" aria-pressed="true" onclick="modo(0)">Mapa</button><button id="b3d" aria-pressed="false" onclick="modo(1)">3D</button><button id="abrirGuia" aria-pressed="false" aria-controls="guia">◎ Bússola</button>
<span id="controles3d" hidden><button id="bg" onclick="girar=!girar;this.textContent=girar?'⏸ Parar giro':'⟳ Girar'">⟳ Girar</button><button onclick="giro=0;girar=0;sujo=true;document.getElementById('bg').textContent='⟳ Girar'">Norte</button></span></header>
<div id="guia" hidden>
 <div id="orientar">
  <svg id="rosa" viewBox="0 0 140 140" aria-hidden="true">
   <circle cx="70" cy="70" r="62" fill="@fundo@" stroke="@borda@"/>
   <circle cx="70" cy="70" r="57" fill="none" stroke="@borda@" stroke-width="5" stroke-dasharray="1.5 13.423"/>
   <g id="cardeais" fill="@texto@" font-size="14" font-weight="bold" text-anchor="middle">
    <text x="70" y="33" fill="@alerta@">N</text><text x="113" y="75">L</text>
    <text x="70" y="117">S</text><text x="27" y="75">O</text>
   </g>
   <path d="M64 1H76L70 13Z" fill="@bussola@"/>
   <path id="setaAlvo" d="M70 36L82 83L70 77L58 83Z" fill="@selecao@" visibility="hidden"/>
   <circle cx="70" cy="70" r="4" fill="@bussola@"/>
  </svg>
  <div id="detalhes"><div id="leitura">—</div><small id="referencia">Direção a partir de casa</small>
   <select id="alvo" aria-label="Aeronave para localizar"><option value="">Sem aeronaves</option></select>
   <div id="instrucao">Aguardando posições</div><small id="azimute"></small>
  </div>
 </div>
 <div id="acoes"><button id="sensor">Ativar sensor</button><button id="calibrar" hidden>Marcar norte</button><button id="ajustar">Manual</button><button id="fecharGuia">Fechar</button></div>
 <div id="manual" hidden><input id="graus" aria-label="Direção manual em graus" type="range" min="0" max="359" value="0"></div>
 <div id="controlePC"><button id="transmitir" aria-pressed="false" disabled>Enviar ao PC</button>
 <span id="estadoPC" role="status">Aguardando a direção</span></div>
 <div id="ajuda" role="status"></div>
</div>
<a id="fonte" style="float:right;color:@bussola@;padding:6px 10px" target="_blank" rel="noopener noreferrer"></a>
<div id="estado" role="status">Carregando dados…</div><div id="mapa"></div><canvas id="c3d" hidden></canvas>
<div id="ficha" hidden><button id="fecharFicha" aria-label="Fechar detalhes">×</button>
<strong id="nome"></strong><small id="modelo"></small><div id="medidas"></div><div id="localizar"></div></div>
<input type="search" id="busca" aria-label="Buscar aeronave" placeholder="Buscar voo, modelo ou matrícula">
<h3>Aeronaves próximas</h3><section><table><thead><tr><th>Voo</th><th>Modelo</th><th>Distância</th><th>Altitude</th><th>Direção</th><th>Fonte</th></tr></thead><tbody id="agora"></tbody></table></section>
<h3>Sinais sem posição · região desconhecida</h3><section><table><thead><tr><th>Matrícula</th><th>Modelo</th><th>Altitude</th><th>Fonte</th><th>Idade</th></tr></thead><tbody id="sinais"></tbody></table></section>
<h3>Previsão nas próximas 6 h</h3><section><table><thead><tr><th>Voo</th><th>Horário</th><th>Dias observados</th><th>Distância</th></tr></thead><tbody id="prev"></tbody></table></section>
<h3>Hoje</h3><section><table><thead><tr><th>Hora</th><th>Voo</th><th>Menor distância</th><th>Menor altitude</th></tr></thead><tbody id="hoje"></tbody></table></section>
<script>
let D={avioes:[],hoje:[],previsao:[],casa:[0,0]},mapa,camada,giro=0,incl=.45,arr=null,em3d=0,girar=0;
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const tab=(id,l,vazio)=>$(id).innerHTML=l.length?l.map(r=>"<tr>"+r.map(c=>"<td>"+esc(c)+"</td>").join("")+"</tr>").join(""):'<tr><td colspan="5">'+esc(vazio)+'</td></tr>';
const cor=a=>a==null?"@solo@":a<1000?"@baixo@":a<3000?"@medio_voo@":a<8000?"@alto@":"@cruzeiro@";
function modo(v){em3d=v;sujo=true;$("mapa").hidden=!!v;$("c3d").hidden=!v;$("controles3d").hidden=!v;
 $("bMapa").setAttribute("aria-pressed",String(!v));$("b3d").setAttribute("aria-pressed",String(!!v));if(!v&&mapa)mapa.invalidateSize()}
let escolhido="", varredura;
function escolher(id,centralizar=false){
 escolhido=id;
 bussola.selecionar(id);
 mostrarFicha();
 desenharMapa();
 sujo=true;
 const a=D.avioes.find(a=>a.id===id);
 if(centralizar && a){
   if(mapa){modo(0);mapa.panTo([a.lat,a.lon]);$("mapa").scrollIntoView({block:"center"})}
   else $("ficha").scrollIntoView({block:"center"});
 }
}
function mostrarFicha(){
 const a=D.avioes.find(a=>a.id===escolhido);
 $("ficha").hidden=!a;
 if(a){
   $("nome").textContent=a.nome;
   $("modelo").textContent=a.modelo;
   $("localizar").textContent=a.olhar||"";
   const dados=[["Distância",a.dist],["Altitude",a.solo?"Solo":a.altTxt],
     ["Velocidade",a.velocidade||"—"],["Direção",Number.isFinite(a.azimute)?Math.round(a.azimute)%360+"°":"—"]];
   $("medidas").innerHTML=dados.map(([k,v])=>"<div><small>"+k+"</small><b>"+esc(v)+"</b></div>").join("");
 }
 listar();
}
function listar(){
 const termo=$("busca").value.toLowerCase().trim();
 const lista=D.avioes.filter(a=>[a.nome,a.modelo,a.matricula,a.tipo,a.id].join(" ").toLowerCase().includes(termo));
 tab("agora",lista.map(a=>[a.nome,a.modelo,a.dist,a.altTxt,a.olhar,D.demo?"Demo":a.fonte]),termo?"Nenhum resultado":"Nenhum avião agora");
 lista.forEach((a,i)=>{
   const linha=$("agora").rows[i],btn=document.createElement("button");
   btn.textContent=a.nome;
   btn.onclick=()=>escolher(a.id,true);
   linha.cells[0].replaceChildren(btn);
   linha.classList.toggle("ativo",a.id===escolhido);
 });
}
$("busca").oninput=listar;
$("fecharFicha").onclick=()=>escolher("");
function silhueta(a,tinta){
 const giro=Number.isFinite(a.rumo)?a.rumo:0;
 const d=a.classe==="leve"?"M14 2h4l1 9h11v4H19l-1 11 5 1v2H9v-2l5-1-1-11H2v-4h11Z":
   a.classe==="heli"?"M16 1a5 8 0 1 1 0 16a5 8 0 1 1 0-16M14 16h4v12h4v2H10v-2h4ZM2 9h28v2H2Z":
   a.classe==="militar"?"M16 1l4 11 10 11-10-2 3 9-7-3-7 3 3-9-10 2 10-11Z":
   "M16 1Q18 1 18 6V12L30 20V22L18 18V26L23 29V31L16 29L9 31V29L14 26V18L2 22V20L14 12V6Q14 1 16 1";
 return '<svg width="28" height="28" viewBox="0 0 32 32" style="transform:rotate('+giro+'deg)" fill="'+tinta+'">'+
  (Number.isFinite(a.rumo)?'<path d="'+d+'"/>':'<rect x="10" y="10" width="12" height="12"/>')+'</svg>';
}
function iniciarMapa(){
 mapa=L.map("mapa").setView(D.casa,innerWidth<600?9:10);
 L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{attribution:"© OpenStreetMap contributors"}).addTo(mapa);
 camada=L.layerGroup().addTo(mapa);
 const circulos=[10,20,30].map(r=>L.circle(D.casa,{radius:r*1000,fill:false,color:"@aneis@",opacity:.6,weight:1,interactive:false}).addTo(mapa));
 for(const [i,c] of circulos.entries()){
   L.marker([c.getBounds().getNorth(),D.casa[1]],{interactive:false,keyboard:false,
    icon:L.divIcon({className:"km",html:(i+1)*10+" km",iconSize:[48,18],iconAnchor:[24,18]})}).addTo(mapa);
 }
 varredura=L.marker(D.casa,{interactive:false,keyboard:false,pane:"overlayPane"});
 function ajustar(){
   const centro=mapa.latLngToLayerPoint(D.casa);
   const raio=Math.abs(centro.y-mapa.latLngToLayerPoint([circulos[2].getBounds().getNorth(),D.casa[1]]).y);
   if(raio>1200||raio<30){varredura.remove();return}
   varredura.setIcon(L.divIcon({className:"",html:'<div class="varredura"></div>',iconSize:[2*raio,2*raio]})).addTo(mapa);
 }
 ajustar();mapa.on("zoomend",ajustar);
 L.marker(D.casa,{interactive:false,keyboard:false,icon:L.divIcon({className:"casa",html:"⌂",iconSize:[30,30]})}).addTo(mapa);
}
function desenharMapa(){
 if(!window.L){$("mapa").textContent="Sem internet para o mapa. Use o 3D.";return}
 if(!mapa)iniciarMapa();
 camada.clearLayers();
 for(const a of D.avioes){
  const ativo=a.id===escolhido,tinta=ativo?"@selecao@":a.solo?"@solo@":cor(a.alt);
  if(ativo && $("guia").hidden)L.polyline([D.casa,[a.lat,a.lon]],{color:tinta,dashArray:"5 6",weight:2,interactive:false}).addTo(camada);
  L.polyline(a.rastro.map(p=>[p[0],p[1]]),{color:tinta,weight:2,interactive:false}).addTo(camada);
  L.marker([a.lat,a.lon],{title:a.nome,zIndexOffset:ativo?500:0,icon:L.divIcon({className:"aviao"+(ativo?" selecionado":""),iconSize:[36,36],html:silhueta(a,tinta)})})
    .bindTooltip(esc(a.nome)+(ativo?"<br>"+esc(a.altTxt):""),{permanent:true,direction:"right",offset:[12,0],className:ativo?"ativo":""})
    .on("click",()=>escolher(a.id)).addTo(camada);
 }
 bussola.mapa();
}
function desenhar3d(){
 const c=$("c3d"),g=c.getContext("2d");if(c.width!==c.clientWidth)c.width=c.clientWidth;if(c.height!==c.clientHeight)c.height=c.clientHeight;g.clearRect(0,0,c.width,c.height);
 const w=c.width,h=c.height,R=50,e=Math.min(w,h*1.6)/2.3/R;
 const P=(x,y,z)=>{const X=x*Math.cos(giro)-y*Math.sin(giro),Y=x*Math.sin(giro)+y*Math.cos(giro);return[w/2+X*e,h*.68-(Y*Math.sin(incl)+z*Math.cos(incl))*e]};
 const linha=(pts,cr)=>{g.strokeStyle=cr;g.beginPath();pts.forEach((p,i)=>i?g.lineTo(...p):g.moveTo(...p));g.stroke()};
 const xy=(la,lo)=>[(lo-D.casa[1])*111.2*Math.cos(D.casa[0]*Math.PI/180),(la-D.casa[0])*111.2];
 const z=m=>(m||0)/1000*2;
 for(const r of[10,20,30,40,50])linha([...Array(73)].map((_,i)=>P(r*Math.cos(i/36*Math.PI),r*Math.sin(i/36*Math.PI),0)),"@grade@");
 const angulo=bussola.rumo();
 if(angulo!==null){const rad=angulo*Math.PI/180;linha([P(0,0,0),P(R*Math.sin(rad),R*Math.cos(rad),0)],"@bussola@")}
 g.fillStyle="@texto@";g.font="13px system-ui";g.fillText("N",...P(0,R+3,0));g.fillText("casa",...P(0,0,0));
 for(const a of D.avioes){const[x,y]=xy(a.lat,a.lon);if(Math.hypot(x,y)>R)continue;
  linha(a.rastro.map(p=>P(...xy(p[0],p[1]),z(p[2]))),cor(a.alt));linha([P(x,y,0),P(x,y,z(a.alt))],"@eixos@");
  const q=P(x,y,z(a.alt));g.fillStyle=escolhido===a.id?"@selecao@":cor(a.alt);g.beginPath();g.arc(...q,5,0,7);g.fill();g.fillText(a.nome+" "+a.altTxt,q[0]+8,q[1])}
 g.fillStyle="@suave@";g.fillText("raio 50 km · altura ampliada 2× · arraste para girar",8,h-8)
}
const c=$("c3d");c.onpointerdown=e=>{arr=[e.clientX,e.clientY];c.setPointerCapture(e.pointerId)};c.onpointerup=()=>arr=null;
c.onpointermove=e=>{if(!arr)return;giro+=(e.clientX-arr[0])/150;incl=Math.max(.1,Math.min(1.5,incl+(e.clientY-arr[1])/200));arr=[e.clientX,e.clientY];sujo=true};
let sujo=true,versao=null;
window.addEventListener("resize",()=>sujo=true);
function anima(){if(em3d&&!document.hidden&&(sujo||(girar&&!arr))){if(girar&&!arr)giro+=.009;desenhar3d();sujo=false}}
async function atualizar(){try{
 const resp=await fetch("/dados",{cache:"no-store",signal:AbortSignal.timeout(8000)});
 if(!resp.ok)throw Error();
 D=await resp.json();
 if(!D.demo && ["adsb.fi","adsb.lol"].includes(D.fonte)){
   $("fonte").href="https://"+D.fonte+"/";$("fonte").textContent=D.fonte;
 }
 const idade=D.hora?Math.max(0,Math.floor(Date.now()/1000-D.hora)):null;
 const aviso=D.erro||(idade===null?"Aguardando a primeira leitura":idade>60?"Posições antigas":"");
 $("estado").className=aviso?"erro":"";
 $("estado").textContent=(D.demo?"DEMONSTRAÇÃO · ":"")+(aviso?aviso+" · ":"")+(idade===null?"":("Última leitura há "+idade+" s"));
 const recentes=(D.sinais||[]).filter(a=>Date.now()/1000-a.hora<=60);
 tab("sinais",recentes.map(a=>[a.nome,a.modelo,a.alt,a.fonte,Math.max(0,Math.floor(Date.now()/1000-a.hora))+" s"]),"Nenhum sinal sem posição");
 if(idade>D.validade)D.avioes=[];
 const chave=JSON.stringify([D.hora,idade>D.validade,D.erro]);
 if(chave===versao)return;
 versao=chave;sujo=true;bussola.atualizar();
 mostrarFicha();
 tab("prev",D.previsao.map(p=>[p.voo,"por volta de "+p.hora,p.dias+" de "+p.total+" ("+p.chance+"%)",p.km.toFixed(1)+" km"]),"Ainda sem previsões: precisa de alguns dias de histórico");
 tab("hoje",D.hoje,"Nada ainda");desenharMapa()}catch(e){bussola.desconectar();versao=null;$("estado").className="erro";$("estado").textContent="Painel desconectado · exibindo a última leitura"}finally{setTimeout(atualizar,5000)}}
/* BUSSOLA */
atualizar();setInterval(anima,50);
</script>"""

MODELO = MODELO.replace("/* BUSSOLA */", Path(__file__).with_name("bussola.js").read_text(encoding="utf8"))

def pagina_tema(paleta):
    campos = dict(paleta, inicio=360-paleta["abertura"], alfa=f'{round(255*paleta["intensidade"]/100):02x}')
    return re.sub(r"@([a-z_]+)@",lambda m:str(campos[m[1]]),MODELO)


PAGINA = pagina_tema(cores.ativo)


class Pagina(BaseHTTPRequestHandler):
    def autorizado(self):
        if getattr(self.server, "credencial", None):
            esperado = "Basic " + base64.b64encode(("radar:"+self.server.credencial).encode()).decode()
            if not secrets.compare_digest(self.headers.get("Authorization","").encode(), esperado.encode()):
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="Mini Radar"')
                self.end_headers()
                return False
        return True

    def do_POST(self):
        if not self.autorizado(): return
        if self.path != "/bussola":
            self.send_error(404)
            return
        protocolo = "https" if isinstance(self.connection,ssl.SSLSocket) else "http"
        host = self.headers.get("Host","")
        if (self.headers.get("Origin") != f"{protocolo}://{host}" or
                self.headers.get("X-Mini-Radar") != "bussola" or
                self.headers.get_content_type() != "application/json"):
            self.send_error(403)
            return
        try:
            tamanho = int(self.headers.get("Content-Length","0"))
            if not 0 < tamanho <= 256 or "Transfer-Encoding" in self.headers:
                raise ValueError
            self.connection.settimeout(2)
            dados = json.loads(self.rfile.read(tamanho))
            status = bussola_pc.receber(dados["sessao"],dados["graus"],dados["modo"])
        except (ValueError,KeyError,TypeError,TimeoutError):
            status = 400
        self.send_response(status)
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length","0")
        self.end_headers()

    def do_GET(self):
        if not self.autorizado(): return
        if self.path not in ("/","/dados"):
            self.send_error(404)
            return
        dados = self.path == "/dados"
        corpo = foto if dados else PAGINA.encode()
        self.send_response(200)
        self.send_header("Content-Type", ("application/json" if dados else "text/html") + "; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.end_headers(); self.wfile.write(corpo)
    def log_message(self, *a): pass

def contexto_https():
    cert, chave = CERTIFICADOS / "radar.crt", CERTIFICADOS / "radar.key"
    if not (cert.exists() or chave.exists() or os.getenv("RADAR_HTTPS_HOST")):
        return None
    if not (cert.is_file() and chave.is_file()):
        raise OSError("HTTPS incompleto. Confira radar.crt e radar.key em certificados.")
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexto.load_cert_chain(cert, chave, password="")
    return contexto


def servir(host, credencial=None, contexto=None):
    srv = ThreadingHTTPServer((host, PORTA), Pagina)
    srv.credencial = credencial
    if contexto:
        try:
            srv.socket = contexto.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
        except Exception:
            srv.server_close()
            raise
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

def iniciar_local():
    global servidor
    if servidor is None: servidor = servir("127.0.0.1")


def abrir():
    iniciar_local()
    webbrowser.open(f"http://127.0.0.1:{PORTA}")

def endereco():
    global compartilhado, senha
    if compartilhado is None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            u.connect(("8.8.8.8", 80))
            ip = u.getsockname()[0]
        if not ipaddress.ip_address(ip).is_private:
            raise OSError("Use uma rede local privada.")
        contexto = contexto_https()
        host = os.getenv("RADAR_HTTPS_HOST") or ip
        if host != ip and socket.gethostbyname(host) != ip:
            raise OSError("RADAR_HTTPS_HOST deve apontar para o endereço local deste computador.")
        senha = secrets.token_urlsafe(10)
        compartilhado = servir(ip, senha, contexto)
        compartilhado.url = f"{'https' if contexto else 'http'}://{host}:{PORTA}"
    dica = ("Toque em Bússola e permita o uso do sensor." if compartilhado.url.startswith("https:")
            else "Em HTTP a bússola é manual. Para o sensor, use Mais → Bússola no Android (USB) ou configure HTTPS.")
    return f"Abra {compartilhado.url} na mesma rede.\nUsuário radar\nSenha {senha}\n\n{dica}"

def encerrar():
    global compartilhado, servidor, senha
    for srv in (compartilhado, servidor):
        if srv:
            srv.shutdown()
            srv.server_close()
    compartilhado = servidor = senha = None
    bussola_pc.limpar()

def falha(motivo):
    global foto
    foto = json.dumps(dict(json.loads(foto),erro=motivo)).encode()

def instalar(m, olhar):
    global foto
    foto = json.dumps({"casa": [m.LAT, m.LON], "fonte":m.coleta.fonte, "demo":m.DEMO, "avioes": [], "hoje": [], "previsao": []}).encode()
    avisados = set()
    def registrar2(lista, agora=None):
        global foto
        agora = agora or time.time()
        avioes = []
        for a in sorted(lista, key=lambda a: m.posicao(a["lat"], a["lon"])[0]):
            pos = (m.historico.get(a["hex"]) or {}).get("pos", [])[-40:]
            km, angulo = m.posicao(a["lat"],a["lon"])
            avioes.append({"id":a["hex"],"azimute":math.degrees(angulo)%360 if km>.01 else None,
                           "solo":a.get("alt_baro")=="ground","hora":a.get("hora",agora),
                           "matricula":a.get("r"),"tipo":a.get("t"),"classe":m.cartografia.tipo(m,a),
                           "velocidade":f'{a["gs"]*1.852:.0f} km/h' if a.get("gs") is not None else None,
                           "nome": identificacao(a), "modelo": m.modelo_extenso(a.get("t")), "fonte":a.get("fonte",m.coleta.fonte),
                           "lat": a["lat"], "lon": a["lon"], "alt": m.altitude_m(a), "altTxt": m.fmt_m(m.altitude_m(a)),
                           "rumo": a.get("track"), "dist": m.fmt_km(m.posicao(a["lat"], a["lon"])[0]),
                           "olhar": olhar(a), "rastro": [[p[1], p[2], p[3] * 0.3048 if p[3] is not None else None] for p in pos]})
        recentes = [p for p in m.todas_passagens() if agora - p["inicio"] < 30*86400]
        previsao = prever(recentes, agora, m.banco.cobertura())
        hoje = [[m.fmt_hora(p["inicio"]), p["callsign"], m.fmt_km(p["km"]), m.fmt_m(p["alt_min"])]
                for p in sorted(recentes,key=lambda p:p["inicio"],reverse=True) if m.fmt_data(p["inicio"]) == m.fmt_data(agora)][:50]
        sinais = [dict(nome=a.get("r") or identificacao(a),modelo=m.modelo_extenso(a.get("t")),
                       alt="Solo" if a.get("alt_baro")=="ground" else m.fmt_m(m.altitude_m(a)),
                       fonte="Demo" if m.DEMO else a["fonte"],hora=a["hora"]) for a in m.sem_posicao]
        foto = json.dumps({"casa": [m.LAT, m.LON], "hora": agora, "demo":m.DEMO, "fonte":m.coleta.fonte,"sinais":sinais,
                           "validade":m.coleta.intervalo+30, "avioes": avioes, "hoje": hoje, "previsao": previsao}).encode()
        if m.erro_dados: falha(m.erro_dados)
        if m.DEMO: return
        for p in previsao:                       # avisa uns 10 min antes de quem costuma passar perto
            chave = (p["voo"], m.fmt_data(agora))
            if p["falta"] <= 10 and p["chance"] >= 60 and p["km"] <= m.alerta.get() and chave not in avisados:
                avisados.add(chave)
                m.notificar("Passagem prevista", f"{p['voo']} costuma passar por volta das {p['hora']}")
                if m.var_voz.get():
                    m.falar(f"Previsão: {m.nome_falado(p['voo'])} costuma passar daqui a uns dez minutos.")
    return registrar2
