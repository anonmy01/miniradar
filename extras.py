"""Funções extras do mini radar. 'm' é o programa principal."""
import csv, io, json, math, os, threading, time, urllib.request
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import cores, web, painel as interface, arquivo, logging
import queue, subprocess, shutil
from pathlib import Path
from sinais import alvos, identificacao
from coleta import Coleta, FONTES, INTERVALOS_FI


def encaminhar_bussola():
    """Usa apenas uma conexão que o usuário já autorizou no ADB."""
    adb = shutil.which("adb") or str(Path.home()/"Desktop"/"platform-tools"/"adb.exe")
    if not Path(adb).is_file():
        raise OSError("ADB não encontrado. Use a opção USB ou instale o Android Platform Tools.")

    def executar(*args):
        p = subprocess.run([adb,*args],capture_output=True,text=True,errors="replace",
                           timeout=7,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if p.returncode:
            raise OSError("O ADB não conseguiu conectar. Confira a depuração sem fio e se a porta está livre.")
        return p.stdout

    aparelhos = [linha.split()[0] for linha in executar("devices").splitlines()
                 if len(linha.split())>=2 and linha.split()[1]=="device"]
    if len(aparelhos)!=1:
        raise OSError("Conecte um único Android autorizado ao ADB. Ative a depuração sem fio na mesma rede e confira com adb devices. Depois tente novamente.")
    porta = f"tcp:{web.PORTA}"
    comando = ("-s",aparelhos[0],"reverse")
    for linha in executar(*comando,"--list").splitlines():
        campos = linha.split()
        if len(campos)>=2 and campos[-2]==porta:
            if campos[-1]!=porta:
                raise OSError("A porta do celular já está sendo usada por outro serviço.")
            return
    executar(*comando,"--no-rebind",porta,porta)


def instalar(m):
    arq = lambda n: os.path.join(m.pasta_dados, n)
    def ler(n, padrao):
        try:
            with open(arq(n), encoding="utf-8") as f: return json.load(f)
        except FileNotFoundError: return padrao
    def gravar(n, dados):
        m.banco.enviar(n,m.gravar_seguro,arq(n),json.dumps(dados))
    cfg = {"favoritos": "", "ignorados": "", "ini": 23, "fim": 7, "silencio": False,
           "varredura": True, "calor": False, "resumo": "", "backup": "", "iss": True}
    cfg.update({"economia":False, "dias":0, "copias":7, "limite":500, "intervalo":20})
    cfg.update({"fonte":"adsb.fi", "intervalo_fi":5})
    cfg.update({"monitorar":"PR-URS", "apoio":True, "avisar_posicao":True})
    for chave, valor in ler("extras.json", {}).items():
        if chave in cfg and type(valor) is type(cfg[chave]):
            cfg[chave] = valor
    if cfg["limite"] not in (500,1000,7200): cfg["limite"] = 500
    if cfg["intervalo"] not in m.dados.INTERVALOS: cfg["intervalo"] = 20
    if cfg["fonte"] not in FONTES: cfg["fonte"] = "adsb.fi"
    if cfg["intervalo_fi"] not in INTERVALOS_FI: cfg["intervalo_fi"] = 5
    m.coleta = Coleta(m.pasta_script, m.fila, m.DEMO, cfg["fonte"])
    try: alvos(cfg["monitorar"])
    except ValueError:
        logging.warning("Lista de matrículas inválida. Revise em F2.")
        cfg["monitorar"] = ""
    m.coleta.matriculas = cfg["monitorar"]
    m.coleta.segundos = cfg["intervalo_fi"] if m.coleta.fonte == "adsb.fi" else cfg["intervalo"]
    if cfg["dias"] not in (0,7,30,90,365): cfg["dias"] = 0
    if cfg["copias"] not in (3,7,14,30,90): cfg["copias"] = 7
    m.opcoes = cfg
    if m.coleta.chave: m.coleta.limite = cfg["limite"]
    if m.DEMO: m.LAT, m.LON = -29.96, -51.19
    marcas = {}
    def salvar():
        for chave, marca in marcas.items():
            marca.set(cfg[chave])
        gravar("extras.json", cfg)
    casa = ler("casa.json", None)
    if casa: m.LAT, m.LON = casa
    calor = ler("calor.json", {})
    j = m.janela
    nome = identificacao
    hoje = lambda: [p for p in m.todas_passagens() if m.fmt_data(p["inicio"]) == m.fmt_data(time.time())]

    # ---- silêncio por horário ----
    def quieto():
        h, a, b = time.localtime().tm_hour, cfg["ini"], cfg["fim"]
        return cfg["silencio"] and (a <= h < b if a < b else h >= a or h < b)
    def calavel(f): return lambda *x: None if quieto() else f(*x)
    m.bip, m.sirene = calavel(m.bip), calavel(m.sirene)
    notificar = m.notificar
    # Consultar Tk somente na thread da interface.
    def aviso(titulo, mensagem):
        if not quieto() and m.var_notif.get(): notificar(titulo, mensagem)
    m.notificar = aviso

    # ---- para onde olhar ----
    def olhar(a):
        km, ang = m.posicao(a["lat"], a["lon"])
        alt = m.altitude_m(a)
        if alt is None: return ""
        lado = ["norte", "nordeste", "leste", "sudeste", "sul", "sudoeste", "oeste", "noroeste"][round(math.degrees(ang) / 45) % 8]
        graus = math.degrees(math.atan2(alt, max(km, .05) * 1000))
        altura = "quase no horizonte" if graus < 10 else "baixo" if graus < 30 else "bem alto" if graus < 70 else "quase em cima"
        return f"olhe para {lado}, {altura} ({graus:.0f}°)"
    m.olhar = olhar
    info, falar = m.info_aviao, m.falar
    m.info_aviao = lambda a: info(a) + ("  |  " + olhar(a) if olhar(a) else "")
    m.motor_voz.silencio = quieto
    def falar2(txt, cs=None, prioridade=1):
        if not m.var_voz.get() or quieto(): return
        a = next((a for a in m.avioes if cs and nome(a) == cs), None)
        if a and olhar(a): txt += " " + olhar(a).split(" (")[0].capitalize() + "."
        falar(txt, cs, prioridade)
    m.testar_voz = lambda texto:m.motor_voz.agendar(texto,teste=True)
    m.falar = falar2

    # ---- favoritos e ignorados ----
    def na_lista(a, chave):
        itens = {x.strip().upper() for x in cfg[chave].split(",") if x.strip()}
        return bool(itens & {nome(a).upper(), str(a.get("r", "")).upper(), str(a.get("t", "")).upper()})
    def favoritos():
        return [x.strip() for x in cfg["favoritos"].split(",") if x.strip()]
    def alternar_favorito():
        a = m.achar(m.selecionado)
        if not a: return
        codigo = nome(a)
        itens = favoritos()
        if j.favoritado(a): itens = [x for x in itens if x.upper()!=codigo.upper()]
        else: itens.append(codigo)
        cfg["favoritos"] = ", ".join(itens)
        salvar()
        m.atualizar_painel()
    j.favoritado = lambda a: nome(a).upper() in {x.upper() for x in favoritos()}
    j.alternar_favorito = alternar_favorito
    avisar, fav_vistos = m.avisar, set()
    def avisar2():
        todos = m.avioes
        m.avioes = [a for a in todos if not na_lista(a, "ignorados")]
        try: avisar()
        finally: m.avioes = todos
        fav_vistos.intersection_update(a["hex"] for a in todos)
        for a in todos:
            if a.get("localizado") and cfg["avisar_posicao"] and not na_lista(a,"ignorados"):
                distancia = m.fmt_km(m.posicao(a["lat"],a["lon"])[0])
                mensagem = f"{a.get('r') or nome(a)} · {m.modelo_extenso(a.get('t'))} · {distancia}"
                m.notificar("Posição localizada",mensagem)
                m.falar("Posição localizada. " + mensagem)
            if not na_lista(a,"ignorados") and a["hex"] not in fav_vistos and na_lista(a, "favoritos"):
                fav_vistos.add(a["hex"])
                m.notificar("♥ Favorito no radar", f"{nome(a)} {m.modelo_extenso(a.get('t'))}")
                m.falar(f"Favorito no radar: {m.nome_falado(nome(a))}.", nome(a))
    m.avisar = avisar2

    # ---- registro: marcas, mapa de calor, dados do celular ----
    pendente = False
    ultimo_calor = time.monotonic()
    def salvar_calor():
        nonlocal pendente, ultimo_calor
        if pendente:
            gravar("calor.json", calor)
            pendente, ultimo_calor = False, time.monotonic()
    def acumular(lista):
        nonlocal pendente
        for a in lista:
            if a.get("alt_baro") != "ground":
                k = f"{a['lat']:.2f},{a['lon']:.2f}"
                calor[k] = calor.get(k, 0) + 1
                pendente = True
        if time.monotonic()-ultimo_calor >= 120: salvar_calor()
    m.acumular_calor, m.salvar_calor = acumular, salvar_calor

    def desenhar_calor():
        t, alcance = m.tela, m.escala.get() / m.zoom
        def xy(la, lo):
            km, ang = m.posicao(la, lo)
            return km, m.cxG + m.rG*km/alcance*math.sin(ang), m.cyG - m.rG*km/alcance*math.cos(ang)
        if cfg["calor"] and calor:
            maior = math.log1p(max(calor.values()))
            for k, v in calor.items():
                km, x, y = xy(*map(float, k.split(",")))
                if km <= alcance:
                    f, s = math.log1p(v) / maior, max(2, m.rG * .55 / alcance)
                    t.create_rectangle(x-s, y-s, x+s, y+s, outline="", stipple="gray50",
                                       fill=cores.ativo["quente" if f > .7 else "medio" if f > .4 else "frio"])
    m.desenhar_calor = desenhar_calor
    def varrer():
        m.cartografia.varrer(m)
        pausa = j.state()=="iconic" or (not cfg["varredura"] and not web.bussola_pc.ler())
        j.after(250 if pausa or cfg["economia"] else 60, varrer)

    # ---- tempo e Estação Espacial ----
    topo = j.topo
    extra = j.clima
    fora = {"tempo": "", "iss": "", "avisar_iss": False}
    def pegar(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "mini-radar"}), timeout=10) as r:
            return json.load(r)
    def buscar_fora():
        prox, visivel = 0, False
        while True:
            try:
                if time.time() > prox:
                    c = pegar(f"https://api.open-meteo.com/v1/forecast?latitude={m.LAT}&longitude={m.LON}"
                              "&current=temperature_2m,cloud_cover,wind_speed_10m")["current"]
                    fora["tempo"] = f"{c['temperature_2m']:.0f}°C · nuvens {c['cloud_cover']}% · vento {c['wind_speed_10m']:.0f} km/h"
                    prox = time.time() + 900
                s = pegar("https://api.wheretheiss.at/v1/satellites/25544")
                km = m.posicao(s["latitude"], s["longitude"])[0]
                g, R = km / 6371, 6371
                el = math.degrees(math.atan2(math.cos(g) - R / (R + s["altitude"]), math.sin(g)))
                fora["iss"] = f"Estação Espacial: {km:,.0f} km".replace(",", ".")
                if el > 10 and not visivel: fora["avisar_iss"] = True
                visivel = el > 10
            except Exception as e:
                logging.warning("Clima ou ISS indisponível: %s", type(e).__name__)
            time.sleep(60)

    # ---- resumo, backup, CSV ----
    def resumo():
        l = hoje()
        if not l: return "Nenhuma passagem hoje."
        p, b = m.mais_proximas(l)[0], m.mais_baixas(l)
        return (f"Hoje: {len(l)} passagens. Mais perto: {p['callsign']}, {m.fmt_km(p['km'])}."
                + (f" Mais baixo: {b[0]['callsign']}, {m.fmt_m(b[0]['alt_min'])}." if b else ""))
    def backup(automatico=False):
        m.salvar_config()
        salvar_calor()
        if automatico:
            m.banco.enviar("backup",arquivo.backup,m.pasta_dados,m.pasta_script,cfg["copias"])
            return
        m.banco.esperar()
        return arquivo.backup(m.pasta_dados,m.pasta_script,cfg["copias"])
    def exportar(lista=None):
        caminho = os.path.join(m.pasta_script, "historico_radar.csv")
        try:
            with open(caminho, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(["data", "hora", "voo", "modelo", "matrícula", "mais perto (km)", "mais baixo (m)", "distância"])
                for p in m.todas_passagens() if lista is None else lista:
                    w.writerow([m.fmt_data(p["inicio"]), m.fmt_hora(p["inicio"]), p["callsign"], p["modelo"], p["matricula"],
                                f"{p['km']:.1f}".replace(".", ","), "" if p["alt_min"] is None else round(p["alt_min"]),
                                "estimada" if p.get("estimada") else "observada" if "estimada" in p else "sem registro"])
            messagebox.showinfo("Excel", "Criado: " + caminho)
        except OSError as e:
            messagebox.showerror("Excel", f"Feche o arquivo no Excel e tente de novo.\n{e}")

    m.exportar = exportar

    # ---- álbum e conquistas ----
    def album():
        win = tk.Toplevel(j); win.title("📒 Álbum e conquistas"); win.geometry("760x560"); win.configure(bg=m.FUNDO)
        l = m.todas_passagens()
        modelos = {}
        for p in l:
            if p["modelo"]: modelos.setdefault(p["modelo"], []).append(p)
        metas = [("Primeiro avião", len(l) >= 1), ("100 passagens", len(l) >= 100), ("1.000 passagens", len(l) >= 1000),
                 ("10 modelos", len(modelos) >= 10), ("30 modelos", len(modelos) >= 30),
                 ("Primeiro militar", any(p.get("mil") for p in l)), ("Primeiro helicóptero", any(p.get("heli") for p in l)),
                 ("Gigante", any(p["modelo"] in m.GIGANTES for p in l)), ("A menos de 1 km", any(p["km"] < 1 for p in l))]
        tk.Label(win, bg=m.FUNDO, fg=m.TEXTO, justify="left",
                 text="   ".join(("🏆 " if ok else "🔒 ") + n + ("\n" if i % 3 == 2 else "") for i, (n, ok) in enumerate(metas))).pack(pady=8)
        tv = ttk.Treeview(win, columns=("m", "v", "d"), show="headings", height=8)
        for c, t in zip("mvd", ("modelo (clique para ver a foto)", "vezes", "primeira vez")): tv.heading(c, text=t)
        tv.pack(fill="both", expand=True, padx=8)
        for k, ps in sorted(modelos.items(), key=lambda kv: -len(kv[1])):
            tv.insert("", "end", iid=k, values=(m.modelo_extenso(k), len(ps), m.fmt_data(min(p["inicio"] for p in ps))))
        foto = tk.Label(win, bg=m.FUNDO, fg=m.TEXTO); foto.pack(pady=8)
        def mostrar(hex_, n=0):
            if not foto.winfo_exists(): return
            d = m.fotoCache.get(hex_)
            if d is None:
                if m.DEMO: return
                if n == 0: threading.Thread(target=m.buscar_foto, args=(hex_,), daemon=True).start()
                if n < 30: win.after(500, mostrar, hex_, n + 1)
                else: foto.config(text="sem foto", image="")
                return
            try:
                from PIL import Image, ImageTk
                foto.img = ImageTk.PhotoImage(Image.open(io.BytesIO(d["bytes"])).resize((250, 170)))
                foto.config(image=foto.img, text=f"foto: {d['autor']}", compound="top")
            except Exception:
                foto.config(text="sem foto", image="")
        tv.bind("<<TreeviewSelect>>", lambda e: tv.selection() and mostrar(modelos[tv.selection()[0]][-1]["hex"]))

    # ---- painel web, 3D e previsão ----
    m.publicar = web.instalar(m, olhar)
    def celular():
        if m.DEMO: return
        if not messagebox.askyesno("Compartilhar na rede", "O painel inclui as coordenadas de casa. Use somente uma rede de confiança. Sem certificado HTTPS, a conexão é HTTP sem criptografia. Ativar até encerrar o compartilhamento?"): return
        try: messagebox.showinfo("Celular", web.endereco())
        except OSError as e: messagebox.showerror("Celular", str(e))
    def painel():
        try: web.abrir()
        except OSError as e: messagebox.showerror("Painel web", str(e))
    def bussola_wifi():
        try: web.iniciar_local()
        except OSError as e:
            messagebox.showerror("Bússola",str(e))
            return
        resultado = queue.Queue()
        def conectar():
            try:
                encaminhar_bussola()
                resultado.put(None)
            except (OSError,subprocess.TimeoutExpired) as erro:
                resultado.put(str(erro))
        def concluir():
            if resultado.empty():
                j.after(100,concluir)
                return
            menu.entryconfigure("Conectar bússola*",state="normal")
            erro = resultado.get()
            if erro:
                messagebox.showwarning("Bússola",erro)
            elif web.servidor:
                messagebox.showinfo("Bússola conectada ao painel",
                    f"No Chrome do celular, abra http://localhost:{web.PORTA} e toque em Bússola.\n\n"
                    "Com a tela para cima, aponte para o norte e toque em Marcar norte se aparecer. "
                    "Toque em Enviar ao PC e mantenha a página visível.\n\n"
                    "Ao terminar, toque em Parar envio e desative a depuração sem fio.")
        menu.entryconfigure("Conectar bússola*",state="disabled")
        threading.Thread(target=conectar,daemon=True).start()
        j.after(100,concluir)
    def bussola_usb():
        try: web.iniciar_local()
        except OSError as e:
            messagebox.showerror("Bússola no Android", str(e))
            return
        messagebox.showinfo("Bússola no Android pelo Chrome",
            "O painel local está pronto. Use apenas um computador de confiança.\n\n"
            "1. No Android, ative Depuração USB nas opções do desenvolvedor. Conecte o cabo e autorize este PC.\n\n"
            "2. No Chrome do PC, abra chrome://inspect/#devices e marque Discover USB devices. "
            "Em Port forwarding, preencha os campos abaixo, ative Enable port forwarding e salve com Done.\n"
            f"Porta {web.PORTA}    →    localhost:{web.PORTA}\n\n"
            f"3. No Chrome do celular, abra http://localhost:{web.PORTA}, toque em Bússola e permita o sensor se solicitado.\n\n"
            "Ao terminar, desative o encaminhamento e a depuração USB e encerre o painel.")

    # ---- menu, casa, tela cheia ----
    def editar(chave, titulo):
        v = simpledialog.askstring(titulo, "Voos, matrículas ou modelos separados por vírgula:", initialvalue=cfg[chave], parent=j)
        if v is not None: cfg[chave] = v; salvar()
    def horario():
        for k, t in (("ini", "Silêncio começa (hora 0-23)"), ("fim", "Silêncio termina (hora 0-23)")):
            v = simpledialog.askinteger("Silêncio", t, initialvalue=cfg[k], minvalue=0, maxvalue=23, parent=j)
            if v is not None: cfg[k] = v
        salvar()
    def mudar_casa(e):
        if m.modo3d or not m.rG: return
        alc = m.escala.get() / m.zoom
        la, lo = m.destino((e.x - m.cxG) * alc / m.rG, (m.cyG - e.y) * alc / m.rG)
        if messagebox.askyesno("Minha casa", f"Usar este ponto como casa?\n{la:.5f}, {lo:.5f}\nVale após reabrir o radar."):
            gravar("casa.json", [la, lo])
            if os.path.exists(m.ARQ_MAPA): os.remove(m.ARQ_MAPA)
    menu = tk.Menu(j, tearoff=0)
    menu.add_command(label="⚙ Configurações e legenda", command=lambda: interface.configuracoes(m,cfg,salvar))
    menu.add_command(label="Diagnóstico e backups", command=lambda: interface.diagnostico(m,backup))
    menu.add_command(label="Cores e varredura", accelerator="F3", command=lambda: cores.editar(m))
    j.bind("<F3>", lambda _: cores.editar(m))
    menu.add_command(label="🌐 Abrir painel web (mapa e 3D)", command=painel)
    menu.add_command(label="📱 Ver no celular", command=celular)
    menu.add_command(label="Conectar bússola por Wi-Fi", command=bussola_wifi)
    menu.add_command(label="Bússola no Android (USB)", command=bussola_usb)
    menu.add_command(label="Encerrar painel e compartilhamento", command=web.encerrar)
    menu.add_command(label="📒 Álbum e conquistas", command=album)
    menu.add_command(label="📝 Resumo do dia", command=lambda: messagebox.showinfo("Resumo", resumo()))
    menu.add_command(label="📗 Exportar para Excel", command=exportar)
    menu.add_separator()
    menu.add_command(label="♥ Favoritos…", command=lambda: editar("favoritos", "Favoritos"))
    menu.add_command(label="🚫 Ignorados…", command=lambda: editar("ignorados", "Ignorados"))
    menu.add_command(label="🌙 Horário do silêncio…", command=horario)
    for k, t in (("silencio", "Modo silencioso no horário"), ("varredura", "Varredura do radar"),
                 ("calor", "Mapa de calor"), ("iss", "Avisar Estação Espacial")):
        marcas[k] = v = tk.BooleanVar(value=cfg[k])
        menu.add_checkbutton(label=t, variable=v, command=lambda k=k: (cfg.update({k: marcas[k].get()}), salvar(), m.desenhar()))
    menu.add_separator()
    menu.add_command(label="🏠 Mudar casa: Ctrl+clique no radar", state="disabled")
    menu.add_command(label="⛶ Tela cheia (F11)", command=lambda: cheia())
    j._menu_extra = menu
    menu.add_command(label="Estatísticas", command=m.abrir_estatisticas)
    bot = m.visual.botao(topo,"Mais ⌄",lambda:menu.tk_popup(bot.winfo_rootx(),bot.winfo_rooty()+bot.winfo_height()))
    j._botao_mais = bot
    bot.pack(side="left",padx=3)
    j.bind("<F2>", lambda e: interface.configuracoes(m,cfg,salvar))
    cheia = lambda: j.attributes("-fullscreen", not j.attributes("-fullscreen"))
    j.bind("<F11>", lambda e: cheia())
    m.tela.bind("<Control-Button-1>", mudar_casa)

    ultimo_backup = 0
    def relogio():
        nonlocal ultimo_backup
        j.after(5000, relogio)
        if m.DEMO: return
        m.salvar_config()
        if time.monotonic()-ultimo_calor >= 120: salvar_calor()
        dia = time.strftime("%Y-%m-%d")
        clima = fora["tempo"] + "\n" + fora["iss"]
        extra.config(text=clima)
        j.clima_alertas.config(text=clima.strip())
        if fora["avisar_iss"]:
            fora["avisar_iss"] = False
            if cfg["iss"]:
                m.notificar("Estação Espacial", "Está acima do horizonte agora. Visível se for noite e sem nuvens.")
                m.falar("A Estação Espacial está passando agora.")
        if time.localtime().tm_hour >= 22 and cfg["resumo"] != dia and hoje():
            cfg["resumo"] = dia; salvar(); m.notificar("Resumo do dia", resumo()); m.falar(resumo())
        if time.monotonic()-ultimo_backup >= 3600 or not ultimo_backup:
            ultimo_backup = time.monotonic()
            try:
                if not os.path.exists(m.ARQ_ABERTAS): m.registrar_passagens([])
                backup(automatico=True)
            except Exception:
                logging.exception("Falha no backup automático")
                m.status.config(text="Falha no backup. Consulte o diagnóstico.")
    if not m.DEMO: threading.Thread(target=buscar_fora, daemon=True).start()
    j.after(2000, relogio); j.after(500, varrer)
