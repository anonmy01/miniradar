"""Janelas auxiliares do Mini Radar."""
import calendar
import datetime as dt
import logging
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path

import arquivo
import dados
from coleta import FONTES, INTERVALOS_FI
from sinais import alvos, identificacao


def periodo(win, preencher_callback):
    faixa = ttk.Frame(win, padding=5)
    faixa.pack(fill="x")
    hoje = dt.date.today()
    inicio, fim = tk.StringVar(value=hoje.isoformat()), tk.StringVar(value=hoje.isoformat())

    def escolher(var):
        pop = tk.Toplevel(win)
        pop.title("Escolha o dia")
        def definir(d):
            var.set(d.isoformat())
            pop.destroy()
            preencher_callback()
        def mes(d):
            for w in pop.winfo_children(): w.destroy()
            base = d.replace(day=1)
            ttk.Button(pop, text="‹", width=4, command=lambda: mes(base-dt.timedelta(days=1))).grid(row=0,column=0)
            ttk.Label(pop, text=d.strftime("%m / %Y")).grid(row=0,column=1,columnspan=5)
            ttk.Button(pop, text="›", width=4, command=lambda: mes(base+dt.timedelta(days=32))).grid(row=0,column=6)
            for i,n in enumerate("Seg Ter Qua Qui Sex Sáb Dom".split()):
                ttk.Label(pop,text=n).grid(row=1,column=i)
            for i,semana in enumerate(calendar.monthcalendar(d.year,d.month)):
                for j,n in enumerate(semana):
                    if n: ttk.Button(pop,text=n,width=4,command=lambda n=n: definir(d.replace(day=n))).grid(row=i+2,column=j)
        mes(dt.date.fromisoformat(var.get()) if var.get() else hoje)

    def aplicar(tudo):
        inicio.set("" if tudo else dt.date.today().isoformat())
        fim.set(inicio.get())
        preencher_callback()

    for nome,v in (("De",inicio),("Até",fim)):
        ttk.Label(faixa,text=nome).pack(side="left",padx=6)
        ttk.Button(faixa,textvariable=v,command=lambda v=v: escolher(v),width=13).pack(side="left")
    ttk.Button(faixa,text="Hoje",command=lambda: aplicar(False)).pack(side="left",padx=6)
    ttk.Button(faixa,text="Todos",command=lambda: aplicar(True)).pack(side="left")
    ttk.Label(faixa,text="   ≈ distância estimada entre posições").pack(side="left")
    return inicio,fim


def sinais_atuais(m):
    w = tk.Toplevel(m.janela)
    w.title("Sinais sem posição")
    w.geometry("780x360")
    ttk.Label(w, text="Sinais recebidos nos últimos 60 s · a distância e a região são desconhecidas.",
              padding=10).pack(anchor="w")
    colunas = ("Matrícula", "Modelo", "Altitude", "ICAO", "Sinal", "Fonte", "Idade")
    tabela = ttk.Treeview(w, columns=colunas, show="headings", height=8)
    for nome, largura in zip(colunas,(100,180,90,85,90,85,65)):
        tabela.heading(nome,text=nome)
        tabela.column(nome,width=largura,anchor="center")
    tabela.pack(fill="both",expand=True,padx=10)
    resumo = ttk.Label(w,padding=10)
    resumo.pack(anchor="w")
    ttk.Label(w,padding=8,text="F2 → Sinais para acompanhar outras matrículas ou códigos ICAO.").pack(anchor="w")
    def atualizar():
        if not w.winfo_exists(): return
        agora = dt.datetime.now().timestamp()
        tabela.delete(*tabela.get_children())
        for a in m.sem_posicao:
            idade = int(agora-a["hora"])
            if idade > 60: continue
            tabela.insert("", "end", values=(a.get("r") or identificacao(a),m.modelo_extenso(a.get("t")),
                          "Solo" if a.get("alt_baro")=="ground" else m.fmt_m(m.altitude_m(a)),
                          a["hex"].upper(), str(a.get("type") or "—").replace("_"," ").upper(),
                          "Demo" if m.DEMO else a.get("fonte","—"),f"{max(0,idade)} s"))
        msg = " · ".join(v for v in (m.coleta.erro_busca,m.coleta.erro_apoio) if v)
        resumo.config(text=msg or ("Aguardando sinais" if not tabela.get_children() else
                           "Aeronaves com posição confirmada na região aparecem no radar."))
        w.after(1000,atualizar)
    atualizar()


