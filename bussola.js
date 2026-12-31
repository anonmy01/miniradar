// O envio ao computador só começa por toque e dura enquanto o painel estiver visível.
const bussola = (() => {
  const guia = $("guia"), alvo = $("alvo"), sensor = $("sensor");
  const normal = n => (n % 360 + 360) % 360;
  const diferenca = (destino, origem) => normal(destino - origem + 180) - 180;
  const rotulo = n => Math.round(normal(n)) % 360 + "° " +
    ["N","NE","L","SE","S","SO","O","NO"][Math.round(normal(n)/45)%8];
  let ativo = false, leitura = null, geracao = 0, espera, ultima = 0, orientacao;
  let absoluto = false, relativo = null, norte = null;
  let feixe, linha, aviao, ligado = false, chaveLista = "", preferido = "";
  const botaoPC = $("transmitir"), estadoPC = $("estadoPC");
  let envio = null;

  function atualizarBotao() {
    const pronto = Number.isFinite(leitura);
    botaoPC.disabled = !pronto && !envio;
    botaoPC.textContent = envio ? "Parar envio" : "Enviar ao PC";
    botaoPC.setAttribute("aria-pressed",String(!!envio));
    if (!envio) estadoPC.textContent = pronto ? "Compartilhe a direção com o radar." :
      relativo !== null ? "Marque o norte primeiro." : "Aguardando a direção";
  }

  function publicar(canal,graus) {
    return fetch("/bussola",{
      method:"POST", mode:"same-origin", keepalive:graus===null,
      headers:{"Content-Type":"application/json","X-Mini-Radar":"bussola"},
      body:JSON.stringify({sessao:canal.id,graus,modo:canal.modo}),
      signal:AbortSignal.timeout(1800)
    });
  }

  function pararEnvio(aviso="") {
    if (!envio) return;
    clearInterval(envio.timer);
    publicar(envio,null).catch(()=>{}); // O PC também expira a leitura por falta de sinal.
    envio = null;
    atualizarBotao();
    if (aviso) estadoPC.textContent = aviso;
  }

  async function enviar() {
    const canal = envio;
    if (!canal || canal.ocupado || !Number.isFinite(leitura)) return;
    const graus = Math.round(leitura*10)/10 % 360;
    if (graus===canal.ultimo && performance.now()-canal.hora<850) return;
    canal.ocupado = true;
    canal.modo = !$("manual").hidden ? "manual" : absoluto ? "sensor" : "giro";
    try {
      const resposta = await publicar(canal,graus);
      if (envio!==canal) return;
      if (resposta.status===409) {
        pararEnvio("Outro aparelho está enviando a direção.");
        return;
      }
      if (resposta.status!==204) throw Error();
      canal.ultimo = graus;
      canal.hora = performance.now();
      estadoPC.textContent = canal.modo==="manual" ? "Direção manual no PC" : "Enviando ao PC";
    } catch {
      if (envio===canal) pararEnvio("Sem resposta do PC. Confira a conexão e tente de novo.");
    } finally { canal.ocupado=false; }
  }

  botaoPC.onclick = ()=>{
    if (envio) { pararEnvio("Envio encerrado."); return; }
    if (!Number.isFinite(leitura) || document.hidden) return;
    const id = Array.from(crypto.getRandomValues(new Uint8Array(12)),b=>b.toString(16).padStart(2,"0")).join("");
    envio = {id,timer:setInterval(enviar,120)};
    atualizarBotao();
    estadoPC.textContent = "Conectando…";
    enviar();
  };
  window.addEventListener("pagehide",()=>pararEnvio());

  function desenhar() {
    if (guia.hidden) return;
    if (botaoPC.disabled !== (leitura===null && !envio)) atualizarBotao();
    const manual = !$("manual").hidden;
    $("leitura").textContent = leitura === null ? "—" : rotulo(leitura);
    $("referencia").textContent = manual ? "Direção manual" :
      relativo !== null ? (norte === null ? "Aguardando calibração" : "Giroscópio · aproximado") :
      "Topo da tela · aproximado";
    $("cardeais").setAttribute("transform","rotate("+(-leitura || 0)+" 70 70)");
    const direcao = aviao?.azimute;
    const podeGuiar = Number.isFinite(direcao) && leitura !== null;
    $("setaAlvo").setAttribute("visibility", podeGuiar ? "visible" : "hidden");
    $("azimute").textContent = Number.isFinite(direcao) ?
      "De casa · " + rotulo(direcao) + " · " + aviao.dist : "";
    let texto = ligado ? "Sem aeronaves recentes" : "Aguardando dados";
    if (aviao) texto = Number.isFinite(direcao) ? "Direção do avião" : "Sobre o centro do radar";
    if (podeGuiar) {
      const delta = diferenca(direcao, leitura);
      $("setaAlvo").setAttribute("transform","rotate("+delta+" 70 70)");
      texto = Math.abs(delta)<=7 ? "À frente" :
        "Gire "+Math.round(Math.abs(delta))+"° à "+(delta>0 ? "direita" : "esquerda");
    }
    $("instrucao").textContent = texto;
    if (feixe) {
      const elemento = feixe.getElement()?.querySelector(".feixe");
      if (elemento) elemento.style.transform = "rotate("+(leitura || 0)+"deg)";
      feixe.setOpacity(leitura === null ? 0 : 1);
    }
    sujo = true;
  }

  function orientarMapa() {
    if (!mapa || guia.hidden) return;
    if (!feixe) {
      const icon = L.divIcon({className:"",html:'<div class="feixe"></div>',iconSize:[130,130]});
      feixe = L.marker(D.casa,{icon,interactive:false,keyboard:false,opacity:0,zIndexOffset:-1000}).addTo(mapa);
    }
    if (linha) { linha.remove(); linha=null; }
    if (aviao) linha = L.polyline([D.casa,[aviao.lat,aviao.lon]],
      {color:"#e28a00",weight:3,dashArray:"6 6",interactive:false}).addTo(mapa);
    desenhar();
  }

  function atualizar(conectado=true) {
    ligado = conectado;
    if (guia.hidden) return;
    const agora = Date.now()/1000;
    const lista = ligado && !D.erro && agora-D.hora <= D.validade ?
      D.avioes.filter(a=>!a.solo && agora-a.hora<=60) : [];
    const chave = JSON.stringify(lista.map(a=>[a.id,a.nome]));
    if (chave !== chaveLista) {
      chaveLista = chave;
      alvo.replaceChildren(new Option(lista.length ? "Mais próximo · "+lista[0].nome : "Sem aeronaves",""));
      for (const a of lista) alvo.add(new Option(a.nome,a.id));
      if (preferido && !lista.some(a=>a.id===preferido)) alvo.add(new Option("Fora do radar",preferido));
      alvo.value = preferido;
      alvo.disabled = !lista.length && !preferido;
    }
    const anterior = aviao;
    aviao = preferido ? lista.find(a=>a.id===preferido) : lista[0];
    if (aviao!==anterior) orientarMapa();
    desenhar();
  }

  function parar() {
    pararEnvio();
    geracao++;
    clearTimeout(espera);
    window.removeEventListener("deviceorientationabsolute",receber);
    window.removeEventListener("deviceorientation",receber);
    ativo = false;
    absoluto = false;
    relativo = norte = null;
    $("calibrar").hidden = true;
    $("calibrar").textContent = "Marcar norte";
    sensor.hidden = false;
    leitura = null;
    sensor.disabled = false;
    sensor.textContent = "Ativar sensor";
    $("manual").hidden = true;
    atualizarBotao();
  }

  function manual(motivo) {
    parar();
    $("manual").hidden = false;
    leitura = Number($("graus").value);
    $("ajuda").textContent = motivo+" Ajuste a barra com a direção indicada pela bússola do celular.";
    desenhar();
  }

  function receber(e) {
    if (!ativo || document.hidden) return;
    const angulo = window.screen.orientation?.angle ?? window.orientation ?? 0;
    let graus;
    if (Number.isFinite(e.webkitCompassHeading) && !(e.webkitCompassAccuracy<0))
      graus = e.webkitCompassHeading;
    else if ((e.absolute === true || e.type === "deviceorientationabsolute") && Number.isFinite(e.alpha))
      graus = 360-e.alpha;
    else if (!absoluto && e.type==="deviceorientation" && Number.isFinite(e.alpha)) {
      const primeiro = relativo === null;
      relativo = normal(360-e.alpha+angulo);
      if (primeiro) {
        clearTimeout(espera);
        sensor.hidden = true;
        $("calibrar").hidden = false;
        atualizarBotao();
        $("ajuda").textContent = "O giroscópio precisa de uma referência. Com a tela para cima, aponte o topo do celular para o norte e toque em Marcar norte. No mapa, o norte fica para cima.";
        desenhar();
      }
      if (norte === null) return;
    } else return;
    if (graus !== undefined && !absoluto) {
      absoluto = true;
      relativo = norte = leitura = null;
      $("calibrar").hidden = true;
      sensor.hidden = false;
    }
    clearTimeout(espera);
    const novo = absoluto ? normal(graus+angulo) : normal(relativo-norte);
    const tempo = performance.now();
    const peso = Math.max(.05,1-Math.exp(-(tempo-ultima)/100));
    const primeira = leitura===null;
    leitura = primeira || orientacao!==angulo ? novo : normal(leitura + peso*diferenca(novo,leitura));
    orientacao = angulo;
    ultima = tempo;
    if (primeira) $("ajuda").textContent = "Mantenha a tela voltada para cima, quase horizontal. A seta amarela indica o avião a partir de casa.";
    desenhar();
  }

  async function ativar() {
    parar();
    const atual = geracao;
    const evento = window.DeviceOrientationEvent;
    if (!window.isSecureContext) {
      manual("Para usar o sensor, abra Mais → Conectar bússola por Wi-Fi no PC ou configure HTTPS.");
      return;
    }
    if (!evento) { manual("O navegador não oferece o sensor de orientação."); return; }
    try {
      sensor.disabled = true;
      $("ajuda").textContent = "Permita o acesso ao sensor de orientação.";
      const permissao = typeof evento.requestPermission === "function" ?
        await evento.requestPermission(true) : "granted";
      if (geracao!==atual) return;
      if (permissao!=="granted") { manual("Permissão do sensor negada."); return; }
      ativo = true;
      sensor.textContent = "Sensor ativo";
      $("ajuda").textContent = "Aguardando o norte. Deixe o aparelho na horizontal.";
      window.addEventListener("deviceorientationabsolute",receber);
      window.addEventListener("deviceorientation",receber);
      espera = setTimeout(()=>manual("Sem leitura absoluta. Confira o sensor e a permissão do Chrome."),6500);
      desenhar();
    } catch {
      if (geracao===atual) manual("Não foi possível acessar o sensor.");
    }
  }

  function abrir() {
    guia.hidden = false;
    $("abrirGuia").setAttribute("aria-pressed","true");
    if (mapa) mapa.invalidateSize();
    ativar();
    if (escolhido) selecionar(escolhido);
    else atualizar(ligado);
    if (mapa) desenharMapa();
  }
  function fechar() {
    parar();
    guia.hidden = true;
    $("abrirGuia").setAttribute("aria-pressed","false");
    feixe?.remove(); linha?.remove();
    feixe = linha = null;
    if (mapa) { mapa.invalidateSize(); desenharMapa(); }
    sujo=true;
  }
  function selecionar(id) {
    if (guia.hidden) return;
    preferido = id;
    chaveLista = "";
    atualizar(ligado);
  }
  $("abrirGuia").onclick = ()=>guia.hidden ? abrir() : fechar();
  $("fecharGuia").onclick = fechar;
  sensor.onclick = ativar;
  $("calibrar").onclick = ()=>{
    if (!ativo || relativo === null) return;
    norte = relativo;
    leitura = 0;
    ultima = 0;
    $("calibrar").textContent = "Remarcar norte";
    $("ajuda").textContent = "Norte definido por você. Mantenha a tela para cima. Se a direção desviar, aponte para o norte e toque em Remarcar norte.";
    desenhar();
  };
  $("ajustar").onclick = ()=>manual("Modo manual.");
  $("graus").oninput = e=>{leitura = Number(e.target.value); desenhar()};
  alvo.onchange = ()=>escolher(alvo.value);
  document.addEventListener("visibilitychange",()=>{
    if (document.hidden) pararEnvio();
    if (!sensor.disabled || guia.hidden) return;
    if (document.hidden) {
      parar(); desenhar();
      $("ajuda").textContent="Sensor pausado. Toque em Ativar sensor ao voltar.";
    }
  });
  setInterval(()=>{ if (!guia.hidden) atualizar(ligado); },1000);
  return {atualizar,selecionar,mapa:orientarMapa,desconectar:()=>atualizar(false),
          rumo:()=>guia.hidden ? null : leitura};
})();
