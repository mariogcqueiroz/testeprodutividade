#!/usr/bin/env python3
"""Checklist de ambiente antes de rodar o circuito de uso real (Windows e macOS).

  py -3 verificar_ambiente.py            Windows
  python3 verificar_ambiente.py          macOS

Só LÊ o estado da máquina: não instala nada e não altera configurações. Para cada item imprime
OK, AVISO (pode atrapalhar a medição) ou FALHA (o circuito não roda). Código de saída 1 se houver FALHA.
Roda em Python 3.6+ de propósito, para conseguir avisar quando o Python é antigo demais.
"""

import importlib
import os
import platform
import shutil
import subprocess
import sys

IS_WIN = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"
PASTA = os.path.dirname(os.path.abspath(__file__))

resultados = []


def item(nivel, titulo, detalhe=""):
    resultados.append(nivel)
    print("[%-5s] %s%s" % (nivel, titulo, (" - " + detalhe) if detalhe else ""))


def python_e_arquitetura():
    v = sys.version_info
    if v < (3, 8):
        item("FALHA", "Python %d.%d.%d" % v[:3], "o circuito exige Python 3.8 ou mais novo")
    else:
        item("OK", "Python %d.%d.%d" % v[:3], sys.executable)
    host = interp = None
    try:
        sys.path.insert(0, PASTA)
        import preparar_compilador as pc
        host = pc.arquitetura_host()
        interp = pc._normaliza(platform.machine())
    except Exception as e:
        item("AVISO", "arquitetura da máquina", "não foi possível detectar (%r)" % e)
        return
    if host != interp:
        item("AVISO", "Python rodando emulado", "máquina %s, interpretador %s: o próprio circuito (e o "
             "pynput) consumiria energia por emulação. Instale o Python %s nativo." % (host, interp, host))
    else:
        item("OK", "arquitetura", "máquina %s, Python %s (nativo)" % (host, interp))


def modulos():
    nec = [("pynput", "pynput"), ("psutil", "psutil"), ("docx", "python-docx"), ("openpyxl", "openpyxl"),
           ("pandas", "pandas"), ("numpy", "numpy")]
    faltam = []
    for mod, pacote in nec:
        try:
            importlib.import_module(mod)
        except Exception as e:     # ImportError, mas também erro de DLL/arquitetura
            faltam.append(pacote)
            item("FALHA", "módulo %s" % mod, "%s: %s" % (type(e).__name__, str(e)[:90]))
    if not faltam:
        item("OK", "módulos Python", ", ".join(p for _, p in nec))
    else:
        item("AVISO", "para instalar", "%s -m pip install -r requirements.txt" % ("py -3" if IS_WIN else "python3"))


