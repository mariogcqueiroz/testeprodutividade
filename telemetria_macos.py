#!/usr/bin/env python3
"""Telemetria do macOS para o circuito de uso real: macpow (SoC e dreno da bateria) e ioreg (bateria).

Usado por circuito_uso_real_v2.py e cruzar_circuito_macpow.py.

O gravador produz o MESMO formato do collect_benchmark.py (JSON Lines): uma linha por amostra do
`macpow --json` com `_timestamp` (UTC, ISO 8601) e `_sample_index`, e uma linha final
`{"_type": "session_metadata", ...}`. Assim os scripts existentes (extract_metrics.py,
consumo_perfis.py) também leem esse arquivo.

Pré-requisito: brew tap k06a/tap && brew install macpow
Teste manual:   python3 telemetria_macos.py --segundos 10
"""

import argparse
import codecs
import json
import plistlib
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


# ---------- bateria (ioreg) ----------
def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def snapshot_bateria():
    """Estado da bateria via IORegistry (AppleSmartBattery). Mesmos campos do leitor_ioreg.py."""
    p = subprocess.run(["ioreg", "-r", "-c", "AppleSmartBattery", "-a"], capture_output=True, timeout=15)
    if p.returncode or not p.stdout.strip():
        raise RuntimeError("ioreg não retornou AppleSmartBattery (desktop ou sem bateria?)")
    dados = plistlib.loads(p.stdout)
    if isinstance(dados, list):
        dados = dados[0] if dados else {}
    bd = dados.get("BatteryData", {}) or {}
    fcc = _num(dados.get("AppleRawMaxCapacity")) or _num(bd.get("FccComp1"))
    return {
        "mah": _num(dados.get("AppleRawCurrentCapacity")),
        "fcc_mah": fcc,
        "design_mah": _num(dados.get("DesignCapacity")) or _num(bd.get("DesignCapacity")),
        "pct": _num(dados.get("CurrentCapacity")),
        "tensao_mv": _num(dados.get("Voltage")) or _num(dados.get("AppleRawBatteryVoltage")),
        "externo": bool(dados.get("ExternalConnected") or dados.get("AppleRawExternalConnected")),
    }


# ---------- macpow ----------
class GravadorMacpow:
    """Roda `macpow --json` em segundo plano e grava as amostras em JSON Lines enquanto o circuito corre."""

    def __init__(self, saida, intervalo_ms=250, macpow="macpow", warmup=2):
        self.saida = Path(saida)
        self.intervalo_ms = intervalo_ms
        self.macpow = macpow
        self.warmup = warmup
        self.amostras = 0
        self.proc = None
        self._thread = None
        self._arq = None
        self._parar = threading.Event()
        self._erro = None
        self._inicio = None

    def iniciar(self, espera_primeira_s=15):
        if shutil.which(self.macpow) is None and not Path(self.macpow).is_file():
            raise RuntimeError("macpow não encontrado em '%s'. Instale com: brew tap k06a/tap && "
                               "brew install macpow" % self.macpow)
        self.saida.parent.mkdir(parents=True, exist_ok=True)
        self._arq = open(self.saida, "w", encoding="utf-8")
        self._inicio = datetime.now(timezone.utc)
        self.proc = subprocess.Popen([self.macpow, "--json", "--interval", str(self.intervalo_ms)],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self._thread = threading.Thread(target=self._ler, daemon=True)
        self._thread.start()
        limite = time.monotonic() + espera_primeira_s
        while time.monotonic() < limite:
            if self.amostras > 0:
                return
            if self.proc.poll() is not None:
                break
            time.sleep(0.2)
        self.parar()
        raise RuntimeError("macpow não produziu amostras em %ds (código %s%s)"
                           % (espera_primeira_s, self.proc.returncode if self.proc else "?",
                              "; " + self._erro if self._erro else ""))

    def _ler(self):
        dec = json.JSONDecoder()
        texto = codecs.getincrementaldecoder("utf-8")("replace")
        buf, indice = "", 0
        try:
            while not self._parar.is_set():
                bloco = self.proc.stdout.read1(65536)
                if not bloco:
                    break
                buf += texto.decode(bloco)
                while True:
                    i = buf.find("{")
                    if i < 0:
                        buf = ""
                        break
                    try:
                        obj, fim = dec.raw_decode(buf, i)
                    except json.JSONDecodeError:
                        buf = buf[i:]       # objeto incompleto: espera mais dados
                        break
                    buf = buf[fim:]
                    indice += 1
                    if indice <= self.warmup:
                        continue
                    obj["_timestamp"] = datetime.now(timezone.utc).isoformat()
                    obj["_sample_index"] = indice - self.warmup
                    self._arq.write(json.dumps(obj, ensure_ascii=False) + "\n")
                    self._arq.flush()
                    self.amostras += 1
        except Exception as e:  # a thread nunca deve derrubar o circuito
            self._erro = repr(e)

    def parar(self):
        """Encerra o macpow, grava a linha de metadados e fecha o arquivo. Devolve o nº de amostras."""
        if self.proc is None:
            return self.amostras
        self._parar.set()
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
        if self._thread:
            self._thread.join(timeout=3)
        fim = datetime.now(timezone.utc)
        meta = {"_type": "session_metadata", "benchmark_cmd": None, "benchmark_returncode": None,
                "start_time": self._inicio.isoformat(), "end_time": fim.isoformat(),
                "duration_s": (fim - self._inicio).total_seconds(), "sample_count": self.amostras,
                "interval_ms": self.intervalo_ms, "warmup_samples": self.warmup}
        self._arq.write(json.dumps(meta, ensure_ascii=False) + "\n")
        self._arq.close()
        self.proc = None
        return self.amostras


def ler_telemetria(caminho):
    """Amostras do JSON Lines (sem a linha de metadados), com `_ts` = datetime UTC aware."""
    amostras = []
    with open(caminho, encoding="utf-8", errors="replace") as f:
        for linha in f:
            linha = linha.strip()
            if not linha.startswith("{"):
                continue
            try:
                obj = json.loads(linha)
            except json.JSONDecodeError:
                continue
            if obj.get("_type") == "session_metadata":
                continue
            try:
                obj["_ts"] = datetime.fromisoformat(obj["_timestamp"])
            except (KeyError, ValueError, TypeError):
                continue
            amostras.append(obj)
    amostras.sort(key=lambda a: a["_ts"])
    return amostras


def main():
    p = argparse.ArgumentParser(description="Teste do gravador macpow + ioreg (macOS)")
    p.add_argument("--segundos", type=float, default=10)
    p.add_argument("--saida", default="teste_macpow.json")
    p.add_argument("--macpow", default="macpow")
    p.add_argument("--intervalo-ms", type=int, default=250)
    a = p.parse_args()
    try:
        print("ioreg:", snapshot_bateria())
    except Exception as e:
        print("ioreg falhou:", e)
    g = GravadorMacpow(a.saida, a.intervalo_ms, a.macpow)
    g.iniciar()
    time.sleep(a.segundos)
    n = g.parar()
    print("%d amostras em %s" % (n, a.saida))
    am = ler_telemetria(a.saida)
    if am:
        print("primeira amostra:", {k: am[0].get(k) for k in ("_timestamp", "soc", "battery")})
    sys.exit(0 if n else 1)


if __name__ == "__main__":
    main()
