"""Componentes do Mini Radar para desktop."""
import math
import tkinter as tk
from tkinter import ttk

import cartografia
from sinais import identificacao

FUNDO, PAINEL, CAMPO = "#06121d", "#091a28", "#102839"
BORDA, TEXTO, SUAVE = "#2b4a5f", "#f2f8ff", "#adc4d8"
CIANO, OURO = "#31eef0", "#ffca53"


def fonte(px=14, peso="normal"):
    return ("Segoe UI", -px, peso)


def tema(j):
    j.option_add("*Font", fonte())
    j.option_add("*Background", FUNDO)
    j.option_add("*Foreground", TEXTO)
    j.option_add("*activeBackground", CAMPO)
    j.option_add("*activeForeground", CIANO)
    j.option_add("*selectBackground", BORDA)
    j.option_add("*selectForeground", TEXTO)
    j.option_add("*insertBackground", CIANO)
    j.option_add("*Button.relief", "flat")
    j.option_add("*Button.background", CAMPO)
    j.option_add("*Menu.background", PAINEL)
    j.option_add("*Menu.font", fonte(14))
    s = ttk.Style(j)
    if s.theme_use()!="clam": s.theme_use("clam")
    s.configure(".", background=FUNDO, foreground=TEXTO, fieldbackground=CAMPO,
                bordercolor=BORDA, lightcolor=BORDA, darkcolor=BORDA,
                selectbackground=BORDA, selectforeground=TEXTO, font=fonte(13),
                arrowcolor=SUAVE, troughcolor=FUNDO)
    s.configure("TButton", background=CAMPO, padding=(7, 5), relief="flat")
    s.configure("TEntry", padding=5, insertcolor=CIANO)
    s.configure("TCombobox", padding=4)
    s.map("TCombobox", fieldbackground=[("readonly", CAMPO)], foreground=[("readonly", TEXTO)],
          selectbackground=[("readonly", CAMPO)], arrowcolor=[("active", CIANO)])
    s.configure("TCheckbutton", indicatorbackground=CAMPO, indicatorforeground=CIANO, padding=3)
    s.map("TCheckbutton", background=[("active", CAMPO)], indicatorbackground=[("selected", BORDA)])
    s.configure("Treeview", background=PAINEL, rowheight=30, fieldbackground=PAINEL, borderwidth=0)
    s.configure("Treeview.Heading", background=CAMPO, foreground=SUAVE, font=fonte(13,"bold"), padding=6)
    s.configure("TNotebook", borderwidth=0)
    s.configure("TNotebook.Tab", background=CAMPO, foreground=TEXTO, padding=(12, 7))
    for estilo in ("TButton","Treeview.Heading","TNotebook.Tab"):
        s.map(estilo, background=[("selected",BORDA),("active",BORDA)],
              foreground=[("selected", CIANO),("active", CIANO)])
    s.map("Treeview", background=[("selected",BORDA)], foreground=[("selected",CIANO)])


def botao(pai, nome, acao, cor=TEXTO, fundo=None, tamanho=15, **kw):
    fundo = fundo or pai.cget("bg")
    b = tk.Button(pai, text=nome, command=acao, fg=cor, bg=fundo, cursor="hand2",
                  padx=9, pady=5, bd=0, highlightthickness=0, font=fonte(tamanho,"bold"),
                  activeforeground=CIANO, activebackground=CAMPO, **kw)
    b.fundo = fundo
    b.bind("<Enter>", lambda e:b.config(bg=CAMPO))
    b.bind("<Leave>", lambda e:b.config(bg=b.fundo))
    return b


def rotulo(pai, texto="", tamanho=14, cor=TEXTO, peso="normal", **kw):
    return tk.Label(pai, text=texto, fg=cor, bg=pai.cget("bg"), font=fonte(tamanho,peso),
                    bd=0, padx=0, pady=0, **kw)


