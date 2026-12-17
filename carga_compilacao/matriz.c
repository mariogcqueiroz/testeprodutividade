#include <stdlib.h>
#include "carga.h"

/* Produto de duas matrizes dim x dim de inteiros pequenos, acumulando em 64 bits. */
uint64_t matriz_produto(size_t dim, uint64_t semente)
{
    uint64_t s = semente;
    uint32_t *a = malloc(dim * dim * sizeof *a);
    uint32_t *b = malloc(dim * dim * sizeof *b);
    uint64_t *c = calloc(dim * dim, sizeof *c);
    if (!a || !b || !c) {
        free(a); free(b); free(c);
        return 0;
    }
    for (size_t i = 0; i < dim * dim; i++) {
        a[i] = (uint32_t)(lcg_next(&s) >> 33) % 251u;
        b[i] = (uint32_t)(lcg_next(&s) >> 33) % 251u;
    }
    for (size_t i = 0; i < dim; i++)
        for (size_t k = 0; k < dim; k++) {
            uint64_t aik = a[i * dim + k];
            for (size_t j = 0; j < dim; j++)
                c[i * dim + j] += aik * b[k * dim + j];
        }
    uint64_t h = resumo_inicial();
    for (size_t i = 0; i < dim * dim; i++)
        h = resumo_mistura(h, c[i]);
    free(a); free(b); free(c);
    return h;
}
