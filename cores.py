"""Paleta do perfil, compartilhada pelo radar Tk e pelo painel web."""
import json
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, ttk

GRUPOS = {
    "Radar": [
        ("feixe","Varredura","#39dcd8"), ("aneis","Anéis internos","#248e99"),
        ("externo","Anel externo","#26c3c6"), ("eixos","Eixos","#528390"),
        ("bussola","Bússola","#83cbff"), ("grade","Grade 3D","#0e2939"),
        ("previsao","Previsão","#ffae80"), ("replay","Replay","#7fd8ff")],
    "Aeronaves": [
        ("baixo","Até 999 m","#67ece9"), ("medio_voo","1.000 a 2.999 m","#81dcff"),
        ("alto","3.000 a 7.999 m","#f0f6fc"), ("cruzeiro","8.000 m ou mais","#b3bdfd"),
        ("solo","Solo ou sem altitude","#8a97a0"), ("selecao","Seleção","#ffca53"),
        ("alerta","Proximidade","#ff6b6b"), ("emergencia","Emergência","#ff922b")],
    "Interface": [
        ("fundo","Fundo","#06121d"), ("painel","Painéis","#091a28"),
        ("campo","Botões e campos","#102839"), ("borda","Bordas","#2b4a5f"),
        ("texto","Texto","#f2f8ff"), ("suave","Texto secundário","#adc4d8"),
        ("destaque","Destaques","#31eef0"), ("online","Conectado","#66dba5")],
    "Mapa": [
        ("terra","Terreno","#071622"), ("vias","Vias e nomes","#59738b"),
        ("agua","Água","#0a4158"), ("mata","Vegetação","#0b2a2d"),
        ("frio","Pouco tráfego","#ffd60a"), ("medio","Tráfego médio","#ff9500"),
        ("quente","Muito tráfego","#ff3b30")],
}
PADRAO = {k:cor for grupo in GRUPOS.values() for k,_,cor in grupo}
LIMITES = {"intensidade":(0,40,17), "abertura":(5,36,18), "periodo":(4,20,8)}
PADRAO.update({k:v for k,(_,_,v) in LIMITES.items()})
TEMAS = {
    "Oceano": PADRAO,
    "Esmeralda": dict(PADRAO, fundo="#071512", painel="#0b201a", campo="#15332a", borda="#335649",
        destaque="#64f5ae", feixe="#56ff99", aneis="#318c69", externo="#53be83", eixos="#568876",
        baixo="#89ffc9", medio_voo="#8addff", alto="#f5fff6", cruzeiro="#d3c0ff", suave="#b2cfc1",
        terra="#081b15", vias="#608373", agua="#123e42", mata="#124628", grade="#173329"),
    "Ametista": dict(PADRAO, fundo="#110f1d", painel="#1b182b", campo="#2a243f", borda="#53476b",
        destaque="#cfb0ff", feixe="#c393ff", aneis="#8162ae", externo="#aa89ed", eixos="#806798",
        baixo="#5efad2", medio_voo="#9addff", alto="#fff8f2", cruzeiro="#efafff", suave="#cac1df",
        terra="#161324", vias="#7a7395", agua="#252f57", mata="#182e34", grade="#312748"),
}
ativo = PADRAO.copy()


def mapa():
    return tuple(ativo[k] for k in ("terra","vias","mata","agua"))


