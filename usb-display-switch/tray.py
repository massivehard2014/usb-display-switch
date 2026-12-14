#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""系统托盘: 图标常驻、右键菜单(退出/开机自启)、双击气泡。纯 ctypes, 无第三方依赖。"""

import ctypes
import os
import sys
import winreg
from ctypes import wintypes

# ---------- Win32 常量 ----------
WM_USER = 0x0400
WM_TRAYMSG = WM_USER + 20
WM_RBUTTONUP = 0x0205
WM_LBUTTONDBLCLK = 0x0203
WM_DESTROY = 0x0002

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_CHECKED = 0x00000008
MF_UNCHECKED = 0x00000000
MF_DISABLED = 0x00000002
TPM_RIGHTBUTTON = 0x00000002
TPM_RETURNCMD = 0x00000100

ID_EXIT = 1001
ID_AUTOSTART = 1002
ID_TITLE = 1000
ID_SHOW_DEVICES = 1003
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "UsbDisplaySwitch"


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND), ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD), ("pt", POINT),
    ]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
    ]


WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_long, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.LoadImageW.argtypes = [
    wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.LoadImageW.restype = wintypes.HICON
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_uint, wintypes.LPCWSTR]
user32.AppendMenuW.restype = wintypes.BOOL
user32.CheckMenuItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
user32.CheckMenuItem.restype = wintypes.BOOL
user32.TrackPopupMenu.argtypes = [
    wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, ctypes.c_void_p,
]
user32.TrackPopupMenu.restype = ctypes.c_int
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_long
shell32.Shell_NotifyIconW.argtypes = [wintypes.UINT, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT

WM_TASKBARCREATED = user32.RegisterWindowMessageW("TaskbarCreated")


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, RUN_NAME)
            return True
    except OSError:
        return False


def set_autostart(enabled, exe_path=None):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_WRITE) as key:
            if enabled:
                if exe_path is None:
                    exe_path = sys.executable
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, '"%s"' % exe_path)
            else:
                try:
                    winreg.DeleteValue(key, RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


class TrayApp:
    def __init__(self, agent, stop_event, log):
        self.agent = agent
        self.stop_event = stop_event
        self.log = log
        self.hwnd = None
        self.nid = None
        self.wndproc_ref = None
        self.exe_path = sys.executable

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TASKBARCREATED and self.nid:
            # explorer 重启后托盘图标消失, 重新注册
            self.log("检测到 explorer 重启, 重建托盘图标")
            self.nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self.nid))
            return 0
        if msg == WM_TRAYMSG:
            # 托盘回调: wParam=图标ID, lParam=鼠标消息 (之前写反导致菜单失效)
            event = lparam & 0xFFFF
            if event == WM_RBUTTONUP:
                self.log("托盘右键 -> 弹出菜单")
                self._show_menu()
            elif event == WM_LBUTTONDBLCLK:
                self._show_status()
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _show_status(self):
        cur = "-"
        try:
            from monitorcontrol import get_monitors
            monitors = get_monitors()
            if monitors:
                with monitors[self.agent.monitor_index]:
                    cur = str(monitors[self.agent.monitor_index].get_input_source())
        except Exception as e:
            cur = "读取失败: %s" % e
        mode = "自动识别" if self.agent.auto_mode else "精确监听"
        text = "配置: %s | 实测: %s | 模式: %s" % (
            self.agent.cfg["my_input"], cur, mode)
        self._balloon("USB-显示器联动", text)

    def _balloon(self, title, text):
        nid = self.nid
        nid.uFlags = NIF_INFO
        nid.szInfo = text[:250]
        nid.szInfoTitle = title[:60]
        nid.dwInfoFlags = 0
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP

    def _show_menu(self):
        hmenu = user32.CreatePopupMenu()
        user32.AppendMenuW(hmenu, MF_STRING | MF_DISABLED, ID_TITLE, "USB-显示器联动")
        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        flag = MF_CHECKED if autostart_enabled() else MF_UNCHECKED
        user32.AppendMenuW(hmenu, MF_STRING | flag, ID_AUTOSTART, "开机自启动")
        user32.AppendMenuW(hmenu, MF_STRING, ID_SHOW_DEVICES, "查看识别到的设备")
        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(hmenu, MF_STRING, ID_EXIT, "退出")

        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        cmd = user32.TrackPopupMenu(
            hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD,
            pt.x, pt.y, 0, self.hwnd, None)
        user32.DestroyMenu(hmenu)

        if cmd == ID_EXIT:
            self.log("从托盘菜单退出")
            self.stop_event.set()
            user32.PostQuitMessage(0)
        elif cmd == ID_AUTOSTART:
            target = autostart_enabled()
            new_state = not target
            ok = set_autostart(new_state, self.exe_path)
            self.log("开机自启: %s" % ("已开启" if new_state and ok else
                                       "已关闭" if ok else "设置失败"))
            self._balloon("USB-显示器联动",
                          "开机自启已开启" if new_state and ok else
                          "开机自启已关闭" if ok else "开机自启设置失败")
        elif cmd == ID_SHOW_DEVICES:
            a = self.agent
            if a.auto_mode:
                import agent as agent_mod
                keys = agent_mod.online_vidpids(a.ignore)
                title = "自动识别模式 (尚未固定)"
            else:
                keys = set(a.watch)
                title = "精确监听模式"
            text = (", ".join(sorted(keys))[:240] if keys else "未识别到设备")
            self._balloon(title, text)

    def _create_window(self):
        hinst = ctypes.windll.kernel32.GetModuleHandleW(None)
        self.wndproc_ref = WNDPROC(self._wndproc)
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = ctypes.cast(self.wndproc_ref, ctypes.c_void_p)
        wc.hInstance = hinst
        wc.lpszClassName = "UsbDisplaySwitchTray"
        atom = user32.RegisterClassW(ctypes.byref(wc))
        if not atom and ctypes.get_last_error() != 1410:  # 1410 = 类已存在
            raise ctypes.WinError(ctypes.get_last_error())
        self.hwnd = user32.CreateWindowExW(
            0, "UsbDisplaySwitchTray", "USB Display Switch", 0,
            0, 0, 0, 0, None, None, hinst, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())

    def _add_icon(self):
        ico = resource_path("app.ico")
        if not os.path.isfile(ico):
            ico = None
        hicon = user32.LoadImageW(
            None, ico, IMAGE_ICON, 32, 32, LR_LOADFROMFILE) if ico else None
        if not hicon:
            hicon = ctypes.windll.user32.LoadIconW(None, 32512)  # 系统默认图标

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYMSG
        nid.hIcon = hicon
        nid.szTip = "USB-显示器联动 (右键菜单)"
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        self.nid = nid

    def run(self):
        self._create_window()
        self._add_icon()
        self.log("已驻留系统托盘 (右键菜单可退出/设置开机自启)")
        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        # 清理
        if self.nid:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.nid))
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
        self.stop_event.set()
