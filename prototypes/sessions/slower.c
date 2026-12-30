/* Makes processors as slow as those of another computer: takes a share of each, evenly, before anything else may run.
   cc -O2 -o slower prototypes/sessions/slower.c && sudo ./slower 0.55 0,1      needs Linux and root */
#define _GNU_SOURCE
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define PERIOD 500000L /* ns: short against a tick of 10 ms and its work of about 1 ms */
static double share;
static long now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000L + t.tv_nsec; }
static void *take(void *cpu) {
  cpu_set_t s; CPU_ZERO(&s); CPU_SET((long)cpu, &s);
  struct sched_param p = {.sched_priority = 50};
  if (pthread_setaffinity_np(pthread_self(), sizeof s, &s) || pthread_setschedparam(pthread_self(), SCHED_FIFO, &p)) { fprintf(stderr, "slower: needs root\n"); exit(1); }
  for (long at = now();; at += PERIOD) {
    long until = at + (long)(share * PERIOD);
    while (now() < until) __builtin_ia32_pause();
    struct timespec t = {(at + PERIOD) / 1000000000L, (at + PERIOD) % 1000000000L};
    clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &t, NULL);
  }
}
int main(int n, char **a) {
  if (n != 3 || (share = atof(a[1])) < 0 || share > 0.9) return fprintf(stderr, "slower SHARE CPU,CPU\n"), 1;
  pthread_t t;
  for (char *c = strtok(a[2], ","); c; c = strtok(NULL, ",")) pthread_create(&t, NULL, take, (void *)atol(c));
  pthread_join(t, NULL);
}
