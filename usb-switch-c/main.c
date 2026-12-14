/* USB 切换器 -> 显示器信号源自动联动 (纯 Win32 C 版)
 * 无第三方依赖, 编译后单 exe ~100KB
 *
 * 原理: 键鼠被 USB 切换器切走时, 原电脑仍是当前信号源, 趁此时用 DDC/CI
 *       把显示器切到对方输入口。两台电脑各跑一份, 不需要网络。
 */
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <windowsx.h>
#include <shellapi.h>
#include <setupapi.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <time.h>

/* MinGW 未定义的 VCP 信息结构 */
typedef struct _VCP_INFO {
    BYTE bVCPCode;
    DWORD dwCurrent;
    DWORD dwMaximum;
    DWORD dwMonitorType;
} VCP_INFO, *LPVCP_INFO;

#pragma comment(lib, "user32.lib")
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "setupapi.lib")
#pragma comment(lib, "dxva2.lib")

/* ---------- 常量 ---------- */
#define WM_TRAYMSG      (WM_USER + 20)
#define ID_TITLE        1000
#define ID_EXIT         1001
#define ID_AUTOSTART    1002
#define ID_SHOWDEV      1003
#define ID_SHUTDOWN     1004
#define TRAY_ICON_ID    1
#define MUTEX_NAME      L"Local\\UsbDisplaySwitchAgentC"  /* Global\\ 需要 SeCreateGlobalPrivilege, 普通用户可能失败 */
#define RUN_KEY         L"Software\\Microsoft\\Windows\\CurrentVersion\\Run"
#define RUN_NAME        L"UsbDisplaySwitchC"
#define MAX_KEYS        64
#define KEY_LEN         48
#define VAL_LEN         1024
#define LOG_NAME        L"sync.log"
#define CFG_NAME        L"config.ini"

/* ---------- 托盘回调需要的动态 API (兼容 Win2000+) ---------- */
typedef struct _PHYSICAL_MONITOR {
    HANDLE hPhysicalMonitor;
    WCHAR  szPhysicalMonitorDescription[128];
} PHYSICAL_MONITOR, *LPPHYSICAL_MONITOR;

typedef BOOL (WINAPI *FN_GETNUM)(HMONITOR, LPUINT);
typedef BOOL (WINAPI *FN_GETPHYS)(HMONITOR, DWORD, LPPHYSICAL_MONITOR);
typedef BOOL (WINAPI *FN_GETVCP)(HANDLE, BYTE, LPVCP_INFO, LPDWORD, LPDWORD);
typedef BOOL (WINAPI *FN_SETVCP)(HANDLE, BYTE, DWORD);
typedef BOOL (WINAPI *FN_DESTROY)(DWORD, LPPHYSICAL_MONITOR);
typedef BOOL (WINAPI *FN_CAPS_LEN)(HANDLE, LPDWORD);
typedef BOOL (WINAPI *FN_CAPS_GET)(HANDLE, DWORD, LPSTR);

static FN_GETNUM pGetNum = NULL;
static FN_GETPHYS pGetPhys = NULL;
static FN_GETVCP pGetVCP = NULL;
static FN_SETVCP pSetVCP = NULL;
static FN_DESTROY pDestroy = NULL;
static FN_CAPS_LEN pCapsLen = NULL;
static FN_CAPS_GET pCapsGet = NULL;

/* ---------- 全局状态 ---------- */
static HINSTANCE g_hInst = NULL;
static HWND       g_hwnd = NULL;
static int        g_trayOk = 0;
static NOTIFYICONDATAW g_nid;
static UINT       g_wmTaskbarCreated = 0;
static volatile LONG g_running = 1;
static HANDLE     g_mutex = NULL;

/* 配置 */
static int   g_monitorIndex = 0;
static WCHAR g_myInput[32] = L"HDMI1";
static WCHAR g_otherInput[32] = L"DP2";
static WCHAR g_logFile[MAX_PATH] = L"sync.log";
static WCHAR g_watch[MAX_KEYS][KEY_LEN];
static int   g_watchCount = 0;
static WCHAR g_ignore[MAX_KEYS][KEY_LEN];
static int   g_ignoreCount = 0;
static int   g_autoLearn = 1;
static int   g_minGone = 1;
static DWORD g_pollMs = 400;
static DWORD g_debounceMs = 1200;
static DWORD g_cooldownMs = 8000;

static WCHAR g_appDir[MAX_PATH];
static WCHAR g_cfgPath[MAX_PATH];
static WCHAR g_logPath[MAX_PATH];
static DWORD g_lastAttempt = 0;
static DWORD g_lastSwitch = 0;
static int   g_present = -1;
static DWORD g_absentSince = 0;
static WCHAR g_baseline[MAX_KEYS][KEY_LEN];
static int   g_baselineCount = -1;
static WCHAR g_lastGone[KEY_LEN];
static int   g_autoMode = 1;

