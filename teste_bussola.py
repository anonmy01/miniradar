"""Teste opcional do painel móvel com Playwright e Chromium, sem tráfego externo."""
import time
from unittest.mock import patch
import web


def testar(navegador):
    pagina = navegador.new_page(viewport={"width":360,"height":800}, is_mobile=True, has_touch=True)
    erros = []
    pagina.on("pageerror", lambda e: erros.append(str(e)))
    pagina.set_default_timeout(3500)
    pagina.set_default_navigation_timeout(20000)
    pagina.add_init_script("""
        window.angulo = 0;
        Object.defineProperty(screen.orientation, "angle", {get:()=>window.angulo});
        window.DeviceOrientationEvent = class {
          static requestPermission() { return Promise.resolve(window.permissao || "granted") }
        };
        window.simular = (alpha, absoluto=true) => window.dispatchEvent(
          Object.assign(new Event(absoluto ? "deviceorientationabsolute" : "deviceorientation"),
                        {absolute:absoluto,alpha}));
    """)

    def responder(rota):
        if rota.request.url.startswith("http://127.0.0.1:"):
            rota.continue_()
            return
        if rota.request.resource_type == "document":
            rota.fulfill(content_type="text/html; charset=utf-8", body=web.PAGINA)
        elif rota.request.url.endswith("/dados"):
            agora = time.time()
            voo = dict(id="abc123",nome="Voo Leste",azimute=90,lat=0,lon=.02,dist="2 km",
                       hora=agora,alt=1000,altTxt="1000 m",rastro=[],solo=False)
            avioes = [dict(voo,id="solo",solo=True),dict(voo,id="antigo",hora=agora-65),
                      voo,dict(voo,id="def456",nome="Voo Norte",azimute=0,lat=.04,lon=0)]
            rota.fulfill(json=dict(casa=[0,0],avioes=avioes,hora=agora,validade=35,
                                    hoje=[],previsao=[],sinais=[],demo=True))
        else:
            rota.abort()

    pagina.route("**/*", responder)
    def abrir(url):
        pagina.goto(url)
        pagina.wait_for_selector("#agora tr")
        pagina.click("#abrirGuia")
        assert pagina.locator("#alvo option").count() == 3
        assert pagina.evaluate("document.documentElement.scrollWidth <= innerWidth")

    abrir("https://radar.test/")
    pagina.evaluate("simular(270,false)")
    assert pagina.inner_text("#leitura") == "—"
    assert pagina.is_visible("#calibrar")
    assert pagina.get_attribute("#setaAlvo","visibility") == "hidden"
    pagina.click("#calibrar")
    assert pagina.inner_text("#leitura") == "0° N"
    pagina.evaluate("simular(180,false)")
    assert pagina.inner_text("#leitura") == "90° L"
    assert pagina.inner_text("#instrucao") == "À frente"
    pagina.click("#calibrar")
    assert pagina.inner_text("#leitura") == "0° N"
    pagina.evaluate("simular(270)")
    assert not pagina.is_visible("#calibrar")
    pagina.evaluate("simular(50,false)")
    assert pagina.inner_text("#leitura") == "90° L"
    assert pagina.inner_text("#instrucao") == "À frente"
    pagina.select_option("#alvo","def456")
    assert pagina.inner_text("#instrucao") == "Gire 90° à esquerda"
    assert pagina.inner_text("#nome")=="Voo Norte"
    pagina.fill("#busca","Norte")
    assert pagina.locator("#agora button").count()==1
    pagina.fill("#busca","")
    pagina.set_viewport_size({"width":800,"height":360})
    pagina.evaluate("window.angulo=90; simular(0)")
    assert pagina.inner_text("#leitura") == "90° L"
    pagina.click("#b3d")
    assert pagina.is_visible("#c3d")
    pagina.evaluate("D.avioes.pop(); bussola.atualizar()")
    assert pagina.inner_text("#alvo option:checked") == "Fora do radar"
    assert pagina.get_attribute("#setaAlvo","visibility") == "hidden"
    pagina.click("#fecharGuia")
    pagina.evaluate("simular(180)")
    assert pagina.evaluate("bussola.rumo()") is None
    pagina.evaluate('window.permissao="denied"')
    pagina.click("#abrirGuia")
    assert pagina.is_visible("#manual") and "negada" in pagina.inner_text("#ajuda")
    pagina.set_viewport_size({"width":320,"height":640})
    abrir("http://192.168.1.5:8080/")
    assert pagina.is_visible("#manual")
    pagina.locator("#graus").fill("359")
    assert pagina.inner_text("#instrucao") == "Gire 91° à direita"
    pagina.select_option("#alvo","def456")
    assert pagina.inner_text("#instrucao") == "À frente"
    pagina.evaluate("bussola.desconectar()")
    assert pagina.get_attribute("#setaAlvo","visibility") == "hidden"
    abrir("http://localhost:8080/")
    pagina.evaluate("simular(15,false)")
    pagina.click("#calibrar")
    pagina.evaluate("simular(285,false)")
    assert pagina.inner_text("#leitura") == "90° L"
    pagina.click("#fecharGuia")
    pagina.click("#abrirGuia")
    pagina.evaluate("simular(285,false)")
    assert pagina.inner_text("#leitura") == "—"
    pagina.evaluate("simular(0)")
    assert pagina.inner_text("#leitura") == "0° N"
    with patch.object(web,"PORTA",0):
        srv=web.servir("127.0.0.1")
    try:
        pagina.goto(f"http://127.0.0.1:{srv.server_port}/")
        pagina.click("#abrirGuia")
        pagina.evaluate("simular(270,false)")
        assert pagina.is_disabled("#transmitir")
        pagina.click("#calibrar")
        assert web.bussola_pc.ler() is None
        pagina.click("#transmitir")
        pagina.wait_for_function('document.getElementById("estadoPC").textContent==="Enviando ao PC"')
        assert web.bussola_pc.ler()==(0,"giro")
        with pagina.expect_response("**/bussola"):
            pagina.evaluate("simular(180,false)")
        assert web.bussola_pc.ler()==(90,"giro")
        with pagina.expect_response("**/bussola"):
            pagina.click("#transmitir")
        assert web.bussola_pc.ler() is None
        pagina.click("#ajustar")
        pagina.locator("#graus").fill("315")
        with pagina.expect_response("**/bussola"):
            pagina.click("#transmitir")
        assert web.bussola_pc.ler()==(315,"manual")
        with pagina.expect_response("**/bussola"):
            pagina.click("#fecharGuia")
        assert web.bussola_pc.ler() is None
    finally:
        srv.shutdown()
        srv.server_close()
        web.bussola_pc.limpar()
    assert not erros, erros
    print("Bússola OK em HTTPS, HTTP e localhost com orientação simulada.")


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright
    with sync_playwright() as motor:
        browser = motor.chromium.launch(headless=True)
        try:
            testar(browser)
        finally:
            browser.close()