def carregar(caminho):
    resultado = PADRAO.copy()
    try:
        valores = json.loads(caminho.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return resultado
    if isinstance(valores,dict):
        for k in resultado:
            v = valores.get(k)
            if k in LIMITES:
                a,b,_ = LIMITES[k]
                if type(v) is int and a <= v <= b:
                    resultado[k] = v
            elif isinstance(v,str) and re.fullmatch("#[0-9a-fA-F]{6}",v):
                resultado[k] = v.lower()
    return resultado


def vinculos(m):
    """Identifica a função de cada cor uma vez, antes da primeira personalização."""
    papeis = {v:k for k,v in PADRAO.items() if k not in LIMITES}
    opcoes = {"background","foreground","activebackground","activeforeground","highlightbackground",
              "troughcolor","selectcolor","selectbackground","selectforeground","insertbackground"}
    def visitar(w):
        if isinstance(w,tk.Toplevel):
            return
        campos = {}
        for chave in opcoes.intersection(w.keys()):
            valor = str(w.cget(chave))
            if valor in papeis:
                campos[chave] = papeis[valor]
        if campos:
            yield w,campos
        for filho in w.winfo_children():
            yield from visitar(filho)
    return list(visitar(m.janela))


def aplicar(m, valores, salvar=True):
    anterior = mapa()
    ativo.update(valores)
    v,c,j = m.visual,m.cartografia,m.janela
    v.FUNDO = c.ESCURO = m.FUNDO = ativo["fundo"]
    v.TEXTO = c.CLARO = m.TEXTO = ativo["texto"]
    v.CIANO = c.CIANO = ativo["destaque"]
    v.OURO = c.OURO = m.AVIAO = ativo["selecao"]
    v.BORDA,v.SUAVE,v.PAINEL,v.CAMPO = (ativo[k] for k in ("borda","suave","painel","campo"))
    m.ALERTA,m.EMERCOR,m.SOLO,m.REPLAYCOR = (ativo[k] for k in ("alerta","emergencia","solo","replay"))
    c.CORES = tuple(ativo[k] for k in ("baixo","medio_voo","alto","cruzeiro"))
    m.web.PAGINA = m.web.pagina_tema(ativo)
    v.tema(j)
    for w,campos in j.vinculos_cores:
        if not w.winfo_exists(): continue
        w.configure(**{k:ativo[papel] for k,papel in campos.items()})
        if hasattr(w,"fundo"): w.fundo = w.cget("background")
    j.atualizar_voz()
    j.cores_modo()
    j.logo.itemconfigure("aros",outline=v.CIANO)
    j.logo.itemconfigure("traço",fill=v.CIANO)
    m.lista_perto.tag_configure("par",background=v.CAMPO)
    m.lista_perto.tag_configure("impar",background=v.PAINEL)
    m.painel_foto.chave = m.tela.chave_base = None
    m.mapa_cache = (None,None)
    if salvar:
        m.banco.enviar("cores",m.gravar_seguro,j.arq_cores,json.dumps(ativo))
        if anterior != mapa() and m.mapa_base is not None:
            threading.Thread(target=m.preparar_mapa,daemon=True).start()
        v.foto(m)
        m.desenhar()
        c.varrer(m)


def instalar(m):
    j = m.janela
    j.arq_cores = Path(m.pasta_dados)/"cores.json"
    j.vinculos_cores = vinculos(m)
    aplicar(m,carregar(j.arq_cores),salvar=False)


def luminancia(cor):
    def linear(v):
        return v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4
    return sum(peso*linear(int(cor[i:i+2],16)/255) for i,peso in ((1,.2126),(3,.7152),(5,.0722)))


def editar(m):
    j = m.janela
    if getattr(j,"editor_cores",None) and j.editor_cores.winfo_exists():
        j.editor_cores.lift()
        return
    w = j.editor_cores = tk.Toplevel(j)
    w.title("Cores e varredura")
    w.transient(j)
    w.resizable(False,False)
    w.bind("<Escape>",lambda _:w.destroy())
    p = ativo.copy()
    topo = ttk.Frame(w,padding=(18,14,18,8))
    topo.pack(fill="x")
    ttk.Label(topo,text="Cores e varredura",font=m.visual.fonte(20,"bold")).pack(side="left")
    escolha = ttk.Combobox(topo,values=list(TEMAS),width=16,state="readonly")
    escolha.pack(side="right")
    ttk.Label(topo,text="Tema").pack(side="right",padx=9)
    previa = tk.Canvas(w,width=540,height=144,highlightthickness=0)
    previa.pack(padx=18,pady=5)
    abas = ttk.Notebook(w)
    abas.pack(fill="x",padx=18,pady=6)
    botoes,escalas = {},{}
    aviso = ttk.Label(w)
    def atualizar():
        escolha.set(next((nome for nome,valores in TEMAS.items() if p==valores),"Personalizado"))
        for k,b in botoes.items():
            tinta = "#000000" if luminancia(p[k])>.18 else "#ffffff"
            b.config(text=p[k].upper(),background=p[k],foreground=tinta,
                     activebackground=p[k],activeforeground=tinta)
        previa.delete("all")
        previa.config(bg=p["terra"])
        previa.create_polygon(0,112,80,125,175,100,243,144,0,144,fill=p["agua"])
        for r in (32,66,101):
            previa.create_oval(135-r,96-r,135+r,96+r,outline=p["externo" if r==101 else "aneis"])
        previa.create_line(0,96,270,96,fill=p["eixos"],dash=(5,5))
        previa.addtag_all("base")
        m.cartografia.feixe(previa,135,96,101,.97,p["feixe"],p["intensidade"],p["abertura"])
        previa.create_oval(131,92,139,100,fill=p["destaque"],outline="")
        previa.create_text(182,53,text="✈",font=m.visual.fonte(24),fill=p["baixo"])
        previa.create_rectangle(270,0,540,144,fill=p["painel"],outline="")
        for i,(nome,cor) in enumerate((("Mini Radar","destaque"),("Voo de exemplo","texto"),
                                       ("12,4 km   ·   850 m","suave"),("Selecionado","selecao"))):
            previa.create_text(295,23+32*i,text=nome,anchor="w",fill=p[cor],font=m.visual.fonte(16,"bold"))
        def contraste(a,b):
            x,y = sorted((luminancia(p[a]),luminancia(p[b])))
            return (y+.05)/(x+.05)
        baixo = any(contraste(a,b)<3 for a in ("texto","suave","destaque") for b in ("fundo","painel","campo"))
        aviso.config(text="Pouco contraste entre o texto e o fundo." if baixo else
                     "O painel web usa as novas cores ao recarregar a página.")
    def mudar(k):
        cor = colorchooser.askcolor(p[k],parent=w,title="Escolha a cor")[1]
        if cor:
            p[k] = cor.lower()
            atualizar()
    for nome,grupo in GRUPOS.items():
        f = ttk.Frame(abas,padding=(8,9))
        abas.add(f,text=nome)
        for i,(k,rotulo,_) in enumerate(grupo):
            linha,col = divmod(i,2)
            ttk.Label(f,text=rotulo).grid(row=linha,column=col*2,sticky="w",padx=(6,5))
            b = tk.Button(f,command=lambda k=k:mudar(k),width=9,bd=0,pady=5,
                          cursor="hand2",font=("Consolas",-13,"bold"))
            b.grid(row=linha,column=col*2+1,sticky="e",padx=(0,10),pady=3)
            botoes[k] = b
        for col in (0,2): f.columnconfigure(col,weight=1,uniform="texto")
    faixa = ttk.Frame(w)
    faixa.pack(fill="x",padx=18)
    def ajustar(k,valor):
        p[k] = int(valor)
        atualizar()
    for k,nome in (("intensidade","Opacidade (%)"),("abertura","Abertura (°)"),("periodo","Segundos por volta")):
        a,b,_ = LIMITES[k]
        s = tk.Scale(faixa,label=nome,from_=a,to=b,length=165,orient="horizontal",bd=0,
                     highlightthickness=0,troughcolor=m.visual.BORDA,command=lambda x,k=k:ajustar(k,x))
        s.pack(side="left",expand=True,fill="x",padx=4)
        escalas[k] = s
    def tema(valores):
        p.update(valores)
        for k,s in escalas.items(): s.set(p[k])
        atualizar()
    def salvar():
        aplicar(m,p)
        w.destroy()
    escolha.bind("<<ComboboxSelected>>",lambda _:tema(TEMAS[escolha.get()]))
    aviso.pack(anchor="w",padx=19,pady=8)
    acoes = ttk.Frame(w,padding=(18,2,18,14))
    acoes.pack(fill="x")
    ttk.Button(acoes,text="Restaurar padrão",command=lambda:tema(PADRAO)).pack(side="left")
    ttk.Button(acoes,text="Salvar cores",command=salvar).pack(side="right")
    ttk.Button(acoes,text="Cancelar",command=w.destroy).pack(side="right",padx=8)
    tema(p)
    w.update_idletasks()
    x = max(0,j.winfo_rootx()+(j.winfo_width()-w.winfo_width())//2)
    y = max(0,j.winfo_rooty()+(j.winfo_height()-w.winfo_height())//2)
    w.geometry(f"+{x}+{y}")
    w.grab_set()
