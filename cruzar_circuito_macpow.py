#!/usr/bin/env python3
"""Cruza os marcos do circuito (macOS) com a telemetria do macpow e a bateria do ioreg.

Entradas (geradas por circuito_uso_real_v2.py no macOS):
  resultados_circuito/marcos_circuito_<run>.log    Started/Finished Run, INFO ioreg ..., INFO build_n ...
  resultados_circuito/telemetria_<run>.json      JSON Lines do macpow (timestamps em UTC)

Saída: resultados_circuito/metricas_circuito_<run>.csv  (; como separador, , decimal: abre no Excel PT-BR)

Como cada coluna é calculada, por fase [Started, Finished):
  Energia SoC (J)   soma de soc.total_w x dt (amostra mantida até a seguinte; mesma regra do cruzamento do Windows)
  Energia CPU (J)   idem com soc.cpu_w (parcela dos núcleos de CPU)
  Wh consumido      integral de battery.drain_w (energia que saiu da bateria); NÃO usa o delta do ioreg, que
                    atualiza devagar e pode subir durante a descarga (veja o README da pasta bateria/)
  mAh consumido     Wh / tensão média do pack (ioreg no início e no fim da fase) x 1000
  % consumido       mAh / capacidade máxima atual (AppleRawMaxCapacity) x 100
  mAh (ioreg)       delta do AppleRawCurrentCapacity, só para conferência

Os timestamps do macpow são UTC; os marcos são hora local. A conversão usa o deslocamento gravado pelo circuito
(`INFO utc_offset_s=`), então funciona mesmo se este script rodar em outra máquina. Use --utc-offset-h para forçar.
"""

import argparse
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from cruzar_circuito_hwinfo import SAIDA_PADRAO, imprimir_resumo, ler_marcos, marcos_mais_recente
from telemetria_macos import ler_telemetria


def carregar(caminho, offset_s):
    am = ler_telemetria(caminho)
    if not am:
        sys.exit("Nenhuma amostra em %s" % caminho)

    def campo(a, grupo, nome):
        v = (a.get(grupo) or {}).get(nome)
        try:
            return float(v)
        except (TypeError, ValueError):
            return np.nan

    df = pd.DataFrame({
        "Datetime": [a["_ts"].replace(tzinfo=None) + timedelta(seconds=offset_s) for a in am],
        "soc": [campo(a, "soc", "total_w") for a in am],
        "cpu": [campo(a, "soc", "cpu_w") for a in am],
        "gpu": [campo(a, "soc", "gpu_w") for a in am],
        "ane": [campo(a, "soc", "ane_w") for a in am],
        "dreno": [campo(a, "battery", "drain_w") for a in am],
    })
    return df.sort_values("Datetime").reset_index(drop=True)


def integral(sub, col, ini, fim):
    """Integral de P dt (amostra mantida) em [ini, fim): (joules, segundos cobertos, maior intervalo)."""
    p = sub[col].to_numpy(dtype=float)
    ts = (sub["Datetime"] - ini).dt.total_seconds().to_numpy()
    dur = (fim - ini).total_seconds()
    dt = np.diff(np.append(ts, dur))
    dt[0] += ts[0]
    ok = ~np.isnan(p)
    return float((p[ok] * dt[ok]).sum()), float(dt[ok].sum()), float(dt.max())


def numero(d, chave):
    try:
        v = float(d.get(chave))
        return None if np.isnan(v) else v
    except (TypeError, ValueError):
        return None


