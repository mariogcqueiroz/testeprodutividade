#include <string.h>
#include "carga.h"

void ordena_insercao(uint32_t *v, size_t n)
{
    for (size_t i = 1; i < n; i++) {
        uint32_t x = v[i];
        size_t j = i;
        while (j > 0 && v[j - 1] > x) {
            v[j] = v[j - 1];
            j--;
        }
        v[j] = x;
    }
}

static void troca(uint32_t *a, uint32_t *b)
{
    uint32_t t = *a;
    *a = *b;
    *b = t;
}

void ordena_quick(uint32_t *v, size_t n)
{
    while (n > 24) {
        size_t meio = n / 2;
        if (v[0] > v[meio]) troca(&v[0], &v[meio]);
        if (v[0] > v[n - 1]) troca(&v[0], &v[n - 1]);
        if (v[meio] > v[n - 1]) troca(&v[meio], &v[n - 1]);
        uint32_t pivo = v[meio];
        size_t i = 0, j = n - 1;
        for (;;) {
            while (v[i] < pivo) i++;
            while (v[j] > pivo) j--;
            if (i >= j) break;
            troca(&v[i], &v[j]);
            i++;
            j--;
        }
        size_t esq = j + 1;
        /* recursao na menor parte, laco na maior: pilha limitada a O(log n) */
        if (esq < n - esq) {
            ordena_quick(v, esq);
            v += esq;
            n -= esq;
        } else {
            ordena_quick(v + esq, n - esq);
            n = esq;
        }
    }
    ordena_insercao(v, n);
}

static void merge_rec(uint32_t *v, uint32_t *aux, size_t n)
{
    if (n <= 24) {
        ordena_insercao(v, n);
        return;
    }
    size_t m = n / 2;
    merge_rec(v, aux, m);
    merge_rec(v + m, aux, n - m);
    memcpy(aux, v, m * sizeof *v);
    size_t i = 0, j = m, k = 0;
    while (i < m && j < n)
        v[k++] = (aux[i] <= v[j]) ? aux[i++] : v[j++];
    while (i < m)
        v[k++] = aux[i++];
}

void ordena_merge(uint32_t *v, uint32_t *aux, size_t n)
{
    merge_rec(v, aux, n);
}

static void afunda(uint32_t *v, size_t i, size_t n)
{
    for (;;) {
        size_t filho = 2 * i + 1;
        if (filho >= n) return;
        if (filho + 1 < n && v[filho + 1] > v[filho]) filho++;
        if (v[i] >= v[filho]) return;
        troca(&v[i], &v[filho]);
        i = filho;
    }
}

void ordena_heap(uint32_t *v, size_t n)
{
    if (n < 2) return;
    for (size_t i = n / 2; i-- > 0;)
        afunda(v, i, n);
    for (size_t fim = n - 1; fim > 0; fim--) {
        troca(&v[0], &v[fim]);
        afunda(v, 0, fim);
    }
}