def configuracoes(m,cfg,salvar):
    w = tk.Toplevel(m.janela)
    w.title("Configurações e legenda")
    painel = ttk.Notebook(w)
    painel.pack(padx=12,pady=12,fill="both",expand=True)
    geral = ttk.Frame(painel,padding=14)
    alertas = ttk.Frame(painel,padding=14)
    sinais = ttk.Frame(painel,padding=14)
    legenda = tk.Frame(painel,bg=m.FUNDO,padx=18,pady=15)
    for nome,f in (("Dados",geral),("Sinais",sinais),("Alertas e visual",alertas),("Legenda",legenda)):
        painel.add(f,text=nome)

    campos = {}
    def campo(f,k,label,opcoes=None):
        linha=ttk.Frame(f)
        linha.pack(fill="x",pady=4)
        ttk.Label(linha,text=label).pack(side="left")
        v=campos[k]=tk.StringVar(value=str(cfg[k]))
        if opcoes:
            ttk.Combobox(linha,values=opcoes,textvariable=v,width=9,state="readonly").pack(side="right")
        else:
            ttk.Entry(linha,textvariable=v,width=24).pack(side="right")

    ttk.Label(sinais,text="Monitoramento direto pela adsb.fi",font=("TkDefaultFont",10,"bold")).pack(anchor="w")
    campo(sinais,"monitorar","Matrículas ou ICAO")
    ttk.Label(sinais,text="Separe por vírgulas. Exemplo PR-URS, PT-ABC, E48947.\n"
              "O radar também busca aviões que sumiram nos últimos 10 minutos.\n"
              "Um sinal sem coordenadas pode vir de qualquer região.",wraplength=415).pack(anchor="w",pady=8)
    for k,rotulo in (("avisar_posicao","Avisar quando o sinal ganhar posição na região"),
                     ("apoio","Consultar também a adsb.lol ao reabrir")):
        campos[k]=tk.BooleanVar(value=cfg[k])
        ttk.Checkbutton(sinais,text=rotulo,variable=campos[k]).pack(anchor="w")
    ttk.Label(sinais,text="Com a adsb.fi ativa, a consulta complementar envia o centro aproximado à adsb.lol a cada 3 minutos, respeitando as pausas da API.",
              wraplength=410).pack(anchor="w",pady=8)
    campo(geral,"fonte","Fonte de posições ao reabrir",FONTES)
    ttk.Label(geral,text=f"Fonte atual · {m.coleta.fonte}").pack(anchor="w")
    if m.coleta.fonte == "adsb.fi":
        campo(geral,"intervalo_fi","Intervalo em segundos",INTERVALOS_FI)
        ttk.Label(geral,text="Dados de https://adsb.fi · uso pessoal e não comercial").pack(anchor="w",pady=6)
    else:
        campo(geral,"limite","Consultas por dia", (500,1000,7200) if m.coleta.chave else (500,))
        campos["limite"].set(str(m.coleta.limite))
        ttk.Label(geral,text="Chave detectada. Escolha a cota do seu plano." if m.coleta.chave else
                  "Sem chave. Para outros planos, configure ADSB_LOL_API_KEY.").pack(anchor="w")
        campo(geral,"intervalo","Intervalo em segundos (0 = distribuir em 24 h)",dados.INTERVALOS)
        intervalo = ttk.Label(geral)
        intervalo.pack(anchor="w",pady=6)
        def mostrar(*_):
            limite = int(campos["limite"].get())
            segundos = dados.intervalo(limite, int(campos["intervalo"].get()))
            minutos = min(1440, round(segundos*limite/60))
            intervalo.config(text=f"Uma consulta a cada {segundos} s. Cota cheia para cerca de {minutos//60}h{minutos%60:02d}.")
        campos["limite"].trace_add("write",mostrar)
        campos["intervalo"].trace_add("write",mostrar)
        mostrar()
    campo(geral,"dias","Dias de trajetórias no SQLite", (0,7,30,90,365))
    ttk.Label(geral,text="0 mantém tudo. O limite vale a partir da próxima limpeza diária.").pack(anchor="w")
    campo(geral,"copias","Dias de backups automáticos", (3,7,14,30,90))
    campo(alertas,"favoritos","Favoritos")
    campo(alertas,"ignorados","Ignorados")
    ttk.Label(alertas,text="Separe voos, matrículas ou modelos por vírgulas.").pack(anchor="w")
    campo(alertas,"ini","Início do silêncio (hora)",tuple(range(24)))
    campo(alertas,"fim","Fim do silêncio (hora)",tuple(range(24)))
    for k,t in (("economia","Baixo consumo"),("silencio","Silêncio programado"),("varredura","Varredura"),
                ("calor","Mapa de calor"),("iss","Avisar sobre a Estação Espacial")):
        campos[k]=tk.BooleanVar(value=cfg[k])
        ttk.Checkbutton(alertas,text=t,variable=campos[k]).pack(anchor="w")
    cores = m.cartografia.CORES
    for cor,texto in ((cores[0],"Abaixo de 1.000 m"),(cores[1],"1.000 a 2.999 m"),
            (cores[2],"3.000 a 7.999 m"),(cores[3],"8.000 m ou mais"),(m.SOLO,"No solo ou sem altitude"),
            (m.AVIAO,"Aeronave selecionada"),
            (m.ALERTA,"Círculo de proximidade"),(m.EMERCOR,"Círculo de emergência"),
            (m.TEXTO,"Silhueta por categoria   ■ sem rumo"),
            (m.TEXTO,"★ especial   ▲ subindo   ▼ descendo   ≈ estimativa")):
        tk.Label(legenda,text=texto,fg=cor,bg=m.FUNDO,pady=4).pack(anchor="w")

    def aplicar():
        novos={k:type(cfg[k])(v.get()) for k,v in campos.items()}
        try: alvos(novos["monitorar"])
        except ValueError as erro:
            messagebox.showerror("Identificação inválida",str(erro),parent=w)
            return
        if novos["dias"] and novos["dias"]!=cfg["dias"]:
            if not messagebox.askyesno("Retenção","Autorizar a exclusão automática de pontos do SQLite mais antigos que o prazo escolhido?",parent=w): return
        cfg.update(novos)
        m.coleta.matriculas=cfg["monitorar"]
        if m.coleta.fonte == "adsb.fi":
            m.coleta.segundos=cfg["intervalo_fi"]
        else:
            m.coleta.limite=cfg["limite"]
            m.coleta.segundos=cfg["intervalo"]
        salvar()
        m.desenhar()
        w.destroy()
    ttk.Button(w,text="Salvar alterações",command=aplicar).pack(pady=(0,12))


