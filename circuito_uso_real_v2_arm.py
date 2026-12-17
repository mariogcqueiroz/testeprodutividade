#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
circuito_uso_real_v2.py — Circuito de uso real (Web -> Produtividade -> Vídeo -> Compilação).

Mesmo script para macOS (Apple Silicon), Windows ARM64 e Windows x86-64, em
Python 3 nativo. Gera eventos reais de teclado (pynput), sem captura de tela,
para minimizar o custo de observação durante a medição de energia.

Marcos "Started Run: FASE_*" / "Finished Run: FASE_*" vão para
resultados_circuito/marcos_circuito_<run>.log (um por execução), no formato dos parsers do TCC.

Novidade da v2 (Windows): um ÚNICO log do HWiNFO64 cobre as três fases. O script
liga o log pelo atalho global do HWiNFO (Configurações > Registro de sensor >
tecla de atalho de alternância, padrão Ctrl+Alt+F9) antes da 1ª fase e o desliga
depois da última, copiando o CSV para resultados_circuito/hwinfo_<run>.CSV.
Depois, cruzar_circuito_hwinfo.py junta o CSV com os marcos e calcula J por fase.
Pré-requisitos: HWiNFO64 já aberto (Sensors-only) e o atalho habilitado. No macOS
a telemetria é o macpow (+ ioreg), iniciado e encerrado pelo próprio circuito (veja
telemetria_macos.py e cruzar_circuito_macpow.py); use --sem-macpow para desligar.

Fase de compilação (clang nativo, carga em carga_compilacao/): veja preparar_compilador.py.