def metricas_fase(df, nome, ini, fim, ioreg):
    dur = (fim - ini).total_seconds()
    sub = df[(df["Datetime"] >= ini) & (df["Datetime"] < fim)]
    res = {"Fase": nome, "Início": ini.strftime("%H:%M:%S"), "Fim": fim.strftime("%H:%M:%S"),
           "Tempo (s)": round(dur, 1), "Amostras": len(sub)}
    if sub.empty:
        res["Aviso"] = "sem amostras do macpow na janela"
        return res
    avisos = []
    e_soc, coberto, lacuna = integral(sub, "soc", ini, fim)
    e_cpu = integral(sub, "cpu", ini, fim)[0]
    res.update({
        "Potência SoC Média (W)": round(e_soc / coberto, 3) if coberto else None,
        "Potência SoC Pico (W)": round(sub["soc"].max(), 3),
        "Energia SoC (J)": round(e_soc, 1),
        "CPU Média (W)": round(sub["cpu"].mean(), 3),
        "GPU Média (W)": round(sub["gpu"].mean(), 3),
        "ANE Média (W)": round(sub["ane"].mean(), 3),
        "Energia CPU (J)": round(e_cpu, 1),
        "Maior lacuna (s)": round(lacuna, 2),
    })

    # bateria: dreno integrado do macpow; ioreg dá tensão, capacidade máxima e conferência
    antes = next((d for t, d in reversed(ioreg) if t <= ini), None)
    depois = next((d for t, d in ioreg if t >= fim), None)
    if antes and depois:
        for chave, col in (("pct", "Carga Inicial (%)"), ("pct", "Carga Final (%)")):
            v = numero(antes if col.endswith("Inicial (%)") else depois, chave)
            if v is not None:
                res[col] = v
    tomada = any(int(float(d.get("externo", 0))) for d in (antes, depois) if d)
    if tomada:
        # na tomada o dreno é ~0 ou negativo (carregando): Wh e mAh seriam números enganosos
        avisos.append("conectado à tomada: Wh e mAh não calculados (desconecte o carregador)")
    elif sub["dreno"].notna().any():
        e_dreno = integral(sub, "dreno", ini, fim)[0]
        wh = e_dreno / 3600.0
        res["Dreno Médio (W)"] = round(e_dreno / coberto, 3) if coberto else None
        res["Wh consumido"] = round(wh, 4)
        tensoes = [numero(d, "tensao_mv") for d in (antes, depois) if d]
        tensoes = [t for t in tensoes if t]
        if tensoes:
            v = sum(tensoes) / len(tensoes) / 1000.0
            mah = wh / v * 1000.0
            res["Tensão Média (V)"] = round(v, 3)
            res["mAh consumido"] = round(mah, 2)
            fcc = numero(antes or {}, "fcc_mah") or numero(depois or {}, "fcc_mah")
            if fcc:
                res["% consumido"] = round(mah / fcc * 100.0, 3)
        else:
            avisos.append("sem leitura de ioreg: mAh indisponível")
        if antes and depois:
            ma, md = numero(antes, "mah"), numero(depois, "mah")
            if ma is not None and md is not None:
                res["mAh consumido (ioreg)"] = round(ma - md, 1)
        if wh <= 0:
            avisos.append("dreno <= 0 (carregando?)")
    else:
        avisos.append("sem battery.drain_w na telemetria")
    if avisos:
        res["Aviso"] = "; ".join(avisos)
    return res


def total(linhas):
    ok = [l for l in linhas if "Energia SoC (J)" in l]
    if len(ok) < 2:
        return None
    tempo = sum(l["Tempo (s)"] for l in ok)
    res = {"Fase": "TOTAL", "Tempo (s)": round(tempo, 1), "Amostras": sum(l["Amostras"] for l in ok),
           "Energia SoC (J)": round(sum(l["Energia SoC (J)"] for l in ok), 1),
           "Energia CPU (J)": round(sum(l["Energia CPU (J)"] for l in ok), 1),
           "Potência SoC Pico (W)": max(l["Potência SoC Pico (W)"] for l in ok)}
    res["Potência SoC Média (W)"] = round(res["Energia SoC (J)"] / tempo, 3)
    for k in ("Wh consumido", "mAh consumido", "mAh consumido (ioreg)"):
        if all(k in l for l in ok):
            res[k] = round(sum(l[k] for l in ok), 4 if k == "Wh consumido" else 2)
    return res


