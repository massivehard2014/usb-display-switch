#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
探测工具: 确认 DDC/CI 是否可用, 找出输入源数值和 HID 设备 ID

用法:
  python probe.py                 列出显示器信息和在线 HID 设备
  python probe.py 17              把显示器切到输入源 17 (HDMI1), 测试用
  python probe.py DP1             同上, 用名字
"""

import sys
import agent


def probe_monitors():
    print("=" * 60)
    print("显示器 / DDC/CI 探测")
    print("=" * 60)
    try:
        from monitorcontrol import get_monitors
    except ImportError:
        print("缺少 monitorcontrol, 请先运行 install.bat")
        return

    try:
        monitors = get_monitors()
    except Exception as e:
        print("获取显示器失败: %s" % e)
        print("可能原因: DDC/CI 未在显示器菜单中开启, 或显卡驱动屏蔽了 DDC/CI")
        return

    if not monitors:
        print("未检测到支持 DDC/CI 的显示器")
        return

    for idx, m in enumerate(monitors):
        print("\n--- 显示器 #%d ---" % idx)
        with m:
            try:
                cur = m.get_input_source()
                from monitorcontrol import InputSource
                try:
                    name = InputSource(cur).name
                except ValueError:
                    name = "UNKNOWN"
                print("当前输入源: %d (0x%02X) = %s" % (cur, cur, name))
            except Exception as e:
                print("读取当前输入源失败: %s" % e)

            try:
                caps = m.get_vcp_capabilities()
                vals = caps.get("vcp", {}).get(0x60) or caps.get("cmds", {}).get(0x60)
                print("支持输入源数值 (VCP 0x60): %s" % vals)
                print("对应: 15=DP1, 16=DP2, 17=HDMI1, 18=HDMI2")
            except Exception as e:
                print("读取 capabilities 失败: %s" % e)


def probe_hid():
    print("\n" + "=" * 60)
    print("在线 HID 设备 (用于配置 watch_devices)")
    print("=" * 60)
    ids = agent.list_hid_instance_ids()
    if not ids:
        print("未检测到 HID 设备")
        return
    for i in ids:
        print(i)
    print("\n提示: 键鼠通常是含 VID_xxxx&PID_xxxx 的条目,")
    print("      把其中一段写进 config.json 的 watch_devices 即可。")


def main():
    args = list(sys.argv[1:])
    monitor = 0
    if "--monitor" in args:
        i = args.index("--monitor")
        if i + 1 >= len(args):
            print("--monitor 需要跟一个显示器编号")
            return
        monitor = int(args[i + 1])
        del args[i:i + 2]
    if args:
        value = agent.parse_input(args[0])
        print("尝试把显示器 #%d 切到 %s (VCP 0x60 = %d)" % (monitor, args[0], value))
        ok = agent.switch_input(monitor, value, args[0])
        print("结果: %s" % ("成功" if ok else "失败"))
        return
    probe_monitors()
    probe_hid()


if __name__ == "__main__":
    main()
