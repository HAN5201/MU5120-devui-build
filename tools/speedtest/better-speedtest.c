/* better-speedtest — minimal U50 Pro speed test replacement.
 *
 * The open-source zwrt-devui calls /data/plugins/better-speedtest/better-speedtest
 * with `test --json --src <src> --dur <sec> [--no-upload|--no-download]` and
 * parses JSON lines from stdout:
 *   {"phase":"download","mbps":x,"peak":y}
 *   {"phase":"upload","mbps":x,"peak":y}
 *   {"phase":"result","node":..,"source":..,"carrier":..,"city":..,
 *    "dl_avg":..,"dl_peak":..,"ul_avg":..,"ul_peak":..,"ping":..,"jitter":..}
 *   {"phase":"error","msg":..}
 *
 * It talks plain HTTP to speed.cloudflare.com (port 80) so no TLS/curl is needed
 * on the device. Build: zig cc -target arm-linux-musleabihf -O2 -static.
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
        struct timeval tv = { 5, 0 };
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

/* Read the HTTP response, skipping headers; return bytes of body in the window. */
static int download_once(double secs, double *mbps_out, double *peak_out)
{
    int fd = connect_host();
    if (fd < 0) return -1;
    char req[256];
    snprintf(req, sizeof req,
             "GET /__down?bytes=200000000 HTTP/1.1\r\nHost: %s\r\nUser-Agent: better-speedtest/1.0\r\nAccept: */*\r\nConnection: close\r\n\r\n",
             HOST);
    if (send_all(fd, req, strlen(req)) != 0) { close(fd); return -1; }

    char buf[65536];
    size_t total = 0, header = 0;
    int in_body = 0;
    double t0 = now_s();
    double peak = 0.0, last = t0;
    unsigned long win = 0;
    double sum = 0.0;
    int wins = 0;
    int dbg = getenv("BST_DEBUG") != NULL;
    char first[512];
    size_t first_n = 0;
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
        if (dbg) fprintf(stderr, "dbg recv=%zd in_body=%d header=%zu\n", r, in_body, header);
        if (r <= 0) break;
        if (!in_body && first_n < sizeof first) {
            size_t c = (size_t)r < sizeof first - first_n ? (size_t)r : sizeof first - first_n;
            memcpy(first + first_n, buf, c);
            first_n += c;
            if (first_n >= sizeof first) first_n = sizeof first - 1;
        }
        size_t chunk = (size_t)r;
        if (!in_body) {
            if (header + chunk <= sizeof buf) {
                /* look for end of headers inside this chunk (simple scan) */
                for (size_t i = 0; i + 4 <= chunk; i++) {
                    if (buf[i] == '\r' && buf[i+1] == '\n' && buf[i+2] == '\r' && buf[i+3] == '\n') {
                        size_t body = chunk - (i + 4);
                        in_body = 1;
                        chunk = body;
                        break;
                    }
                }
            }
            if (!in_body) { header += (size_t)r; if (header > 8192) break; continue; }
        }
        total += chunk;
        win += chunk;
        double tn2 = now_s();
        if (tn2 - last >= 1.0) {
            double m = (double)win * 8.0 / 1e6 / (tn2 - last);
            if (m > peak) peak = m;
            printf("{\"phase\":\"download\",\"mbps\":%.2f,\"peak\":%.2f}\n", m, peak);
            fflush(stdout);
            sum += m; wins++;
            last = tn2; win = 0;
        }
    }
    close(fd);
    if (dbg) {
        first[first_n] = 0;
        fprintf(stderr, "dbg first=%s\n", first);
        fprintf(stderr, "dbg total=%zu wins=%d\n", total, wins);
    }
    if (wins == 0 && total > 0) {
        double el = now_s() - t0;
        if (el < 0.001) el = 0.001;
        double m = (double)total * 8.0 / 1e6 / el;
        *mbps_out = m;
        *peak_out = m;
        return 0;
    }
    *mbps_out = wins ? sum / wins : 0.0;
    *peak_out = peak;
    return total > 0 || wins > 0 ? 0 : -1;
}

static int upload_once(double secs, double *mbps_out, double *peak_out)
{
    int fd = connect_host();
    if (fd < 0) return -1;
    const size_t BODY = 32 * 1024 * 1024;
    char hdr[256];
    snprintf(hdr, sizeof hdr,
             "POST /__up HTTP/1.1\r\nHost: %s\r\nUser-Agent: better-speedtest/1.0\r\nContent-Type: application/octet-stream\r\nContent-Length: %zu\r\nConnection: close\r\n\r\n",
             HOST, BODY);
    if (send_all(fd, hdr, strlen(hdr)) != 0) { close(fd); return -1; }

    static char chunk[65536];
    memset(chunk, 'A' + 3, sizeof chunk);
    size_t sent = 0;
    double t0 = now_s(), peak = 0.0, last = t0, sum = 0.0;
    unsigned long win = 0;
    int wins = 0;
    while (sent < BODY) {
        double tn = now_s();
        if (tn - t0 >= secs) break;
        ssize_t w = send(fd, chunk, sizeof chunk, MSG_NOSIGNAL);
        if (w <= 0) break;
        sent += (size_t)w;
        win += (size_t)w;
        double tn2 = now_s();
        if (tn2 - last >= 1.0) {
            double m = (double)win * 8.0 / 1e6 / (tn2 - last);
            if (m > peak) peak = m;
            printf("{\"phase\":\"upload\",\"mbps\":%.2f,\"peak\":%.2f}\n", m, peak);
            fflush(stdout);
            sum += m; wins++;
            last = tn2; win = 0;
        }
    }
    close(fd);
    *mbps_out = wins ? sum / wins : 0.0;
    *peak_out = peak;
    return sent > 0 ? 0 : -1;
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
            for (int i = 1; i < n; i++) jsum += samples[i] > samples[i-1] ? samples[i] - samples[i-1] : samples[i-1] - samples[i];
            jitter = n > 1 ? jsum / (n - 1) : 0.0;
        }
    }

    double dl_avg = 0.0, dl_peak = 0.0, ul_avg = 0.0, ul_peak = 0.0;
    int failed = 0;
    if (!no_dl) {
        if (download_once(g_dur / (no_ul ? 1.0 : 2.0), &dl_avg, &dl_peak) != 0) failed = 1;
    }
    if (!failed && !no_ul) {
        if (upload_once(no_dl ? g_dur : g_dur / 2.0, &ul_avg, &ul_peak) != 0) failed = 1;
    }
    if (failed && dl_avg == 0.0 && ul_avg == 0.0) {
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
