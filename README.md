# Mini Radar

Abra **iniciar_radar.bat** no Windows com Python 3.10 ou posterior e Tk. O inicializador tenta instalar Pillow e edge-tts caso faltem. A instalação manual usa `py -3 -m pip install -r requirements.txt`.

Para experimentar sem gastar consultas, abra **demonstracao.bat**. A demonstração usa quatro aeronaves fictícias e dados temporários. A tela principal funciona offline e pode reutilizar o mapa em cache, reposicionado na região de Porto Alegre. Se abrir o painel web, o navegador ainda usa recursos externos de mapa.

## Cores e varredura

Pressione **F3** ou abra **Mais → Cores e varredura**. Escolha Oceano, Esmeralda ou Ametista para começar. Clique nas amostras para mudar as cores do radar, das aeronaves, da interface e do mapa. A prévia usa um voo fictício. **Salvar cores** aplica a paleta e a guarda no perfil local. Para desfazer as mudanças, use **Restaurar padrão** e salve.

A linha dá uma volta a cada 8 segundos por padrão. Ajuste a duração, a abertura e a opacidade do rastro. Com 0% de opacidade ou no modo de baixo consumo, o PC mostra apenas a linha. Para desligar a varredura, use **Mais → Varredura do radar**. A animação é visual e não altera o intervalo de consulta das APIs.

Recarregue o painel no navegador para ver o novo tema. As cores do terreno, da água, da vegetação e das vias são aplicadas ao mapa do PC. O navegador mantém a cartografia fornecida pelo serviço de mapas. A demonstração descarta as preferências ao fechar.

## Uso diário

- Abra **Alertas** para ajustar o alcance, a distância e a altitude de aviso, ativar notificações ou testar a voz. A roda do mouse aproxima e o clique duplo restaura a escala e o centro.
- A ficha mostra a distância e a direção a partir de casa. O rumo indica para onde o avião voa. Clique na estrela para alternar o favorito ou em **Centralizar no mapa** para acompanhar o voo. Clique na foto para consultar o crédito. Se ela estiver indisponível, a ficha usa uma silhueta.
- **Mapa** mostra a carta escura e a varredura. **3D** mostra a altitude em uma projeção inclinada. As alturas são ampliadas e limitadas à área de exibição. A legenda de cores fica em F2.
- Escolha uma aeronave na lista ou no mapa. A busca aceita voo, identificação, modelo e matrícula. Esc limpa a seleção e encerra o replay.
- Use F2 ou **Mais → Configurações e legenda** para ajustar a cota, retenção de trajetórias, backups, economia, favoritos e silêncio. Os controles de voz, notificação e alcance ficam na tela principal. O botão de testar voz é manual.
- Ctrl + clique define o novo ponto central depois de reabrir. Os registros antigos preservam distâncias relativas ao centro usado na coleta.
- Em **Histórico**, clique nas datas para abrir o calendário. Use **Hoje** ou **Todos** como atalhos. Cada aba mostra até 500 registros. **CSV** exporta o filtro completo para historico_radar.csv, substituindo a exportação anterior. A data é a do início local da passagem.
- Selecione uma passagem e clique em **Replay** ou dê dois cliques. São necessários pelo menos dois pontos gravados. O radar mostra o percurso interpolado e mantém as posições atuais visíveis. A velocidade é expressa em minutos de voo por segundo.
- **Mais → Diagnóstico e backups** mostra consumo local, erros recentes e espaço ocupado. Os arquivos radar.log têm rotação automática.

### Voz

Abra **Alertas → Testar voz** para conferir a síntese e o estado do áudio. O teste é manual e funciona mesmo com avisos desligados ou em horário de silêncio. Desligar **Voz** cancela falas pendentes e interrompe a reprodução.

No Windows, deixe **Voz neural · Francisca** marcada para manter a mesma voz. Se a síntese online falhar ou levar mais de 5 segundos, o radar toca um aviso curto gravado com a Francisca, sem os detalhes do voo. Os próximos avisos usam essas gravações por 15 segundos. A demonstração também usa os áudios gravados. Mantenha a pasta `avisos` junto ao programa. Para escolher a voz instalada no Windows, desmarque a opção neural.

Os avisos de proximidade têm prioridade na fila e usam a rota apenas se ela já estiver disponível. O radar descarta avisos com mais de 25 segundos de espera.

## Consultas e interpretação

