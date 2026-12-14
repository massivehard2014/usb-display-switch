# USB 显示切换 (C 版)

纯 Win32 C 实现的「USB 切换器 → 显示器信号源自动联动」工具。**单文件 exe 约 59 KB**，零第三方依赖，不需要 Python 运行时。

## 为什么这么小

Python 版用 PyInstaller 打包，必须把一个 Python 解释器塞进 exe，再怎么裁剪也有 8 MB 底子。C 版直接调用 Windows 系统自带的 DLL：

| 功能 | 实现方式 | 依赖 |
| --- | --- | --- |
| DDC/CI 切输入源 | `dxva2.dll` 的 `SetVCPFeature`（VCP 0x60） | 系统自带 |
| HID 设备枚举 | `SetupAPI`（`SetupDiGetClassDevs` 等） | 系统自带 |
| 系统托盘 | `Shell_NotifyIconW` + 隐藏窗口 | 系统自带 |
| 开机自启 | 注册表 `HKCU\...\Run` | 系统自带 |
| 配置 | INI 风格文本，手写解析 | 无 |
| 图标 | 编译进 exe 资源 | 无 |

运行时依赖只有 `KERNEL32 / USER32 / SHELL32 / ADVAPI32 / SETUPAPI` 和系统 CRT，全是 Win11 自带。

## 功能（与 Python 版对齐）

- 键鼠被 USB 切换器切走时，原电脑趁自己还是当前信号源，用 DDC/CI 把显示器切到对方输入口
- **自动识别 VID/PID**：`watch_devices` 留空即自动模式，首次切换自动把识别到的 VID/PID 写回配置并转精确模式；`ignore_devices` 排除固定设备，`min_gone` 设定最少消失数量
- **系统托盘**：右键菜单（开机自启 / 查看识别到的设备 / 退出）、双击显示配置值与 DDC 实测值
- **单实例互斥**、explorer 重启后自动重建托盘图标
- **切换失败冷却重试**，不会永久丢失一次切换
- 配置带中文注释，写回时保留

## 编译

需要 MinGW-w64（本机用 `scoop install mingw` 装的）：

```bat
build.bat
```

或直接：

```bat
windres -i resource.rc -o resource.o
gcc -municode -Os -s -ffunction-sections -fdata-sections ^
    -Wl,--gc-sections -Wl,--subsystem,windows ^
    main.c resource.o -o USB显示切换.exe ^
    -luser32 -lshell32 -ladvapi32 -lsetupapi -ldxva2
```

`-Os -s --gc-sections` 是体积优化的关键，去掉符号表和未用代码段。

## 使用

1. 把 `USB显示切换.exe` 单独拷到电脑本地（建议 D 盘或文档目录）
2. 双击运行，托盘出现蓝色图标（无窗口是正常的）
3. 首次运行会在 exe 同目录生成带注释的 `config.ini`
4. 用记事本打开，按接线确认 `my_input` / `other_input`：
   - 接 HDMI1 的电脑：`my_input=HDMI1`, `other_input=DP2`
   - 接 DP 的电脑：`my_input=DP2`, `other_input=HDMI1`
   - 改完右键托盘退出，重新双击
5. 按一次切换器，画面自动跟随

## 配置说明

```ini
; 显示器信号源
my_input=HDMI1        ; 本机接的口
other_input=DP2       ; 切走时切到的口（VX2780 的 DP 口是 DP2=16）
monitor_index=0       ; 显示器编号

; 键鼠识别
watch_devices=        ; 留空=自动识别；填 VID_xxxx&PID_xxxx 则精确监听
auto_learn=1          ; 自动识别后写回配置
ignore_devices=       ; 忽略的固定 HID（如触控板）
min_gone=1            ; 至少几个 HID 消失才算切走

; 时序（毫秒）
poll_interval=400
absent_debounce=1200
cooldown=8000

log_file=sync.log
```

`log_file` 和 `sync.log` 写在 exe 同目录。时序单位是**毫秒**（Python 版是秒）。配置支持 `;` / `#` 整行注释和行内注释（`my_input=HDMI1  ; 本机接的口`）。

启动时会读取显示器的 DDC/CI capabilities，如果 `other_input` 不在支持列表里会弹框告警（VX2780-4K-HD 系列实测只支持 16/17/18，DP 口要用 DP2=16，不支持 DP1=15）。读不到 capabilities 时不阻断，只是不校验。

## 前提

1. 显示器开启 DDC/CI（OSD 菜单），建议关掉 Auto Detect
2. 两台电脑各用一根视频线直连显示器不同口，视频线不过 USB 切换器
3. 切换器切换时让键鼠重新枚举（绝大多数杂牌 2in4out 支持）
4. DDC/CI 通道畅通（无源转接头、虚拟机、远程桌面、Surround/Eyefinity 会挡）

## 已知差异

- 配置从 JSON 改成 INI（C 里写 JSON 解析器不划算），字段含义不变，时序单位从秒改成毫秒
- DDC/CI 用 `dxva2.dll`（和 Python 版 monitorcontrol 在 Windows 上的底层相同）；DDC 写入与 capabilities 读取已在 VX2780-4K-HD-2 上实测通过
- 托盘创建失败时（开机自启 explorer 未就绪、远程会话）不退出，降级为后台运行，自动切换功能正常，只是没有右键菜单，需任务管理器结束进程
- 已按代码审查修复：行内注释解析、配置校验失败正确退出、精确模式写回、1MB 栈改堆、长 HID 实例 ID、防抖计时器污染、单实例互斥等

## 文件

- `main.c` — 全部实现（约 880 行）
- `resource.rc` — 图标 + 版本信息
- `app.ico` — 图标
- `build.bat` — 编译脚本（自动探测 gcc）
- `README.md` — 本文件
- `修复说明.md` — 代码审查修复清单
