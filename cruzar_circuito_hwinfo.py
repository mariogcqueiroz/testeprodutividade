#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cruzar_circuito_hwinfo.py — junta os marcos do circuito (marcos_circuito_<run>.log)
com o CSV único do HWiNFO64 e calcula, por fase, potência, energia (J) e bateria.

Cada fase vai de "Started Run: FASE_X" até "Finished Run: FASE_X". Os marcos têm
resolução de 1 s (incerteza de até 1 s em cada ponta); o CSV tem ~250 ms. A energia
é a integral da potência com amostra mantida (soma de P x dt dentro da janela); a coluna de
potência é detectada pela plataforma (Ryzen/Intel, Snapdragon por clusters, sistema).
Uso:
  python cruzar_circuito_hwinfo.py                       # última execução do log
  python cruzar_circuito_hwinfo.py --run 20261028_153000 --hwinfo logs/x.CSV
"""

import argparse
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
SAIDA_PADRAO = BASE_DIR / "resultados_circuito"

def marcos_mais_recente(pasta):
    """Último marcos_circuito*.log da pasta (os nomes levam a data/hora da execução)."""
    achados = sorted(Path(pasta).glob("marcos_circuito*.log"))
    return achados[-1] if achados else Path(pasta) / "marcos_circuito.log"


RE_LINHA = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] (.*)$")
RE_RUN = re.compile(r"^=== INICIANDO CIRCUITO DE USO REAL \(run (\S+)\) ===$")
RE_MARCO = re.compile(r"^(Started|Finished) Run: (\S+)$")
RE_CSV = re.compile(r"^INFO hwinfo_csv=(\S+)")
RE_IOREG = re.compile(r"^INFO ioreg (.*)$")
RE_UTC = re.compile(r"^INFO utc_offset_s=(-?\d+)")
RE_BUILD = re.compile(r"^INFO build_n=(\d+) compila_s=([\d.]+) roda_s=([\d.]+)")

# Candidatas de potência, na mesma ordem do consumo_perfis_windows.py: vale a primeira cujas colunas
# existem no CSV ("A+B" = soma). Assim a plataforma é detectada pelo próprio CSV, sem argumento.
COLUNAS_POTENCIA = [
    "Potência total da CPU [W]",   # Ryzen e Intel
    "CPU Package Power [W]",
    # Snapdragon X: a CPU vem em clusters; 
    "CPU Cluster 0 [W]+CPU Cluster 1 [W]+CPU Cluster 2 [W]",
    "Sistema [W]",                 
    "System [W]",
    "Total System Power [W]",
    "CPU Total Power [W]",
]
DT_MAX_S = 5.0   # teto do intervalo entre amostras válidas na integração
PADROES_TENSAO = ("Voltagem da bateria", "Battery Voltage")
PADROES_CAPACIDADE = ("Capacidade restante", "Remaining Capacity")
PADROES_NIVEL = ("Nível de carga", "Charge Level", "Battery Charge")
PADROES_TAXA = ("Taxa de carga", "Charge Rate")


def ler_marcos(caminho):
    """Retorna {run_id: {'fases': [(nome, inicio, fim)], 'csv': nome|None, 'builds': [...]}} na ordem do arquivo."""
    runs = {}
    atual, abertos = None, {}
    with open(caminho, encoding="utf-8", errors="replace") as f:
        for linha in f:
            m = RE_LINHA.match(linha.rstrip("\n"))
            if not m:
                continue
            ts = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
            msg = m.group(2)
            r = RE_RUN.match(msg)
            if r:
                atual, abertos = r.group(1), {}
                runs[atual] = {"fases": [], "csv": None, "builds": [], "ioreg": [], "utc_offset_s": None}
                continue
            if atual is None:
                atual, abertos = "sem_id", {}
                runs[atual] = {"fases": [], "csv": None, "builds": [], "ioreg": [], "utc_offset_s": None}
            r = RE_MARCO.match(msg)
            if r:
                tipo, nome = r.groups()
                if tipo == "Started":
                    abertos[nome] = ts
                elif nome in abertos:
                    runs[atual]["fases"].append((nome, abertos.pop(nome), ts))
                continue
            r = RE_CSV.match(msg)
            if r:
                runs[atual]["csv"] = r.group(1)
                continue
            r = RE_UTC.match(msg)
            if r:
                runs[atual]["utc_offset_s"] = int(r.group(1))
                continue
            r = RE_IOREG.match(msg)
            if r:
                runs[atual]["ioreg"].append((ts, dict(kv.split("=", 1) for kv in r.group(1).split() if "=" in kv)))
                continue
            r = RE_BUILD.match(msg)
            if r:
                runs[atual]["builds"].append((ts, float(r.group(2)), float(r.group(3))))
    return runs


def ler_hwinfo(caminho):
    try:
        df = pd.read_csv(caminho, encoding="utf-8", on_bad_lines="skip", low_memory=False, dtype=str)
    except UnicodeDecodeError:
        df = pd.read_csv(caminho, encoding="latin1", on_bad_lines="skip", low_memory=False, dtype=str)
    # descarta o rodapé que o HWiNFO acrescenta (cabeçalho repetido e nomes dos dispositivos)
    d = df["Date"].str.extract(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{4})$")
    t = df["Time"].str.extract(r"^(\d{1,2}):(\d{1,2}):(\d{1,2})(?:[.,](\d{1,3}))?$")
    ok = d.notna().all(axis=1) & t.iloc[:, :3].notna().all(axis=1)
    df, d, t = df[ok].copy(), d[ok], t[ok]
    if df.empty:
        sys.exit("Nenhuma linha de dados válida em %s" % caminho)
    # formato do HWiNFO: dd.mm.aaaa e h:mm:ss.mmm (segundos sem zero à esquerda)
    dia = pd.to_datetime(dict(year=d[2].astype(int), month=d[1].astype(int), day=d[0].astype(int)))
    ms = t[3].fillna("0").str.ljust(3, "0").astype(int)
    seg = t[0].astype(int) * 3600 + t[1].astype(int) * 60 + t[2].astype(int) + ms / 1000.0
    df["Datetime"] = dia + pd.to_timedelta(seg, unit="s")
    return df.sort_values("Datetime").reset_index(drop=True)


def achar_colunas(df, padroes):
    return [c for c in df.columns if any(p.lower() in c.lower() for p in padroes)]


def numerica(df, col):
    return pd.to_numeric(df[col], errors="coerce") if col else None


def escolher_potencia(df, coluna=None):
    """Colunas de potência a usar: --coluna ou a primeira candidata presente no CSV.
    Devolve (lista de colunas a somar, descrição da plataforma detectada)."""
    for cand in ([coluna] if coluna else []) + [c for c in COLUNAS_POTENCIA if c != coluna]:
        partes = [x.strip() for x in cand.split("+") if x.strip()]
        if partes and all(x in df.columns for x in partes):
            if len(partes) > 1:
                desc = "soma de %d colunas (clusters da CPU, Snapdragon)" % len(partes)
            elif partes[0].lower().startswith(("sistema", "system", "total system")):
                desc = ""
            else:
                desc = "potência da CPU (Ryzen/Intel)"
            return partes, desc
    cand = [c for c in df.columns if "[W]" in c]
    sys.exit("Coluna de potência não encontrada. Use --coluna (\"A+B\" soma). Colunas [W] do CSV: %s" % cand[:15])


def energia_j(sub, col, ini, fim, dt_max=DT_MAX_S):
    """Integral de P dt (amostra mantida) na janela [ini, fim), em joules, mais cobertura.
    `sub` só traz amostras válidas; cada uma vale até a próxima, no máximo dt_max segundos."""
    p = sub[col].to_numpy(dtype=float)
    ts = (sub["Datetime"] - ini).dt.total_seconds().to_numpy()
    dur = (fim - ini).total_seconds()
    dt = np.diff(np.append(ts, dur))
    dt[0] += ts[0]
    lacuna = float(dt.max())
    dt = np.clip(dt, 0.0, dt_max)
    return float((p * dt).sum()), float(dt.sum()), lacuna


def metricas_fase(df, nome, ini, fim, cols, tratar_zeros=True, dt_max=DT_MAX_S):
    sub = df[(df["Datetime"] >= ini) & (df["Datetime"] < fim)]
    dur = (fim - ini).total_seconds()
    res = {"Fase": nome, "Início": ini.strftime("%H:%M:%S"), "Fim": fim.strftime("%H:%M:%S"),
           "Tempo (s)": round(dur, 1), "Amostras": len(sub)}
    if sub.empty:
        res["Aviso"] = "sem amostras do HWiNFO na janela"
        return res
    sub = sub.copy()
    for c in cols["potencia"]:
        sub[c] = numerica(sub, c)
    sub["_P"] = sub[cols["potencia"]].sum(axis=1, min_count=1)
    validas = sub[sub["_P"].notna() & ((sub["_P"] != 0) if tratar_zeros else True)]
    avisos = []
    res["Amostras válidas"] = len(validas)
    if validas.empty:
        avisos.append("sem amostras válidas de potência na janela")
    else:
        energia, coberto, maior_lacuna = energia_j(validas, "_P", ini, fim, dt_max)
        res.update({
            "Potência Média (W)": round(energia / coberto, 3) if coberto else None,
            "Potência Pico (W)": round(validas["_P"].max(), 3),
            "Energia CPU (J)": round(energia, 1),
            "Maior lacuna (s)": round(maior_lacuna, 2),
        })

    def serie(col):
        return numerica(sub, col).dropna() if col else pd.Series(dtype=float)

    cap, lvl = serie(cols["capacidade"]), serie(cols["nivel"])
    tensao, taxa = serie(cols["tensao"]), serie(cols["taxa"])
    if not cap.empty:
        res["Capacidade Inicial (Wh)"] = round(cap.iloc[0], 3)
        res["Capacidade Final (Wh)"] = round(cap.iloc[-1], 3)
        wh = cap.iloc[0] - cap.iloc[-1]
        res["Wh consumido"] = round(wh, 3)
        if not tensao.empty and tensao.mean() > 0:
            res["mAh consumido"] = round(wh / tensao.mean() * 1000, 1)
        res["Energia Bateria (J)"] = round(wh * 3600, 0)
        if cap.iloc[0] == cap.iloc[-1]:
            avisos.append("capacidade não mudou (tomada ou resolução baixa)")
    if not lvl.empty:
        res["Carga Inicial (%)"] = round(lvl.iloc[0], 1)
        res["Carga Final (%)"] = round(lvl.iloc[-1], 1)
    if not tensao.empty:
        res["Tensão Bateria (V)"] = round(tensao.mean(), 3)
    if not taxa.empty:
        res["Taxa de carga média (W)"] = round(taxa.mean(), 3)
    if avisos:
        res["Aviso"] = "; ".join(avisos)
    return res


def total(linhas):
    ok = [l for l in linhas if "Energia CPU (J)" in l]
    if len(ok) < 2:
        return None
    tempo = sum(l["Tempo (s)"] for l in ok)
    energia = sum(l["Energia CPU (J)"] for l in ok)
    res = {"Fase": "TOTAL", "Tempo (s)": round(tempo, 1), "Amostras": sum(l["Amostras"] for l in ok),
           "Energia CPU (J)": round(energia, 1), "Potência Média (W)": round(energia / tempo, 3),
           "Potência Pico (W)": max(l["Potência Pico (W)"] for l in ok)}
    if all("Wh consumido" in l for l in ok):
        res["Wh consumido"] = round(sum(l["Wh consumido"] for l in ok), 3)
        if all("mAh consumido" in l for l in ok):
            res["mAh consumido"] = round(sum(l["mAh consumido"] for l in ok), 1)
        res["Energia Bateria (J)"] = round(sum(l["Energia Bateria (J)"] for l in ok), 0)
    return res


def imprimir_resumo(saida, colunas):
    """Tabela compacta no console (a completa, com todas as colunas, fica no CSV)."""
    cols = [c for c in colunas if c in saida.columns]
    print("\nResumo por fase (todas as colunas no CSV):")
    print(saida[cols].to_string(index=False, na_rep="-"))


def main():
    p = argparse.ArgumentParser(description="Cruza marcos do circuito com o log único do HWiNFO.")
    p.add_argument("--marcos", help="arquivo de marcos (padrão: o marcos_circuito_*.log mais recente)")
    p.add_argument("--hwinfo", help="CSV do HWiNFO (padrão: o registrado nos marcos da execução)")
    p.add_argument("--run", help="id da execução no log (padrão: a última)")
    p.add_argument("--out", help="CSV de saída (padrão: <pasta dos marcos>/metricas_circuito_<run>.csv)")
    p.add_argument("--coluna", help="coluna de potência, se não quiser a detecção automática "
                                    "(\"A+B\" soma colunas)")
    p.add_argument("--detalhes", action="store_true",
                   help="mostra também a coluna de potência detectada e os avisos de capacidade (só no CSV por padrão)")
    p.add_argument("--sem-tratar-zeros", action="store_true", help="não descarta amostras com potência 0")
    p.add_argument("--dt-max", type=float, default=DT_MAX_S,
                   help="teto (s) do intervalo entre amostras na integração (padrão %.1f)" % DT_MAX_S)
    a = p.parse_args()

    marcos = Path(a.marcos) if a.marcos else marcos_mais_recente(SAIDA_PADRAO)
    if not marcos.is_file():
        sys.exit("Log de marcos não encontrado: %s" % marcos)
    runs = ler_marcos(marcos)
    if not runs:
        sys.exit("Nenhuma execução encontrada em %s" % marcos)
    run = a.run or list(runs)[-1]
    if run not in runs:
        sys.exit("Execução %s não existe. Disponíveis: %s" % (run, ", ".join(runs)))
    fases = runs[run]["fases"]
    if not fases:
        sys.exit("A execução %s não tem fases completas (Started/Finished)." % run)

    csv = Path(a.hwinfo) if a.hwinfo else (marcos.parent / runs[run]["csv"] if runs[run]["csv"] else None)
    if csv is None or not csv.is_file():
        sys.exit("CSV do HWiNFO não encontrado (%s). Informe --hwinfo." % csv)

    print("Execução %s | marcos: %s | HWiNFO: %s" % (run, marcos, csv))
    df = ler_hwinfo(csv)
    print("HWiNFO: %d amostras, %s a %s" % (len(df), df["Datetime"].iloc[0], df["Datetime"].iloc[-1]))

    potencia, plataforma = escolher_potencia(df, a.coluna)
    primeira = lambda pad: (achar_colunas(df, pad) or [None])[0]
    cols = {"potencia": potencia, "tensao": primeira(PADROES_TENSAO), "capacidade": primeira(PADROES_CAPACIDADE),
            "nivel": primeira(PADROES_NIVEL), "taxa": primeira(PADROES_TAXA)}
    if a.detalhes:
        print("Potência: %s -> %s" % (" + ".join(potencia), plataforma))

    ini_csv, fim_csv = df["Datetime"].iloc[0], df["Datetime"].iloc[-1]
    linhas = []
    for nome, ini, fim in fases:
        tol = timedelta(seconds=1.5)   # os marcos têm resolução de 1 s
        if ini < ini_csv - tol or fim > fim_csv + tol:
            print("Aviso: %s (%s a %s) fora do intervalo do CSV" % (nome, ini, fim))
        linha = metricas_fase(df, nome, ini, fim, cols, not a.sem_tratar_zeros, a.dt_max)
        if nome == "FASE_COMPILACAO":
            builds = [b for b in runs[run]["builds"] if ini <= b[0] <= fim]
            if builds:
                linha["Compilações"] = len(builds)
                linha["Tempo médio de compilação (s)"] = round(sum(b[1] for b in builds) / len(builds), 2)
                linha["Tempo médio de execução (s)"] = round(sum(b[2] for b in builds) / len(builds), 2)
                if "Energia CPU (J)" in linha:
                    linha["J por compilação"] = round(linha["Energia CPU (J)"] / len(builds), 1)
        linhas.append(linha)
    t = total(linhas)
    if t:
        linhas.append(t)

    out = Path(a.out) if a.out else marcos.parent / ("metricas_circuito_%s.csv" % run)
    saida = pd.DataFrame(linhas)
    saida.to_csv(out, index=False, sep=";", encoding="utf-8-sig", decimal=",")
    imprimir_resumo(saida, ("Fase", "Tempo (s)", "Potência Média (W)", "Potência Pico (W)", "Energia CPU (J)",
                            "Wh consumido", "mAh consumido", "Compilações", "J por compilação"))
    for l in linhas:       # "capacidade não mudou" é esperado na tomada: fica só na coluna Aviso do CSV
        avisos = [x for x in (l.get("Aviso") or "").split("; ")
                  if x and (a.detalhes or not x.startswith("capacidade não mudou"))]
        if avisos:
            print("Aviso [%s]: %s" % (l["Fase"], "; ".join(avisos)))
    print("\nMétricas exportadas para: %s" % out)


if __name__ == "__main__":
    main()
