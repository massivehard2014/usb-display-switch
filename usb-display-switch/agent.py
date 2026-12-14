#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
USB 切换器 -> 显示器信号源 自动联动守护程序

原理:
  杂牌 USB 切换器切走键鼠时,原电脑会看到 HID 设备被拔出。
  此时原电脑仍是显示器的当前信号源,趁这个窗口发 DDC/CI 命令,
  把显示器切到另一台电脑的输入口即可。

  两台电脑各跑一份本程序,不需要网络互联。

依赖:
  Python 3.8+  和  monitorcontrol   (pip install monitorcontrol)

用法:
  python agent.py [config.json]
"""

import ctypes
import json
import os
import re
import sys
import threading
import time
from ctypes import wintypes

def app_dir():
    """onefile 打包后 __file__ 在临时目录, 配置文件/日志应放 exe 所在目录。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = app_dir()
LOG_FILE = None
CONSOLE_MODE = False


def fatal(title, message):
    """配置/启动错误: 控制台打印或弹框, 然后退出。"""
    log("%s: %s" % (title, message))
    if CONSOLE_MODE:
        print("[%s] %s" % (title, message))
    else:
        try:
            ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
        except Exception:
            pass
    sys.exit(1)


# ---------------------------------------------------------------- 日志
def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    try:
        print(line, flush=True)
    except Exception:
        pass
    if LOG_FILE:
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


# ------------------------------------------------- HID 设备检测(SetupAPI)
class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.c_void_p),
    ]


class SP_DEVINFO_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("ClassGuid", GUID),
        ("DevInst", wintypes.DWORD),
        ("Reserved", ctypes.c_void_p),
    ]


def _make_guid(text):
    parts = text.strip().strip("{}").split("-")
    g = GUID()
    g.Data1 = int(parts[0], 16)
    g.Data2 = int(parts[1], 16)
    g.Data3 = int(parts[2], 16)
    raw = bytes.fromhex(parts[3] + parts[4])
    for i in range(8):
        g.Data4[i] = raw[i]
    return g


GUID_HID = _make_guid("{4d1e55b2-f16f-11cf-88cb-001111000030}")
DIGCF_PRESENT = 0x00000002
DIGCF_DEVICEINTERFACE = 0x00000010
ERROR_NO_MORE_ITEMS = 259
INVALID_HANDLE = wintypes.HANDLE(-1).value

_setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
_setupapi.SetupDiGetClassDevsW.argtypes = [
    ctypes.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD
]
_setupapi.SetupDiGetClassDevsW.restype = wintypes.HANDLE
_setupapi.SetupDiEnumDeviceInfo.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(SP_DEVINFO_DATA)
]
_setupapi.SetupDiEnumDeviceInfo.restype = wintypes.BOOL
_setupapi.SetupDiGetDeviceInstanceIdW.argtypes = [
    wintypes.HANDLE, ctypes.POINTER(SP_DEVINFO_DATA), wintypes.LPWSTR,
    wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
]
_setupapi.SetupDiGetDeviceInstanceIdW.restype = wintypes.BOOL
_setupapi.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]
_setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL


def list_hid_instance_ids():
    """返回当前在线的所有 HID 设备实例 ID (只在设备真正存在时列出)。"""
    hdev = _setupapi.SetupDiGetClassDevsW(
        ctypes.byref(GUID_HID), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE
    )
    if hdev == INVALID_HANDLE:
        return []
    ids = []
    try:
        idx = 0
        while True:
            devinfo = SP_DEVINFO_DATA()
            devinfo.cbSize = ctypes.sizeof(devinfo)
            ok = _setupapi.SetupDiEnumDeviceInfo(hdev, idx, ctypes.byref(devinfo))
            if not ok:
                if ctypes.get_last_error() == ERROR_NO_MORE_ITEMS:
                    break
                idx += 1
                continue
            idbuf = ctypes.create_unicode_buffer(1024)
            if _setupapi.SetupDiGetDeviceInstanceIdW(
                hdev, ctypes.byref(devinfo), idbuf, len(idbuf), None
            ):
                ids.append(idbuf.value)
            idx += 1
    finally:
        _setupapi.SetupDiDestroyDeviceInfoList(hdev)
    return ids


# ---------------------------------------------------------------- DDC/CI
_INPUT_NAMES = {
    "DP1": 0x0F, "DP2": 0x10, "HDMI1": 0x11, "HDMI2": 0x12,
    "ANALOG1": 0x01, "DVI1": 0x03,
}


def parse_input(value):
    if isinstance(value, int):
        return value
    s = str(value).strip()
    if s.isdigit():
        return int(s)
    return _INPUT_NAMES[s.upper()]


