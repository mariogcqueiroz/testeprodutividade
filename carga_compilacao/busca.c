#include "carga.h"

size_t busca_binaria(const uint32_t *v, size_t n, uint32_t x)
{
    size_t lo = 0, hi = n;
    while (lo < hi) {
        size_t m = lo + (hi - lo) / 2;
        if (v[m] < x) lo = m + 1;
        else hi = m;
    }
    return (lo < n && v[lo] == x) ? lo : (size_t)-1;
}
