/*
 * WIN-RSS READER v1.0 - 100% Pure C (Win32 GUI + WinHTTP)
 * Local Windows Desktop App — Zero External Libraries
 *
 * Features:
 *  - Input box + [Add Feed] button to add custom RSS/Atom URLs (saved to feeds.txt)
 *  - [Load Feed] button to fetch and parse live XML over HTTP/HTTPS via WinHTTP
 *  - Split UI: Feeds List | Headlines List | Article Summary Preview + [Open in Browser]
 */

#define UNICODE
#define _UNICODE
#define WIN32_LEAN_AND_MEAN

#include <windows.h>
#include <winhttp.h>
#include <shellapi.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include <stdbool.h>

/* Control IDs */
enum {
    IDC_URL_EDIT = 101,
    IDC_BTN_ADD,
    IDC_BTN_LOAD,
    IDC_BTN_REMOVE,
    IDC_BTN_OPEN,
    IDC_LIST_FEEDS,
    IDC_LIST_ARTICLES,
    IDC_EDIT_PREVIEW,
    IDC_STATUS_LABEL
};

#define MAX_FEEDS      64
#define MAX_ARTICLES   60
#define MAX_URL_LEN    512
#define MAX_TITLE_LEN  256
#define MAX_DESC_LEN   2048

typedef struct {
    wchar_t name[128];
    wchar_t url[MAX_URL_LEN];
} FeedSource;

typedef struct {
    wchar_t title[MAX_TITLE_LEN];
    wchar_t link[MAX_URL_LEN];
    wchar_t pub_date[96];
    wchar_t summary[MAX_DESC_LEN];
} Article;

/* Global State */
static FeedSource g_feeds[MAX_FEEDS];
static int g_feed_count = 0;

static Article g_articles[MAX_ARTICLES];
static int g_article_count = 0;

static HWND g_hUrlEdit, g_hBtnAdd, g_hBtnLoad, g_hBtnRemove, g_hBtnOpen;
static HWND g_hListFeeds, g_hListArticles, g_hEditPreview, g_hStatus;
static HFONT g_hFontUI, g_hFontBold;

/* =========================================================================
 * FEED PERSISTENCE (feeds.txt)
 * ========================================================================= */

void save_feeds_to_disk(void) {
    FILE *f = _wfopen(L"feeds.txt", L"w, ccs=UTF-8");
    if (!f) return;
    for (int i = 0; i < g_feed_count; i++) {
        fwprintf(f, L"%ls|%ls\n", g_feeds[i].name, g_feeds[i].url);
    }
    fclose(f);
}

void derive_feed_label(const wchar_t *url, wchar_t *out_name, size_t max_len) {
    const wchar_t *p = wcsstr(url, L"://");
    p = p ? (p + 3) : url;
    if (wcsncmp(p, L"www.", 4) == 0) p += 4;

    size_t i = 0;
    while (p[i] && p[i] != L'/' && p[i] != L'?' && i + 1 < max_len) {
        out_name[i] = p[i];
        i++;
    }
    out_name[i] = L'\0';
    if (i == 0) wcscpy_s(out_name, max_len, L"Custom Feed");
}

void add_feed_entry(const wchar_t *name, const wchar_t *url, bool save) {
    if (g_feed_count >= MAX_FEEDS || !url || wcslen(url) < 8) return;
    wcsncpy_s(g_feeds[g_feed_count].name, 128, name, _TRUNCATE);
    wcsncpy_s(g_feeds[g_feed_count].url, MAX_URL_LEN, url, _TRUNCATE);
    g_feed_count++;
    if (save) save_feeds_to_disk();
}

void load_feeds_from_disk(void) {
    g_feed_count = 0;
    FILE *f = _wfopen(L"feeds.txt", L"r, ccs=UTF-8");
    if (f) {
        wchar_t line[1024];
        while (fgetws(line, 1024, f)) {
            size_t len = wcslen(line);
            while (len > 0 && (line[len - 1] == L'\n' || line[len - 1] == L'\r')) {
                line[--len] = L'\0';
            }
            wchar_t *sep = wcschr(line, L'|');
            if (sep) {
                *sep = L'\0';
                add_feed_entry(line, sep + 1, false);
            }
        }
        fclose(f);
    }

    if (g_feed_count == 0) {
        add_feed_entry(L"Ars Technica", L"https://feeds.arstechnica.com/arstechnica/technology-lab", false);
        add_feed_entry(L"Hacker News", L"https://hnrss.org/frontpage", false);
        add_feed_entry(L"BBC Tech", L"https://feeds.bbci.co.uk/news/technology/rss.xml", false);
        add_feed_entry(L"The Verge", L"https://www.theverge.com/rss/index.xml", false);
        save_feeds_to_disk();
    }
}