def check_input_support(monitor_index, input_value):
    """校验目标输入源是否被显示器支持。返回 (是否支持, 说明)。读不到时不阻断。"""
    try:
        from monitorcontrol import get_monitors
        monitors = get_monitors()
        if monitor_index >= len(monitors):
            return False, "显示器索引 %d 超出范围(共 %d 台)" % (monitor_index, len(monitors))
        with monitors[monitor_index] as m:
            caps = m.get_vcp_capabilities()
        allowed = caps.get("inputs") or []
        if not allowed:
            return True, "显示器未报告输入源列表, 跳过校验"
        allowed = [int(x) for x in allowed]
        return input_value in allowed, "支持值 %s" % sorted(allowed)
    except Exception as e:
        return True, "读取 capabilities 失败(%s), 跳过校验" % e


def switch_input(monitor_index, input_value, label, retries=3):
    """用 DDC/CI 把指定显示器切到目标输入口。必须在本机是当前信号源时调用。"""
    from monitorcontrol import get_monitors

    last_err = None
    for attempt in range(retries):
        try:
            monitors = get_monitors()
            if not monitors:
                raise RuntimeError("monitorcontrol 未检测到支持 DDC/CI 的显示器")
            if monitor_index < 0 or monitor_index >= len(monitors):
                raise RuntimeError(
                    "monitor_index=%d 超出范围,实际检测到 %d 台"
                    % (monitor_index, len(monitors))
                )
            monitor = monitors[monitor_index]
            with monitor:
                monitor.set_input_source(input_value)
            log("显示器 %d 已切到 %s (VCP 0x60 = %d)" %
                (monitor_index, label, input_value))
            return True
        except Exception as e:
            last_err = e
            if attempt < retries - 1:
                time.sleep(0.4)
    log("切换失败: %s" % last_err)
    return False


# ---------------------------------------------------------------- 自动识别
_VIDPID_RE = re.compile(r"VID_[0-9A-Fa-f]{4}&PID_[0-9A-Fa-f]{4}")


def online_vidpids(ignore=None):
    """当前在线 HID 设备的 VID/PID 集合(去重)。"""
    ignore = [x.upper() for x in (ignore or [])]
    result = set()
    for iid in list_hid_instance_ids():
        m = _VIDPID_RE.search(iid)
        if m:
            key = m.group(0).upper()
            if not any(x in key for x in ignore):
                result.add(key)
    return result


# ---------------------------------------------------------------- 主逻辑
class Agent:
    def __init__(self, cfg, cfg_path=None):
        self.cfg = cfg
        self.cfg_path = cfg_path or os.path.join(APP_DIR, "config.json")
        self.watch = [str(x).upper() for x in cfg.get("watch_devices", [])]
        self.auto_mode = not self.watch
        self.auto_learn = bool(cfg.get("auto_learn", True))
        self.ignore = [str(x).upper() for x in cfg.get("ignore_devices", [])]
        self.min_gone = int(cfg.get("min_gone", 1))
        self.poll = float(cfg.get("poll_interval", 0.5))
        self.debounce = float(cfg.get("absent_debounce", 0.5))
        self.cooldown = float(cfg.get("cooldown", 10))
        self.monitor_index = int(cfg.get("monitor_index", 0))
        self.my_input = parse_input(cfg["my_input"])
        self.other_input = parse_input(cfg["other_input"])
        self.present = None
        self.absent_since = None
        self.last_switch = 0.0
        self.last_attempt = 0.0
        # 自动模式状态
        self.baseline = None
        self.baseline_since = None
        self.learned_keys = []
        self.learning = False
        self._last_gone = set()

    def devices_present(self):
        if self.auto_mode:
            return True  # 自动模式靠变化检测,没有"某设备"概念
        ids = [i.upper() for i in list_hid_instance_ids()]
        return any(any(key in i for key in self.watch) for i in ids)

    def save_learned(self, keys):
        """把自动识别到的 VID/PID 写回配置文件, 转成精确模式。"""
        keys = [k.upper() for k in keys]
        try:
            with open(self.cfg_path, "r", encoding="utf-8-sig") as f:
                original = f.read()
            updated = replace_json_field(original, "watch_devices", keys)
            with open(self.cfg_path, "w", encoding="utf-8") as f:
                f.write(updated)
            self.watch = keys
            self.auto_mode = False
            self.learned_keys = keys
            self.learning = False
            log("自动识别完成, 已写入配置: %s" % ", ".join(keys))
            return True
        except Exception as e:
            log("写入配置失败(不影响本次运行): %s" % e)
            self.learned_keys = keys
            self.learning = False
            return False

    def tick(self):
        if self.auto_mode:
            self._tick_auto()
        else:
            self._tick_manual()

    def _tick_manual(self):
        now = time.time()
        present = self.devices_present()
        if self.present is None:
            self.present = present
            log("初始状态: 键鼠%s本机" % ("在" if present else "不在"))
            return
        if self.present and not present:
            if self.absent_since is None:
                self.absent_since = now
            elif (now - self.absent_since >= self.debounce and
                  now - self.last_switch >= self.cooldown and
                  now - self.last_attempt >= self.cooldown):
                self.last_attempt = now
                log("检测到键鼠被切走 -> 正在切换显示器信号源...")
                if switch_input(self.monitor_index, self.other_input,
                                str(self.cfg["other_input"])):
                    self.last_switch = now
                    self.present = False
                    self.absent_since = None
                else:
                    # 失败: 保持 present=True 与 absent_since, 冷却后下一轮重试
                    log("切换失败, 将在冷却后重试")
        elif not self.present and present:
            log("键鼠切回本机,等待对方电脑切换显示器")
            self.present = True
            self.absent_since = None
        else:
            self.absent_since = None

    def _tick_auto(self):
        now = time.time()
        cur = online_vidpids(self.ignore)

        if self.baseline is None:
            self.baseline = set(cur)
            self.baseline_since = now
            log("自动识别模式: 基线记录 %d 个 HID 设备, 等待切换事件" % len(cur))
            return

        gone = self.baseline - cur
        if not gone:
            # 设备齐全: 更新基线并确认"键鼠在本机"
            self.baseline = set(cur)
            self.baseline_since = now
            if self.present is False:
                log("键鼠切回本机,等待对方电脑切换显示器")
            self.present = True
            return

        # 有设备消失: 保持基线不变, 等 debounce 确认是切换器切走
        if self.absent_since is None or gone != self._last_gone:
            self.absent_since = now
            self._last_gone = set(gone)
        if (len(gone) >= self.min_gone and
                now - self.absent_since >= self.debounce and
                now - self.last_switch >= self.cooldown and
                now - self.last_attempt >= self.cooldown):
            self.last_attempt = now
            log("自动识别: %d 个 HID 设备被切走 -> %s (原因: %s)" % (
                len(gone), ", ".join(sorted(gone)), ", ".join(sorted(gone))))
            ok = switch_input(self.monitor_index, self.other_input,
                              str(self.cfg["other_input"]))
            if not ok:
                # 切换失败: 不写配置、不动基线, 冷却后重试
                log("切换失败, 将在冷却后重试 (本次不写入配置)")
                self.absent_since = now
                return
            if self.auto_learn or self.learning:
                self.save_learned(sorted(gone))
            self.last_switch = now
            self.present = False
            self.baseline = set(cur)
            self.absent_since = None
            self._last_gone = set()


