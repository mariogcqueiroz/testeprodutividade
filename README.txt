CIRCUITO DE USO REAL - MEDIÇÃO DE ENERGIA (Ryzen/x86-64 e Snapdragon/ARM64)
=============================================================================

Executa um circuito automatizado de uso (navegação web, produtividade com
Word e Excel, reprodução de vídeo e compilação em C) e cruza os marcos de
cada fase com o log do HWiNFO para calcular potência, energia (J) e bateria
por fase.

Fases (nesta ordem, cada uma com a mesma duração):
  1. FASE_NAVEGACAO_WEB
  2. FASE_PRODUTIVIDADE
  3. FASE_REPRODUCAO_VIDEO
  4. FASE_COMPILACAO

Duas versões dos scripts, uma por arquitetura:

  Ryzen (x86-64)                 Snapdragon (ARM64)
  circuito_uso_real_v2.py        circuito_uso_real_v2_arm.py
  verificar_ambiente.py          verificar_ambiente_arm.py

Elas só diferem na pasta/processo do HWiNFO (HWiNFO64 x HWiNFO_ARM64).
Os demais arquivos (preparar_compilador.py, cruzar_circuito_hwinfo.py,
carga_compilacao/, requirements.txt) são comuns às duas.


1. INSTALAÇÃO (uma vez por máquina)
-----------------------------------

Python 3.14, nativo em cada máquina (marcar "Add python.exe to PATH"):
  Ryzen:      https://www.python.org/ftp/python/3.14.10/python-3.14.10-amd64.exe
  Snapdragon: https://www.python.org/ftp/python/3.14.10/python-3.14.10-arm64.exe

Use o instalador ARM64 no Snapdragon: um Python x64 emulado distorce a
medição (o próprio circuito passaria a consumir energia por emulação).
O verificar_ambiente avisa se isso acontecer.

No diretório com os arquivos (PowerShell ou Prompt de Comando):

  py -3 -m pip install -r requirements.txt
  py -3 -m verificar_ambiente              (Snapdragon: verificar_ambiente_arm)
  py -3 -m preparar_compilador --instalar

- verificar_ambiente só lê o estado da máquina (Python, módulos, Word, Excel,
  navegador, HWiNFO, clang, bateria). Não instala nada. Corrija toda linha
  FALHA antes de seguir; AVISO é algo que pode atrapalhar a medição.
- preparar_compilador --instalar baixa o clang (llvm-mingw, com SHA-256
  conferido) para a pasta do usuário, sem administrador e sem alterar o PATH.
  Pede confirmação; use --sim para pular a pergunta.


2. HWiNFO
---------

Configuração do atalho (uma vez só):
  Configurações de sensores > Geral > Registro de sensor
    - marcar "Ativar tecla de atalho de alternância"
    - Tecla de Atalho: Ctrl+Alt+F9
    - Output File Format: CSV
  Período de pesquisa > Global: 250 ms (as amostras do log saem de 250 em 250 ms)

  Referência visual: docs/hwinfo_atalho.jpeg

A cada abertura do HWiNFO:
  1. abrir em Sensors-only;
  2. confirmar o UAC (permissão de administrador) e clicar em Iniciar;
  3. deixar o atalho Ctrl+Alt+F9 ativo e o log PARADO.

O UAC e o Iniciar são manuais toda vez. O circuito liga o log sozinho antes da
primeira fase e desliga depois da última. O atalho é um alternador: se o
HWiNFO já estiver gravando, o circuito se recusa a iniciar.


3. EXECUÇÃO (uma "passada")
---------------------------

Condições das medições: brilho em 50%, modo de energia normal, carregador
desconectado, economia de bateria igual em todas as medições, mesmos Wi-Fi e
volume, apps em segundo plano fechados.

  Ryzen:
  py -3 -m circuito_uso_real_v2 --duracao-min 15 --espera-inicial-s 5

  Snapdragon:
  py -3 -m circuito_uso_real_v2_arm --duracao-min 15 --espera-inicial-s 5

Somente esta linha é repetida a cada passada; os passos 1 e 2 não se repetem.
Durante a execução, não toque no teclado nem no mouse (o circuito envia teclas
reais). A duração total é aproximadamente 4 x duracao-min mais 10 s entre fases.

Parada de emergência: criar o arquivo resultados_circuito\PARAR (o log do
HWiNFO é encerrado e o cruzamento roda com o que foi coletado).


