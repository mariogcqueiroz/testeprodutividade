#ifndef CARGA_H
#define CARGA_H

#include <stddef.h>
#include <stdint.h>

/* Gerador congruencial linear: so aritmetica inteira, resultado igual em qualquer arquitetura. */
uint64_t lcg_next(uint64_t *estado);
void preencher(uint32_t *v, size_t n, uint64_t semente);

/* Ordenacao (cada funcao ordena v[0..n) em ordem crescente). */
void ordena_insercao(uint32_t *v, size_t n);
void ordena_quick(uint32_t *v, size_t n);
void ordena_merge(uint32_t *v, uint32_t *aux, size_t n);
void ordena_heap(uint32_t *v, size_t n);

/* Busca binaria: indice de x em v (ordenado) ou (size_t)-1. */
size_t busca_binaria(const uint32_t *v, size_t n, uint32_t x);

/* Nucleos numericos; todos devolvem um resumo de 64 bits. */
uint64_t matriz_produto(size_t dim, uint64_t semente);
uint64_t tabela_hash(const uint32_t *v, size_t n);
uint64_t crivo(size_t limite);

/* Resumo FNV-1a de 64 bits. */
uint64_t resumo_inicial(void);
uint64_t resumo_mistura(uint64_t h, uint64_t x);
uint64_t resumo_vetor(const uint32_t *v, size_t n);

#endif