/* ---------- 工具函数 ---------- */
static void logmsg(const WCHAR *fmt, ...) {
    va_list ap;
    WCHAR buf[2048];
    SYSTEMTIME st;
    GetLocalTime(&st);
    va_start(ap, fmt);
    _vsnwprintf(buf, 2048, fmt, ap);
    va_end(ap);
    FILE *f = _wfopen(g_logPath, L"a, ccs=UTF-8");
    if (f) {
        fwprintf(f, L"[%02d:%02d:%02d] %ls\n",
                 st.wHour, st.wMinute, st.wSecond, buf);
        fclose(f);
    }
    wprintf(L"[%02d:%02d:%02d] %ls\n", st.wHour, st.wMinute, st.wSecond, buf);
}

static void fatalbox(const WCHAR *msg) {
    logmsg(L"错误: %ls", msg);
    MessageBoxW(NULL, msg, L"USB显示切换 - 错误", MB_ICONERROR);
}

static BOOL is_ignored(const WCHAR *key) {
    for (int i = 0; i < g_ignoreCount; i++)
        if (wcsstr(key, g_ignore[i])) return TRUE;
    return FALSE;
}

/* 解析输入源名字或数字 -> VCP 值 */
static int parse_input(const WCHAR *s) {
    if (*s >= L'0' && *s <= L'9') {
        int v = _wtoi(s);
        return (v >= 1 && v <= 255) ? v : -1;   /* VCP 值是 0..255, 超范围直接拒绝 */
    }
    if (!_wcsicmp(s, L"DP1")) return 0x0F;
    if (!_wcsicmp(s, L"DP2")) return 0x10;
    if (!_wcsicmp(s, L"HDMI1")) return 0x11;
    if (!_wcsicmp(s, L"HDMI2")) return 0x12;
    if (!_wcsicmp(s, L"DVI1")) return 0x03;
    if (!_wcsicmp(s, L"ANALOG1")) return 0x01;
    return -1;
}

/* ---------- 配置读写 (INI 风格, 带 ; 注释, 手写保留注释的写回) ---------- */
static void trim_ws(WCHAR *s) {
    WCHAR *p = s;
    while (*p == L' ' || *p == L'\t') p++;
    if (p != s) memmove(s, p, (wcslen(p) + 1) * sizeof(WCHAR));
    p = s + wcslen(s);
    while (p > s && (p[-1] == L' ' || p[-1] == L'\t' || p[-1] == L'\r')) *(--p) = 0;
}

/* 判断这一行是否就是 key=... (不分配内存) */
static int cfg_has_key(const WCHAR *line, const WCHAR *key) {
    const WCHAR *p = line;
    while (*p == L' ' || *p == L'\t') p++;
    if (*p == L';' || *p == L'#' || *p == L'[' || *p == 0) return 0;
    size_t n = wcslen(key);
    if (_wcsnicmp(p, key, n) != 0) return 0;
    p += n;
    while (*p == L' ' || *p == L'\t') p++;
    return *p == L'=';
}

static WCHAR *cfg_get_value(const WCHAR *line, const WCHAR *key) {
    const WCHAR *p = line;
    while (*p == L' ' || *p == L'\t') p++;
    if (*p == L';' || *p == L'#' || *p == L'[' || *p == 0) return NULL;
    size_t n = wcslen(key);
    if (_wcsnicmp(p, key, n) != 0) return NULL;
    const WCHAR *q = p + n;
    while (*q == L' ' || *q == L'\t') q++;
    if (*q != L'=') return NULL;
    q++;
    while (*q == L' ' || *q == L'\t') q++;
    WCHAR *out = calloc(VAL_LEN, sizeof(WCHAR));
    if (!out) return NULL;
    int i = 0;
    while (*q && *q != L'\r' && *q != L'\n' && i < VAL_LEN - 1) {
        out[i++] = *q++;
    }
    out[i] = 0;
    /* 剥行内注释: 分号/井号前必须有空白或位于值首, 避免误伤路径 */
    for (int k = 0; out[k]; k++) {
        if ((out[k] == L';' || out[k] == L'#') && (k == 0 || out[k-1] == L' ' || out[k-1] == L'\t')) {
            out[k] = 0;
            break;
        }
    }
    trim_ws(out);
    return out;
}

/* 读取一串 VID/PID, 逗号分隔 */
static int cfg_read_keys(WCHAR dst[][KEY_LEN], const WCHAR *line, const WCHAR *key, int max) {
    WCHAR *val = cfg_get_value(line, key);
    if (!val || !*val) { free(val); return 0; }
    int cnt = 0;
    WCHAR *p = val;
    while (*p && cnt < max) {
        WCHAR *comma = wcschr(p, L',');
        if (comma) *comma = 0;
        trim_ws(p);
        if (*p) {
            _snwprintf(dst[cnt], KEY_LEN, L"%s", p);
            cnt++;
        }
        if (!comma) break;
        p = comma + 1;
    }
    free(val);
    return cnt;
}

static int cfg_field_int(WCHAR *line, const WCHAR *key, int def) {
    WCHAR *v = cfg_get_value(line, key);
    if (!v || !*v) { free(v); return def; }
    int r = _wtoi(v);
    free(v);
    return r;
}

static void cfg_field_str(WCHAR *line, const WCHAR *key, WCHAR *dst, size_t n) {
    WCHAR *v = cfg_get_value(line, key);
    if (v && *v) { wcsncpy(dst, v, n); dst[n-1] = 0; }
    free(v);
}

