"""Referencia em Python do checksum de main.c (gera esperado.json).

Uso: py -3 referencia.py [n ...]    (padrao: 2000000)
O resultado so depende de aritmetica inteira de 64 bits, por isso e igual em qualquer arquitetura.
"""
import json
import sys
from pathlib import Path

M64 = (1 << 64) - 1
SEMENTE = 12345
LIMITE_INSERCAO = 20000


def lcg(estado):
    return (estado * 6364136223846793005 + 1442695040888963407) & M64


def preencher(n, semente):
    s, v = semente, []
    for _ in range(n):
        s = lcg(s)
        v.append((s >> 33) & 0xFFFFFFFF)
    return v


def mistura(h, x):
    return ((h ^ x) * 0x100000001B3) & M64


def resumo(vetor):
    h = 0xCBF29CE484222325
    for x in vetor:
        h = mistura(h, x)
    return h


def matriz(dim, semente):
    s, a, b = semente, [], []
    for _ in range(dim * dim):
        s = lcg(s)
        a.append(((s >> 33) & 0xFFFFFFFF) % 251)
        s = lcg(s)
        b.append(((s >> 33) & 0xFFFFFFFF) % 251)
    h = 0xCBF29CE484222325
    for i in range(dim):
        linha = a[i * dim:(i + 1) * dim]
        for j in range(dim):
            col = b[j::dim]
            h = mistura(h, sum(x * y for x, y in zip(linha, col)))
    return h


def tabela_hash(v):
    distintas = set(v)
    achadas = sum(1 for k in v if (k ^ 1) in distintas)
    return (len(distintas) * 1000003 + achadas) & M64


def crivo(limite):
    c = bytearray(limite + 1)
    i = 2
    while i * i <= limite:
        if not c[i]:
            c[i * i::i] = b"\x01" * len(range(i * i, limite + 1, i))
        i += 1
    primos = [k for k in range(2, limite + 1) if not c[k]]
    h = mistura(0xCBF29CE484222325, len(primos))
    return mistura(h, sum(primos) & M64)


def checksum(n):
    orig = preencher(n, SEMENTE)
    ordenado = sorted(orig)
    h_sort = resumo(ordenado)
    h_ins = resumo(sorted(orig[:min(n, LIMITE_INSERCAO)]))
    conj = set(ordenado)
    achados = sum(1 for i in range(0, n, 7) if orig[i] in conj)
    h = 0xCBF29CE484222325
    for x in (h_sort, h_ins, achados, matriz(160, SEMENTE + 1), tabela_hash(orig), crivo(2 * n)):
        h = mistura(h, x)
    return h


if __name__ == "__main__":
    tamanhos = [int(a) for a in sys.argv[1:]] or [2000000]
    destino = Path(__file__).with_name("esperado.json")
    dados = {}
    if destino.exists():
        dados = json.loads(destino.read_text(encoding="utf-8"))
    for n in tamanhos:
        dados[str(n)] = "%016x" % checksum(n)
        print(n, dados[str(n)])
    destino.write_text(json.dumps(dados, indent=2) + "\n", encoding="utf-8")
