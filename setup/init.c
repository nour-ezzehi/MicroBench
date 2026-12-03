/* Minimal guest init for the Firecracker microVM workload.
 *
 * The kernel connects fd 0/1/2 of init to /dev/console; Firecracker exposes
 * that console on stdout, which the harness captures.  Writing the token is
 * the first thing the guest does, so the observed time is dominated by the
 * runtime's launch path rather than by application logic.
 */
#include <unistd.h>

int main(void)
{
    const char ready[] = "IGNITE-BENCH-READY\n";
    ssize_t ignored = write(1, ready, sizeof(ready) - 1);
    (void)ignored;
    for (;;) {
        pause();
    }
}