static void generate_default_config(void) {
    FILE *f = _wfopen(g_cfgPath, L"w, ccs=UTF-8");
    if (!f) return;
    fwprintf(f, L"; USB显示切换 配置文件 (INI 格式, ; 开头是注释)\n");
    fwprintf(f, L"; ===== 显示器信号源 =====\n");
    fwprintf(f, L"; 本机视频线接的口 / 切走时切到的口\n");
    fwprintf(f, L"; VX2780-4K-HD 系列实测: DP口=DP2(16), HDMI1=17, HDMI2=18\n");
    fwprintf(f, L"; 可用: HDMI1 HDMI2 DP1 DP2 或数字\n");
    fwprintf(f, L"my_input=HDMI1\n");
    fwprintf(f, L"other_input=DP2\n");
    fwprintf(f, L"monitor_index=0\n\n");
    fwprintf(f, L"; ===== 键鼠识别 =====\n");
    fwprintf(f, L"; 留空 = 自动识别 (首次切换后自动写入 VID/PID)\n");
    fwprintf(f, L"watch_devices=\n");
    fwprintf(f, L"auto_learn=1\n");
    fwprintf(f, L"; 忽略的固定 HID, 如触控板: ignore_devices=VID_04F3\n");
    fwprintf(f, L"ignore_devices=\n");
    fwprintf(f, L"min_gone=1\n\n");
    fwprintf(f, L"; ===== 时序 (毫秒) =====\n");
    fwprintf(f, L"poll_interval=400\n");
    fwprintf(f, L"absent_debounce=1200\n");
    fwprintf(f, L"cooldown=8000\n\n");
    fwprintf(f, L"; 日志文件名 (相对 exe 目录)\n");
    fwprintf(f, L"log_file=sync.log\n");
    fclose(f);
}

static int load_config(void) {
    FILE *f = _wfopen(g_cfgPath, L"r, ccs=UTF-8");
    if (!f) {
        generate_default_config();
        logmsg(L"已自动生成配置文件: %ls", g_cfgPath);
        f = _wfopen(g_cfgPath, L"r, ccs=UTF-8");
    }
    if (!f) {
        fatalbox(L"无法创建配置文件, 请检查目录权限。");
        return 0;
    }
    WCHAR line[1024];
    while (fgetws(line, 1024, f)) {
        /* 每个字段都先判断该行是否属于它, 否则会被非匹配行重置为默认值 */
        if (cfg_has_key(line, L"my_input"))      cfg_field_str(line, L"my_input", g_myInput, 32);
        if (cfg_has_key(line, L"other_input"))   cfg_field_str(line, L"other_input", g_otherInput, 32);
        if (cfg_has_key(line, L"log_file"))      cfg_field_str(line, L"log_file", g_logFile, MAX_PATH);
        if (cfg_has_key(line, L"monitor_index")) g_monitorIndex = cfg_field_int(line, L"monitor_index", g_monitorIndex);
        if (cfg_has_key(line, L"auto_learn"))    g_autoLearn = cfg_field_int(line, L"auto_learn", g_autoLearn);
        if (cfg_has_key(line, L"min_gone"))      g_minGone = cfg_field_int(line, L"min_gone", g_minGone);
        if (cfg_has_key(line, L"poll_interval")) g_pollMs = cfg_field_int(line, L"poll_interval", g_pollMs);
        if (cfg_has_key(line, L"absent_debounce")) g_debounceMs = cfg_field_int(line, L"absent_debounce", g_debounceMs);
        if (cfg_has_key(line, L"cooldown"))      g_cooldownMs = cfg_field_int(line, L"cooldown", g_cooldownMs);
        if (cfg_has_key(line, L"watch_devices")) g_watchCount = cfg_read_keys(g_watch, line, L"watch_devices", MAX_KEYS);
        if (cfg_has_key(line, L"ignore_devices")) g_ignoreCount = cfg_read_keys(g_ignore, line, L"ignore_devices", MAX_KEYS);
    }
    fclose(f);
    if (g_watchCount > 0) g_autoMode = 0;

    /* 校验输入源 */
    if (parse_input(g_myInput) < 0 || parse_input(g_otherInput) < 0) {
        WCHAR msg[512];
        _snwprintf(msg, 512,
            L"配置项取值无法识别:\nmy_input=%ls\nother_input=%ls\n\n"
            L"只能用 DP1 DP2 HDMI1 HDMI2 DVI1 ANALOG1 或数字。",
            g_myInput, g_otherInput);
        fatalbox(msg);
        return 0;
    }
    swprintf(g_logPath, MAX_PATH, L"%ls\\%ls", g_appDir, g_logFile);
    return 1;
}

