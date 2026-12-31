"""Desenho do radar e projeção 3D. Posições em km a partir da casa."""
import math
from cores import ativo as C, mapa
import time
from functools import lru_cache
from sinais import identificacao

CIANO, OURO, CLARO, ESCURO = "#31eef0", "#ffca53", "#f2f8ff", "#06121d"
CORES = ("#67ece9", "#81dcff", "#f0f6fc", "#b3bdfd")


def noturno(img, paleta=None):
    """Realça a rede viária e separa água, vegetação e áreas urbanas do mapa em cache."""
    from PIL import Image, ImageChops, ImageOps
    terra, vias, mata_cor, agua_cor = paleta or mapa()
    r,g,b = img.split()
    agua = ImageChops.subtract(b,r).point(lambda v:max(0,min(255,(v-6)*8)))
    mata = ImageChops.subtract(g,b).point(lambda v:max(0,min(155,(v-9)*5)))
    luz = img.convert("L").point(lambda v:min(255,abs(239-v)*2.4+max(0,v-239)*3))
    base = ImageOps.colorize(luz,terra,vias)
    base = Image.composite(Image.new("RGB",img.size,mata_cor),base,mata)
    return Image.composite(Image.new("RGB",img.size,agua_cor),base,agua)


def tipo(m,a):
    t = a.get("t") or ""
    if t in m.HELICOPTEROS or a.get("category")=="A7": return "heli"
    if "militar" in m.motivo_raro(a): return "militar"
    if t.startswith(("BE","PA","C1","C2","SR","PC","AT","P2","P3")) or a.get("category")=="A1": return "leve"
    return "jato"


@lru_cache(maxsize=180)
def icone(classe,cor,rumo,px=32):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA",(144,144))
    d = ImageDraw.Draw(im)
    if classe=="heli":
        d.ellipse((55,26,89,83),fill=cor)
        d.polygon([(63,62),(81,62),(75,130),(69,130)],fill=cor)
        d.line((55,123,89,123),fill=cor,width=6)
        d.ellipse((24,12,120,108),outline=cor,width=3)
        for x in (31,113): d.line((x,19,144-x,101),fill=cor,width=7)
    else:
        if classe=="militar":
            pts = [(72,7),(79,36),(88,41),(94,65),(127,99),(87,94),(99,127),(72,115)]
        elif classe=="leve":
            pts = [(72,15),(79,19),(82,46),(127,48),(130,53),(130,65),(82,66),
                   (77,108),(96,113),(96,122),(76,121),(72,128)]
            d.line((51,15,93,15),fill=cor,width=4)
        else:
            pts = [(72,7),(78,12),(81,22),(81,48),(132,83),(132,92),
                   (81,74),(78,108),(98,123),(98,130),(75,124),(72,133)]
            for x in (45,99): d.rounded_rectangle((x-5,49,x+5,70),3,fill=cor)
        d.polygon(pts+[(144-x,y) for x,y in reversed(pts)],fill=cor)
    return im.rotate(-rumo,resample=Image.Resampling.BICUBIC).resize((px,px),Image.Resampling.LANCZOS)


@lru_cache(maxsize=200)
def imagem(classe,cor,rumo,px):
    from PIL import ImageTk
    return ImageTk.PhotoImage(icone(classe,cor,rumo,px))


def simbolo(t,x,y,classe,cor,rumo,px=32):
    if rumo is None:
        t.create_rectangle(x-6,y-6,x+6,y+6,fill=cor,outline=ESCURO)
        return
    try:
        img = imagem(classe,cor,round(rumo/3)*3,px)
        t.visiveis.append(img)
        t.create_image(x,y,image=img)
    except ImportError:
        a = math.radians(rumo)
        t.create_polygon(*[(x+s*math.sin(a+b),y-s*math.cos(a+b))
                           for s,b in ((13,0),(11,2.55),(6,math.pi),(11,-2.55))],fill=cor)