void refresh_feed_listbox(int select_idx) {
    SendMessageW(g_hListFeeds, LB_RESETCONTENT, 0, 0);
    for (int i = 0; i < g_feed_count; i++) {
        SendMessageW(g_hListFeeds, LB_ADDSTRING, 0, (LPARAM)g_feeds[i].name);
    }
    if (g_feed_count > 0) {
        if (select_idx < 0 || select_idx >= g_feed_count) select_idx = 0;
        SendMessageW(g_hListFeeds, LB_SETCURSEL, select_idx, 0);
    }
}

/* =========================================================================
 * WINHTTP NETWORK FETCHER (SUPPORTS HTTP & HTTPS)
 * ========================================================================= */

char *http_get_utf8(const wchar_t *url, DWORD *out_len) {
    URL_COMPONENTSW uc = {0};
    wchar_t host[256] = {0};
    wchar_t path[1024] = {0};

    uc.dwStructSize = sizeof(uc);
    uc.lpszHostName = host;
    uc.dwHostNameLength = 256;
    uc.lpszUrlPath = path;
    uc.dwUrlPathLength = 1024;

    if (!WinHttpCrackUrl(url, 0, 0, &uc)) {
        return NULL;
    }

    HINTERNET hSession = WinHttpOpen(L"WinRSSReader/1.0",
                                     WINHTTP_ACCESS_TYPE_DEFAULT_PROXY,
                                     WINHTTP_NO_PROXY_NAME,
                                     WINHTTP_NO_PROXY_BYPASS, 0);
    if (!hSession) return NULL;

    WinHttpSetTimeouts(hSession, 8000, 8000, 8000, 10000);

    HINTERNET hConnect = WinHttpConnect(hSession, host, uc.nPort, 0);
    if (!hConnect) {
        WinHttpCloseHandle(hSession);
        return NULL;
    }

    DWORD flags = (uc.nScheme == INTERNET_SCHEME_HTTPS) ? WINHTTP_FLAG_SECURE : 0;
    HINTERNET hRequest = WinHttpOpenRequest(hConnect, L"GET",
                                            path[0] ? path : L"/",
                                            NULL, WINHTTP_NO_REFERER,
                                            WINHTTP_DEFAULT_ACCEPT_TYPES, flags);
    if (!hRequest) {
        WinHttpCloseHandle(hConnect);
        WinHttpCloseHandle(hSession);
        return NULL;
    }

    /* Enable modern TLS protocols */
    DWORD sec_flags = WINHTTP_FLAG_SECURE_PROTOCOL_TLS1_2 | WINHTTP_FLAG_SECURE_PROTOCOL_TLS1_3;
    WinHttpSetOption(hSession, WINHTTP_OPTION_SECURE_PROTOCOLS, &sec_flags, sizeof(sec_flags));

    char *buffer = NULL;
    DWORD total = 0;

    if (WinHttpSendRequest(hRequest, WINHTTP_NO_ADDITIONAL_HEADERS, 0,
                           WINHTTP_NO_REQUEST_DATA, 0, 0, 0) &&
        WinHttpReceiveResponse(hRequest, NULL)) {

        DWORD avail = 0;
        while (WinHttpQueryDataAvailable(hRequest, &avail) && avail > 0) {
            if (total + avail > 4 * 1024 * 1024) break; /* 4 MB safety cap */
            char *next_buf = (char *)realloc(buffer, total + avail + 1);
            if (!next_buf) break;
            buffer = next_buf;

            DWORD read = 0;
            if (WinHttpReadData(hRequest, buffer + total, avail, &read)) {
                total += read;
                buffer[total] = '\0';
            } else {
                break;
            }
        }
    }

    WinHttpCloseHandle(hRequest);
    WinHttpCloseHandle(hConnect);
    WinHttpCloseHandle(hSession);

    if (out_len) *out_len = total;
    return buffer;
}

