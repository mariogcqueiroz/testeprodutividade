#!/usr/bin/env python3
"""Verifica (e, se pedido, instala) o clang usado pela fase de compilacao do circuito.

  py -3 preparar_compilador.py              so verifica e diz o que falta
  py -3 preparar_compilador.py --instalar   baixa e extrai o llvm-mingw (Windows), pedindo confirmacao

Windows: llvm-mingw (clang + lld + UCRT), mesma versao em x64 e ARM64, extraido em
~/.llvm-mingw. Nao precisa de administrador, nao altera PATH nem configuracoes do sistema.
macOS: usa o clang da Apple (xcode-select --install) ou `brew install llvm`; o script so orienta.

Este modulo tambem e usado por circuito_uso_real_v2.py (achar_clang, arquitetura_*).
"""

import argparse
import ctypes
import hashlib
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

IS_WIN = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"

LLVM_MINGW_TAG = "20261020"
LLVM_MINGW_BASE = "https://github.com/mstorsjo/llvm-mingw/releases/download/%s/" % LLVM_MINGW_TAG
# arquitetura do host Windows -> (arquivo, tamanho em bytes, SHA-256)
LLVM_MINGW_ARQUIVOS = {
    "x64": ("llvm-mingw-%s-ucrt-x86_64.zip" % LLVM_MINGW_TAG, 190612575,
            "fd5462b7f5d93b2ff981fcd3f9c7e427e47f3203c64ea91c27bcc444eebd74cd"),
    "arm64": ("llvm-mingw-%s-ucrt-aarch64.zip" % LLVM_MINGW_TAG, 185737889,
              "8f24fedd0b75c674c6c83dec2d76a7ac31a690120212843a17e465ef49854f69"),
}
LLVM_MINGW_RAIZ = Path.home() / ".llvm-mingw"

MAQUINAS_PE = {0xAA64: "arm64", 0x8664: "x64", 0x14C: "x86"}


# ---------- arquitetura ----------
def _normaliza(txt):
    t = (txt or "").lower()
    if "aarch64" in t or "arm64" in t:
        return "arm64"
    if "x86_64" in t or "amd64" in t or "x64" in t:
        return "x64"
    if t.startswith("i686") or t.startswith("i386") or t == "x86":
        return "x86"
    return t or "desconhecida"


def arquitetura_host():
    """Arquitetura real da maquina, mesmo se o Python for x64 emulado em ARM."""
    if IS_WIN:
        try:
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.IsWow64Process2.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ushort),
                                          ctypes.POINTER(ctypes.c_ushort)]
            processo, nativa = ctypes.c_ushort(), ctypes.c_ushort()
            if k.IsWow64Process2(k.GetCurrentProcess(), ctypes.byref(processo), ctypes.byref(nativa)):
                return MAQUINAS_PE.get(nativa.value, "0x%x" % nativa.value)
        except Exception:
            pass
    if IS_MAC:
        try:
            r = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True)
            if r.stdout.strip() == "1":
                return "arm64"
        except Exception:
            pass
    return _normaliza(platform.machine())


def arquitetura_exe(caminho):
    """Arquitetura do executavel (cabecalho PE). None se nao for PE (ex.: macOS)."""
    try:
        with open(caminho, "rb") as f:
            if f.read(2) != b"MZ":
                return None
            f.seek(0x3C)
            off = struct.unpack("<I", f.read(4))[0]
            f.seek(off)
            if f.read(4) != b"PE\0\0":
                return None
            return MAQUINAS_PE.get(struct.unpack("<H", f.read(2))[0], "desconhecida")
    except OSError:
        return None


def alvo_compilador(cc):
    """(triplet, arquitetura do alvo) de `cc -dumpmachine`."""
    r = subprocess.run([str(cc), "-dumpmachine"], capture_output=True, text=True, timeout=60)
    triplet = r.stdout.strip()
    return triplet, _normaliza(triplet)


def versao_compilador(cc):
    r = subprocess.run([str(cc), "--version"], capture_output=True, text=True, timeout=60)
    return (r.stdout.splitlines() or ["?"])[0].strip()


# ---------- localizacao ----------
def achar_clang(preferido=None):
    """Caminho do clang a usar: --compilador, llvm-mingw do usuario, PATH, locais conhecidos."""
    if preferido:
        p = Path(preferido)
        if p.is_file():
            return p
        w = shutil.which(preferido)
        if w:
            return Path(w)
        return None
    candidatos = []
    if IS_WIN:
        candidatos += sorted(LLVM_MINGW_RAIZ.glob("llvm-mingw-*/bin/clang.exe"), reverse=True)
    w = shutil.which("clang")
    if w:
        candidatos.append(Path(w))
    if IS_WIN:
        candidatos.append(Path(r"C:\Program Files\LLVM\bin\clang.exe"))
    if IS_MAC:
        candidatos += [Path("/opt/homebrew/opt/llvm/bin/clang"), Path("/usr/local/opt/llvm/bin/clang")]
    return next((c for c in candidatos if c.is_file()), None)