Parada de emergência (o terminal não tem foco durante o circuito):
crie o arquivo  resultados_circuito/PARAR  (o log do HWiNFO também é encerrado)
"""

import argparse
import json
import os
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if sys.version_info < (3, 8):
    sys.exit("Python %d.%d é antigo demais: use 3.8 ou mais novo (veja verificar_ambiente.py)" % sys.version_info[:2])

IS_MAC = platform.system() == "Darwin"
IS_WIN = platform.system() == "Windows"

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "resultados_circuito"
CARGA_DIR = BASE_DIR / "carga_compilacao"

HWINFO_DIR = Path(r"C:\Program Files\HWiNFO_ARM64")
HWINFO_PROC = "HWiNFO_ARM64.EXE"
HWINFO_ATALHO = "ctrl+alt+f9"

NAVEGADORES = {
    "chrome": {"mac": "Google Chrome", "win": "chrome", "titulo": "Chrome"},
    "edge": {"mac": "Microsoft Edge", "win": "msedge", "titulo": "Edge"},
    "safari": {"mac": "Safari", "win": None, "titulo": "Safari"},
}

URLS_WEB = [
    "https://en.wikipedia.org/wiki/Apple_Silicon",
    "https://news.ycombinator.com",
    "https://en.wikipedia.org/wiki/ARM_architecture_family",
]

PARAGRAFOS_WORD = [
    "Avaliação de eficiência energética e desempenho em sistemas computacionais heterogêneos.",
    "Testando o processamento em segundo plano, a retenção em memória e as transições de frequência.",
    "A comparação entre arquiteturas ARM e x86 exige um mesmo percurso de uso, repetido em cada plataforma.",
    "O consumo de energia em joules é obtido pela integração da potência medida ao longo de cada fase.",
    "A autonomia da bateria depende do perfil de uso, do brilho da tela e da eficiência do sistema.",
]

# 1º resultado do YouTube para "cinematic 4k nature" (pesquisado em 2026-10-24, 236 min)
URL_VIDEO = "https://www.youtube.com/watch?v=a-8XiE7W7u4"

# nome do processo (psutil) para confirmar que o app fechou
PROC_WORD = ("Microsoft Word",) if IS_MAC else ("WINWORD.EXE",)
PROC_EXCEL = ("Microsoft Excel",) if IS_MAC else ("EXCEL.EXE",)

FUNCOES_EXCEL = {
    "pt": ("SOMA", "MÉDIA", "MÁXIMO"),
    "en": ("SUM", "AVERAGE", "MAX"),
}


class Interrompido(Exception):
    pass


class Circuito:
    def __init__(self, args):
        self.args = args
        self.simulado = args.simulado
        self.rng = random.Random(args.seed)
        self.run_id = time.strftime("%Y%m%d_%H%M%S")
        self.log_dir = Path(args.saida)
        self.log_path = self.log_dir / ("marcos_circuito_%s.log" % self.run_id)
        self.arq_parar = self.log_dir / "PARAR"
        self.nav = NAVEGADORES[args.navegador]
        self.funcoes = FUNCOES_EXCEL[args.idioma_office]
        self.workdir = Path(tempfile.mkdtemp(prefix="circuito_"))
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.usa_hwinfo = IS_WIN and not args.sem_hwinfo
        self.hwinfo_dir = Path(args.hwinfo_dir)
        self.hwinfo_log = None   # CSV do HWiNFO em gravação
        self.usa_macpow = IS_MAC and not args.sem_macpow
        self.macpow = None       # gravador do macpow (macOS)
        self.acordado = False    # pedido de "não suspender" ativo (Windows)
        self.cafeina = None      # processo caffeinate (macOS)

        if self.simulado:
            class Key:  # substituto sem pynput: cada tecla vira seu nome
                def __getattr__(self, nome):
                    return nome
            Key = Key()
        else:
            from pynput.keyboard import Controller, Key
            self.kb = Controller()
        self.Key = Key
        self.mod = Key.cmd if IS_MAC else Key.ctrl           # atalhos de app
        self.mod_palavra = Key.alt if IS_MAC else Key.ctrl   # navegação por palavra
        self.teclas_hwinfo = self.parse_atalho(args.hwinfo_atalho) if self.usa_hwinfo else ()

    # ---------- log ----------
    def marco(self, msg):
        linha = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
        print(linha, flush=True)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(linha + "\n")

    def info_bateria(self, rotulo):
        try:
            import psutil
            b = psutil.sensors_battery()
            if b:
                self.marco("INFO bateria_%s=%.0f%% na_tomada=%s" % (rotulo, b.percent, b.power_plugged))
        except Exception:
            pass

    # ---------- HWiNFO64: um log para o circuito inteiro ----------
    def parse_atalho(self, texto):
        """'ctrl+alt+f9' -> teclas do pynput (modificadores, F1-F12 ou um caractere)."""
        teclas = []
        for parte in texto.lower().replace(" ", "").split("+"):
            if parte in ("ctrl", "alt", "shift") or parte in ("f%d" % i for i in range(1, 13)):
                teclas.append(getattr(self.Key, parte))
            elif len(parte) == 1:
                teclas.append(parte)
            else:
                sys.exit("Atalho do HWiNFO inválido: %r" % texto)
        return tuple(teclas)

    def enviar_atalho_hwinfo(self):
        """Envia o atalho sem passar por pausa(), para funcionar também ao parar com PARAR."""
        for t in self.teclas_hwinfo:
            self.kb.press(t)
        for t in reversed(self.teclas_hwinfo):
            self.kb.release(t)

    def logs_hwinfo(self):
        return {p: p.stat().st_size for p in self.hwinfo_dir.glob("HWiNFO_LOG_*.CSV")}

    def hwinfo_rodando(self):
        return bool(self.processos((HWINFO_PROC,)))

    def hwinfo_gravando(self):
        """Arquivos HWiNFO_LOG_* escritos nos últimos 3 s (log já ligado)."""
        agora = time.time()
        return [p.name for p in self.hwinfo_dir.glob("HWiNFO_LOG_*.CSV")
                if agora - p.stat().st_mtime < 3]

    def esperar_novo_log(self, antes, limite_s):
        fim = time.monotonic() + limite_s
        while time.monotonic() < fim:
            novos = [p for p in self.logs_hwinfo() if p not in antes]
            if novos:
                return max(novos, key=lambda p: p.stat().st_mtime)
            time.sleep(0.5)
        return None

    @staticmethod
    def esperar_estavel(arq, estavel_s=3, limite_s=20):
        """True quando o arquivo para de crescer por estavel_s segundos."""
        ult = arq.stat().st_size
        desde = time.monotonic()
        fim = desde + limite_s
        while time.monotonic() < fim:
            time.sleep(0.5)
            t = arq.stat().st_size
            if t != ult:
                ult, desde = t, time.monotonic()
            elif time.monotonic() - desde >= estavel_s:
                return True
        return False

    def hwinfo_iniciar_log(self):
        if not self.usa_hwinfo:
            return
        if self.simulado:
            self.marco("INFO hwinfo (simulado): log não iniciado")
            return
        if not self.hwinfo_rodando():
            raise RuntimeError("HWiNFO64 não está aberto: abra em Sensors-only (UAC e Iniciar manuais)")
        gravando = self.hwinfo_gravando()
        if gravando:   # o atalho é um alternador: enviá-lo agora PARARIA o log
            raise RuntimeError("HWiNFO já está gravando %s: pare o log antes de iniciar" % gravando)
        antes = set(self.logs_hwinfo())
        novo = None
        for tentativa in (1, 2):
            self.enviar_atalho_hwinfo()
            novo = self.esperar_novo_log(antes, 10)
            if novo:
                break
            self.marco("INFO hwinfo: nenhum log novo após o atalho (tentativa %d)" % tentativa)
        if not novo:
            raise RuntimeError("log do HWiNFO não iniciou: confira o atalho %s e a pasta dos logs (%s; se o HWiNFO "
                               "grava em outra, use --hwinfo-dir). Estado do alternador incerto: confira se há "
                               "um log em andamento." % (self.args.hwinfo_atalho, self.hwinfo_dir))
        tam = novo.stat().st_size
        time.sleep(3)
        if novo.stat().st_size <= tam:
            raise RuntimeError("log do HWiNFO criado, mas não está crescendo: %s" % novo.name)
        self.hwinfo_log = novo
        self.marco("INFO hwinfo_log_iniciado=%s atalho=%s" % (novo.name, self.args.hwinfo_atalho))

    def hwinfo_parar_log(self):
        """Desliga o log, espera o CSV fechar e copia para a pasta de resultados."""
        if self.hwinfo_log is None:
            return
        arq, self.hwinfo_log = self.hwinfo_log, None
        for tentativa in (1, 2):
            self.enviar_atalho_hwinfo()
            if self.esperar_estavel(arq):
                break
            self.marco("INFO hwinfo: log ainda crescendo após o atalho (tentativa %d)" % tentativa)
        else:
            self.marco("ERRO hwinfo: log não parou; pare manualmente (%s)" % arq)
            return
        destino = self.log_dir / ("hwinfo_%s.CSV" % self.run_id)
        shutil.copy2(arq, destino)
        self.marco("INFO hwinfo_csv=%s origem=%s" % (destino.name, arq))

    # ---------- telemetria no macOS (macpow + ioreg) ----------
    def macpow_iniciar(self):
        if not self.usa_macpow:
            return
        if self.simulado:
            self.marco("INFO macpow (simulado): telemetria não iniciada")
            return
        import telemetria_macos as tm
        destino = self.log_dir / ("telemetria_%s.json" % self.run_id)
        g = tm.GravadorMacpow(destino, self.args.macpow_intervalo_ms, self.args.macpow)
        g.iniciar()
        self.macpow = g
        self.marco("INFO macpow_iniciado=%s intervalo_ms=%d" % (destino.name, self.args.macpow_intervalo_ms))
        time.sleep(2)   # a 1ª fase só começa com a telemetria já estável

    def macpow_parar(self):
        if self.macpow is None:
            return
        g, self.macpow = self.macpow, None
        n = g.parar()
        self.marco("INFO macpow_json=%s amostras=%d" % (g.saida.name, n))

    def snapshot_bateria(self):
        """Registra a bateria (ioreg) nas fronteiras das fases; o cruzamento usa para mAh e tensão."""
        if not self.usa_macpow or self.simulado:
            return
        try:
            import telemetria_macos as tm
            b = tm.snapshot_bateria()
        except Exception as e:
            self.marco("INFO ioreg indisponível: %r" % e)
            return
        self.marco("INFO ioreg mah=%s fcc_mah=%s pct=%s tensao_mv=%s externo=%d"
                   % (b["mah"], b["fcc_mah"], b["pct"], b["tensao_mv"], int(b["externo"])))

    # ---------- manter tela e sistema ativos ----------
    def manter_acordado(self):
        """Pede ao sistema que não apague a tela nem suspenda enquanto o circuito roda.

        Necessário porque a fase de compilação não gera teclado/mouse: sem isso a tela apaga (3 a 5 min) e o
        PC suspende (10 a 15 min), o que distorce a energia e interrompe a coleta. É um pedido do processo
        (o mesmo que players de vídeo fazem): some quando o circuito termina e NÃO altera nenhuma
        configuração de energia do sistema."""
        if self.args.permitir_suspensao:
            self.marco("INFO manter_acordado=desligado (--permitir-suspensao)")
            return
        if self.simulado:
            return
        ok = False
        if IS_WIN:
            import ctypes
            f = ctypes.windll.kernel32.SetThreadExecutionState
            f.argtypes, f.restype = [ctypes.c_uint32], ctypes.c_uint32
            ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2
            ok = self.acordado = f(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED) != 0
        elif IS_MAC:
            # -d: não apagar a tela; -i: não suspender por inatividade; -w: vale enquanto este processo viver
            self.cafeina = subprocess.Popen(["caffeinate", "-d", "-i", "-w", str(os.getpid())],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.3)
            ok = self.cafeina.poll() is None
        self.marco("INFO manter_acordado=%s" % ("ativo" if ok else "FALHOU: confira as configurações de energia"))

    def liberar_acordado(self):
        if self.acordado:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)   # só ES_CONTINUOUS: limpa o pedido
            self.acordado = False
        if self.cafeina is not None:
            self.cafeina.terminate()
            self.cafeina = None

    # ---------- cruzamento automático no fim ----------
    def cruzar_resultados(self):
        """Roda o cruzador da plataforma logo depois do circuito e mostra a tabela (CSV em resultados_circuito/)."""
        if self.args.sem_cruzar or self.simulado:
            return
        if not (self.usa_hwinfo or self.usa_macpow):
            self.marco("INFO cruzamento não executado: sem telemetria (--sem-hwinfo / --sem-macpow)")
            return
        script = BASE_DIR / ("cruzar_circuito_macpow.py" if self.usa_macpow else "cruzar_circuito_hwinfo.py")
        self.marco("INFO cruzando marcos e telemetria (%s)" % script.name)
        try:
            env = dict(os.environ, PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, str(script), "--marcos", str(self.log_path),
                                "--run", self.run_id], env=env)
            if r.returncode:
                self.marco("ERRO cruzamento (código %d): rode manualmente %s --marcos %s"
                           % (r.returncode, script.name, self.log_path))
        except Exception as e:     # nunca mascara o resultado do circuito
            self.marco("ERRO cruzamento: %r" % e)

    # ---------- tempo ----------
    def pausa(self, base, jitter=0.25):
        t = 0.01 if self.simulado else max(0.05, base * (1 + self.rng.uniform(-jitter, jitter)))
        fim = time.monotonic() + t
        while True:
            if self.arq_parar.exists():
                raise Interrompido("arquivo PARAR encontrado")
            r = fim - time.monotonic()
            if r <= 0:
                return
            time.sleep(min(r, 2))

    @staticmethod
    def esgotado(inicio, dur):
        return (time.monotonic() - inicio) >= dur

    # ---------- entrada ----------
    def atalho(self, *teclas):
        if self.simulado:
            return
        for t in teclas:
            self.kb.press(t)
        for t in reversed(teclas):
            self.kb.release(t)
        self.pausa(0.15)

    def tecla(self, tecla, vezes=1, intervalo=0.15):
        for _ in range(vezes):
            if not self.simulado:
                self.kb.press(tecla)
                self.kb.release(tecla)
            self.pausa(intervalo)

    def digitar(self, texto, cps=6.0):
        """Digita caractere a caractere com ritmo humano (cps = caracteres/s médios)."""
        if self.simulado:
            return
        for c in texto:
            if c == "\n":
                self.kb.press(self.Key.enter)
                self.kb.release(self.Key.enter)
            else:
                self.kb.type(c)
            atraso = self.rng.uniform(0.4, 1.6) / cps
            if c in " ,." and self.rng.random() < 0.15:
                atraso += self.rng.uniform(0.3, 0.9)  # pausa de "pensar"
            self.pausa(atraso, 0)

    # ---------- aplicativos ----------
    def executar(self, cmd):
        if self.simulado:
            return
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def focar(self, nome_mac, titulo_win):
        if self.simulado:
            return
        if IS_MAC:
            self.executar(["osascript", "-e", 'tell application "%s" to activate' % nome_mac])
        elif IS_WIN:
            self.executar(["powershell", "-NoProfile", "-c",
                           "(New-Object -ComObject WScript.Shell).AppActivate('%s')" % titulo_win])
        self.pausa(1, 0)

    def abrir_url(self, url):
        self.marco("INFO abrindo " + url)
        if self.simulado:
            return
        if IS_MAC:
            self.executar(["open", "-a", self.nav["mac"], url])
        else:
            self.executar(["cmd", "/c", "start", "", self.nav["win"], "--new-window", url])

    def focar_navegador(self):
        self.focar(self.nav["mac"], self.nav["titulo"])

    def fechar_janela_navegador(self):
        self.atalho(self.mod, self.Key.shift, "w")
        self.pausa(2, 0)

    def abrir_arquivo(self, caminho, app_mac):
        if self.simulado:
            return
        if IS_MAC:
            self.executar(["open", "-a", app_mac, str(caminho)])
        else:
            os.startfile(str(caminho))  # abre no app padrão (Word/Excel)

    def fechar_app(self):
        if self.simulado:
            return
        if IS_MAC:
            self.atalho(self.Key.cmd, "q")
        else:
            self.atalho(self.Key.alt, self.Key.f4)
        self.pausa(3, 0)

    # ---------- FASE 1: WEB ----------
    def fase_web(self, dur):
        urls = self.args.urls or URLS_WEB
        self.marco("Started Run: FASE_NAVEGACAO_WEB")
        ini = time.monotonic()
        self.abrir_url(urls[0])
        self.pausa(8, 0.1)
        i = 0
        while not self.esgotado(ini, dur):
            self.focar_navegador()
            for _ in range(self.rng.randint(5, 8)):
                if self.esgotado(ini, dur):
                    break
                r = self.rng.random()
                if r < 0.70:
                    self.tecla(self.Key.page_down, intervalo=0)
                elif r < 0.85:
                    self.tecla(self.Key.space, intervalo=0)
                else:
                    self.tecla(self.Key.page_up, intervalo=0)
                self.pausa(3.5, 0.6)   # tempo de "leitura"
            if self.esgotado(ini, dur):
                break
            i += 1
            url = urls[i % len(urls)]
            self.marco("INFO navegando para " + url)
            self.focar_navegador()
            self.atalho(self.mod, "l")
            self.pausa(0.8)
            self.digitar(url, cps=14)
            self.tecla(self.Key.enter)
            self.pausa(8, 0.2)
        if not self.simulado:
            self.fechar_janela_navegador()
        self.marco("Finished Run: FASE_NAVEGACAO_WEB")

    # ---------- FASE 2: PRODUTIVIDADE ----------
    def preparar_arquivos_office(self):
        if self.simulado:
            return None, None
        from docx import Document
        from openpyxl import Workbook
        docx = self.workdir / "documento_teste.docx"
        xlsx = self.workdir / "planilha_teste.xlsx"
        Document().save(docx)
        Workbook().save(xlsx)
        return docx, xlsx

    def inicio_doc_word(self):
        self.atalho(*((self.Key.cmd, self.Key.up) if IS_MAC else (self.Key.ctrl, self.Key.home)))

    def fim_doc_word(self):
        self.atalho(*((self.Key.cmd, self.Key.down) if IS_MAC else (self.Key.ctrl, self.Key.end)))

    def trabalho_word(self, dur):
        ini = time.monotonic()
        n = 0
        while not self.esgotado(ini, dur):
            par = PARAGRAFOS_WORD[n % len(PARAGRAFOS_WORD)]
            primeira, _, resto = par.partition(" ")
            self.atalho(self.mod, "b")                    # primeira palavra em negrito
            self.digitar(primeira + " ")
            self.atalho(self.mod, "b")
            self.digitar(resto + "\n")
            self.pausa(1.5)
            n += 1
            if n % 4 == 0 and not self.esgotado(ini, dur):   # "revisão"
                self.inicio_doc_word()
                self.pausa(2)
                self.atalho(self.Key.shift, self.Key.down)
                self.pausa(2)
                self.atalho(self.Key.shift, self.Key.down)
                self.pausa(2)
                self.fim_doc_word()
                self.pausa(1)

    def trabalho_excel(self, dur):
        f_soma, f_media, f_max = self.funcoes
        ini = time.monotonic()
        while not self.esgotado(ini, dur):
            self.atalho(self.Key.ctrl, self.Key.home)
            for _ in range(10):                            # 10 linhas x 3 colunas
                for col in range(3):
                    self.digitar(str(self.rng.randint(1, 999)), cps=8)
                    if col < 2:
                        self.tecla(self.Key.tab)
                self.tecla(self.Key.enter)                 # volta à coluna A, linha abaixo
                self.pausa(0.5)
            self.digitar("=%s(A1:A10)" % f_soma, cps=7)
            self.tecla(self.Key.tab)
            self.digitar("=%s(B1:B10)" % f_media, cps=7)
            self.tecla(self.Key.tab)
            self.digitar("=%s(C1:C10)" % f_max, cps=7)
            self.tecla(self.Key.enter)
            self.pausa(2)
            self.atalho(self.Key.ctrl, self.Key.home)      # "conferir" resultados
            self.tecla(self.Key.down, vezes=10, intervalo=0.4)
            self.tecla(self.Key.right, vezes=2, intervalo=0.4)
            self.pausa(3)

    @staticmethod
    def processos(nomes):
        import psutil
        alvo = {n.lower() for n in nomes}
        return [p for p in psutil.process_iter(["name"])
                if (p.info["name"] or "").lower() in alvo]

    def fechar_documento(self, nomes_proc):
        """Salva, fecha e garante que o app saiu, mesmo se sobrar o diálogo de salvar."""
        if self.simulado:
            return
        self.atalho(self.mod, "s")
        self.pausa(2)
        self.fechar_app()
        self.pausa(3)
        if not self.processos(nomes_proc):
            return
        self.marco("INFO %s ainda aberto (diálogo de salvar?): respondendo 'Não salvar'" % nomes_proc[0])
        if IS_MAC:
            self.atalho(self.Key.cmd, "d")
        else:
            self.digitar("n", cps=1)   # "Não Salvar" / "Don't Save" (N nos dois idiomas)
        self.pausa(3)
        restantes = self.processos(nomes_proc)
        if restantes:
            self.marco("INFO %s não fechou: encerrando o processo" % nomes_proc[0])
            for p in restantes:
                try:
                    p.kill()
                except Exception:
                    pass
            self.pausa(2)

    def fase_produtividade(self, dur):
        self.marco("Started Run: FASE_PRODUTIVIDADE")
        docx, xlsx = self.preparar_arquivos_office()
        ini = time.monotonic()

        self.abrir_arquivo(docx, "Microsoft Word")
        self.pausa(10, 0.1)
        self.focar("Microsoft Word", "Word")
        self.trabalho_word(dur / 2)
        self.fechar_documento(PROC_WORD)

        self.abrir_arquivo(xlsx, "Microsoft Excel")
        self.pausa(10, 0.1)
        self.focar("Microsoft Excel", "Excel")
        self.trabalho_excel(max(1, dur - (time.monotonic() - ini)))
        self.fechar_documento(PROC_EXCEL)
        self.marco("Finished Run: FASE_PRODUTIVIDADE")

    # ---------- FASE 3: VÍDEO ----------
    def pagina_video(self):
        if self.simulado or not self.args.video:
            return URL_VIDEO
        video = Path(self.args.video).expanduser().resolve()
        if not video.is_file():
            sys.exit("Arquivo de vídeo não encontrado: %s" % video)
        html = (
            '<!doctype html><meta charset="utf-8"><title>Video</title>'
            "<style>html,body{margin:0;background:#000;height:100%}"
            "video{width:100%;height:100%;object-fit:contain}</style>"
            '<video id="v" src="' + video.as_uri() + '" loop></video>'
            "<script>const v=document.getElementById('v');v.play().catch(()=>{});"
            "addEventListener('keydown',e=>{if(e.key==='p')v.play();"
            "if(e.key==='f')document.documentElement.requestFullscreen();});</script>"
        )
        pagina = self.workdir / "player.html"
        pagina.write_text(html, encoding="utf-8")
        return pagina.as_uri()

    def fase_video(self, dur):
        url = self.pagina_video()
        self.marco("Started Run: FASE_REPRODUCAO_VIDEO")
        ini = time.monotonic()
        self.abrir_url(url)
        self.pausa(8, 0.1)
        self.focar_navegador()
        if not self.simulado:
            if self.args.video:
                self.digitar("p", cps=1)    # player local: gesto do usuário libera a reprodução
                self.pausa(1)
            self.digitar("f", cps=1)        # tela cheia (atalho do YouTube e do player local)
        while not self.esgotado(ini, dur):
            self.pausa(15, 0)
        if not self.simulado:
            self.tecla(self.Key.esc)
            self.pausa(2)
            self.fechar_janela_navegador()
        self.marco("Finished Run: FASE_REPRODUCAO_VIDEO")

    # ---------- FASE 4: COMPILAÇÃO ----------
    def preparar_compilacao(self):
        """Acha o clang, confere que é nativo e devolve (caminho, checksum esperado ou None)."""
        if self.simulado:
            self.marco("INFO compilacao (simulada): nada será compilado")
            return None, None
        try:
            import preparar_compilador as pc
        except ImportError:
            sys.exit("preparar_compilador.py precisa estar na mesma pasta do circuito")
        cc = pc.achar_clang(self.args.compilador)
        if not cc:
            sys.exit("clang não encontrado. Rode: py -3 preparar_compilador.py --instalar (Windows) "
                     "ou xcode-select --install (macOS)")
        info = pc.avaliar(cc)
        self.marco("INFO compilador=%s alvo=%s binario=%s host=%s nativo=%s caminho=%s"
                   % (info["versao"], info["alvo"], info["binario_arq"], info["host"], info["nativo"],
                      info["caminho"]))
        if not info["nativo"] and not self.args.permitir_emulado:
            sys.exit("compilador não é nativo nesta máquina (host=%s, alvo=%s, binário=%s): a fase mediria "
                     "emulação. Use --permitir-emulado para ignorar." % (info["host"], info["alvo"],
                                                                         info["binario_arq"]))
        esperado = None
        arq = CARGA_DIR / "esperado.json"
        if arq.is_file():
            esperado = json.loads(arq.read_text(encoding="utf-8")).get(str(self.args.compilacao_n))
        self.marco("INFO carga n=%d jobs=%d checksum_esperado=%s"
                   % (self.args.compilacao_n, self.jobs_compilacao(), esperado or "(sem referência)"))
        return Path(info["caminho"]), esperado

    def jobs_compilacao(self):
        return self.args.compilacao_jobs or os.cpu_count() or 1

    def compilar_e_rodar(self, cc, esperado):
        """Uma iteração: copia os fontes, compila tudo (-O2) em paralelo, liga e roda. Devolve tempos."""
        pasta = Path(tempfile.mkdtemp(prefix="build_", dir=str(self.workdir)))
        try:
            fontes = sorted(CARGA_DIR.glob("*.c"))
            for f in fontes + [CARGA_DIR / "carga.h"]:
                shutil.copy2(f, pasta / f.name)
            exe = pasta / ("carga.exe" if IS_WIN else "carga")

            def compilar(fonte):
                obj = pasta / (fonte.stem + ".o")
                r = subprocess.run([str(cc), "-O2", "-std=c11", "-c", fonte.name, "-o", obj.name],
                                   cwd=pasta, capture_output=True, text=True)
                if r.returncode:
                    raise RuntimeError("falha ao compilar %s: %s" % (fonte.name, r.stderr.strip()[-500:]))
                return obj

            t0 = time.perf_counter()
            with ThreadPoolExecutor(max_workers=self.jobs_compilacao()) as ex:
                objs = list(ex.map(compilar, fontes))
            r = subprocess.run([str(cc), *[o.name for o in objs], "-o", exe.name],
                               cwd=pasta, capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError("falha ao ligar: %s" % r.stderr.strip()[-500:])
            t_compila = time.perf_counter() - t0

            t0 = time.perf_counter()
            r = subprocess.run([str(exe), str(self.args.compilacao_n)], cwd=pasta,
                               capture_output=True, text=True, timeout=1800)
            t_roda = time.perf_counter() - t0
            m = re.search(r"CHECKSUM=([0-9a-f]{16})", r.stdout)
            if r.returncode or not m:
                raise RuntimeError("execução da carga falhou (código %s): %s"
                                   % (r.returncode, (r.stdout + r.stderr).strip()[-300:]))
            if esperado and m.group(1) != esperado:
                raise RuntimeError("checksum %s diferente do esperado %s" % (m.group(1), esperado))
            return t_compila, t_roda, m.group(1)
        finally:
            shutil.rmtree(pasta, ignore_errors=True)

    def fase_compilacao(self, dur):
        cc, esperado = self.compilacao_pronta
        self.marco("Started Run: FASE_COMPILACAO")
        ini = time.monotonic()
        duracoes, n = [], 0
        while not self.esgotado(ini, dur):
            if cc is None:
                self.pausa(15, 0)
                continue
            restante = dur - (time.monotonic() - ini)
            if duracoes and restante < statistics.median(duracoes):
                self.pausa(5, 0)    # não cabe outra iteração: fica ocioso até o fim da janela
                continue
            t0 = time.monotonic()
            t_compila, t_roda, soma = self.compilar_e_rodar(cc, esperado)
            duracoes.append(time.monotonic() - t0)
            n += 1
            self.marco("INFO build_n=%d compila_s=%.2f roda_s=%.2f checksum=%s" % (n, t_compila, t_roda, soma))
        self.marco("Finished Run: FASE_COMPILACAO")

    # ---------- orquestração ----------
    def executar_circuito(self):
        dur = self.args.duracao_min * 60
        fases = {"web": self.fase_web, "produtividade": self.fase_produtividade,
                 "video": self.fase_video, "compilacao": self.fase_compilacao}
        self.marco("=== INICIANDO CIRCUITO DE USO REAL (run %s) ===" % self.run_id)
        self.marco("INFO so=%s arch=%s python=%s navegador=%s seed=%s duracao_fase_min=%s"
                   % (platform.platform(), platform.machine(), platform.python_version(),
                      self.args.navegador, self.args.seed, self.args.duracao_min))
        self.marco("INFO utc_offset_s=%d" % time.localtime().tm_gmtoff)   # telemetria em UTC -> hora local
        self.info_bateria("inicio")
        # confere o compilador antes de gastar 1 h nas outras fases e antes de ligar o log do HWiNFO
        self.compilacao_pronta = self.preparar_compilacao() if "compilacao" in self.args.fases else None
        try:
            self.manter_acordado()
            self.hwinfo_iniciar_log()
            self.macpow_iniciar()
            self.snapshot_bateria()
            for k, nome in enumerate(self.args.fases):
                if k:
                    self.pausa(self.args.intervalo_s, 0)
                fases[nome](dur)
                self.snapshot_bateria()
            self.info_bateria("fim")
            self.marco("=== CIRCUITO DE USO REAL FINALIZADO COM SUCESSO ===")
        except Interrompido as e:
            self.marco("INTERROMPIDO: %s" % e)
            self.arq_parar.unlink(missing_ok=True)
        except Exception as e:
            self.marco("ERRO DURANTE A EXECUÇÃO: %r" % e)
            raise
        finally:
            self.hwinfo_parar_log()
            self.macpow_parar()
            self.liberar_acordado()
            self.cruzar_resultados()


def main():
    for fluxo in (sys.stdout, sys.stderr):      # console legado do Windows (cp1252/cp850) não pode quebrar o log
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    p = argparse.ArgumentParser(description="Circuito de uso real (Web, Produtividade, Vídeo).")
    p.add_argument("--fases", default="web,produtividade,video,compilacao",
                   help="lista separada por vírgula (padrão: web,produtividade,video,compilacao)")
    p.add_argument("--duracao-min", type=float, default=20, help="minutos por fase (padrão 20)")
    p.add_argument("--intervalo-s", type=float, default=10, help="pausa entre fases (s)")
    p.add_argument("--espera-inicial-s", type=float, default=15,
                   help="contagem regressiva antes de começar (s)")
    p.add_argument("--navegador", choices=list(NAVEGADORES), default="edge")
    p.add_argument("--video", help="arquivo de vídeo local; sem ele, usa o vídeo do YouTube (URL_VIDEO)")
    p.add_argument("--urls", nargs="+", help="URLs da fase web (padrão: lista interna)")
    p.add_argument("--idioma-office", choices=list(FUNCOES_EXCEL), default="pt",
                   help="idioma do Excel, define os nomes das funções (padrão pt)")
    p.add_argument("--seed", type=int, default=42, help="semente do ritmo humano (igual em todas as plataformas)")
    p.add_argument("--sem-hwinfo", action="store_true",
                   help="não controla o log do HWiNFO (padrão no macOS; no Windows ele é ligado)")
    p.add_argument("--hwinfo-atalho", default=HWINFO_ATALHO,
                   help="atalho global de log do HWiNFO (padrão %s)" % HWINFO_ATALHO)
    p.add_argument("--hwinfo-dir", default=str(HWINFO_DIR),
                   help="pasta onde o HWiNFO grava HWiNFO_LOG_*.CSV (padrão %s)" % HWINFO_DIR)
    p.add_argument("--saida", default=str(LOG_DIR),
                   help="pasta dos marcos e do CSV copiado (padrão %s)" % LOG_DIR)
    p.add_argument("--sem-cruzar", action="store_true",
                   help="não roda o cruzamento (tabela de métricas) ao terminar")
    p.add_argument("--permitir-suspensao", action="store_true",
                   help="não impede a tela de apagar nem o sistema de suspender (padrão: impede)")
    p.add_argument("--sem-macpow", action="store_true",
                   help="não grava a telemetria do macpow (padrão no macOS: grava)")
    p.add_argument("--macpow", default="macpow", help="executável do macpow (padrão: macpow)")
    p.add_argument("--macpow-intervalo-ms", type=int, default=250,
                   help="intervalo de amostragem do macpow (padrão 250 ms)")
    p.add_argument("--compilador", help="clang da fase compilacao (caminho ou nome); padrão: auto")
    p.add_argument("--compilacao-jobs", type=int, default=0,
                   help="compilações em paralelo (padrão: nº de CPUs lógicas)")
    p.add_argument("--compilacao-n", type=int, default=2000000,
                   help="tamanho do vetor da carga (padrão 2000000; checksum de referência em esperado.json)")
    p.add_argument("--permitir-emulado", action="store_true",
                   help="aceita compilador não nativo (a medição passa a incluir emulação)")
    p.add_argument("--simulado", action="store_true",
                   help="não envia teclas nem abre apps; só valida o fluxo e o log")
    args = p.parse_args()

    args.fases = [f.strip() for f in args.fases.split(",") if f.strip()]
    invalidas = set(args.fases) - {"web", "produtividade", "video", "compilacao"}
    if invalidas:
        p.error("fases inválidas: %s" % ", ".join(sorted(invalidas)))
    if args.navegador == "safari" and not IS_MAC:
        p.error("Safari só existe no macOS")
    if not (IS_MAC or IS_WIN) and not args.simulado:
        p.error("Sistema não suportado: use macOS ou Windows")

    c = Circuito(args)
    if not args.simulado:
        if c.usa_macpow:
            print("Telemetria: macpow (%s) será iniciado pelo circuito; Mac fora da tomada para medir bateria."
                  % args.macpow)
        if c.usa_hwinfo:
            print("HWiNFO64 deve estar aberto (Sensors-only) com o atalho %s habilitado."
                  % args.hwinfo_atalho)
        print("Mãos fora do teclado/mouse. Iniciando em %ds... (parar: criar %s)"
              % (args.espera_inicial_s, c.arq_parar))
        time.sleep(args.espera_inicial_s)
    c.executar_circuito()


if __name__ == "__main__":
    main()
