#ifndef OPTCERT_HARNESS_H
#define OPTCERT_HARNESS_H

#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sched.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <linux/perf_event.h>
#include <x86intrin.h>

static inline void pin_core0(void) {
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(0, &set);
    (void)sched_setaffinity(0, sizeof(set), &set);
}

typedef struct {
    int fd_cyc;
    int fd_ins;
    int ok;
} pmu_t;

static inline pmu_t pmu_open(void) {
    pmu_t p = { -1, -1, 0 };
    struct perf_event_attr pe;
    memset(&pe, 0, sizeof(pe));
    pe.type = PERF_TYPE_HARDWARE;
    pe.size = sizeof(pe);
    pe.disabled = 1;
    pe.exclude_kernel = 1;
    pe.exclude_hv = 1;

    pe.config = PERF_COUNT_HW_CPU_CYCLES;
    p.fd_cyc = (int)syscall(__NR_perf_event_open, &pe, 0, -1, -1, 0);
    if (p.fd_cyc < 0) return p;

    pe.config = PERF_COUNT_HW_INSTRUCTIONS;
    p.fd_ins = (int)syscall(__NR_perf_event_open, &pe, 0, -1, p.fd_cyc, 0);
    if (p.fd_ins < 0) {
        close(p.fd_cyc);
        p.fd_cyc = -1;
        return p;
    }
    p.ok = 1;
    return p;
}

static inline void pmu_start(pmu_t *p) {
    if (!p->ok) return;
    ioctl(p->fd_cyc, PERF_EVENT_IOC_RESET, PERF_IOC_FLAG_GROUP);
    ioctl(p->fd_cyc, PERF_EVENT_IOC_ENABLE, PERF_IOC_FLAG_GROUP);
}

static inline void pmu_stop(pmu_t *p, uint64_t *cycles, uint64_t *insns) {
    if (!p->ok) { *cycles = 0; *insns = 0; return; }
    ioctl(p->fd_cyc, PERF_EVENT_IOC_DISABLE, PERF_IOC_FLAG_GROUP);
    ssize_t r1 = read(p->fd_cyc, cycles, sizeof(*cycles));
    ssize_t r2 = read(p->fd_ins, insns, sizeof(*insns));
    (void)r1; (void)r2;
}

static inline void pmu_close(pmu_t *p) {
    if (p->fd_ins >= 0) close(p->fd_ins);
    if (p->fd_cyc >= 0) close(p->fd_cyc);
}

static inline uint64_t rdtsc_start(void) {
    unsigned int lo, hi;
    __asm__ __volatile__ (
        "lfence\n\t"
        "rdtsc\n\t"
        : "=a"(lo), "=d"(hi)
        :
        : "memory"
    );
    return ((uint64_t)hi << 32) | lo;
}

static inline uint64_t rdtsc_end(void) {
    unsigned int lo, hi, aux;
    __asm__ __volatile__ (
        "rdtscp\n\t"
        "lfence\n\t"
        : "=a"(lo), "=d"(hi), "=c"(aux)
        :
        : "memory"
    );
    return ((uint64_t)hi << 32) | lo;
}

static int cmp_double(const void *a, const void *b) {
    double da = *(const double *)a;
    double db = *(const double *)b;
    return (da > db) - (da < db);
}

static inline double median_d(double *arr, int n) {
    qsort(arr, (size_t)n, sizeof(double), cmp_double);
    return arr[n / 2];
}

static inline uint64_t sm64_next(uint64_t *s) {
    uint64_t z = (*s += 0x9e3779b97f4a7c15ULL);
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
    return z ^ (z >> 31);
}

#define ANTI_DCE_U64(x)  __asm__ __volatile__("" : "+r"(x) : : "memory")
#define ANTI_DCE_M128(x) __asm__ __volatile__("" : "+x"(x) : : "memory")

#endif /* OPTCERT_HARNESS_H */
