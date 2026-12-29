/* The clock of a test run whose today is another day (SHEKEL_FAKE_TODAY): the machine's own
 * clock, MOVED seconds on.
 *
 * scripts/test.sh builds it for one run, with that run's MOVED, and every program of the run
 * loads it before the C library (LD_PRELOAD): PostgreSQL in its container, pytest, and each
 * program a test starts.  So all of them read one clock, and it runs, as the machine's does.
 *
 * It is linked with no C library, so one file loads under both: the container's (Alpine's musl)
 * and the host's (glibc).  Each holds syscall(), the one function it needs from them.  Only the
 * two clocks that tell the date are moved.  Those that measure a wait are left alone, so a
 * timeout lasts as long as it says.
 *
 * WHAT STAYS ON THE REAL DAY, so a test that reads it beside this clock fails:
 *   - a file's times, which the kernel stamps;
 *   - a program started in an environment without LD_PRELOAD (tests/_child_env.py);
 *   - a program that asks the kernel itself: one linked with no shared library, and any written
 *     in Go, however it is linked (restic, measured 2026-12-28);
 *   - a program in a container a test starts itself.
 * A wait UNTIL a time on the date's clock, not for a length of time, ends at once or not for
 * months: multiprocessing's Semaphore.acquire(timeout=) is one (measured 2026-12-28).
 */
#include <stddef.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

int clock_gettime(clockid_t clock, struct timespec *at)
{
    int failed = (int)syscall(SYS_clock_gettime, clock, at);

    if (!failed && (clock == CLOCK_REALTIME || clock == CLOCK_REALTIME_COARSE))
        at->tv_sec += MOVED;
    return failed;
}

int gettimeofday(struct timeval *restrict at, void *restrict zone)
{
    struct timespec now;
    int failed = clock_gettime(CLOCK_REALTIME, &now);

    (void)zone;
    if (!failed) {
        at->tv_sec = now.tv_sec;
        at->tv_usec = now.tv_nsec / 1000;
    }
    return failed;
}

time_t time(time_t *at)
{
    struct timespec now;

    if (clock_gettime(CLOCK_REALTIME, &now))
        return (time_t)-1;
    if (at != NULL)
        *at = now.tv_sec;
    return now.tv_sec;
}

int timespec_get(struct timespec *at, int base)
{
    return base == TIME_UTC && !clock_gettime(CLOCK_REALTIME, at) ? base : 0;
}