def diagnostico(m,backup):
    w=tk.Toplevel(m.janela)
    w.title("Diagnóstico e backups")
    raiz=Path(m.pasta_script)
    pasta=Path(m.pasta_dados)
    arquivos=raiz/"backups"
    total=sum(f.stat().st_size for f in pasta.iterdir() if f.is_file())
    ttk.Label(w,text=f"Dados em {pasta}\nEspaço ocupado {total/1048576:.2f} MB · {len(m.todas_passagens())} passagens\n"
              f"{m.coleta.fonte} · Consultas locais {m.coleta.consumo} · Erros atuais {m.erro_dados or m.erro_hist or m.erro_disco or m.erro_gravacao or 'nenhum'}",
              padding=12).pack(anchor="w")
    area=tk.Text(w,width=82,height=14,wrap="word",bg=m.FUNDO,fg=m.TEXTO,padx=10,pady=8)
    area.pack(fill="both",expand=True)
    log=raiz/"radar.log"
    area.insert("end", (log.read_text(encoding="utf8")[-4000:] if log.exists() else "") or "Nenhum erro registrado.")
    area.see("end")
    area.config(state="disabled")
    def agir(acao):
        try:
            if acao=="Criar":
                if not Path(m.ARQ_ABERTAS).exists(): m.registrar_passagens([])
                msg=f"Cópia verificada em {backup()}"
            else:
                nome=filedialog.askopenfilename(parent=w,initialdir=arquivos,filetypes=[("Backup","*.zip")])
                if not nome: return
                if acao=="Verificar":
                    arquivo.validar(nome)
                    msg="Cópia íntegra e legível."
                else:
                    if not messagebox.askyesno("Restaurar","Usar esta cópia na próxima abertura? Os dados atuais serão mantidos na pasta original. Use somente cópias de confiança.",parent=w): return
                    novo=arquivo.restaurar(raiz,nome)
                    msg=f"Reabra o radar para usar {novo}. Alterações até fechar ficam na pasta atual."
            messagebox.showinfo("Backup",msg,parent=w)
        except Exception as e:
            logging.exception("Operação de backup")
            messagebox.showerror("Backup",str(e),parent=w)
    botoes=ttk.Frame(w,padding=10)
    botoes.pack()
    for a in ("Criar","Verificar","Restaurar"):
        ttk.Button(botoes,text=a,command=lambda a=a: agir(a),state="disabled" if m.DEMO else "normal").pack(side="left",padx=5)