def cabecalho(m, j):
    topo = j.topo = tk.Frame(j,bg=FUNDO,height=59)
    topo.pack(fill="x")
    topo.pack_propagate(False)
    tk.Frame(j,bg=BORDA,height=1).pack(fill="x")
    j.logo = logo = tk.Canvas(topo,bg=FUNDO,width=40,height=40,highlightthickness=0)
    logo.pack(side="left",padx=(14,6))
    for r in (7,13,18):
        logo.create_oval(20-r,20-r,20+r,20+r,outline=CIANO,tags='aros',width=2 if r==18 else 1)
    logo.create_line(20,20,36,4,fill=CIANO,width=3,tags='traço')
    logo.create_oval(17,17,23,23,fill=CIANO,tags='traço',outline="")
    rotulo(topo,"Mini Radar",23,TEXTO,"bold").pack(side="left",padx=(0,14))
    ativo = tk.Frame(topo,bg=FUNDO)
    ativo.pack(side="left",fill="y")
    tk.Frame(ativo,bg=CIANO,height=3).pack(side="bottom",fill="x")
    botao(ativo,"Radar",m.limpar_selecao,CIANO).pack(expand=True)
    botao(topo,"Histórico",m.abrir_hoje).pack(side="left",padx=4)
    botao(topo,"Replay",lambda:m.iniciar_replay() if m.selecionado else m.abrir_hoje()).pack(side="left")
    botao(topo,"⚙",lambda:j._menu_extra.invoke(0),SUAVE,tamanho=22).pack(side="right",padx=(0,10))
    botao(topo,"Alertas",lambda:alternar_ajustes(m),SUAVE).pack(side="right",padx=3)
    voz = tk.Canvas(topo,width=80,height=32,bg=FUNDO,highlightthickness=0,cursor="hand2",takefocus=True)
    voz.pack(side="right")
    def atualizar_voz(*_):
        voz.delete("all")
        ligado = m.var_voz.get()
        voz.create_text(17,16,text="Voz",fill=TEXTO,font=fonte(15,"bold"))
        voz.create_line(49,16,68,16,fill=CIANO if ligado else BORDA,width=19,capstyle="round")
        x = 68 if ligado else 49
        voz.create_oval(x-7,9,x+7,23,fill=TEXTO,outline="")
    for ev in ("<Button-1>","<space>","<Return>"):
        voz.bind(ev, lambda e:m.var_voz.set(not m.var_voz.get()))
    m.var_voz.trace_add("write",atualizar_voz)
    j.atualizar_voz = atualizar_voz
    atualizar_voz()
    m.live = rotulo(topo,"●  Aguardando",14,SUAVE,"bold")
    m.live.pack(side="right",padx=(3,12))
    j.clima = rotulo(topo,"",12,SUAVE,justify="left")
    j.clima.pack(side="right",padx=10)


def alternar_ajustes(m):
    f = m.janela.ajustes
    if f.winfo_manager():
        f.place_forget()
    else:
        f.place(relx=1,y=60,x=-8,anchor="ne")
        f.lift()


def ajustes(m, j):
    popup = j.ajustes = tk.Frame(j,bg=PAINEL,padx=16,pady=12,highlightbackground=BORDA,highlightthickness=1)
    linha = tk.Frame(popup,bg=PAINEL)
    linha.pack(fill="x")
    rotulo(linha,"Alcance e alertas",18,TEXTO,"bold").pack(side="left")
    botao(linha,"×",lambda:alternar_ajustes(m),tamanho=20).pack(side="right")
    def regua(nome, valor, minimo, maximo, passo=1):
        s = tk.Scale(popup,from_=minimo,to=maximo,resolution=passo,orient="horizontal",
                     length=300,label=nome,bg=PAINEL,fg=TEXTO,highlightthickness=0,
                     troughcolor=BORDA,activebackground=CIANO,bd=1,sliderrelief="raised",
                     font=fonte(13),command=lambda *_:m.desenhar())
        s.set(valor)
        s.pack(fill="x",pady=4)
        return s
    m.escala = regua("Alcance do radar (km)",30,5,100)
    m.alerta = regua("Distância de alerta (km)",5,1,20)
    m.altura = regua("Limite de voo baixo (m)",1500,300,6000,100)
    def neural():
        m.motor_voz.interromper()
        m.motor_voz.usar_neural = m.var_neural.get()
        m.motor_voz.pausa_neural = 0
        j.info_voz.config(text="Francisca selecionada" if m.var_neural.get() else "Voz do sistema selecionada")
    for texto,var,acao in (("Mapa de fundo",m.var_mapa,m.desenhar),("Notificações",m.var_notif,None),
                            ("Alertar sobre voos baixos",m.var_baixo,None),("Alertar sobre aeronaves raras",m.var_raros,None),
                            ("Voz neural · Francisca",m.var_neural,neural),("Abrir com o Windows",m.var_inicio,m.alternar_inicio)):
        tk.Checkbutton(popup,text=texto,variable=var,command=acao,bg=PAINEL,selectcolor=CAMPO,
                       activebackground=PAINEL,fg=TEXTO,bd=0,anchor="w",cursor="hand2").pack(fill="x",pady=1)
    j.info_voz = rotulo(popup,"",12,SUAVE,wraplength=300)
    j.info_voz.pack(fill="x")
    botao(popup,"Testar voz",lambda:m.testar_voz("Teste do radar. Avião a três quilômetros."),CIANO,CAMPO).pack(fill="x",pady=3)