def main():
    p = argparse.ArgumentParser(description="Cruza marcos do circuito com a telemetria do macpow (macOS).")
    p.add_argument("--marcos", help="arquivo de marcos (padrão: o marcos_circuito_*.log mais recente)")
    p.add_argument("--telemetria", help="JSON do macpow (padrão: telemetria_<run>.json ao lado dos marcos)")
    p.add_argument("--run", help="id da execução no log (padrão: a última)")
    p.add_argument("--out", help="CSV de saída (padrão: <pasta dos marcos>/metricas_circuito_<run>.csv)")
    p.add_argument("--utc-offset-h", type=float,
                   help="fuso da hora local dos marcos em horas (ex.: -3); padrão: o gravado pelo circuito")
    a = p.parse_args()

    marcos = Path(a.marcos) if a.marcos else marcos_mais_recente(SAIDA_PADRAO)
    if not marcos.is_file():
        sys.exit("Arquivo de marcos não encontrado: %s" % marcos)
    runs = ler_marcos(marcos)
    if not runs:
        sys.exit("Nenhuma execução encontrada em %s" % marcos)
    run = a.run or list(runs)[-1]
    if run not in runs:
        sys.exit("Execução %s não existe. Disponíveis: %s" % (run, ", ".join(runs)))
    info = runs[run]
    if not info["fases"]:
        sys.exit("A execução %s não tem fases completas (Started/Finished)." % run)

    tel = Path(a.telemetria) if a.telemetria else marcos.parent / ("telemetria_%s.json" % run)
    if not tel.is_file():
        sys.exit("Telemetria do macpow não encontrada (%s). Informe --telemetria." % tel)

    if a.utc_offset_h is not None:
        offset_s = int(a.utc_offset_h * 3600)
        origem = "--utc-offset-h"
    elif info["utc_offset_s"] is not None:
        offset_s, origem = info["utc_offset_s"], "marcos"
    else:
        offset_s, origem = int(__import__("time").localtime().tm_gmtoff), "fuso desta máquina"
    print("Execução %s | marcos: %s | telemetria: %s" % (run, marcos, tel))
    print("Fuso aplicado ao macpow (UTC -> local): %+.2f h (%s)" % (offset_s / 3600.0, origem))

    df = carregar(tel, offset_s)
    print("macpow: %d amostras, %s a %s" % (len(df), df["Datetime"].iloc[0], df["Datetime"].iloc[-1]))

    linhas = []
    for nome, ini, fim in info["fases"]:
        tol = timedelta(seconds=1.5)   # os marcos têm resolução de 1 s
        if ini < df["Datetime"].iloc[0] - tol or fim > df["Datetime"].iloc[-1] + tol:
            print("Aviso: %s (%s a %s) fora do intervalo da telemetria" % (nome, ini, fim))
        linha = metricas_fase(df, nome, ini, fim, info["ioreg"])
        if nome == "FASE_COMPILACAO":
            builds = [b for b in info["builds"] if ini <= b[0] <= fim]
            if builds:
                linha["Compilações"] = len(builds)
                linha["Tempo médio de compilação (s)"] = round(sum(b[1] for b in builds) / len(builds), 2)
                linha["Tempo médio de execução (s)"] = round(sum(b[2] for b in builds) / len(builds), 2)
                if "Energia SoC (J)" in linha:
                    linha["J por compilação"] = round(linha["Energia SoC (J)"] / len(builds), 1)
        linhas.append(linha)
    t = total(linhas)
    if t:
        linhas.append(t)

    out = Path(a.out) if a.out else marcos.parent / ("metricas_circuito_%s.csv" % run)
    saida = pd.DataFrame(linhas)
    saida.to_csv(out, index=False, sep=";", encoding="utf-8-sig", decimal=",")
    imprimir_resumo(saida, ("Fase", "Tempo (s)", "Potência SoC Média (W)", "Energia SoC (J)", "Energia CPU (J)",
                            "Wh consumido", "mAh consumido", "Compilações", "J por compilação"))
    for l in linhas:
        if l.get("Aviso"):
            print("Aviso [%s]: %s" % (l["Fase"], l["Aviso"]))
    print("\nMétricas exportadas para: %s" % out)


if __name__ == "__main__":
    main()
