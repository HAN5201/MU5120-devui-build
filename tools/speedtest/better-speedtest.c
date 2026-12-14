/* better-speedtest — minimal U50 Pro speed test replacement.
 *
 * zwrt-devui calls /data/plugins/better-speedtest/better-speedtest with
 * `test --json --src <src> --dur <sec> [--no-upload|--no-download]` and parses
 * JSON lines from stdout:
 *   {"phase":"start","msg":..}
 *   {"phase":"download","mbps":x,"peak":y}
 *   {"phase":"upload","mbps":x,"peak":y}
 *   {"phase":"result",...,"dl_avg":..,"dl_peak":..,"ul_avg":..,"ul_peak":..,
 *    "ping":..,"jitter":..}
 *   {"phase":"error","msg":..}
 *
 * Uses plain HTTP to speed.cloudflare.com (port 80): 10 MB chunks
 * (/__down?bytes=10000000 and POST /__up); larger sizes are rejected with 403.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

static const char *HOST = "speed.cloudflare.com";
static int g_dur = 10;
static size_t g_dl_total = 0, g_ul_total = 0;

static double now_s(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

static int connect_host(void)
{
    struct addrinfo hints, *res = NULL, *p;
    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    if (getaddrinfo(HOST, "80", &hints, &res) != 0 || !res)
        return -1;
    int fd = -1;
    for (p = res; p; p = p->ai_next) {
        fd = socket(p->ai_family, p->ai_socktype, p->ai_protocol);
        if (fd < 0) continue;
        struct timeval tv = { 4, 0 };
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
        if (connect(fd, p->ai_addr, p->ai_addrlen) == 0) break;
        close(fd);
        fd = -1;
    }
    freeaddrinfo(res);
    if (fd >= 0) {
        int one = 1;
        setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
    }
    return fd;
}

static int send_all(int fd, const char *buf, size_t n)
{
    size_t off = 0;
    while (off < n) {
        ssize_t w = send(fd, buf + off, n - off, MSG_NOSIGNAL);
        if (w <= 0) return -1;
        off += (size_t)w;
    }
    return 0;
}

/* One 10 MB download, counting body bytes for up to remaining seconds. */
static void download_chunk(double secs, double *sum, double *peak, int *wins,
                           double *last, unsigned long *win, double t0)
{
    int fd = connect_host();
    if (fd < 0) return;
    char req[256];
    snprintf(req, sizeof req,
             "GET /__down?bytes=10000000 HTTP/1.1\r\nHost: %s\r\nUser-Agent: better-speedtest/1.0\r\nAccept: */*\r\nConnection: close\r\n\r\n",
             HOST);
    if (send_all(fd, req, strlen(req)) != 0) { close(fd); return; }

    char buf[65536];
    size_t header = 0;
    int in_body = 0;
    for (;;) {
        double tn = now_s();
        if (tn - t0 >= secs) break;
        struct timeval tv = { 0, 300000 };
        fd_set rf;
        FD_ZERO(&rf);
        FD_SET(fd, &rf);
        if (select(fd + 1, &rf, NULL, NULL, &tv) <= 0)
            continue;
        ssize_t r = recv(fd, buf, sizeof buf, 0);
        if (r <= 0) break;
        size_t chunk = (size_t)r;
        if (!in_body) {
            int found = 0;
            for (size_t i = 0; i + 4 <= chunk; i++) {
                if (buf[i] == '\r' && buf[i+1] == '\n' && buf[i+2] == '\r' && buf[i+3] == '\n') {
                    chunk = chunk - (i + 4);
                    in_body = 1;
                    found = 1;
                    break;
                }
            }
            if (!found) {
                header += (size_t)r;
                if (header > 8192) break;
                continue;
            }
        }
        g_dl_total += chunk;
        *win += chunk;
        double tn2 = now_s();
        if (tn2 - *last >= 1.0) {
            double m = (double)*win * 8.0 / 1e6 / (tn2 - *last);
            if (m > *peak) *peak = m;
            *sum += m; (*wins)++;
            printf("{\"phase\":\"download\",\"mbps\":%.2f,\"peak\":%.2f}\n", m, *peak);
            fflush(stdout);
            *last = tn2;
            *win = 0;
        }
    }
    close(fd);
}