def cor_altitude(m,a):
    alt = m.altitude_m(a)
    if alt is None or a.get("alt_baro")=="ground": return m.SOLO
    return CORES[0 if alt<1000 else 1 if alt<3000 else 2 if alt<8000 else 3]


def _fundo(m,w,h,r,alcance,achatamento):
    t = m.tela
    x,y = m.cxG,m.cyG
    def elipse(raio,**kw):
        t.create_oval(x-raio,y-raio*achatamento,x+raio,y+raio*achatamento,**kw)
    if not m.modo3d:
        m.desenhar_mapa(w,h,alcance/r)
        m.desenhar_calor()
    else:
        for i in range(-10,11):
            xx,yy = x+i*r/10,y+i*r*achatamento/10
            t.create_line(xx,y-r*achatamento,xx,y+r*achatamento,fill=C["grade"])
            t.create_line(x-r,yy,x+r,yy,fill=C["grade"])
        t.create_text(w-15,70,text="Altura ampliada 2×  ·  Norte ao fundo",anchor="e",fill=C["suave"])
    t.create_line(0,y,w,y,fill=C["eixos"],dash=(6,5))
    t.create_line(x,0,x,h,fill=C["eixos"],dash=(6,5))
    for i in (1,2,3):
        ri = r*i/3
        elipse(ri,outline=C["externo"] if i==3 else C["aneis"])
        km = alcance*i/3
        texto = f"{km:.1f}".removesuffix(".0").replace(".",",")+" km"
        yy = y-ri*achatamento-11
        t.create_rectangle(x-29,yy-9,x+29,yy+9,fill=ESCURO,outline="")
        t.create_text(x,yy,text=texto,font=("Segoe UI",-12,"bold"),fill=CIANO)
    for grau in range(0,360,10):
        a = math.radians(grau)
        u,v = math.sin(a),-math.cos(a)*achatamento
        p = r-(6 if grau%30==0 else 3)
        t.create_line(x+r*u,y+r*v,x+p*u,y+p*v,fill=C["externo"])
    t.create_oval(x-15,y-15,x+15,y+15,outline=CIANO,fill=C["campo"],width=2)
    t.create_polygon(x-9,y,x,y-9,x+9,y,x+7,y,x+7,y+7,x+2,y+7,x+2,y+1,
                     x-2,y+1,x-2,y+7,x-7,y+7,x-7,y,fill=CLARO)
    if w>530:
        xx,yy = w-49,h-66
        t.create_oval(xx-34,yy-34,xx+34,yy+34,fill=ESCURO,outline=C["borda"])
        for rot,dx,dy in (("N",0,-23),("S",0,23),("L",23,0),("O",-23,0)):
            t.create_text(xx+dx,yy+dy,text=rot,fill=CIANO if rot=="N" else CLARO,font=("Segoe UI",-11,"bold"))
        t.create_polygon(xx,yy-15,xx+5,yy+9,xx,yy+5,xx-5,yy+9,fill=CLARO)
    t.addtag_all("base")


def na_mira(azimute, direcao):
    return abs((azimute-direcao+180)%360-180) <= 7