def avaliar(cc, host=None):
    """Dicionario com versao, alvo, arquitetura do binario e se e nativo na maquina."""
    host = host or arquitetura_host()
    triplet, alvo = alvo_compilador(cc)
    binario = arquitetura_exe(cc)          # None fora do Windows
    nativo = alvo == host and (binario is None or binario == host)
    return {"caminho": str(cc), "versao": versao_compilador(cc), "alvo": triplet, "alvo_arq": alvo,
            "binario_arq": binario, "host": host, "nativo": nativo}


# ---------- instalacao ----------
def _baixar(url, destino, tamanho):
    with urllib.request.urlopen(url) as r, open(destino, "wb") as f:
        feito, ultimo = 0, -1
        while True:
            bloco = r.read(1 << 20)
            if not bloco:
                break
            f.write(bloco)
            feito += len(bloco)
            pct = int(100 * feito / tamanho) // 10
            if pct != ultimo:
                ultimo = pct
                print("  %d%%" % (pct * 10), flush=True)


def instalar_windows(sim):
    host = arquitetura_host()
    if host not in LLVM_MINGW_ARQUIVOS:
        sys.exit("Arquitetura do host nao suportada pelo instalador: %s" % host)
    nome, tamanho, sha = LLVM_MINGW_ARQUIVOS[host]
    pasta = LLVM_MINGW_RAIZ / nome.replace(".zip", "")
    if (pasta / "bin" / "clang.exe").is_file():
        print("llvm-mingw ja instalado em %s" % pasta)
        return
    print("Vai baixar:")
    print("  arquivo : %s (%.0f MB)" % (nome, tamanho / 1e6))
    print("  origem  : %s%s" % (LLVM_MINGW_BASE, nome))
    print("  destino : %s (sem administrador, PATH intacto)" % pasta)
    if not sim and input("Continuar? [s/N] ").strip().lower() not in ("s", "sim", "y", "yes"):
        sys.exit("Cancelado.")
    with tempfile.TemporaryDirectory(prefix="llvm_mingw_") as tmp:
        zip_path = Path(tmp) / nome
        print("Baixando...")
        _baixar(LLVM_MINGW_BASE + nome, zip_path, tamanho)
        h = hashlib.sha256()
        with open(zip_path, "rb") as f:
            for bloco in iter(lambda: f.read(1 << 20), b""):
                h.update(bloco)
        if h.hexdigest() != sha:
            sys.exit("SHA-256 diferente do esperado (%s): download descartado." % h.hexdigest())
        print("SHA-256 conferido. Extraindo...")
        LLVM_MINGW_RAIZ.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(LLVM_MINGW_RAIZ)
    print("Instalado em %s" % pasta)


def main():
    p = argparse.ArgumentParser(description="Verifica/instala o clang da fase de compilacao.")
    p.add_argument("--instalar", action="store_true", help="baixa e extrai o llvm-mingw (so Windows)")
    p.add_argument("--sim", action="store_true", help="com --instalar: nao pede confirmacao")
    p.add_argument("--compilador", help="caminho ou nome do clang a verificar")
    a = p.parse_args()

    print("Maquina: %s (%s), host real = %s" % (platform.system(), platform.machine(), arquitetura_host()))
    if a.instalar:
        if IS_WIN:
            instalar_windows(a.sim)
        else:
            print("Instalacao automatica so existe para Windows.")
    cc = achar_clang(a.compilador)
    if not cc:
        if IS_WIN:
            print("clang NAO encontrado. Rode:  py -3 preparar_compilador.py --instalar")
        elif IS_MAC:
            print("clang NAO encontrado. Rode:  xcode-select --install  (ou brew install llvm)")
        else:
            print("clang NAO encontrado. Instale o pacote clang da distribuicao.")
        sys.exit(1)
    info = avaliar(cc)
    for k in ("caminho", "versao", "alvo", "binario_arq", "host", "nativo"):
        print("  %-12s %s" % (k, info[k]))
    if not info["nativo"]:
        print("ATENCAO: compilador NAO nativo nesta maquina (emulado ou alvo diferente).")
        sys.exit(2)
    print("OK: compilador nativo.")


if __name__ == "__main__":
    main()