/* 把自动识别结果写回配置文件的 watch_devices 行, 保留注释 */
static void cfg_save_watch(WCHAR keys[][KEY_LEN], int count) {
    FILE *f = _wfopen(g_cfgPath, L"r, ccs=UTF-8");
    if (!f) return;
    /* 原来用 WCHAR lines[512][1024] 占 1MB 栈, 在默认 1MB 栈的机器上会直接崩 */
    WCHAR *lines = (WCHAR *)calloc(512, 1024 * sizeof(WCHAR));
    if (!lines) { fclose(f); return; }
    int n = 0;
    while (f && n < 512 && fgetws(lines + (size_t)n * 1024, 1024, f)) n++;
    if (f) fclose(f);

    size_t need = 16;
    for (int i = 0; i < count; i++) need += wcslen(keys[i]) + 1;
    WCHAR *newline = (WCHAR *)calloc(need + 4, sizeof(WCHAR));
    if (!newline) return;
    wcscpy(newline, L"watch_devices=");
    for (int i = 0; i < count; i++) {
        if (i) wcscat(newline, L",");
        wcscat(newline, keys[i]);
    }
    wcscat(newline, L"\n");

    f = _wfopen(g_cfgPath, L"w, ccs=UTF-8");
    if (!f) return;
    int replaced = 0;
    for (int i = 0; i < n; i++) {
        WCHAR *v = cfg_get_value(lines + (size_t)i * 1024, L"watch_devices");
        if (v) {
            free(v);
            fputws(newline, f);
            replaced = 1;
        } else {
            fputws(lines + (size_t)i * 1024, f);
        }
    }
    if (!replaced) fputws(newline, f);
    fclose(f);
    free(newline);
    free(lines);

    g_watchCount = count;
    for (int i = 0; i < count; i++) wcscpy(g_watch[i], keys[i]);
    g_autoMode = 0;
}

/* ---------- DDC/CI ---------- */
static HMODULE g_dxva2 = NULL;

static int init_dxva2(void) {
    if (!g_dxva2) g_dxva2 = LoadLibraryW(L"dxva2.dll");
    if (!g_dxva2) return 0;
    pGetNum    = (FN_GETNUM)GetProcAddress(g_dxva2, "GetNumberOfPhysicalMonitorsFromHMONITOR");
    pGetPhys   = (FN_GETPHYS)GetProcAddress(g_dxva2, "GetPhysicalMonitorsFromHMONITOR");
    pGetVCP    = (FN_GETVCP)GetProcAddress(g_dxva2, "GetVCPFeatureAndVCPFeatureReply");
    pSetVCP    = (FN_SETVCP)GetProcAddress(g_dxva2, "SetVCPFeature");
    pDestroy   = (FN_DESTROY)GetProcAddress(g_dxva2, "DestroyPhysicalMonitors");
    pCapsLen   = (FN_CAPS_LEN)GetProcAddress(g_dxva2, "GetCapabilitiesStringLength");
    pCapsGet   = (FN_CAPS_GET)GetProcAddress(g_dxva2, "CapabilitiesRequestAndCapabilitiesReply");
    return pGetNum && pGetPhys && pGetVCP && pSetVCP && pDestroy;
}

typedef struct { HMONITOR monitors[16]; int count; } MON_LIST;

static BOOL CALLBACK enum_monitors(HMONITOR hMon, HDC hdc, LPRECT rc, LPARAM lp) {
    MON_LIST *list = (MON_LIST *)lp;
    if (list->count < 16) list->monitors[list->count++] = hMon;
    return TRUE;
}
/* 读取显示器 VCP 0x60 支持值, 校验目标值。
 * 返回: 1=支持或无法判断(不阻断), 0=明确不支持。
 * 同时把读到的支持值写进 detail 供日志显示。 */
static int check_input_supported(int target, WCHAR *detail, size_t detailLen) {
    detail[0] = 0;
    if (!init_dxva2() || !pCapsLen || !pCapsGet) return 1;
    MON_LIST list = {0};
    EnumDisplayMonitors(NULL, NULL, enum_monitors, (LPARAM)&list);
    if (!list.count) return 1;
    UINT num = 0;
    if (!pGetNum(list.monitors[0], &num) || !num) return 1;
    LPPHYSICAL_MONITOR arr = (LPPHYSICAL_MONITOR)calloc(num, sizeof(PHYSICAL_MONITOR));
    if (!arr || !pGetPhys(list.monitors[0], num, arr)) { free(arr); return 1; }

    int result = 1;
    DWORD len = 0;
    if (pCapsLen(arr[0].hPhysicalMonitor, &len) && len > 0 && len < 65536) {
        char *caps = (char *)calloc(len + 1, 1);
        if (caps && pCapsGet(arr[0].hPhysicalMonitor, len, caps)) {
            char *v = strstr(caps, "vcp(");
            if (v) {
                /* capabilities 里 0x60 段形如 "60(0F 11 12)"，直接搜 "60(" */
                char *seg = strstr(v, "60(");
                if (seg) {
                    char *q = seg + 3;
                    char values[64] = {0};
                    int vn = 0;
                    int found = 0;
                    while (*q && *q != ')' && vn < 60) {
                        while (*q == ' ') q++;
                        if (*q == ')' || !*q) break;
                        char hex[3] = {0};
                        int hn = 0;
                        while (*q && hn < 2 && isxdigit((unsigned char)*q)) hex[hn++] = *q++;
                        hex[hn] = 0;
                        if (hn) {
                            int val = (int)strtol(hex, NULL, 16);
                            if (val == target) found = 1;
                            if (vn) values[vn++] = ' ';
                            values[vn++] = hex[0];
                            values[vn++] = hex[1];
                        }
                        while (*q && *q != ' ' && *q != ')') q++;
                    }
                    values[vn] = 0;
                    _snwprintf(detail, detailLen, L"支持值 %hhs", values);
                    if (!found) result = 0;
                }
            }
        }
        free(caps);
    }
    pDestroy(num, arr);
    free(arr);
    return result;
}