def barra_mapa(m,j):
    c = m.tela
    busca = tk.Frame(c,bg=PAINEL,highlightthickness=1,highlightbackground=BORDA)
    busca.place(x=14,y=14)
    rotulo(busca,"⌕",22,SUAVE).pack(side="left",padx=(10,8))
    e = tk.Entry(busca,textvariable=m.busca_atual,bg=PAINEL,width=27,font=fonte(14),fg=TEXTO,
                 insertbackground=CIANO,bd=0,highlightthickness=0)
    e.pack(side="left",pady=9)
    dica = rotulo(e,"Buscar voo, modelo ou matrícula",13,SUAVE)
    dica.bind("<Button-1>",lambda _: e.focus_set())
    def placeholder(*_):
        if not m.busca_atual.get() and j.focus_get()!=e:
            dica.place(x=0,rely=.5,anchor="w")
        else: dica.place_forget()
    m.busca_atual.trace_add("write",placeholder)
    e.bind("<FocusIn>",placeholder)
    e.bind("<FocusOut>",placeholder)
    e.bind("<Return>",lambda _:selecionar(m,m.ids_lista[0]) if m.ids_lista else None)
    placeholder()
    botao(busca,"×",lambda:m.busca_atual.set(""),SUAVE,tamanho=17).pack(side="left")
    botao(busca,"☷",lambda:alternar_ajustes(m),CIANO,CAMPO,18).pack(side="left",fill="y")
    modos = tk.Frame(c,bg=PAINEL,highlightthickness=1,highlightbackground=BORDA)
    modos.place(relx=1,x=-14,y=14,anchor="ne")
    def modo(valor):
        m.modo3d = valor
        m.foco = None
        cores_modo()
        m.desenhar()
    def cores_modo():
        mapa.config(fg=SUAVE if m.modo3d else CIANO)
        prof.config(fg=CIANO if m.modo3d else SUAVE)
    j.cores_modo = cores_modo
    mapa = botao(modos,"Mapa",lambda:modo(False),CIANO)
    prof = botao(modos,"3D",lambda:modo(True),SUAVE)
    mapa.pack(side="left")
    prof.pack(side="left")
    j.modo = modo
    controles = tk.Frame(c,bg=PAINEL,highlightthickness=1,highlightbackground=BORDA)
    controles.place(x=14,rely=1,y=-34,anchor="sw")
    for t,fn in (("+",lambda:m.dar_zoom(1.2)),("−",lambda:m.dar_zoom(1/1.2)),("⌖",m.resetar_zoom)):
        botao(controles,t,fn,tamanho=19,width=2).pack()
    resumo = tk.Frame(c,bg=PAINEL,highlightthickness=1,highlightbackground=BORDA)
    resumo.place(relx=.5,rely=1,y=-32,anchor="s")
    def item(nome):
        f = tk.Frame(resumo,bg=PAINEL)
        f.pack(side="left",padx=10,pady=9)
        rotulo(f,nome,13,SUAVE).pack(side="left")
        dado = rotulo(f,"–",15,TEXTO,"bold")
        dado.pack(side="left",padx=(7,0))
        return dado
    m.lbl_total,m.lbl_perto,m.lbl_hoje = item("No ar"),item("Mais próximo"),item("Hoje")
    m.lbl_recorde = rotulo(j.ajustes,"",13,OURO)
    m.lbl_recorde.pack()
    j.clima_alertas = rotulo(j.ajustes,"",12,SUAVE)
    j.clima_alertas.pack()
    def ajustar(evento):
        e.config(width=27 if evento.width>=590 else 21)
        dica.config(text="Buscar voo, modelo ou matrícula" if evento.width>=590 else "Voo, modelo ou matrícula")
        if evento.width<535 or m.replay: resumo.place_forget()
        else: resumo.place(relx=.5,rely=1,y=-32,anchor="s")
    c.bind("<Configure>",ajustar,add="+")
    j.resumo = resumo