/* =========================================================================
 * XML / RSS / ATOM PARSER & HTML CLEANER
 * ========================================================================= */

void clean_xml_text(const char *src, size_t len, wchar_t *dst, size_t dst_max) {
    char *tmp = (char *)malloc(len + 1);
    if (!tmp) {
        dst[0] = L'\0';
        return;
    }

    size_t j = 0;
    bool in_tag = false;
    for (size_t i = 0; i < len; i++) {
        /* Strip CDATA wrappers */
        if (i + 9 <= len && strncmp(src + i, "<![CDATA[", 9) == 0) {
            i += 8;
            continue;
        }
        if (i + 3 <= len && strncmp(src + i, "]]>", 3) == 0) {
            i += 2;
            continue;
        }

        char c = src[i];
        if (c == '<') {
            in_tag = true;
            tmp[j++] = ' ';
        } else if (c == '>') {
            in_tag = false;
        } else if (!in_tag) {
            if (c == '&') {
                if (strncmp(src + i, "&amp;", 5) == 0)       { tmp[j++] = '&';  i += 4; }
                else if (strncmp(src + i, "&lt;", 4) == 0)   { tmp[j++] = '<';  i += 3; }
                else if (strncmp(src + i, "&gt;", 4) == 0)   { tmp[j++] = '>';  i += 3; }
                else if (strncmp(src + i, "&quot;", 6) == 0) { tmp[j++] = '"';  i += 5; }
                else if (strncmp(src + i, "&apos;", 6) == 0) { tmp[j++] = '\''; i += 5; }
                else if (strncmp(src + i, "&#39;", 5) == 0)  { tmp[j++] = '\''; i += 4; }
                else if (strncmp(src + i, "&nbsp;", 6) == 0) { tmp[j++] = ' ';  i += 5; }
                else tmp[j++] = c;
            } else if (c == '\r' || c == '\n' || c == '\t') {
                tmp[j++] = ' ';
            } else {
                tmp[j++] = c;
            }
        }
    }
    tmp[j] = '\0';

    /* Collapse consecutive spaces */
    size_t k = 0;
    bool prev_space = true;
    for (size_t i = 0; tmp[i]; i++) {
        if (tmp[i] == ' ') {
            if (!prev_space) tmp[k++] = ' ';
            prev_space = true;
        } else {
            tmp[k++] = tmp[i];
            prev_space = false;
        }
    }
    if (k > 0 && tmp[k - 1] == ' ') k--;
    tmp[k] = '\0';

    MultiByteToWideChar(CP_UTF8, 0, tmp, -1, dst, (int)dst_max);
    free(tmp);
}

bool extract_tag(const char *block, const char *block_end,
                 const char *open_tag, const char *close_tag,
                 wchar_t *out, size_t out_max) {
    const char *s = strstr(block, open_tag);
    if (!s || s >= block_end) return false;
    s += strlen(open_tag);

    /* Advance past attributes if tag opened like <title type="html"> */
    if (open_tag[strlen(open_tag) - 1] != '>') {
        const char *gt = strchr(s, '>');
        if (!gt || gt >= block_end) return false;
        s = gt + 1;
    }

    const char *e = strstr(s, close_tag);
    if (!e || e > block_end) return false;

    clean_xml_text(s, (size_t)(e - s), out, out_max);
    return true;
}

bool extract_atom_href(const char *block, const char *block_end, wchar_t *out, size_t out_max) {
    const char *p = block;
    while ((p = strstr(p, "<link")) != NULL && p < block_end) {
        const char *gt = strchr(p, '>');
        if (!gt || gt > block_end) break;
        const char *href = strstr(p, "href=");
        if (href && href < gt) {
            char quote = href[5];
            if (quote == '"' || quote == '\'') {
                const char *start = href + 6;
                const char *end = strchr(start, quote);
                if (end && end < gt) {
                    clean_xml_text(start, (size_t)(end - start), out, out_max);
                    return true;
                }
            }
        }
        p = gt + 1;
    }
    return false;
}