/* 切换显示器输入源。返回 1 成功 */
static int switch_input(int value) {
    if (!init_dxva2()) {
        logmsg(L"DDC/CI 初始化失败: 找不到 dxva2.dll 或函数");
        return 0;
    }
    MON_LIST list = {0};
    EnumDisplayMonitors(NULL, NULL, enum_monitors, (LPARAM)&list);
    if (list.count == 0) {
        logmsg(L"DDC/CI 失败: 未枚举到显示器");
        return 0;
    }
    int start = g_monitorIndex;
    if (start < 0 || start >= list.count) start = 0;
    int ok = 0;
    for (int i = start; i < list.count; i++) {
        UINT num = 0;
        if (!pGetNum(list.monitors[i], &num) || num == 0) continue;
        LPPHYSICAL_MONITOR arr = (LPPHYSICAL_MONITOR)calloc(num, sizeof(PHYSICAL_MONITOR));
        if (!pGetPhys(list.monitors[i], num, arr)) { free(arr); continue; }
        for (UINT j = 0; j < num; j++) {
            if (pSetVCP(arr[j].hPhysicalMonitor, 0x60, (DWORD)value)) {
                ok = 1;
            } else {
                /* 回退: 有些显示器需要 0x60 用单字节 (低 8 位) */
                DWORD cur = 0, max = 0;
                VCP_INFO info = {0};
                if (pGetVCP(arr[j].hPhysicalMonitor, 0x60, &info, &cur, &max)) {
                    if (pSetVCP(arr[j].hPhysicalMonitor, 0x60, (DWORD)(value & 0xFF))) ok = 1;
                }
            }
        }
        pDestroy(num, arr);
        free(arr);
        if (ok) break;
    }
    if (ok) logmsg(L"显示器已切到输入源 0x%02X", value);
    else logmsg(L"DDC/CI 切换失败 (目标 0x%02X)", value);
    return ok;
}

/* ---------- HID 设备枚举 (SetupAPI) ---------- */
static GUID GUID_HID = {0x4d1e55b2, 0xf16f, 0x11cf, {0x88,0xcb,0x00,0x11,0x11,0x00,0x00,0x30}};

/* 从实例 ID 提取 VID_xxxx&PID_xxxx, 返回是否提取到 */
static int extract_vpid(const WCHAR *iid, WCHAR out[KEY_LEN]) {
    const WCHAR *v = wcsstr(iid, L"VID_");
    if (!v) return 0;
    /* 中间缓冲不能用 KEY_LEN: 实例 ID 从 VID_ 起可能超 47 字符, swprintf 会返回 -1 并丢设备 */
    WCHAR key[256];
    int n = swprintf(key, 256, L"%ls", v);
    if (n < 0) return 0;
    /* 截断到 PID 结束后 8 位 */
    WCHAR *pid = wcsstr(key, L"PID_");
    if (!pid) return 0;
    WCHAR *end = pid + 4;
    int digits = 0;
    while (*end && digits < 4 && ((*end >= L'0' && *end <= L'9') || (*end >= L'A' && *end <= L'F') || (*end >= L'a' && *end <= L'f'))) {
        end++; digits++;
    }
    *end = 0;
    for (WCHAR *p = key; *p; p++) if (*p >= L'a' && *p <= L'f') *p -= 32;
    wcscpy(out, key);
    return 1;
}

/* 枚举当前在线 HID 的 VID/PID 集合 */
static int enum_hid_keys(WCHAR keys[][KEY_LEN], int max) {
    HDEVINFO dev = SetupDiGetClassDevsW(&GUID_HID, NULL, NULL, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE);
    if (dev == INVALID_HANDLE_VALUE) return 0;
    int cnt = 0;
    SP_DEVINFO_DATA info;
    info.cbSize = sizeof(SP_DEVINFO_DATA);
    for (DWORD i = 0; i < 256 && cnt < max; i++) {
        if (!SetupDiEnumDeviceInfo(dev, i, &info)) {
            if (GetLastError() == ERROR_NO_MORE_ITEMS) break;
            continue;
        }
        WCHAR id[1024];
        if (SetupDiGetDeviceInstanceIdW(dev, &info, id, 1024, NULL)) {
            WCHAR key[KEY_LEN];
            if (extract_vpid(id, key) && !is_ignored(key)) {
                int dup = 0;
                for (int k = 0; k < cnt; k++) if (!wcscmp(keys[k], key)) { dup = 1; break; }
                if (!dup) { wcscpy(keys[cnt], key); cnt++; }
            }
        }
    }
    SetupDiDestroyDeviceInfoList(dev);
    return cnt;
}

/* 精确模式: watch 中是否至少有一个在线 */
static int precise_present(void) {
    WCHAR cur[MAX_KEYS][KEY_LEN];
    int n = enum_hid_keys(cur, MAX_KEYS);
    for (int i = 0; i < g_watchCount; i++)
        for (int j = 0; j < n; j++)
            if (wcsstr(cur[j], g_watch[i]) || wcsstr(g_watch[i], cur[j])) return 1;
    return 0;
}

