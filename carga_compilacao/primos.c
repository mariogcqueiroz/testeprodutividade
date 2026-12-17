#include <stdlib.h>
#include "carga.h"

/* Crivo de Eratostenes ate limite (inclusive): quantidade de primos e soma deles. */
uint64_t crivo(size_t limite)
{
    unsigned char *composto = calloc(limite + 1, 1);
    if (!composto) return 0;
    for (size_t i = 2; i * i <= limite; i++)
        if (!composto[i])
            for (size_t j = i * i; j <= limite; j += i)
                composto[j] = 1;
    uint64_t qtd = 0, soma = 0;
    for (size_t i = 2; i <= limite; i++)
        if (!composto[i]) { qtd++; soma += i; }
    free(composto);
    return resumo_mistura(resumo_mistura(resumo_inicial(), qtd), soma);
}