O radar consulta [adsb.fi](https://adsb.fi/) a cada **5 segundos** por padrão, sem chave, para uso pessoal e não comercial. O aplicativo envia o ponto central e o raio de consulta à fonte escolhida. O tempo entre novas posições depende dos receptores e da rede. Consulte os [termos da API](https://github.com/adsbfi/opendata).

Em **F2 → Dados** é possível alterar o intervalo da fonte ativa. Para trocar a fonte principal, selecione a outra, salve e reabra o radar. Cada fonte respeita a pausa informada pelo serviço quando há erro 429. Os contadores locais ficam separados em consumo-fi.json e consumo.json.

### Aeronaves pequenas e sinais sem posição

O radar aceita aeronaves de qualquer porte. A busca por raio depende de coordenadas. Em **F2 → Sinais**, informe matrículas ou códigos ICAO separados por vírgula. O PR-URS (E48947) vem na lista inicial e pode ser removido. Com a adsb.fi ativa, o programa faz uma busca adicional por identificação aproximadamente a cada 15 segundos, em rodízio. Inclui os códigos dos aviões que perderam a posição após aparecer na região nos últimos dez minutos.

**Sinais sem posição** exibe identificação, modelo, altitude, fonte e idade dos sinais recentes que não têm coordenadas válidas. Um sinal desses pode vir de qualquer lugar. Ele expira em 60 segundos e fica fora do mapa, das passagens e dos alertas de proximidade. Se uma posição recente aparecer na região, o aviso de localização respeita as preferências de voz, notificações, ignorados e silêncio.

Por padrão, com a adsb.fi ativa, o radar também consulta a [adsb.lol](https://www.adsb.lol/) a cada três minutos. Envia o centro arredondado a uma casa decimal e filtra o raio real localmente. A rede complementar pode encontrar aeronaves ausentes da principal. O radar usa a posição mais recente por código, por até 60 segundos. Desmarque a opção em **F2 → Sinais** e reabra para desativar. Um avião sem sinal disponível nas redes ou sem identificação conhecida pode não aparecer.

A alternativa [adsb.lol](https://www.adsb.lol/docs/open-data/api/) mantém as configurações anteriores. Só ela usa a variável de ambiente `ADSB_LOL_API_KEY` e o limite diário de 500, 1.000 ou 7.200 consultas. Para distribuir a cota pelo dia, escolha 0 no intervalo dessa fonte.

A barra informa a idade da última consulta bem-sucedida. Observações recebidas com mais de 60 segundos são descartadas. A tela sinaliza quando a leitura envelhece e remove posições depois do intervalo esperado mais 30 segundos. As trajetórias são amostras. O símbolo ≈ indica distância estimada entre duas observações com até 210 segundos de diferença. A previsão de aproximação pressupõe velocidade e rumo constantes. As altitudes são aproximadas e não medem diretamente a distância ao solo.

A previsão por horário considera voos de pelo menos três dias nos últimos 30. A frequência leva em conta dias com o voo e dias com leituras até 15 minutos do horário típico. A cobertura só é registrada a partir desta versão. Interprete os percentuais como frequência observada. Use o programa para observação recreativa.

## Painel e privacidade

**Mais → Abrir painel web** inicia o servidor local na porta 8080. **Ver no celular** pede confirmação e exibe endereço, usuário e senha temporária. Use apenas uma rede privada de confiança. O painel informa as coordenadas do centro. Por padrão, o acesso pelo Wi-Fi usa HTTP sem criptografia. **Encerrar painel e compartilhamento** interrompe ambos os acessos.

O centro inicial está em centro.local.json, separado do código. Uma alteração com Ctrl + clique fica em casa.json na pasta de dados e tem prioridade. Ao transferir o app para outro computador, leve também centro.local.json. Sem os dois arquivos, o centro padrão é regional. Evite compartilhar coordenadas, backups e a pasta de dados. As consultas de posições e meteorologia enviam o centro aos serviços externos. Mapas, rotas, fotos, ISS e voz neural dependem de seus respectivos provedores. A voz neural envia o texto para síntese.

### Bússola no Android

Toque em **Bússola** no painel, permita o sensor se solicitado e mantenha o celular quase horizontal, com a tela para cima. A direção em graus corresponde ao topo da tela. O indicador da bússola mostra para onde você aponta e a seta de destino aponta para o avião. Gire até ler **À frente**. A direção é aproximada e parte da casa configurada no radar. O painel dispensa GPS.

Para ver a direção no computador, toque em **Enviar ao PC** e mantenha a página visível. O feixe da bússola substitui a varredura e destaca as aeronaves visíveis em voo a até 7° de cada lado, no mapa ou no 3D. O PC recebe a direção e o modo de leitura, sem gravar um histórico da bússola. Para encerrar, toque em **Parar envio**. Se a conexão cair, o feixe some após 3 segundos sem atualização. A barra manual também pode ser usada para testar.

O painel acompanha o avião mais próximo em voo com posição recente. Para fixar outro, escolha o voo na lista ou toque no avião no mapa. Se ele sumir, escolha **Mais próximo** para voltar à seleção automática.

Se aparecer **Marcar norte**, o celular está enviando apenas os giros. Use uma rua ou outro ponto de referência no mapa para identificar o norte, que fica na parte de cima do mapa. Com o celular na horizontal, aponte o topo da tela para o norte real e toque em **Marcar norte**. A direção pode desviar com o tempo. Use **Remarcar norte** para corrigir. Repita ao reabrir a bússola ou reativar o sensor.

No Android, o [sensor de orientação](https://developer.mozilla.org/en-US/docs/Web/API/Window/deviceorientationabsolute_event) exige um contexto seguro.

- **Wi-Fi com HTTP**. Toque em **Manual** e ajuste a barra para o rumo indicado pela bússola do celular. A barra também funciona se o sensor estiver indisponível ou sem permissão.
- **Depuração sem fio com ADB**. Com um único aparelho pareado e conectado pelo [ADB sem fio](https://developer.android.com/tools/adb), abra **Mais → Conectar bússola por Wi-Fi**. O radar abre o servidor local e configura o encaminhamento da porta 8080. No Chrome do Android, abra [o painel local](http://localhost:8080). Repita o procedimento após reconectar o aparelho. Ao terminar, use `adb reverse --remove tcp:8080` e desative a depuração sem fio.
- **USB pelo Chrome**. No PC, abra **Mais → Bússola no Android (USB)**. Ative a depuração USB nas opções do desenvolvedor do Android, conecte o cabo e autorize somente um PC de confiança. No Chrome do computador abra `chrome://inspect/#devices`, marque **Discover USB devices** e abra **Port forwarding**. Configure `8080` à esquerda e `localhost:8080` à direita. Marque **Enable port forwarding** e clique em **Done**. No Chrome do celular abra [o painel local](http://localhost:8080). Ao terminar, desative o encaminhamento e a depuração USB. Consulte o [guia do Chrome](https://developer.chrome.com/docs/devtools/remote-debugging/local-server).
- **Wi-Fi com HTTPS**. Coloque a cadeia de certificados em `certificados/radar.crt` e a chave privada sem senha em `certificados/radar.key`, ambos em PEM, junto ao projeto. Proteja a chave. O Android deve confiar no certificado e ele deve cobrir o IP local do PC. Para usar um nome DNS coberto pelo certificado, defina a variável de ambiente `RADAR_HTTPS_HOST` com o nome que resolve para esse IP no PC e no celular. Reinicie o radar e use **Mais → Ver no celular**. Se houver aviso de certificado, corrija a configuração antes de usar.

## Dados e recuperação

O programa grava trajetórias e histórico e cria backups automáticos em segundo plano. Feche pela janela para que ele conclua as gravações pendentes. O diagnóstico mostra eventuais falhas de gravação.

A pasta data contém o histórico diário em JSON, passagens encerradas em JSONL, configurações, passagens abertas e o banco trajetos.sqlite. As novas posições são gravadas incrementalmente. O replay também tenta usar os pontos restantes dos JSON antigos. A retenção padrão do SQLite é ilimitada. O prazo opcional se aplica aos pontos do banco. Os JSON antigos e as cópias existentes podem conter trajetórias por mais tempo.

O radar cria cópias ZIP verificadas na abertura e a cada hora. Mantém as quatro mais recentes e a última de cada dia dentro do número de dias configurado. As cópias antigas com prefixo backup- são preservadas. As cópias ficam no mesmo computador. Para proteção contra perda do disco, guarde uma cópia em outro local.

Em **Diagnóstico e backups**, use **Criar**, **Verificar** ou **Restaurar**. Restaure apenas arquivos confiáveis. Após a confirmação, uma nova pasta restaurado-* recebe os dados. Feche e reabra o radar para entrar nela. O arquivo perfil.txt indica a pasta ativa. Para voltar ao conjunto original, com o radar fechado renomeie perfil.txt para perfil-anterior.txt. Os dados de ambos os conjuntos permanecem nas respectivas pastas.

## Desenvolvimento

- dados.py normaliza observações e interpola o replay. geometria.py calcula distâncias e rumos.
- coleta.py agenda as consultas. arquivo.py controla gravação, SQLite e backups.
- mini_radar.py coordena o Tk. extras.py e painel.py fornecem recursos e janelas adicionais. web.py contém o painel e as previsões.
- `py -3 -B -m unittest -v test_radar` testa lógica, persistência e HTTP local.
- `py -3 -B teste_interface.py` abre e fecha as janelas com dados de demonstração e testa os controles principais.
- `py -3 -B teste_bussola.py` testa a bússola de `bussola.js` com orientação simulada. Esse teste opcional requer Playwright e Chromium.