/* 集合差: base - cur, 结果放 gone, 返回数量 */
static int set_diff(WCHAR base[][KEY_LEN], int bn, WCHAR cur[][KEY_LEN], int cn, WCHAR gone[][KEY_LEN]) {
    int n = 0;
    for (int i = 0; i < bn && n < MAX_KEYS; i++) {
        int found = 0;
        for (int j = 0; j < cn; j++) if (!wcscmp(base[i], cur[j])) { found = 1; break; }
        if (!found) { wcscpy(gone[n], base[i]); n++; }
    }
    return n;
}

/* ---------- 切换状态机 ---------- */
static DWORD now_ms(void) { return GetTickCount(); }

static int do_switch(const WCHAR *reason) {
    int value = parse_input(g_otherInput);
    logmsg(L"%ls -> 正在切换显示器信号源 (0x%02X)", reason, value);
    int ok = switch_input(value);
    if (ok) {
        g_lastSwitch = now_ms();
    } else {
        logmsg(L"切换失败, 将在冷却后重试");
    }
    return ok;
}

static void tick_detect(void) {
    DWORD now = now_ms();
    if (g_autoMode) {
        WCHAR cur[MAX_KEYS][KEY_LEN];
        int cn = enum_hid_keys(cur, MAX_KEYS);
        if (g_baselineCount < 0) {
            g_baselineCount = cn;
            for (int i = 0; i < cn; i++) wcscpy(g_baseline[i], cur[i]);
            logmsg(L"自动识别模式: 基线记录 %d 个 HID 设备, 等待切换事件", cn);
            return;
        }
        WCHAR gone[MAX_KEYS][KEY_LEN];
        int gn = set_diff(g_baseline, g_baselineCount, cur, cn, gone);
        if (gn == 0) {
            g_baselineCount = cn;
            for (int i = 0; i < cn; i++) wcscpy(g_baseline[i], cur[i]);
            g_present = 1;
            /* 设备全回来了: 复位防抖计时, 否则下次同一设备再消失会绕过 absent_debounce */
            g_absentSince = 0;
            g_lastGone[0] = 0;
            return;
        }
        if (g_absentSince == 0 || wcscmp(gone[0], g_lastGone)) {
            g_absentSince = now;
            wcscpy(g_lastGone, gone[0]);
        }
        if (gn >= g_minGone && now - g_absentSince >= g_debounceMs &&
            now - g_lastSwitch >= g_cooldownMs && now - g_lastAttempt >= g_cooldownMs) {
            g_lastAttempt = now;
            WCHAR reason[512];
            wcscpy(reason, L"自动识别: HID 设备被切走");
            int ok = switch_input(parse_input(g_otherInput));
            if (!ok) {
                logmsg(L"切换失败, 将在冷却后重试 (本次不写入配置)");
                g_absentSince = now;
                return;
            }
            g_lastSwitch = now;
            if (g_autoLearn) {
                cfg_save_watch(gone, gn);
                logmsg(L"自动识别完成, 已写入配置:");
                for (int i = 0; i < gn; i++) logmsg(L"  %ls", gone[i]);
            }
            g_present = 0;
            g_baselineCount = cn;
            for (int i = 0; i < cn; i++) wcscpy(g_baseline[i], cur[i]);
            g_absentSince = 0;
            g_lastGone[0] = 0;
        }
    } else {
        int present = precise_present();
        if (g_present < 0) {
            g_present = present;
            logmsg(L"初始状态: 键鼠%ls本机", present ? L"在" : L"不在");
            return;
        }
        if (g_present && !present) {
            if (!g_absentSince) g_absentSince = now;
            else if (now - g_absentSince >= g_debounceMs &&
                     now - g_lastSwitch >= g_cooldownMs &&
                     now - g_lastAttempt >= g_cooldownMs) {
                g_lastAttempt = now;
                if (do_switch(L"检测到键鼠被切走")) {
                    g_present = 0;
                    g_absentSince = 0;
                }
            }
        } else if (!g_present && present) {
            logmsg(L"键鼠切回本机, 等待对方电脑切换显示器");
            g_present = 1;
            g_absentSince = 0;
        } else {
            g_absentSince = 0;
        }
    }
}

/* ---------- 工作线程 ---------- */
static DWORD WINAPI worker_thread(LPVOID lp) {
    while (g_running) {
        tick_detect();
        Sleep(g_pollMs);
    }
    return 0;
}

/* ---------- 托盘与窗口 ---------- */
static void show_balloon(const WCHAR *title, const WCHAR *text) {
    g_nid.uFlags = NIF_INFO;
    wcsncpy(g_nid.szInfo, text, 256);
    g_nid.szInfo[255] = 0;
    wcsncpy(g_nid.szInfoTitle, title, 64);
    g_nid.szInfoTitle[63] = 0;
    g_nid.dwInfoFlags = 0;
    Shell_NotifyIconW(NIM_MODIFY, &g_nid);
    g_nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
}