/* One 10 MB upload, counting sent bytes for up to remaining seconds. */
static void upload_chunk(double secs, double *sum, double *peak, int *wins,
                         double *last, unsigned long *win, double t0)
{
    int fd = connect_host();
    if (fd < 0) return;
    const size_t BODY = 10 * 1024 * 1024;
    char hdr[256];
    snprintf(hdr, sizeof hdr,
             "POST /__up HTTP/1.1\r\nHost: %s\r\nUser-Agent: better-speedtest/1.0\r\nContent-Type: application/octet-stream\r\nContent-Length: %zu\r\nConnection: close\r\n\r\n",
             HOST, BODY);
    if (send_all(fd, hdr, strlen(hdr)) != 0) { close(fd); return; }

    static char chunk[65536];
    memset(chunk, 'A', sizeof chunk);
    size_t sent = 0;
    while (sent < BODY) {
        double tn = now_s();
        if (tn - t0 >= secs) break;
        ssize_t w = send(fd, chunk, sizeof chunk, MSG_NOSIGNAL);
        if (w <= 0) break;
        sent += (size_t)w;
        g_ul_total += (size_t)w;
        *win += (size_t)w;
        double tn2 = now_s();
        if (tn2 - *last >= 1.0) {
            double m = (double)*win * 8.0 / 1e6 / (tn2 - *last);
            if (m > *peak) *peak = m;
            *sum += m; (*wins)++;
            printf("{\"phase\":\"upload\",\"mbps\":%.2f,\"peak\":%.2f}\n", m, *peak);
            fflush(stdout);
            *last = tn2;
            *win = 0;
        }
    }
    close(fd);
}

static int ping_once(double *ms_out)
{
    double t0 = now_s();
    int fd = connect_host();
    if (fd < 0) return -1;
    close(fd);
    *ms_out = (now_s() - t0) * 1000.0;
    return 0;
}

int main(int argc, char **argv)
{
    int no_dl = 0, no_ul = 0;
    const char *src = "cnspeed";
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--dur") && i + 1 < argc) g_dur = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--src") && i + 1 < argc) src = argv[++i];
        else if (!strcmp(argv[i], "--no-upload")) no_ul = 1;
        else if (!strcmp(argv[i], "--no-download")) no_dl = 1;
    }
    if (g_dur < 1) g_dur = 1;
    if (g_dur > 30) g_dur = 30;

    printf("{\"phase\":\"start\",\"msg\":\"正在测速\"}\n");
    fflush(stdout);

    double ping = 0.0, jitter = 0.0;
    {
        double samples[4];
        int n = 0;
        for (int i = 0; i < 4; i++) {
            double ms;
            if (ping_once(&ms) == 0) samples[n++] = ms;
        }
        if (n) {
            double sum = 0.0;
            for (int i = 0; i < n; i++) sum += samples[i];
            ping = sum / n;
            double jsum = 0.0;
            for (int i = 1; i < n; i++)
                jsum += samples[i] > samples[i-1] ? samples[i] - samples[i-1] : samples[i-1] - samples[i];
            jitter = n > 1 ? jsum / (n - 1) : 0.0;
        }
    }

    double dl_avg = 0.0, dl_peak = 0.0, ul_avg = 0.0, ul_peak = 0.0;
    int dl_wins = 0, ul_wins = 0;
    double dl_secs = no_ul ? (double)g_dur : g_dur / 2.0;
    double ul_secs = no_dl ? (double)g_dur : (double)g_dur - dl_secs;
    if (dl_secs < 2.0) dl_secs = 2.0;
    if (ul_secs < 2.0) ul_secs = 2.0;

    if (!no_dl) {
        double t0 = now_s(), last = t0, sum = 0.0, peak = 0.0;
        unsigned long win = 0;
        double end = t0 + dl_secs;
        while (now_s() < end) {
            double rem = end - now_s();
            if (rem < 0.2) break;
            download_chunk(end, &sum, &peak, &dl_wins, &last, &win, t0);
        }
        dl_avg = dl_wins ? sum / dl_wins : 0.0;
        dl_peak = peak;
    }
    if (!no_ul) {
        double t0 = now_s(), last = t0, sum = 0.0, peak = 0.0;
        unsigned long win = 0;
        double end = t0 + ul_secs;
        while (now_s() < end) {
            double rem = end - now_s();
            if (rem < 0.2) break;
            upload_chunk(end, &sum, &peak, &ul_wins, &last, &win, t0);
        }
        ul_avg = ul_wins ? sum / ul_wins : 0.0;
        ul_peak = peak;
    }

    if (g_dl_total == 0 && g_ul_total == 0) {
        printf("{\"phase\":\"error\",\"msg\":\"无法连接测速服务器\"}\n");
        fflush(stdout);
        return 1;
    }
    printf("{\"phase\":\"result\",\"node\":\"speed.cloudflare.com\",\"source\":\"%s\",\"carrier\":\"\",\"city\":\"\","
           "\"dl_avg\":%.2f,\"dl_peak\":%.2f,\"ul_avg\":%.2f,\"ul_peak\":%.2f,\"ping\":%.0f,\"jitter\":%.1f,\"ul_msg\":\"\"}\n",
           src, dl_avg, dl_peak, ul_avg, ul_peak, ping, jitter);
    fflush(stdout);
    return 0;
}