def selecionar(m, chave):
    if m.replay: m.parar_replay()
    m.selecionado = chave
    if m.foco: m.foco = chave
    m.atualizar_painel()


def lateral(m,j):
    import painel
    tk.Frame(j,bg=BORDA,width=1).pack(side="right",fill="y",after=j.lateral)
    lado = j.lateral
    m.painel_foto = tk.Label(lado,bg=CAMPO,fg=SUAVE,bd=0,padx=0,pady=0,font=fonte(13))
    m.painel_foto.pack(fill="x",padx=9,pady=(9,0))
    ficha = tk.Frame(lado,bg=PAINEL)
    ficha.pack(fill="x",padx=15,pady=(7,0))
    titulo = tk.Frame(ficha,bg=PAINEL)
    titulo.pack(fill="x")
    j.favorito = botao(titulo,"☆",lambda:j.alternar_favorito(),OURO,tamanho=22)
    j.favorito.pack(side="right")
    m.painel_titulo = rotulo(titulo,"",24,TEXTO,"bold",anchor="w")
    m.painel_titulo.pack(side="left")
    j.tipo = rotulo(titulo,"",12,OURO,"bold")
    j.tipo.pack(side="left",padx=8)
    m.painel_info = rotulo(ficha,"",14,SUAVE,anchor="w",justify="left")
    m.painel_info.pack(fill="x")
    m.painel_rota = rotulo(ficha,"",12,CIANO,anchor="w",justify="left")
    m.painel_rota.pack(fill="x",pady=(1,6))
    j.grades = tk.Frame(ficha,bg=BORDA)
    j.grades.pack(fill="x")
    j.grades.columnconfigure((0,1),weight=1,uniform="a")
    j.valores = []
    for i,n in enumerate(("⌖   Distância","△   Altitude","◷   Velocidade","➤   Direção")):
        f = tk.Frame(j.grades,bg=PAINEL)
        f.grid(row=i//2,column=i%2,sticky="nsew",padx=(0 if not i%2 else 1,0),pady=(1,0))
        rotulo(f,n,13,SUAVE).pack(anchor="w",padx=7,pady=(5,0))
        valor = rotulo(f,"—",18,TEXTO,"bold")
        valor.pack(anchor="w",padx=7,pady=(0,5))
        j.valores.append(valor)
    j.previsao = rotulo(ficha,"",12,SUAVE,anchor="w",justify="left")
    j.previsao.pack(fill="x",pady=5)
    caixa = tk.Frame(ficha,bg=CIANO,padx=1,pady=1)
    caixa.pack(fill="x")
    j.centro = botao(caixa,"⌖   Centralizar no mapa",lambda:centralizar(m),CIANO,CAMPO)
    j.centro.pack(fill="x")
    comandos = tk.Frame(lado,bg=PAINEL)
    comandos.pack(fill="x",padx=15,pady=(5,0))
    m.b_replay = botao(comandos,"▷  Replay",m.iniciar_replay,SUAVE,tamanho=13)
    m.b_replay.pack(side="left")
    botao(comandos,"Estatísticas",m.abrir_estatisticas,SUAVE,tamanho=13).pack(side="right")
    m.frame_replay = tk.Frame(comandos,bg=PAINEL)
    m.b_replay_play = botao(m.frame_replay,"Ⅱ",m.replay_play_pause,CIANO)
    m.b_replay_vel = botao(m.frame_replay,"×2 min/s",m.replay_vel_troca,CIANO)
    m.b_replay_play.pack(side="left")
    m.b_replay_vel.pack(side="left")
    botao(m.frame_replay,"×",m.parar_replay,OURO).pack(side="left")
    m.bot_sinais = botao(lado,"Sinais sem posição · 0",lambda:painel.sinais_atuais(m),CIANO,CAMPO,13)
    m.bot_sinais.pack(side="bottom",fill="x",padx=12,pady=8)
    linha = tk.Frame(lado,bg=PAINEL)
    linha.pack(fill="x",padx=13,pady=6)
    rotulo(linha,"Aeronaves próximas",15,TEXTO,"bold").pack(side="left")
    ttk.Combobox(linha,textvariable=m.ordem_atual,width=10,state="readonly",font=fonte(12),
                 values=("Distância","Altitude","Velocidade")).pack(side="right")
    m.ids_lista = []
    m.lista_perto = tv = ttk.Treeview(lado,columns=("voo","tipo","dist","alt"),show="",selectmode="browse",height=4)
    for nome,largura in zip(tv["columns"],(90,48,65,70)):
        tv.column(nome,width=largura,minwidth=30,anchor="w" if nome=="voo" else "e")
    tv.tag_configure("par",background="#102637")
    tv.tag_configure("impar",background="#0b1f2e")
    tv.tag_configure("vazio",foreground=SUAVE)
    tv.pack(fill="both",expand=True,padx=12)
    def escolher(_):
        sel = tv.selection()
        if sel and sel[0] in m.ids_lista and sel[0]!=m.selecionado:
            selecionar(m,sel[0])
    tv.bind("<<TreeviewSelect>>",escolher)
    def adaptar(e):
        largura = e.width-30
        for label in (m.painel_info,m.painel_rota,j.previsao):
            label.config(wraplength=largura)
        altura = max(60,min(int(largura*.57),e.height-514))
        if e.height < 570:
            m.painel_foto.pack_forget()
        elif not m.painel_foto.winfo_manager():
            m.painel_foto.pack(fill="x",padx=9,pady=(9,0),before=ficha)
        j.tam_foto = (e.width-18,altura)
        foto(m)
    lado.bind("<Configure>",adaptar)


def centralizar(m):
    if m.foco:
        m.foco = None
    elif m.achar(m.selecionado):
        m.foco = m.selecionado
    else:
        m.resetar_zoom()
    m.atualizar_painel()


def foto(m):
    j, w = m.janela, m.painel_foto
    a = m.achar(m.selecionado) if not m.replay else None
    dados = m.fotoCache.get(m.selecionado) if a else None
    chave = (j.tam_foto,m.selecionado,id(dados),bool(m.replay),bool(a))
    if getattr(w,"chave",None)==chave: return
    w.chave = chave
    w.unbind("<Button-1>")
    w.config(cursor="")
    texto = ("REPLAY" if m.replay else "SELECIONE UMA AERONAVE" if not a else
             "VOO SIMULADO" if m.DEMO else "BUSCANDO FOTO" if dados is None else "FOTO INDISPONÍVEL")
    try:
        from PIL import Image, ImageTk, ImageOps, ImageDraw
        from io import BytesIO
        largura, altura = j.tam_foto
        img = None
        if dados and dados.get("bytes"):
            try:
                with Image.open(BytesIO(dados["bytes"])) as original:
                    img = ImageOps.fit(original.convert("RGB"),j.tam_foto,method=Image.Resampling.LANCZOS)
                w.config(cursor="hand2")
                w.bind("<Button-1>",lambda _:m.messagebox.showinfo("Crédito da foto",dados.get("autor") or "Sem crédito"))
            except (OSError,ValueError,Image.DecompressionBombError):
                texto = "FOTO INDISPONÍVEL"
        if img is None:
            img = Image.new("RGB",j.tam_foto,CAMPO)
            d = ImageDraw.Draw(img)
            cx,cy = largura//2, altura//2-8
            for raio in range(25,largura,22):
                d.ellipse((cx-raio,cy-raio,cx+raio,cy+raio),outline=BORDA)
            d.line((0,cy,largura,cy),fill=BORDA)
            d.line((cx,0,cx,altura),fill=BORDA)
            tipo = cartografia.tipo(m,a) if a else "jato"
            icone = cartografia.icone(tipo,CIANO,45,max(31,int(altura*.68)))
            img.paste(icone,(cx-icone.width//2,cy-icone.height//2),icone)
            d.rectangle((0,altura-22,largura,altura),fill=PAINEL)
            d.text((cx,altura-11),texto,fill=SUAVE,anchor="mm")
        w.image = ImageTk.PhotoImage(img)
        w.config(image=w.image,text="")
    except ImportError:
        w.config(image="",text=texto)


def detalhes(m,a):
    j = m.janela
    if m.foco and not m.achar(m.foco): m.foco = None
    j.centro.config(text="⌖   Voltar para casa" if m.foco else "⌖   Centralizar no mapa" if a else "⌖   Centralizar em casa")
    j.favorito.config(state="normal" if a else "disabled")
    j.tipo.config(text="")
    j.previsao.config(text="")
    for v in j.valores: v.config(text="—")
    if m.replay:
        m.painel_titulo.config(text="Replay")
        m.painel_info.config(text=m.replay["nome"])
        m.painel_rota.config(text=f'{len(m.replay["pontos"])} posições gravadas')
        j.centro.config(state="disabled")
        foto(m)
        return
    j.centro.config(state="normal")
    m.b_replay.config(state="normal" if a else "disabled")
    if not a:
        m.painel_titulo.config(text="Visão geral")
        m.painel_info.config(text="Escolha um avião na lista ou no mapa.")
        proximos = [v for v in m.avioes if v.get("alt_baro")!="ground"]
        if proximos:
            proximo = min(proximos,key=lambda v:m.posicao(v["lat"],v["lon"])[0])
            m.painel_rota.config(text="Mais próximo  ·  "+identificacao(proximo))
            preencher_medidas(m,proximo)
            j.previsao.config(text=m.olhar(proximo).capitalize())
        else:
            m.painel_rota.config(text="Aguardando aeronaves em voo")
        j.favorito.config(text="☆")
        foto(m)
        return
    preencher_medidas(m,a)
    nome = identificacao(a)
    m.painel_titulo.config(text=nome)
    j.tipo.config(text=a.get("t") or "")
    j.favorito.config(text="★" if j.favoritado(a) else "☆")
    cs = (a.get("flight") or "").strip()
    m.painel_info.config(text=" · ".join(x for x in (m.modelo_extenso(a.get("t")),m.companhia(cs),
                        a.get("r") if nome!=a.get("r") else "",a.get("fonte")) if x))
    m.painel_rota.config(text="Voo simulado" if m.DEMO else m.rotaCache.get(cs,"Buscando rota…" if cs else "Rota indisponível"))
    rumo = f'{a["track"]:.0f}°' if a.get("track") is not None else "—"
    j.previsao.config(text=m.previsao_aproximacao(a).capitalize()+"  ·  rumo "+rumo+"\n"+m.olhar(a).capitalize())
    if m.DEMO: foto(m)


def preencher_medidas(m,a):
    km,ang = m.posicao(a["lat"],a["lon"])
    graus = round(math.degrees(ang))%360
    direcao = ("N","NE","L","SE","S","SO","O","NO")[round(graus/45)%8]
    valores = (m.fmt_km(km),"Solo" if a.get("alt_baro")=="ground" else m.fmt_m(m.altitude_m(a)),
               f'{a["gs"]*1.852:.0f} km/h' if a.get("gs") is not None else "—",
               f"{graus}° {direcao}" if km>.01 else "Sobre casa")
    for v,t in zip(m.janela.valores,valores): v.config(text=t)


def montar(m):
    j = m.janela
    tema(j)
    j.minsize(820,590)
    j.tam_foto = (320,140)
    m.var_voz = tk.BooleanVar(value=False)
    m.var_inicio = tk.BooleanVar(value=m.inicia_com_windows())
    m.var_notif,m.var_baixo,m.var_neural,m.var_mapa,m.var_raros = (tk.BooleanVar(value=True) for _ in range(5))
    m.busca_atual,m.ordem_atual = tk.StringVar(),tk.StringVar(value="Distância")
    cabecalho(m,j)
    j.lateral = tk.Frame(j,bg=PAINEL,width=350)
    j.lateral.pack(side="right",fill="y")
    j.lateral.pack_propagate(False)
    def redimensionar(e):
        if e.widget!=j: return
        j.lateral.config(width=max(302,min(460,round(e.width*.295))))
        if e.width<1220:
            j.clima.pack_forget()
        elif not j.clima.winfo_manager():
            j.clima.pack(side="right",padx=10)
    j.bind("<Configure>",redimensionar)
    rodape = tk.Frame(j,bg=FUNDO)
    rodape.pack(side="bottom",fill="x")
    m.conexao = rotulo(rodape,"",12,SUAVE,anchor="w")
    m.conexao.pack(side="left",padx=8,pady=3)
    m.status = rotulo(j,"Buscando aviões…",12,SUAVE,anchor="w")
    m.status.pack(side="bottom",fill="x",padx=8)
    m.tela = tk.Canvas(j,bg=FUNDO,highlightthickness=0)
    m.tela.pack(fill="both",expand=True)
    ajustes(m,j)
    lateral(m,j)
    barra_mapa(m,j)
    for var in (m.ordem_atual,m.busca_atual):
        var.trace_add("write",lambda *_:m.atualizar_resumo())