static int autostart_enabled(void) {
    HKEY hk;
    if (RegOpenKeyExW(HKEY_CURRENT_USER, RUN_KEY, 0, KEY_READ, &hk) != ERROR_SUCCESS) return 0;
    WCHAR buf[1024];
    DWORD len = sizeof(buf);
    LONG r = RegQueryValueExW(hk, RUN_NAME, NULL, NULL, (LPBYTE)buf, &len);
    RegCloseKey(hk);
    return r == ERROR_SUCCESS;
}

static void set_autostart(int enable) {
    HKEY hk;
    if (RegOpenKeyExW(HKEY_CURRENT_USER, RUN_KEY, 0, KEY_WRITE, &hk) != ERROR_SUCCESS) return;
    if (enable) {
        WCHAR exe[MAX_PATH];
        GetModuleFileNameW(NULL, exe, MAX_PATH);
        WCHAR val[MAX_PATH + 8];
        swprintf(val, MAX_PATH + 8, L"\"%ls\"", exe);
        RegSetValueExW(hk, RUN_NAME, 0, REG_SZ, (LPBYTE)val, (DWORD)((wcslen(val) + 1) * sizeof(WCHAR)));
    } else {
        RegDeleteValueW(hk, RUN_NAME);
    }
    RegCloseKey(hk);
}

static void show_devices(void) {
    WCHAR title[128], text[512];
    if (g_autoMode) {
        WCHAR cur[MAX_KEYS][KEY_LEN];
        int n = enum_hid_keys(cur, MAX_KEYS);
        wcscpy(title, L"自动识别模式 (在线设备)");
        wcscpy(text, L"");
        for (int i = 0; i < n && i < 6; i++) {
            if (i) wcscat(text, L", ");
            wcscat(text, cur[i]);
        }
        if (!n) wcscpy(text, L"未识别到设备");
    } else {
        wcscpy(title, L"精确监听模式 (配置中的设备)");
        wcscpy(text, L"");
        for (int i = 0; i < g_watchCount && i < 6; i++) {
            if (i) wcscat(text, L", ");
            wcscat(text, g_watch[i]);
        }
    }
    show_balloon(title, text);
}

static void show_menu(void) {
    HMENU menu = CreatePopupMenu();
    AppendMenuW(menu, MF_STRING | MF_DISABLED, ID_TITLE, L"USB显示切换 (C版)");
    AppendMenuW(menu, MF_SEPARATOR, 0, NULL);
    AppendMenuW(menu, MF_STRING | (autostart_enabled() ? MF_CHECKED : MF_UNCHECKED),
                ID_AUTOSTART, L"开机自启动");
    AppendMenuW(menu, MF_STRING, ID_SHOWDEV, L"查看识别到的设备");
    AppendMenuW(menu, MF_SEPARATOR, 0, NULL);
    AppendMenuW(menu, MF_STRING, ID_EXIT, L"退出");
    POINT pt;
    GetCursorPos(&pt);
    SetForegroundWindow(g_hwnd);
    int cmd = TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD,
                             pt.x, pt.y, 0, g_hwnd, NULL);
    DestroyMenu(menu);
    if (cmd == ID_EXIT) {
        logmsg(L"从托盘菜单退出");
        PostQuitMessage(0);
    } else if (cmd == ID_AUTOSTART) {
        int en = !autostart_enabled();
        set_autostart(en);
        show_balloon(L"USB显示切换", en ? L"开机自启已开启" : L"开机自启已关闭");
    } else if (cmd == ID_SHOWDEV) {
        show_devices();
    }
}

static LRESULT CALLBACK wndproc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
    if (g_wmTaskbarCreated && msg == g_wmTaskbarCreated) {
        logmsg(L"检测到 explorer 重启, 重建托盘图标");
        g_nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
        g_trayOk = Shell_NotifyIconW(NIM_ADD, &g_nid) ? 1 : 0;
        if (!g_trayOk) logmsg(L"重建托盘图标失败 (可能仍无 explorer 托盘)");
        return 0;
    }
    if (msg == WM_TRAYMSG) {
        UINT ev = (UINT)(lp & 0xFFFF);
        if (ev == WM_RBUTTONUP) {
            logmsg(L"托盘右键 -> 弹出菜单");
            show_menu();
        } else if (ev == WM_LBUTTONDBLCLK) {
            WCHAR text[512];
            int cur = -1;
            if (init_dxva2()) {
                MON_LIST ml = {0};
                EnumDisplayMonitors(NULL, NULL, enum_monitors, (LPARAM)&ml);
                if (ml.count) {
                    UINT num = 0;
                    if (pGetNum(ml.monitors[0], &num) && num) {
                        LPPHYSICAL_MONITOR arr = (LPPHYSICAL_MONITOR)calloc(num, sizeof(PHYSICAL_MONITOR));
                        if (pGetPhys(ml.monitors[0], num, arr)) {
                            DWORD val = 0, max = 0;
                            VCP_INFO info = {0};
                            if (pGetVCP(arr[0].hPhysicalMonitor, 0x60, &info, &val, &max)) cur = (int)(val & 0xFF);
                        }
                        pDestroy(num, arr); free(arr);
                    }
                }
            }
            WCHAR actual[64];
            if (cur >= 0) swprintf(actual, 64, L"%d (0x%02X)", cur, cur);
            else wcscpy(actual, L"读取失败");
            swprintf(text, 512, L"配置: %ls | 实测: %ls | 模式: %ls",
                     g_myInput, actual, g_autoMode ? L"自动识别" : L"精确监听");
            show_balloon(L"USB显示切换", text);
        }
        return 0;
    }
    if (msg == WM_DESTROY) {
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(h, msg, wp, lp);
}

