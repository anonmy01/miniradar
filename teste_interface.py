"""Exercita Tk em modo de demonstração, sem tráfego externo nem dados de usuário."""
import sys
import time
import json
import logging
import tkinter as tk
from unittest.mock import patch

if __name__ == "__main__":
    sys.argv.append("--demo")
    import mini_radar as m
    import arquivo
    import dados
    import web, cores
    from tkinter import ttk
    with patch("urllib.request.urlopen", side_effect=AssertionError("Acesso externo na demonstração")), \
         patch.object(m, "ja_aberto", return_value=False), \
         patch.object(m, "trava"), patch.object(m.messagebox, "showinfo") as aviso:
        m.main(loop=False)
        erros=[]
        m.janela.report_callback_exception=lambda *e: erros.append(e)
        try:
            m.janela.update()
            m.coleta.parar.set()
            def filhos(w):
                for filho in w.winfo_children():
                    yield filho
                    yield from filhos(filho)
            m.janela._menu_extra.invoke("Cores*")
            editor=m.janela.editor_cores
            combo=next(w for w in filhos(editor) if isinstance(w,ttk.Combobox))
            combo.set("Ametista")
            combo.event_generate("<<ComboboxSelected>>")
            m.janela.update()
            next(w for w in filhos(editor) if isinstance(w,ttk.Button) and w.cget("text")=="Salvar cores").invoke()
            m.banco.esperar()
            assert cores.carregar(m.janela.arq_cores)==cores.TEMAS["Ametista"]
            assert m.tela.cget("bg")==cores.ativo["fundo"] and cores.ativo["feixe"] in web.PAGINA
            assert m.tela.find_withtag("cauda") and m.tela.type("cauda")=="image"
            cores.aplicar(m,dict(cores.PADRAO,intensidade=0))
            assert m.tela.find_withtag("raio") and not m.tela.find_withtag("cauda")
            m.opcoes["economia"]=True
            cores.aplicar(m,cores.PADRAO)
            assert not m.tela.find_withtag("cauda")
            m.opcoes["economia"]=False
            assert m.tela.cget("bg")==cores.PADRAO["fundo"]
            agora=time.time()
            m.processar(agora,dados.simulacao(m.destino,0))
            voos=dados.simulacao(m.destino,4)
            for a in voos: a["hora"]=agora+4
            m.processar(agora+4,voos)
            assert len(m.avioes)==4 and not m.erro_disco and not m.erro_hist
            publicados=json.loads(web.foto)["avioes"]
            assert len(publicados)==4
            assert {a["id"] for a in publicados}=={a["hex"] for a in voos}
            assert all(0 <= a["azimute"] < 360 and a["hora"]==agora+4 for a in publicados)
            with patch.object(web,"iniciar_local") as local:
                m.janela._menu_extra.invoke("Bússola no Android*")
                local.assert_called_once()
            sinal=dict(hex="e48947",r="PR-URS",t="BE9L",alt_baro=4050,type="mode_s",
                       hora=agora,fonte="adsb.fi")
            m.processar(agora+4,voos,[sinal])
            assert "e48947" not in m.historico and "e48947" not in m.abertas
            assert len(m.avioes)==4 and len(m.sem_posicao)==1
            assert json.loads(web.foto)["sinais"][0]["nome"]=="PR-URS"
            m.bot_sinais.invoke()
            with patch.object(m,"notificar") as aviso,patch.object(m,"falar") as voz:
                m.var_raros.set(False)
                m.alerta.set(1)
                m.avioes=[dict(voos[0],r="PR-URS",flight="",hex="e48947",localizado=True,gs=0)]
                m.avisar()
                aviso.assert_called_once()
                assert aviso.call_args.args[0]=="Posição localizada"
                voz.assert_called_once()
            m.avioes=voos
            m.selecionado=voos[0]["hex"]
            m.atualizar_painel()
            m.janela.update()
            assert m.lista_perto.selection()==(m.selecionado,)
            assert m.janela.valores[2].cget("text").endswith("km/h")
            m.janela.centro.invoke()
            assert m.foco==m.selecionado
            assert m.aviao_em(*m.tela.alvos[m.selecionado])==m.selecionado
            m.janela.favorito.invoke()
            assert m.janela.favoritado(voos[0])
            m.janela.favorito.invoke()
            assert not m.janela.favoritado(voos[0])
            direcao=json.loads(web.foto)["avioes"][0]["azimute"]
            web.bussola_pc.receber("a"*24,direcao,"giro")
            m.cartografia.varrer(m)
            assert m.tela.find_withtag("aviao_na_mira")
            m.janela.modo(True)
            assert m.modo3d and m.foco is None
            m.cartografia.varrer(m)
            assert m.tela.find_withtag("aviao_na_mira")
            web.bussola_pc.limpar()
            m.cartografia.varrer(m)
            assert not m.tela.find_withtag("aviao_na_mira")
            m.janela.modo(False)
            m.visual.alternar_ajustes(m)
            assert m.janela.ajustes.winfo_manager()=="place"
            m.visual.alternar_ajustes(m)
            m.iniciar_replay()
            assert m.replay and m.replay["p"]<.05
            m.atualizar_painel()
            assert m.frame_replay.winfo_manager()=="pack"
            m.replay_play_pause()
            m.replay_vel_troca()
            m.parar_replay()
            assert not m.replay and not m.replay_job
            m.busca_atual.set("R44")
            assert len(m.ids_lista)==1
            m.busca_atual.set("")
            m.ordem_atual.set("Altitude")
            m.abrir_hoje()
            m.abrir_estatisticas()
            m.janela._menu_extra.invoke(0)
            m.janela._menu_extra.invoke(1)
            m.janela.update()
            assert not erros, erros
            p=m.todas_passagens()[0]
            m.iniciar_replay(p)
            assert m.replay and len(m.replay["pontos"])>=2
            m.limpar_selecao()
            m.exportar([p])
            m.salvar_config()
            m.salvar_calor()
            m.banco.esperar()
            nome=arquivo.backup(m.pasta_dados,m.pasta_script)
            arquivo.validar(nome)
            m.fechar()
            print("Interface, filtros, replay ao vivo e histórico, CSV, configurações e backup OK")
        finally:
            logging.shutdown()
