/* SPDX-License-Identifier: MIT OR Apache-2.0 */
/*
 * term.c — `term.size`, `term.raw` and `term.read` (ADR-0166).
 *
 * The raw mode is process-wide termios state. Restore runs from `atexit` (normal
 * return, `os.exit`, panic) and from SIGTERM/SIGHUP/SIGQUIT handlers; the app also
 * calls `term.raw(false)` in its own `finally`. `read` returns raw bytes: NULL is
 * timeout, an empty `LoxBytes` is EOF, non-empty is data (possibly partial).
 *
 * Signatures come from `kernel_gen.h`; never edit that header by hand.
 */
#include "lox_runtime.h"
#include "kernel_gen.h"

#include <errno.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <unistd.h>

static struct termios saved_termios;
static int raw_active = 0;
static int cleanup_installed = 0;

static void restore_terminal(void) {
    if (!raw_active) {
        return;
    }
    raw_active = 0;
    (void)tcsetattr(STDIN_FILENO, TCSAFLUSH, &saved_termios);
}

static void on_signal(int signal_number) {
    restore_terminal();
    signal(signal_number, SIG_DFL);
    raise(signal_number);
}

static void install_cleanup(void) {
    if (cleanup_installed) {
        return;
    }
    cleanup_installed = 1;
    (void)atexit(restore_terminal);
    const int signals[] = {SIGTERM, SIGHUP, SIGQUIT};
    for (size_t index = 0; index < sizeof signals / sizeof signals[0]; index++) {
        struct sigaction action;
        memset(&action, 0, sizeof action);
        action.sa_handler = on_signal;
        sigemptyset(&action.sa_mask);
        (void)sigaction(signals[index], &action, NULL);
    }
}

/* `term.size() -> List[Int]`: `[columns, rows]`; `[0, 0]` outside a terminal. */
void *lox_term_size(void) {
    struct winsize window;
    int64_t columns = 0;
    int64_t rows = 0;
    if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &window) == 0) {
        columns = (int64_t)window.ws_col;
        rows = (int64_t)window.ws_row;
    }
    void *list = lox_list_new();
    lox_list_push(list, 1, columns);
    lox_list_push(list, 1, rows);
    return list;
}

/* `term.raw(enabled)`: idempotent; failure is a catchable R1000. */
void lox_term_raw(int32_t enabled, int32_t line, int32_t column) {
    if (enabled) {
        if (raw_active) {
            return;
        }
        if (tcgetattr(STDIN_FILENO, &saved_termios) != 0) {
            lox_panic(line, column, "R1000", "term.raw() requires a terminal.");
            return;
        }
        struct termios raw = saved_termios;
        raw.c_iflag &= ~(BRKINT | ICRNL | INPCK | ISTRIP | IXON);
        raw.c_oflag &= ~OPOST;
        raw.c_cflag |= CS8;
        raw.c_lflag &= ~(ECHO | ICANON | IEXTEN | ISIG);
        raw.c_cc[VMIN] = 0;
        raw.c_cc[VTIME] = 0;
        if (tcsetattr(STDIN_FILENO, TCSAFLUSH, &raw) != 0) {
            lox_panic(line, column, "R1000", "term.raw() requires a terminal.");
            return;
        }
        raw_active = 1;
        install_cleanup();
        return;
    }
    restore_terminal();
}

/* `term.read(timeoutMs, maxBytes)`: NULL timeout, empty EOF, non-empty data. */
void *lox_term_read(int64_t timeout_ms, int64_t max_bytes, int32_t line,
                    int32_t column) {
    if (timeout_ms < 0) {
        lox_panic(line, column, "R1000",
                  "term.read() expects a non-negative timeout.");
        return NULL;
    }
    if (max_bytes <= 0) {
        lox_panic(line, column, "R1000",
                  "term.read() expects a positive maxBytes.");
        return NULL;
    }
    struct pollfd descriptor;
    descriptor.fd = STDIN_FILENO;
    descriptor.events = POLLIN;
    descriptor.revents = 0;
    int wait_ms = timeout_ms > INT_MAX ? INT_MAX : (int)timeout_ms;
    int ready;
    do {
        ready = poll(&descriptor, 1, wait_ms);
    } while (ready < 0 && errno == EINTR);
    if (ready == 0) {
        return NULL;
    }
    if (ready < 0) {
        lox_panic(line, column, "R1000", "term.read() failed.");
        return NULL;
    }
    if ((descriptor.revents & (POLLERR | POLLNVAL)) != 0) {
        lox_panic(line, column, "R1000", "term.read() failed.");
        return NULL;
    }
    LoxBytes *bytes = lox_bytes_new(max_bytes);
    ssize_t count;
    do {
        count = read(STDIN_FILENO, bytes->data, (size_t)max_bytes);
    } while (count < 0 && errno == EINTR);
    if (count < 0) {
        if (errno == EAGAIN || errno == EWOULDBLOCK) {
            return NULL;
        }
        lox_panic(line, column, "R1000", "term.read() failed.");
        return NULL;
    }
    bytes->len = (int64_t)count;
    return bytes;
}