def apontar(m, leitura):
    """O setor parte de casa, inclusive quando a câmera acompanha um voo."""
    t = m.tela
    graus, modo = leitura
    x,y = m.cxG,m.cyG
    r = m.rG
    fator = .49 if m.modo3d else 1
    if m.foco:
        r = max(r, math.hypot(t.winfo_width()/2-x,(t.winfo_height()/2-y)/fator))
    def ponta(delta,distancia):
        ang = math.radians(graus+delta)
        return x+distancia*math.sin(ang), y-distancia*fator*math.cos(ang)

    setor = [ponta(-7,16),*(ponta(a,r) for a in range(-7,8)),ponta(7,16)]
    t.create_polygon(*setor,fill="",outline=C["bussola"],tags="varredura")
    t.create_line(*ponta(0,16),*ponta(0,r),width=2,fill=C["bussola"],arrow="last",tags="varredura")
    if t.find_withtag("base"): t.tag_raise("varredura","base")
    agora = time.time()
    alvos = []
    for a in m.avioes:
        chave = a["hex"]
        if (chave not in t.alvos or a.get("alt_baro")=="ground" or
                agora-a["hora"]>60 or m.erro_dados):
            continue
        km,ang = m.posicao(a["lat"],a["lon"])
        if km<=.01 or not na_mira(math.degrees(ang),graus): continue
        ax,ay = t.alvos[chave]
        t.create_oval(ax-25,ay-25,ax+25,ay+25,outline=C["bussola"],width=3,
                      tags=("varredura","aviao_na_mira"))
        alvos.append((km,identificacao(a)))

    rotulo = {"sensor":"Bússola","giro":"Giroscópio","manual":"Manual"}[modo]
    lado = ("N","NE","L","SE","S","SO","O","NO")[int((graus+22.5)/45)%8]
    texto = f"{rotulo}   {int(graus+0.5)%360}° {lado}"
    if alvos:
        texto += "   ·   "+min(alvos)[1]
        if len(alvos)>1: texto += f" +{len(alvos)-1}"
    else:
        texto += "   ·   Sem alvo à frente"
    aviso = t.create_text(26,83,anchor="w",text=texto,fill=C["texto"],
                          font=("Segoe UI",-14,"bold"),tags="varredura")
    largura = t.bbox(aviso)[2]+11
    t.create_rectangle(14,67,largura,99,fill=C["painel"],outline=C["bussola"],tags="varredura")
    t.tag_raise(aviso)


def varrer(m):
    t = m.tela
    if not m.rG or m.janela.state()=="iconic": return
    leitura = m.web.bussola_pc.ler()
    if leitura is not None:
        chave = (leitura,t.versao,int(time.monotonic()),m.erro_dados)
        if getattr(t,"ultima_direcao",None)==chave: return
        t.ultima_direcao = chave
        t.delete("varredura")
        apontar(m,leitura)
        return
    if getattr(t,"ultima_direcao",None) is not None:
        t.ultima_direcao = None
        t.delete("varredura")
    if not m.opcoes.get("varredura") or m.modo3d:
        t.delete("varredura")
        return
    x,y,r = m.cxG,m.cyG,m.rG
    ang = time.monotonic()*math.tau/C["periodo"]
    intensidade = 0 if m.opcoes["economia"] else C["intensidade"]
    feixe(t,x,y,r,ang,C["feixe"],intensidade,C["abertura"])


def gradiente(r,ang,cor,intensidade,abertura):
    """Só rasteriza a área ocupada pela cauda. O alfa se reduz até zero."""
    from PIL import Image, ImageDraw, ImageColor
    passos = 64
    delta = math.radians(abertura)/passos
    pontos = [(round(r*math.sin(ang-i*delta)),round(-r*math.cos(ang-i*delta)))
              for i in range(passos+1)]
    xs,ys = zip((0,0),*pontos)
    x,y = min(xs),min(ys)
    im = Image.new("RGBA",(max(xs)-x+1,max(ys)-y+1))
    d = ImageDraw.Draw(im)
    rgb = ImageColor.getrgb(cor)
    for i in reversed(range(passos)):
        alfa = round(255*intensidade/100*(1-i/passos)**1.7)
        d.polygon([(-x,-y),*( (a-x,b-y) for a,b in pontos[i:i+2])],fill=(*rgb,alfa))
    d.ellipse((-x-16,-y-16,-x+16,-y+16),fill=(0,0,0,0))
    return im,x,y