4. PARÂMETROS OPCIONAIS DO CIRCUITO
-----------------------------------

  --hwinfo-dir "D:\HWiNFO64"   pasta onde o HWiNFO grava HWiNFO_LOG_*.CSV.
                               Padrão: C:\Program Files\HWiNFO64 (x86) ou
                               C:\Program Files\HWiNFO_ARM64 (ARM)
  --navegador edge|chrome      navegador usado. Padrão: edge
  --duracao-min N              minutos por fase. Padrão: 20
  --espera-inicial-s N         contagem regressiva antes de começar. Padrão: 15
  --intervalo-s N              pausa entre fases. Padrão: 10
  --fases LISTA                subconjunto e ordem, separados por vírgula.
                               Padrão: web,produtividade,video,compilacao
  --idioma-office pt|en        idioma do Excel (nomes das funções). Padrão: pt
  --video ARQUIVO              vídeo local no lugar do vídeo do YouTube
  --urls URL [URL ...]         URLs da fase web no lugar da lista interna
  --seed N                     semente do ritmo de digitação. Padrão: 42
                               (manter igual nas duas plataformas)
  --hwinfo-atalho TECLAS       atalho de log do HWiNFO. Padrão: ctrl+alt+f9
  --saida PASTA                pasta dos resultados. Padrão: resultados_circuito
  --sem-hwinfo                 não controla o log do HWiNFO
  --sem-cruzar                 não calcula as métricas ao terminar
  --permitir-suspensao         não impede a tela de apagar / o PC de suspender
  --compilador CAMINHO         clang específico para a fase de compilação
  --compilacao-jobs N          compilações em paralelo. Padrão: CPUs lógicas
  --compilacao-n N             tamanho do vetor da carga. Padrão: 2000000
  --permitir-emulado           aceita clang não nativo (inclui emulação na medição)
  --simulado                   não envia teclas nem abre apps; valida só o fluxo

Exemplos:
  py -3 -m circuito_uso_real_v2 --duracao-min 15 --navegador chrome
  py -3 -m circuito_uso_real_v2_arm --duracao-min 15 --hwinfo-dir "D:\HWiNFO_ARM64"
  py -3 -m circuito_uso_real_v2 --fases web,video --duracao-min 5 --simulado


5. SAÍDAS
---------

No terminal: marcos de cada fase e, ao final, a tabela resumo por fase
(potência média e pico, energia em J, Wh/mAh consumidos, compilações e J por
compilação).

Em resultados_circuito/ (um conjunto por execução, identificado por <run>):
  marcos_circuito_<run>.log    marcos Started/Finished de cada fase
  hwinfo_<run>.CSV             cópia do log do HWiNFO da execução inteira
  metricas_circuito_<run>.csv  métricas por fase e total (separador ";")


6. RECALCULAR AS MÉTRICAS
-------------------------

O cruzamento roda sozinho no fim. Para refazer a partir dos arquivos salvos:

  py -3 cruzar_circuito_hwinfo.py
  py -3 cruzar_circuito_hwinfo.py --run 20261028_153000

Opções: --marcos ARQUIVO, --hwinfo CSV, --run ID, --out CSV, --coluna "A+B"
(coluna de potência, se não quiser a detecção automática), --dt-max SEGUNDOS
(teto do intervalo entre amostras na integração, padrão 5), --detalhes.


7. macOS (Apple Silicon)
------------------------

O mesmo circuito (circuito_uso_real_v2.py) roda no macOS, com outra telemetria:
 Arquivos: telemetria_macos.py e cruzar_circuito_macpow.py.

Preparação (uma vez):
  brew tap k06a/tap && brew install macpow
  python3 -m pip install -r requirements.txt
  python3 verificar_ambiente.py
  xcode-select --install          (clang da Apple, se ainda não houver)
  Ajustes > Privacidade e Segurança > Acessibilidade: marcar o terminal usado

Execução (Mac fora da tomada para medir bateria):
  python3 circuito_uso_real_v2.py --duracao-min 15 --espera-inicial-s 5

Saídas em resultados_circuito/: marcos_circuito_<run>.log,
telemetria_<run>.json e metricas_circuito_<run>.csv.

Parâmetros específicos:
  --macpow-intervalo-ms N      intervalo de amostragem do macpow. Padrão: 250
  --macpow EXECUTAVEL          caminho do macpow. Padrão: macpow
  --sem-macpow                 não grava a telemetria do macpow
  --navegador safari           disponível só no macOS
