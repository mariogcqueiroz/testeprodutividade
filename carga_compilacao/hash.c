#include <stdlib.h>
#include "carga.h"

#define VAZIO 0xFFFFFFFFu

/* Tabela com enderecamento aberto: insere todas as chaves, depois consulta v[i]^1. */
uint64_t tabela_hash(const uint32_t *v, size_t n)
{
    size_t cap = 1;
    int bits = 0;
    while (cap < 2 * n) { cap <<= 1; bits++; }
    if (bits == 0) return 0;
    uint32_t *t = malloc(cap * sizeof *t);
    if (!t) return 0;
    for (size_t i = 0; i < cap; i++) t[i] = VAZIO;
    size_t mascara = cap - 1;
    uint64_t distintas = 0, achadas = 0;
    for (size_t i = 0; i < n; i++) {
        uint32_t k = v[i];
        size_t p = (size_t)((k * 2654435761u) >> (32 - bits)) & mascara;
        while (t[p] != VAZIO && t[p] != k) p = (p + 1) & mascara;
        if (t[p] == VAZIO) { t[p] = k; distintas++; }
    }
    for (size_t i = 0; i < n; i++) {
        uint32_t k = v[i] ^ 1u;
        size_t p = (size_t)((k * 2654435761u) >> (32 - bits)) & mascara;
        while (t[p] != VAZIO && t[p] != k) p = (p + 1) & mascara;
        if (t[p] == k) achadas++;
    }
    free(t);
    return distintas * 1000003u + achadas;
}