static int create_tray(void) {
    WNDCLASSW wc = {0};
    wc.hInstance = g_hInst;
    wc.lpszClassName = L"UsbDisplaySwitchTrayC";
    wc.lpfnWndProc = wndproc;
    if (!RegisterClassW(&wc) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS) return 0;
    g_hwnd = CreateWindowExW(0, L"UsbDisplaySwitchTrayC", L"USB Display Switch C",
                             0, 0, 0, 0, 0, NULL, NULL, g_hInst, NULL);
    if (!g_hwnd) return 0;

    HICON hicon = (HICON)LoadImageW(g_hInst, MAKEINTRESOURCEW(1), IMAGE_ICON, 32, 32, LR_DEFAULTCOLOR);
    if (!hicon) hicon = LoadIconW(NULL, IDI_APPLICATION);

    memset(&g_nid, 0, sizeof(g_nid));
    g_nid.cbSize = sizeof(NOTIFYICONDATAW);
    g_nid.hWnd = g_hwnd;
    g_nid.uID = TRAY_ICON_ID;
    g_nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
    g_nid.uCallbackMessage = WM_TRAYMSG;
    g_nid.hIcon = hicon;
    wcscpy(g_nid.szTip, L"USB显示切换 (右键菜单)");
    g_trayOk = Shell_NotifyIconW(NIM_ADD, &g_nid) ? 1 : 0;
    return g_trayOk;
}

/* ---------- main ---------- */
int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE hPrev, PWSTR cmdline, int show) {
    g_hInst = hInst;

    /* 单实例 */
    g_mutex = CreateMutexW(NULL, FALSE, MUTEX_NAME);
    if (GetLastError() == ERROR_ALREADY_EXISTS) {
        MessageBoxW(NULL, L"USB显示切换已经在运行, 请勿重复启动。", L"USB显示切换", MB_ICONINFORMATION);
        return 0;
    }
    if (!g_mutex) logmsg(L"警告: 单实例互斥创建失败 (err=%lu), 可能重复启动", GetLastError());

    /* 目录 */
    GetModuleFileNameW(NULL, g_appDir, MAX_PATH);
    WCHAR *slash = wcsrchr(g_appDir, L'\\');
    if (slash) *slash = 0;
    swprintf(g_cfgPath, MAX_PATH, L"%ls\\%ls", g_appDir, CFG_NAME);
    if (!load_config()) return 1;

    g_wmTaskbarCreated = RegisterWindowMessageW(L"TaskbarCreated");
    if (!create_tray()) {
        /* 托盘不可用(开机自启时 explorer 未就绪/远程会话)不应退出, 降级为无界面运行 */
        logmsg(L"警告: 创建托盘图标失败, 降级为后台运行 (无托盘菜单)");
        if (!g_hwnd) {
            /* 连窗口都没有, 用消息专用窗口撑住消息循环, 否则 worker 线程仍可工作但无法退出 */
            g_hwnd = CreateWindowExW(0, L"UsbDisplaySwitchTrayC", L"USB Display Switch C",
                                     0, 0, 0, 0, 0, HWND_MESSAGE, NULL, g_hInst, NULL);
        }
        if (!g_hwnd) {
            fatalbox(L"创建托盘图标失败, 且无法建立消息窗口。");
            return 1;
        }
    }
    logmsg(L"启动: 本机=%ls 对方=%ls 显示器#%d 模式=%ls",
           g_myInput, g_otherInput, g_monitorIndex,
           g_autoMode ? L"自动识别" : L"精确监听");

    /* 校验目标输入源是否被显示器支持(读不到 capabilities 时不阻断) */
    {
        WCHAR detail[128];
        int supported = check_input_supported(parse_input(g_otherInput), detail, 128);
        if (!supported) {
            WCHAR warn[512];
            _snwprintf(warn, 512,
                L"目标输入源 %ls 可能不被显示器支持 (%ls)。\n"
                L"切换可能无效, 请用 probe 或查看显示器菜单核实。",
                g_otherInput, detail);
            logmsg(L"警告: %ls", warn);
            if (g_trayOk) MessageBoxW(NULL, warn, L"USB显示切换 - 配置告警", MB_ICONWARNING);
        } else if (detail[0]) {
            logmsg(L"输入源校验: %ls %ls", g_otherInput, detail);
        }
    }

    if (g_trayOk) logmsg(L"已驻留系统托盘 (右键菜单可退出/开机自启)");
    else          logmsg(L"托盘不可用, 已降级为后台运行 (无右键菜单, 需任务管理器结束进程)");

    HANDLE hThread = CreateThread(NULL, 0, worker_thread, NULL, 0, NULL);
    if (hThread) CloseHandle(hThread);

    MSG msg;
    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }

    g_running = 0;
    Shell_NotifyIconW(NIM_DELETE, &g_nid);
    if (g_hwnd) DestroyWindow(g_hwnd);
    if (g_mutex) CloseHandle(g_mutex);
    logmsg(L"已停止");
    return 0;
}