int parse_feed_xml(const char *xml) {
    g_article_count = 0;
    if (!xml) return 0;

    bool is_atom = (strstr(xml, "<item") == NULL && strstr(xml, "<entry") != NULL);
    const char *item_open  = is_atom ? "<entry" : "<item";
    const char *item_close = is_atom ? "</entry>" : "</item>";

    const char *cursor = xml;
    while (g_article_count < MAX_ARTICLES) {
        const char *start = strstr(cursor, item_open);
        if (!start) break;
        const char *end = strstr(start, item_close);
        if (!end) break;

        Article *art = &g_articles[g_article_count];
        ZeroMemory(art, sizeof(Article));

        if (!extract_tag(start, end, "<title", "</title>", art->title, MAX_TITLE_LEN)) {
            wcscpy_s(art->title, MAX_TITLE_LEN, L"(Untitled Article)");
        }

        if (is_atom) {
            extract_atom_href(start, end, art->link, MAX_URL_LEN);
            extract_tag(start, end, "<updated", "</updated>", art->pub_date, 96);
            if (!extract_tag(start, end, "<summary", "</summary>", art->summary, MAX_DESC_LEN)) {
                extract_tag(start, end, "<content", "</content>", art->summary, MAX_DESC_LEN);
            }
        } else {
            extract_tag(start, end, "<link", "</link>", art->link, MAX_URL_LEN);
            extract_tag(start, end, "<pubDate", "</pubDate>", art->pub_date, 96);
            if (!extract_tag(start, end, "<description", "</description>", art->summary, MAX_DESC_LEN)) {
                extract_tag(start, end, "<content:encoded", "</content:encoded>", art->summary, MAX_DESC_LEN);
            }
        }

        if (art->summary[0] == L'\0') {
            wcscpy_s(art->summary, MAX_DESC_LEN, L"No summary text provided by this feed.");
        }

        g_article_count++;
        cursor = end + strlen(item_close);
    }

    return g_article_count;
}

/* =========================================================================
 * UI ACTIONS & EVENT HANDLERS
 * ========================================================================= */

void show_article_preview(int idx) {
    if (idx < 0 || idx >= g_article_count) {
        SetWindowTextW(g_hEditPreview, L"");
        EnableWindow(g_hBtnOpen, FALSE);
        return;
    }

    const Article *art = &g_articles[idx];
    wchar_t buf[MAX_DESC_LEN + MAX_TITLE_LEN + MAX_URL_LEN + 128];
    swprintf(buf, sizeof(buf) / sizeof(wchar_t),
             L"%ls\r\n"
             L"Published: %ls\r\n"
             L"Link: %ls\r\n"
             L"----------------------------------------------------------------------\r\n"
             L"%ls",
             art->title,
             art->pub_date[0] ? art->pub_date : L"N/A",
             art->link[0] ? art->link : L"(No link)",
             art->summary);

    SetWindowTextW(g_hEditPreview, buf);
    EnableWindow(g_hBtnOpen, art->link[0] != L'\0');
}

void trigger_load_selected_feed(HWND hwnd) {
    int sel = (int)SendMessageW(g_hListFeeds, LB_GETCURSEL, 0, 0);
    if (sel == LB_ERR || sel < 0 || sel >= g_feed_count) {
        SetWindowTextW(g_hStatus, L"Select a feed from the list first.");
        return;
    }

    wchar_t status_msg[512];
    swprintf(status_msg, 512, L"Loading [%ls] (%ls)...", g_feeds[sel].name, g_feeds[sel].url);
    SetWindowTextW(g_hStatus, status_msg);
    EnableWindow(g_hBtnLoad, FALSE);
    UpdateWindow(hwnd);

    DWORD bytes = 0;
    char *xml_data = http_get_utf8(g_feeds[sel].url, &bytes);

    if (!xml_data || bytes == 0) {
        SetWindowTextW(g_hStatus, L"Failed to download feed. Check URL or internet connection.");
        EnableWindow(g_hBtnLoad, TRUE);
        free(xml_data);
        return;
    }

    int count = parse_feed_xml(xml_data);
    free(xml_data);

    SendMessageW(g_hListArticles, LB_RESETCONTENT, 0, 0);
    for (int i = 0; i < count; i++) {
        wchar_t row[MAX_TITLE_LEN + 16];
        swprintf(row, MAX_TITLE_LEN + 16, L"%02d. %ls", i + 1, g_articles[i].title);
        SendMessageW(g_hListArticles, LB_ADDSTRING, 0, (LPARAM)row);
    }

    if (count > 0) {
        SendMessageW(g_hListArticles, LB_SETCURSEL, 0, 0);
        show_article_preview(0);
        swprintf(status_msg, 512, L"Loaded %d articles from %ls (%lu KB).",
                 count, g_feeds[sel].name, (bytes + 1023) / 1024);
    } else {
        show_article_preview(-1);
        swprintf(status_msg, 512, L"Downloaded %lu bytes, but no RSS/Atom items were found.", bytes);
    }

    SetWindowTextW(g_hStatus, status_msg);
    EnableWindow(g_hBtnLoad, TRUE);
}

