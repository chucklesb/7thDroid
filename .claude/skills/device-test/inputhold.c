/* Hold the device's touchscreen and pad so nobody can disturb a test by touching them.
 *
 *   inputhold SECONDS NAME...
 *
 * Opens every input device whose name contains one of the NAMEs (see /proc/bus/input/devices) and takes
 * exclusive ownership of it (EVIOCGRAB): Android and DroidDeck stop receiving its events. It drains the
 * events until SECONDS pass or it gets SIGTERM/SIGINT, then exits. The kernel drops a grab when its file
 * closes, so a killed or crashed holder never leaves the device locked. Prints one line per held device
 * and a final count of the events it swallowed. Needs root. Built static for arm64 by build_inputhold.sh.
 */
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define MAX_HELD 16
static volatile sig_atomic_t stop;
static void on_signal(int sig) { (void)sig; stop = 1; }

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: inputhold SECONDS NAME...\n");
        return 2;
    }
    int seconds = atoi(argv[1]);
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_signal;
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGHUP, &sa, NULL);

    FILE *list = fopen("/proc/bus/input/devices", "r");
    if (!list) { perror("/proc/bus/input/devices"); return 1; }
    struct pollfd held[MAX_HELD];
    int nheld = 0;
    char line[512], name[512] = "";
    while (fgets(line, sizeof line, list)) {
        if (!strncmp(line, "N: Name=\"", 9)) {
            snprintf(name, sizeof name, "%s", line + 9);
            char *quote = strrchr(name, '"');
            if (quote) *quote = 0;
        } else if (!strncmp(line, "H: Handlers=", 12)) {
            char *event = strstr(line, "event");
            int wanted = 0;
            for (int i = 2; i < argc; i++) if (strstr(name, argv[i])) wanted = 1;
            if (!event || !wanted || nheld == MAX_HELD) continue;
            char path[64];
            snprintf(path, sizeof path, "/dev/input/event%d", atoi(event + 5));
            int fd = open(path, O_RDONLY | O_NONBLOCK);
            if (fd < 0 || ioctl(fd, EVIOCGRAB, (void *)1) < 0) {
                fprintf(stderr, "cannot hold %s (%s): %s\n", path, name, strerror(errno));
                if (fd >= 0) close(fd);
                continue;
            }
            held[nheld].fd = fd;
            held[nheld].events = POLLIN;
            nheld++;
            printf("held %s %s\n", path, name);
        }
    }
    fclose(list);
    fflush(stdout);
    if (!nheld) { fprintf(stderr, "no input device held\n"); return 1; }

    long swallowed = 0;
    time_t end = time(NULL) + seconds;
    while (!stop && time(NULL) < end) {
        if (poll(held, nheld, 500) <= 0) continue;
        for (int i = 0; i < nheld; i++) {
            struct input_event ev[64];
            ssize_t n;
            while ((n = read(held[i].fd, ev, sizeof ev)) > 0) swallowed += n / sizeof ev[0];
        }
    }
    printf("released %d devices, swallowed %ld events\n", nheld, swallowed);
    return 0;
}
