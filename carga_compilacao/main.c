/* Carga de trabalho do circuito: ordena vetores com 4 algoritmos, busca, multiplica matrizes,
 * usa uma tabela hash e um crivo. Imprime um resumo (checksum) que independe da arquitetura.
 * Uso: carga [n]    (n = tamanho do vetor, padrao 2000000)
 */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "carga.h"

#define N_PADRAO 2000000u
#define LIMITE_INSERCAO 20000u
#define SEMENTE 12345u

uint64_t lcg_next(uint64_t *estado)
{
    *estado = *estado * 6364136223846793005ULL + 1442695040888963407ULL;
    return *estado;
}

void preencher(uint32_t *v, size_t n, uint64_t semente)
{
    uint64_t s = semente;
    for (size_t i = 0; i < n; i++)
        v[i] = (uint32_t)(lcg_next(&s) >> 33);
}

uint64_t resumo_inicial(void)
{
    return 0xcbf29ce484222325ULL;
}

uint64_t resumo_mistura(uint64_t h, uint64_t x)
{
    return (h ^ x) * 0x100000001b3ULL;
}

uint64_t resumo_vetor(const uint32_t *v, size_t n)
{
    uint64_t h = resumo_inicial();
    for (size_t i = 0; i < n; i++)
        h = resumo_mistura(h, v[i]);
    return h;
}

int main(int argc, char **argv)
{
    size_t n = N_PADRAO;
    if (argc > 1) {
        n = (size_t)strtoull(argv[1], NULL, 10);
        if (n < 1000) {
            fprintf(stderr, "n deve ser >= 1000\n");
            return 2;
        }
    }
    uint32_t *orig = malloc(n * sizeof *orig);
    uint32_t *a = malloc(n * sizeof *a);
    uint32_t *aux = malloc(n * sizeof *aux);
    if (!orig || !a || !aux) {
        fprintf(stderr, "sem memoria para n=%zu\n", n);
        return 2;
    }
    preencher(orig, n, SEMENTE);

    memcpy(a, orig, n * sizeof *a);
    ordena_quick(a, n);
    uint64_t h_quick = resumo_vetor(a, n);

    memcpy(a, orig, n * sizeof *a);
    ordena_merge(a, aux, n);
    uint64_t h_merge = resumo_vetor(a, n);

    memcpy(a, orig, n * sizeof *a);
    ordena_heap(a, n);
    uint64_t h_heap = resumo_vetor(a, n);

    size_t m = n < LIMITE_INSERCAO ? n : LIMITE_INSERCAO;
    memcpy(aux, orig, m * sizeof *aux);
    ordena_insercao(aux, m);
    uint64_t h_ins = resumo_vetor(aux, m);

    if (h_quick != h_merge || h_quick != h_heap) {
        printf("FALHA ordenacoes divergem quick=%016" PRIx64 " merge=%016" PRIx64 " heap=%016" PRIx64 "\n",
               h_quick, h_merge, h_heap);
        return 1;
    }

    /* a esta ordenado (heapsort): busca um de cada 7 elementos do vetor original */
    uint64_t achados = 0;
    for (size_t i = 0; i < n; i += 7)
        if (busca_binaria(a, n, orig[i]) != (size_t)-1)
            achados++;

    uint64_t h_mat = matriz_produto(160, SEMENTE + 1);
    uint64_t h_hash = tabela_hash(orig, n);
    uint64_t h_crivo = crivo(2 * n);

    uint64_t h = resumo_inicial();
    h = resumo_mistura(h, h_quick);
    h = resumo_mistura(h, h_ins);
    h = resumo_mistura(h, achados);
    h = resumo_mistura(h, h_mat);
    h = resumo_mistura(h, h_hash);
    h = resumo_mistura(h, h_crivo);

    printf("CHECKSUM=%016" PRIx64 " N=%zu\n", h, n);
    free(orig); free(a); free(aux);
    return 0;
}