void handle_add_feed(HWND hwnd) {
    wchar_t url[MAX_URL_LEN] = {0};
    GetWindowTextW(g_hUrlEdit, url, MAX_URL_LEN);

    /* Trim leading/trailing spaces */
    wchar_t *p = url;
    while (*p == L' ' || *p == L'\t') p++;
    size_t len = wcslen(p);
    while (len > 0 && (p[len - 1] == L' ' || p[len - 1] == L'\t')) p[--len] = L'\0';

    if (len == 0) {
        MessageBoxW(hwnd, L"Please enter an RSS or Atom feed URL first.", L"Add Feed", MB_ICONINFORMATION);
        return;
    }

    wchar_t full_url[MAX_URL_LEN];
    if (wcsncmp(p, L"http://", 7) != 0 && wcsncmp(p, L"https://", 8) != 0) {
        swprintf(full_url, MAX_URL_LEN, L"https://%ls", p);
    } else {
        wcscpy_s(full_url, MAX_URL_LEN, p);
    }

    wchar_t label[128];
    derive_feed_label(full_url, label, 128);
    add_feed_entry(label, full_url, true);

    int new_idx = g_feed_count - 1;
    refresh_feed_listbox(new_idx);
    SetWindowTextW(g_hUrlEdit, L"");

    wchar_t msg[256];
    swprintf(msg, 256, L"Added feed '%ls'. Click [Load Feed] or loading now...", label);
    SetWindowTextW(g_hStatus, msg);

    trigger_load_selected_feed(hwnd);
}

void layout_controls(int w, int h) {
    int pad = 12;
    int top_bar_h = 30;
    int status_h = 24;

    /* Top URL bar + Buttons */
    int btn_add_w = 100;
    int btn_load_w = 110;
    int edit_w = w - (pad * 4) - btn_add_w - btn_load_w;
    if (edit_w < 120) edit_w = 120;

    MoveWindow(g_hUrlEdit, pad, pad, edit_w, top_bar_h, TRUE);
    MoveWindow(g_hBtnAdd,  pad * 2 + edit_w, pad, btn_add_w, top_bar_h, TRUE);
    MoveWindow(g_hBtnLoad, pad * 3 + edit_w + btn_add_w, pad, btn_load_w, top_bar_h, TRUE);

    /* Main Content Area */
    int body_y = pad * 2 + top_bar_h;
    int body_h = h - body_y - status_h - pad;
    if (body_h < 150) body_h = 150;

    int left_w = 220;
    int right_x = pad * 2 + left_w;
    int right_w = w - right_x - pad;
    if (right_w < 200) right_w = 200;

    /* Left: Feeds List + Remove Button */
    int rem_h = 28;
    MoveWindow(g_hListFeeds, pad, body_y, left_w, body_h - rem_h - 6, TRUE);
    MoveWindow(g_hBtnRemove, pad, body_y + body_h - rem_h, left_w, rem_h, TRUE);

    /* Right Top: Headlines List */
    int list_h = (int)(body_h * 0.52);
    MoveWindow(g_hListArticles, right_x, body_y, right_w, list_h, TRUE);

    /* Right Bottom: Preview Box + Open in Browser Button */
    int prev_y = body_y + list_h + 8;
    int prev_h = body_h - list_h - 8 - rem_h - 6;
    if (prev_h < 60) prev_h = 60;

    MoveWindow(g_hEditPreview, right_x, prev_y, right_w, prev_h, TRUE);
    MoveWindow(g_hBtnOpen, right_x, prev_y + prev_h + 6, 160, rem_h, TRUE);

    /* Bottom Status Bar */
    MoveWindow(g_hStatus, pad, h - status_h - 4, w - pad * 2, status_h, TRUE);
}

LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
    switch (msg) {
        case WM_CREATE: {
            g_hFontUI = CreateFontW(17, 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE,
                                    DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS,
                                    CLEARTYPE_QUALITY, DEFAULT_PITCH, L"Segoe UI");
            g_hFontBold = CreateFontW(17, 0, 0, 0, FW_SEMIBOLD, FALSE, FALSE, FALSE,
                                      DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS,
                                      CLEARTYPE_QUALITY, DEFAULT_PITCH, L"Segoe UI");

            g_hUrlEdit = CreateWindowExW(WS_EX_CLIENTEDGE, L"EDIT", L"",
                                         WS_CHILD | WS_VISIBLE | ES_AUTOHSCROLL,
                                         0, 0, 0, 0, hwnd, (HMENU)IDC_URL_EDIT, NULL, NULL);
            SendMessageW(g_hUrlEdit, EM_SETCUEBANNER, TRUE, (LPARAM)L"Paste RSS/Atom URL (e.g., https://hnrss.org/newest)...");

            g_hBtnAdd = CreateWindowW(L"BUTTON", L"+ Add Feed",
                                      WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
                                      0, 0, 0, 0, hwnd, (HMENU)IDC_BTN_ADD, NULL, NULL);

            g_hBtnLoad = CreateWindowW(L"BUTTON", L"Load Feed",
                                       WS_CHILD | WS_VISIBLE | BS_DEFPUSHBUTTON,
                                       0, 0, 0, 0, hwnd, (HMENU)IDC_BTN_LOAD, NULL, NULL);

            g_hListFeeds = CreateWindowExW(WS_EX_CLIENTEDGE, L"LISTBOX", NULL,
                                           WS_CHILD | WS_VISIBLE | WS_VSCROLL | LBS_NOTIFY | LBS_NOINTEGRALHEIGHT,
                                           0, 0, 0, 0, hwnd, (HMENU)IDC_LIST_FEEDS, NULL, NULL);

            g_hBtnRemove = CreateWindowW(L"BUTTON", L"Remove Selected Feed",
                                         WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
                                         0, 0, 0, 0, hwnd, (HMENU)IDC_BTN_REMOVE, NULL, NULL);

            g_hListArticles = CreateWindowExW(WS_EX_CLIENTEDGE, L"LISTBOX", NULL,
                                              WS_CHILD | WS_VISIBLE | WS_VSCROLL | LBS_NOTIFY | LBS_NOINTEGRALHEIGHT,
                                              0, 0, 0, 0, hwnd, (HMENU)IDC_LIST_ARTICLES, NULL, NULL);

            g_hEditPreview = CreateWindowExW(WS_EX_CLIENTEDGE, L"EDIT", L"",
                                             WS_CHILD | WS_VISIBLE | WS_VSCROLL | ES_MULTILINE | ES_READONLY,
                                             0, 0, 0, 0, hwnd, (HMENU)IDC_EDIT_PREVIEW, NULL, NULL);

            g_hBtnOpen = CreateWindowW(L"BUTTON", L"Open in Browser",
                                       WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
                                       0, 0, 0, 0, hwnd, (HMENU)IDC_BTN_OPEN, NULL, NULL);
            EnableWindow(g_hBtnOpen, FALSE);

            g_hStatus = CreateWindowW(L"STATIC", L"Ready. Select a feed and click [Load Feed].",
                                      WS_CHILD | WS_VISIBLE | SS_LEFTNOWORDWRAP,
                                      0, 0, 0, 0, hwnd, (HMENU)IDC_STATUS_LABEL, NULL, NULL);

            HWND ctrls[] = {
                g_hUrlEdit, g_hBtnAdd, g_hBtnLoad, g_hListFeeds,
                g_hBtnRemove, g_hListArticles, g_hEditPreview, g_hBtnOpen, g_hStatus
            };
            for (int i = 0; i < 9; i++) {
                SendMessageW(ctrls[i], WM_SETFONT, (WPARAM)g_hFontUI, TRUE);
            }
            SendMessageW(g_hBtnLoad, WM_SETFONT, (WPARAM)g_hFontBold, TRUE);

            load_feeds_from_disk();
            refresh_feed_listbox(0);
            return 0;
        }

        case WM_SIZE:
            layout_controls(LOWORD(lParam), HIWORD(lParam));
            return 0;

        case WM_COMMAND: {
            int id = LOWORD(wParam);
            int code = HIWORD(wParam);

            if (id == IDC_BTN_ADD) {
                handle_add_feed(hwnd);
            } else if (id == IDC_BTN_LOAD) {
                trigger_load_selected_feed(hwnd);
            } else if (id == IDC_BTN_REMOVE) {
                int sel = (int)SendMessageW(g_hListFeeds, LB_GETCURSEL, 0, 0);
                if (sel != LB_ERR && sel >= 0 && sel < g_feed_count) {
                    for (int i = sel; i < g_feed_count - 1; i++) {
                        g_feeds[i] = g_feeds[i + 1];
                    }
                    g_feed_count--;
                    save_feeds_to_disk();
                    refresh_feed_listbox(sel > 0 ? sel - 1 : 0);
                    SetWindowTextW(g_hStatus, L"Removed feed.");
                }
            } else if (id == IDC_BTN_OPEN) {
                int sel = (int)SendMessageW(g_hListArticles, LB_GETCURSEL, 0, 0);
                if (sel != LB_ERR && sel >= 0 && sel < g_article_count && g_articles[sel].link[0]) {
                    ShellExecuteW(hwnd, L"open", g_articles[sel].link, NULL, NULL, SW_SHOWNORMAL);
                }
            } else if (id == IDC_LIST_FEEDS && code == LBN_DBLCLK) {
                trigger_load_selected_feed(hwnd);
            } else if (id == IDC_LIST_ARTICLES && code == LBN_SELCHANGE) {
                int sel = (int)SendMessageW(g_hListArticles, LB_GETCURSEL, 0, 0);
                show_article_preview(sel);
            } else if (id == IDC_LIST_ARTICLES && code == LBN_DBLCLK) {
                int sel = (int)SendMessageW(g_hListArticles, LB_GETCURSEL, 0, 0);
                if (sel != LB_ERR && sel >= 0 && sel < g_article_count && g_articles[sel].link[0]) {
                    ShellExecuteW(hwnd, L"open", g_articles[sel].link, NULL, NULL, SW_SHOWNORMAL);
                }
            }
            return 0;
        }

        case WM_DESTROY:
            DeleteObject(g_hFontUI);
            DeleteObject(g_hFontBold);
            PostQuitMessage(0);
            return 0;
    }
    return DefWindowProcW(hwnd, msg, wParam, lParam);
}

int main(void) {
    HINSTANCE hInstance = GetModuleHandleW(NULL);

    WNDCLASSW wc = {0};
    wc.lpfnWndProc = WndProc;
    wc.hInstance = hInstance;
    wc.hCursor = LoadCursorW(NULL, IDC_ARROW);
    wc.hbrBackground = (HBRUSH)(COLOR_BTNFACE + 1);
    wc.lpszClassName = L"WinRSSReaderClass";

    if (!RegisterClassW(&wc)) {
        MessageBoxW(NULL, L"Failed to register window class.", L"Error", MB_ICONERROR);
        return 1;
    }

    HWND hwnd = CreateWindowW(
        L"WinRSSReaderClass",
        L"RSS Reader (100% C - Win32 + WinHTTP)",
        WS_OVERLAPPEDWINDOW,
        CW_USEDEFAULT, CW_USEDEFAULT,
        980, 640,
        NULL, NULL, hInstance, NULL
    );

    if (!hwnd) {
        MessageBoxW(NULL, L"Failed to create window.", L"Error", MB_ICONERROR);
        return 1;
    }

    ShowWindow(hwnd, SW_SHOWDEFAULT);
    UpdateWindow(hwnd);

    MSG msg;
    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    return (int)msg.wParam;
}