def feixe(t,x,y,r,ang,cor,intensidade,abertura):
    u,v = math.sin(ang),-math.cos(ang)
    foto = None
    if intensidade:
        try:
            from PIL import ImageTk
            im,dx,dy = gradiente(r,ang,cor,intensidade,abertura)
            foto = ImageTk.PhotoImage(im,master=t)
        except ImportError:
            pass
    if not t.find_withtag("raio") or bool(foto)!=bool(t.find_withtag("cauda")):
        t.delete("varredura")
        if foto:
            t.create_image(0,0,anchor="nw",tags=("varredura","cauda"))
        t.create_line(0,0,0,0,tags=("varredura","raio"))
        if t.find_withtag("base"): t.tag_raise("varredura","base")
    if foto:
        t.coords("cauda",x+dx,y+dy)
        t.itemconfigure("cauda",image=foto)
    t.foto_feixe = foto
    t.itemconfigure("raio",fill=cor)
    t.coords("raio",x+u*16,y+v*16,x+u*r,y+v*r)


def _etiqueta(t,x,y,texto,cor,detalhe,ocupados,prioridade):
    w,h = t.winfo_width(),t.winfo_height()
    fonte = ("Segoe UI",-13,"bold")
    label = t.create_text(0,0,text=texto,font=fonte,anchor="nw",fill=cor)
    largura = max(t.bbox(label)[2]+11,len(detalhe)*7+10)
    altura = 42 if detalhe else 24
    pos = [(x+20,y-altura/2),(x-20-largura,y-altura/2),(x-largura/2,y-altura-20),(x-largura/2,y+20)]
    def penalidade(p):
        a,b = p
        fora = a<2 or b<2 or a+largura>w-2 or b+altura>h-2
        return 10*fora+sum(a<d and a+largura>c and b<f and b+altura>e for c,e,d,f in ocupados)
    a,b = min(pos,key=penalidade)
    if penalidade((a,b)) and not prioridade:
        t.delete(label)
        return
    a,b = max(1,min(w-largura-1,a)),max(1,min(h-altura-1,b))
    ocupados.append((a,b,a+largura,b+altura))
    t.create_rectangle(a,b,a+largura,b+altura,fill=ESCURO,outline=cor if prioridade else C["borda"])
    t.coords(label,a+5,b+2)
    t.tag_raise(label)
    if detalhe:
        t.create_text(a+5,b+21,text=detalhe,font=("Segoe UI",-12),anchor="nw",fill=CLARO if prioridade else C["previsao"])