def run_detection(agent, stop_event):
    while not stop_event.is_set():
        try:
            agent.tick()
        except Exception as e:
            log("检测异常: %s" % e)
        stop_event.wait(agent.poll)


def detect_config_path(args):
    for a in args:
        if a.lower().endswith(".json"):
            return a
    return os.path.join(APP_DIR, "config.json")


def strip_json_comments(text):
    """去掉 // 行注释, 让配置文件可以带说明。保留字符串里的 //。"""
    out = []
    for line in text.splitlines():
        in_str = False
        esc = False
        cut = len(line)
        for i, ch in enumerate(line):
            if esc:
                esc = False
                continue
            if ch == "\\" and in_str:
                esc = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if not in_str and ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                cut = i
                break
        out.append(line[:cut])
    return "\n".join(out)


def load_config(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        text = f.read()
    return json.loads(strip_json_comments(text))


def replace_json_field(text, field, value):
    """替换顶层字段的值, 保留文件里的注释和其他内容。"""
    import re
    encoded = json.dumps(value, ensure_ascii=False)
    pattern = re.compile(
        r'("' + re.escape(field) + r'"\s*:\s*)(\[[^\]]*\]|"[^"]*"|[^,\n}]+)')
    if pattern.search(text):
        return pattern.sub(lambda m: m.group(1) + encoded, text, count=1)
    # 字段不存在: 在最后一个 } 前插入, 按前一段是否有内容决定是否补逗号
    idx = text.rfind("}")
    if idx < 0:
        return text
    head = text[:idx].rstrip()
    sep = "" if head.endswith("{") or not head else ",\n"
    return head + sep + '  "%s": %s\n' % (field, encoded) + text[idx:]


DEFAULT_CONFIG = """{
  // ===== 显示器信号源 =====
  // 本机视频线接的口 / 切走时把显示器切到的口
  // 可用名字: HDMI1 HDMI2 DP1 DP2, 或直接用实测数字。
  // 注意: VX2780-4K-HD 系列实测支持 16/17/18, 不支持 15(DP1),
  //       它的 DP 口对应的是 DP2=16。请用 probe 工具核实后填写。
  // 标准值参考: 15=DP1 16=DP2 17=HDMI1 18=HDMI2
  "my_input": "HDMI1",
  "other_input": "DP2",

  // 第几台显示器, 单显示器填 0
  "monitor_index": 0,

  // ===== 键鼠识别 =====
  // 留空 [] = 自动识别 (推荐, 首次切换后自动写入 VID/PID)
  // 也可手动填, 例: ["VID_046D&PID_C52B"]
  "watch_devices": [],

  // 自动识别后是否把结果写回本文件 (true/false)
  "auto_learn": true,

  // 自动识别时忽略的固定 HID 设备, 如触控板/内置键盘
  // 例: ["VID_04F3"] 防止误判
  "ignore_devices": [],

  // 至少几个 HID 设备消失才算键鼠被切走, 默认 1
  "min_gone": 1,

  // ===== 时序 (一般不用改) =====
  // 检测间隔秒数
  "poll_interval": 0.4,
  // 键鼠消失持续多久才判定为切走, 防抖动
  "absent_debounce": 1.2,
  // 两次切换的最小间隔秒数
  "cooldown": 8,

  // 日志文件名, 写在 exe 同目录
  "log_file": "sync.log"
}
"""


def ensure_config(path):
    """配置文件不存在时自动生成一个带注释的默认配置。"""
    if os.path.isfile(path):
        return False
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(DEFAULT_CONFIG)
        return True
    except Exception as e:
        try:
            ctypes.windll.user32.MessageBoxW(
                0, "无法创建配置文件:\n%s\n\n请检查目录权限。" % e,
                "USB-显示器联动", 0x10)
        except Exception:
            pass
        sys.exit(1)


def main():
    global LOG_FILE, CONSOLE_MODE
    args = sys.argv[1:]
    console_mode = "--console" in args
    CONSOLE_MODE = console_mode

    # 单实例互斥: 防止重复双击起多个进程写坏配置/日志
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    mutex = kernel32.CreateMutexW(None, False, "Global\\UsbDisplaySwitchAgent")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        msg = "USB显示切换已经在运行, 请勿重复启动。"
        if console_mode:
            print(msg)
        else:
            ctypes.windll.user32.MessageBoxW(0, msg, "USB显示切换", 0x40)
        sys.exit(0)

    cfg_path = detect_config_path(args)

    created = ensure_config(cfg_path)
    try:
        cfg = load_config(cfg_path)
    except Exception as e:
        fatal("USB显示切换 - 配置错误",
              "配置文件解析失败: %s\n\n%s" % (cfg_path, e))

    LOG_FILE = cfg.get("log_file")
    if LOG_FILE and not os.path.isabs(LOG_FILE):
        LOG_FILE = os.path.join(APP_DIR, LOG_FILE)

    if created:
        log("已自动生成配置文件: %s (用记事本打开可修改, 内含注释说明)" % cfg_path)

    try:
        agent = Agent(cfg, cfg_path)
    except (KeyError, ValueError, TypeError) as e:
        fatal("USB显示切换 - 配置错误",
              "配置项取值无法识别: %s\n\n"
              "my_input / other_input 只能是 DP1 DP2 HDMI1 HDMI2 "
              "DVI1 ANALOG1 或数字(如 16)。\n"
              "配置文件: %s" % (e, cfg_path))

    # 启动时校验目标输入源是否被显示器支持, 配错就明确告警(不阻断)
    supported, detail = check_input_support(agent.monitor_index, agent.other_input)
    if not supported:
        warn = ("目标输入源 %s(0x%02X) 不在显示器支持列表内 (%s)。\n"
                "切换可能无效! 请运行 probe 工具核实后修改 config.json。" % (
                    cfg["other_input"], agent.other_input, detail))
        log("警告: " + warn)
        if not console_mode:
            try:
                ctypes.windll.user32.MessageBoxW(
                    0, warn, "USB显示切换 - 配置告警", 0x30)
            except Exception:
                pass
    else:
        log("输入源校验: %s(0x%02X) %s" % (
            cfg["other_input"], agent.other_input, detail))

    mode = "自动识别" if agent.auto_mode else "精确监听"
    log("启动: 本机=%s(0x%02X) 对方=%s(0x%02X) 显示器#%d 模式=%s 监听=%s" % (
        cfg["my_input"], agent.my_input,
        cfg["other_input"], agent.other_input,
        agent.monitor_index, mode,
        agent.watch if agent.watch else "自动(首次切换后自动写入配置)"))

    stop_event = threading.Event()
    worker = threading.Thread(
        target=run_detection, args=(agent, stop_event), daemon=True)
    worker.start()

    if console_mode:
        log("控制台模式 (Ctrl+C 退出)")
        try:
            while not stop_event.is_set():
                stop_event.wait(0.5)
        except KeyboardInterrupt:
            stop_event.set()
            log("已停止")
    else:
        import tray
        tray.TrayApp(agent, stop_event, log).run()


if __name__ == "__main__":
    main()