def _app_path_win(exe):
    import winreg
    for raiz in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(raiz, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\%s" % exe) as k:
                return winreg.QueryValue(k, None)
        except OSError:
            pass
    return shutil.which(exe)


def aplicativos():
    if IS_WIN:
        for rotulo, exes in (("Word", ["WINWORD.EXE"]), ("Excel", ["EXCEL.EXE"]),
                             ("navegador", ["chrome.exe", "msedge.exe"])):
            achados = [(e, _app_path_win(e)) for e in exes]
            achados = [(e, c) for e, c in achados if c]
            if achados:
                item("OK", rotulo, "; ".join(e for e, _ in achados))
            else:
                item("FALHA", rotulo, "não encontrado (%s)" % "/".join(exes))
    elif IS_MAC:
        for rotulo, apps in (("Word", ["Microsoft Word"]), ("Excel", ["Microsoft Excel"]),
                             ("navegador", ["Google Chrome", "Microsoft Edge", "Safari"])):
            achados = [a for a in apps if os.path.isdir("/Applications/%s.app" % a)
                       or os.path.isdir("/System/Applications/%s.app" % a)
                       or os.path.isdir("/Applications/Safari.app") and a == "Safari"]
            if achados:
                item("OK", rotulo, ", ".join(achados))
            else:
                item("FALHA", rotulo, "não encontrado em /Applications (%s)" % ", ".join(apps))


def telemetria():
    if IS_WIN:
        rodando, pasta = False, None
        try:
            import psutil
            for p in psutil.process_iter(["name", "exe"]):
                if (p.info["name"] or "").lower() == "hwinfo_arm64.exe":
                    rodando, pasta = True, os.path.dirname(p.info["exe"] or "")
                    break
        except Exception:
            pass
        instalado = os.path.isdir(r"C:\Program Files\HWiNFO_ARM64")
        if rodando:
            item("OK", "HWiNFO64 aberto", "confira: Sensors-only, atalho Ctrl+Alt+F9 ativo e log PARADO")
            if pasta and os.path.normcase(pasta) != os.path.normcase(r"C:\Program Files\HWiNFO_ARM64"):
                item("AVISO", "HWiNFO64 fora da pasta padrão", "está em %s. Se os logs aparecem lá, rode o circuito "
                     "com --hwinfo-dir \"%s\"" % (pasta, pasta))
        elif instalado:
            item("AVISO", "HWiNFO64 instalado mas fechado", "abra em Sensors-only (UAC e Iniciar manuais)")
        else:
            item("FALHA", "HWiNFO64", "não encontrado em C:\\Program Files\\HWiNFO_ARM64 (use --hwinfo-dir se "
                 "estiver em outra pasta)")
    elif IS_MAC:
        if shutil.which("macpow"):
            item("OK", "macpow", shutil.which("macpow"))
        else:
            item("FALHA", "macpow", "brew tap k06a/tap && brew install macpow")
        try:
            r = subprocess.run(["ioreg", "-r", "-c", "AppleSmartBattery"], capture_output=True, timeout=15)
            ok = r.returncode == 0 and b"AppleSmartBattery" in r.stdout
            item("OK" if ok else "AVISO", "ioreg (bateria)", "" if ok else "sem AppleSmartBattery (desktop?)")
        except Exception as e:
            item("AVISO", "ioreg (bateria)", repr(e))
        try:       # permissão de Acessibilidade, necessária para o pynput enviar teclas
            import ctypes
            lib = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/"
                                          "ApplicationServices")
            lib.AXIsProcessTrusted.restype = ctypes.c_bool
            if lib.AXIsProcessTrusted():
                item("OK", "Acessibilidade", "o terminal pode enviar teclas")
            else:
                item("FALHA", "Acessibilidade", "Ajustes > Privacidade e Segurança > Acessibilidade e "
                     "Monitoramento de Entrada: marque este terminal")
        except Exception:
            item("AVISO", "Acessibilidade", "não foi possível verificar; confira em Privacidade e Segurança")


def compilador():
    try:
        sys.path.insert(0, PASTA)
        import preparar_compilador as pc
        cc = pc.achar_clang()
        if not cc:
            item("FALHA", "clang (fase de compilação)", "rode preparar_compilador.py --instalar (Windows) "
                 "ou xcode-select --install (macOS)")
            return
        info = pc.avaliar(cc)
        nivel = "OK" if info["nativo"] else "FALHA"
        item(nivel, "clang", "%s | alvo %s | nativo=%s" % (info["versao"].split(" (")[0], info["alvo"],
                                                              info["nativo"]))
    except Exception as e:
        item("AVISO", "clang", repr(e))


def energia_e_disco():
    try:
        import psutil
        b = psutil.sensors_battery()
        if b is None:
            item("AVISO", "bateria", "sem bateria detectada (desktop?): Wh/mAh não existirão")
        elif b.power_plugged:
            item("AVISO", "carregador conectado", "ótimo para testar o fluxo; DESCONECTE para medir bateria "
                 "(%.0f%%)" % b.percent)
        else:
            item("OK", "na bateria", "%.0f%%" % b.percent)
    except Exception:
        pass
    livre = shutil.disk_usage(PASTA).free / 1e9
    item("OK" if livre > 2 else "AVISO", "espaço livre", "%.1f GB (o log do HWiNFO a 250 ms passa de 1 MB/min)" % livre)


def lembretes():
    print("\nNão verificável por script (confira à mão, o script não altera configurações):")
    for t in ("o circuito já impede a tela de apagar e o PC de suspender enquanto roda; fechar a tampa e a ação de "
              "bateria crítica continuam valendo",
              "economia de bateria (reduz brilho em ~20%): desligada ou igual em todas as medições",
              "mesmo brilho de tela, volume e rede (Wi-Fi) em todas as medições; feche apps em segundo plano",
              "idioma do Excel: use --idioma-office en se não for português",
              "antivírus em tempo real (Defender) na mesma configuração em todas as medições",
              "relógio sincronizado (os marcos usam a hora local)"):
        print("  - " + t)


def main():
    print("Ambiente: %s %s | %s\n" % (platform.system(), platform.release(), platform.platform()))
    python_e_arquitetura()
    modulos()
    aplicativos()
    telemetria()
    compilador()
    energia_e_disco()
    lembretes()
    falhas = resultados.count("FALHA")
    avisos = resultados.count("AVISO")
    print("\nResumo: %d FALHA, %d AVISO, %d OK" % (falhas, avisos, resultados.count("OK")))
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