def desenhar(m):
    t = m.tela
    if not t.winfo_exists() or m.janela.state()=="iconic" or not hasattr(m,"desenhar_calor"): return
    w,h = t.winfo_width(),t.winfo_height()
    r = min(w/2-22,h/2-62)
    if r<40: return
    alcance = m.escala.get()/m.zoom
    fator = .49 if m.modo3d else 1
    if m.modo3d: r = min(w*.45,h*.65)
    cx,cy = w/2,h*(.64 if m.modo3d else .49)
    def delta(lat,lon):
        km,ang = m.posicao(lat,lon)
        return r*km/alcance*math.sin(ang),-r*km/alcance*math.cos(ang)*fator
    def altura(alt):
        return min(max(0,alt or 0)*.002*r/alcance,h*.40) if m.modo3d else 0
    alvo = m.achar(m.foco) if m.foco else None
    if alvo:
        dx,dy = delta(alvo["lat"],alvo["lon"])
        cx -= dx
        cy += altura(m.altitude_m(alvo))-dy
    m.cxG,m.cyG,m.rG = cx,cy,r
    chave = (w,h,cx,cy,alcance,m.modo3d,m.var_mapa.get(),id(m.mapa_base),
             m.opcoes.get("calor"),m.ultimo_ok if m.opcoes.get("calor") else 0)
    if getattr(t,"chave_base",None)!=chave:
        t.delete("all")
        _fundo(m,w,h,r,alcance,fator)
        t.chave_base = chave
    else: t.delete("!base&&!varredura")
    t.visiveis = []
    t.versao = getattr(t,"versao",0)+1
    t.alvos = {}
    def xy(lat,lon,alt=0):
        x,y = delta(lat,lon)
        return cx+x,cy+y-altura(alt)
    itens = []
    for a in m.avioes:
        chave = a["hex"]
        la,lo = a["lat"],a["lon"]
        x,y = xy(la,lo,m.altitude_m(a))
        if x<-10 or x>w+10 or y<-10 or y>h+10: continue
        if not alvo and m.posicao(la,lo)[0]>alcance: continue
        ativo = chave==m.selecionado
        emerg = str(a.get("squawk")) in m.EMERGENCIA
        cor = m.EMERCOR if emerg else OURO if ativo else cor_altitude(m,a)
        t.alvos[chave] = (x,y)
        itens.append((a,x,y,ativo,emerg,cor))
        if ativo: t.create_line(cx,cy,x,y,fill=OURO,dash=(5,5))
        pontos = m.rastros.get(chave,[])
        if len(pontos)>1:
            pts = [xy(*p) for p in pontos]
            t.create_line(*pts,fill=cor,width=2 if ativo else 1,smooth=True)
        if m.modo3d:
            ex,ey = xy(la,lo)
            t.create_line(ex,ey,x,y,fill=C["eixos"],dash=(2,3))
            t.create_oval(ex-2,ey-2,ex+2,ey+2,fill=cor)
    ocupados = [(x-15,y-15,x+15,y+15) for x,y in t.alvos.values()]
    ocupados.extend([(0,0,325,56),(w-130,0,w,56),(w/2-190,h-78,w/2+190,h)])
    for a,x,y,ativo,emerg,cor in sorted(itens,key=lambda p:not p[3]):
        km,dist,tempo,parado = m.cpa(a)
        hover = a["hex"]==m.hover_hex
        if emerg or km<=m.alerta.get():
            t.create_oval(x-21,y-21,x+21,y+21,outline=m.EMERCOR if emerg else m.ALERTA,width=2)
        if ativo or hover:
            t.create_oval(x-18,y-18,x+18,y+18,outline=OURO if ativo else CLARO,width=2,fill=ESCURO)
        simbolo(t,x,y,tipo(m,a),cor,a.get("track"),32 if ativo else 29)
        taxa = a.get("baro_rate") or 0
        texto = ("★ " if m.motivo_raro(a) else "")+identificacao(a)+(" ▲" if taxa>100 else " ▼" if taxa< -100 else "")
        detalhe = m.fmt_m(m.altitude_m(a)) if ativo or hover else ""
        if not detalhe and not parado and dist is not None and dist<m.alerta.get()*2 and 0<tempo<=900 and km>dist:
            detalhe = f"mín {m.fmt_km(dist)} em {max(1,round(tempo/60))} min"
        _etiqueta(t,x,y,texto,cor if ativo or emerg else CLARO,detalhe,ocupados,ativo or hover or emerg)
    if m.replay:
        pts = m.replay["pontos"]
        t.create_line(*[xy(p[1],p[2]) for p in pts],fill=m.REPLAYCOR,width=2)
        instante,la,lo,trk = m.dados.interpolar(pts,m.replay["p"])
        simbolo(t,*xy(la,lo),"jato",m.REPLAYCOR,trk)
        hora = time.strftime("%H:%M:%S",time.localtime(instante))
        t.create_rectangle(w/2-175,h-70,w/2+175,h-26,fill=ESCURO,outline=C["borda"])
        t.create_text(w/2,h-54,fill=m.REPLAYCOR,text=f"▶ {m.replay['nome']}  ·  {hora}  ·  ×{m.replayVel} min/s")
        t.create_line(w/2-150,h-36,w/2+150,h-36,fill=C["borda"],width=3)
        t.create_line(w/2-150,h-36,w/2-150+300*m.replay["p"],h-36,fill=m.REPLAYCOR,width=3)
