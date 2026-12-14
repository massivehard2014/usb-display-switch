# USB 切换器 → 显示器信号源联动工具

按一下 USB 切换器把键鼠切到另一台电脑，显示器画面自动跟着切过去。两台电脑各跑一个后台小程序，**不需要联网通信**。

## 核心原理

关键点在于：**DDC/CI 命令只能由当前正在显示的那台电脑发出，显示器才会响应。**

```
键鼠在 A，显示器显示 A 的画面
        │
        │ 按切换器，键鼠被切到 B
        ▼
A 检测到自己的键鼠被拔走
        │
        │ A 趁自己还是当前信号源，用 DDC/CI 把显示器切到 B 的视频口
        ▼
B 的画面出现，键鼠也在 B —— 完成
```

反过来同理。所以程序只需要在"键鼠被切走"的瞬间动作，由被切走的那台发命令；让刚接管键鼠的电脑去切是行不通的，因为此时它还不是显示器的信号源。

检测切换用 SetupAPI 轮询 HID 设备：键鼠被物理切走时会触发设备重新枚举，程序据此判断。全程无需切换器提供任何软件接口，杂牌 USB 2in4out 切换器即可。

## 两个版本

| | **C 版**（`usb-switch-c/`） | Python 版（`usb-display-switch/`） |
| --- | --- | --- |
| 状态 | **推荐**，持续维护 | 早期实现，保留作参考 |
| exe 体积 | **约 60 KB** | 约 8.3 MB |
| 依赖 | 零第三方依赖，纯 Win32 API | PyInstaller + Python 运行时 |
| 配置 | `config.ini`（INI，带注释） | `config.json`（JSON，带注释） |
| 编译 | MinGW-w64，`build.bat` 一键 | PyInstaller，`build.spec` |

功能两者对齐：自动识别 VID/PID、托盘右键菜单（开机自启 / 查看设备 / 退出）、双击显示状态、单实例互斥、explorer 重启重建图标、切换失败冷却重试、输入源支持校验。

体积差异的原因：Python 版必须把整个解释器塞进 exe；C 版直接调用 Windows 自带的 `dxva2.dll`（DDC/CI）、`SetupAPI`（HID 枚举）、`Shell_NotifyIconW`（托盘），不需要打包运行时。

## 快速开始

1. 下载 `usb-switch-c/release/USB显示切换.exe`，**两台电脑各放一份**（建议放 D 盘或文档目录，别放需要管理员权限的路径）
2. 双击运行，托盘出现蓝色图标（没有窗口是正常的）
3. 首次运行自动在 exe 同目录生成带中文注释的 `config.ini`
4. 用记事本打开，只需确认两个字段：

   | 接线 | `my_input` | `other_input` |
   | --- | --- | --- |
   | A 机接 HDMI1，B 机接 DP | `HDMI1` | `DP2` |
   | B 机接 DP，A 机接 HDMI1 | `DP2` | `HDMI1` |

   > VX2780-4K-HD 系列实测 VCP 0x60 只支持 `16/17/18`，DP 口对应 **DP2=16**，不支持 DP1=15。程序启动时会读显示器 capabilities 校验，填错会弹框告警。

5. 右键托盘图标 → 退出，再重新双击 exe 使配置生效（**配置不是热加载**）
6. 按一次切换器，画面在 1～2 秒内跟随。VID/PID 在首次切换时自动识别并写回配置

出问题时看 exe 同目录的 `sync.log`。

## 硬件前提

缺一不可：

1. **显示器开启 DDC/CI**（OSD 菜单里手动开），建议同时关掉 Auto Detect，否则会和软件抢着切
2. **两台电脑各用一根视频线直连显示器不同输入口**，视频线不过 USB 切换器。如果用的是 HDMI+USB 一体的 KVM，画面本来就会跟着切，用不上这个软件
3. **切换器切键鼠时要让电脑感知到设备断开重连**（触发 HID 重新枚举）。绝大多数杂牌 2in4out 切换器支持；少数带 Hub 芯片、刻意保持连接的切换器不行
4. **DDC/CI 通道畅通**：无源转接头、虚拟机、远程桌面、NVIDIA Surround / AMD Eyefinity 会挡住

输入源编号多数按标准（DP1=15、HDMI1=17、HDMI2=18），但个别显示器不按标准。`probe.py`（Python 版）可以读出实际支持值。

## 项目结构

```
.
├── README.md                      本文件
├── LICENSE                        MIT
├── usb-switch-c/                  C 版（推荐）
│   ├── main.c                     全部实现：配置/DDC/HID/托盘/状态机
│   ├── resource.rc                图标 + 版本信息
│   ├── app.ico                    图标
│   ├── build.bat                  编译脚本（自动探测 gcc）
│   ├── README.md                  C 版详细说明
│   ├── 修复说明.md                代码审查修复清单
│   └── release/
│       ├── USB显示切换.exe        成品，约 60 KB
│       ├── README.md
│       └── 修复说明.md
└── usb-display-switch/            Python 版（早期实现）
    ├── agent.py                   主程序/状态机/自动识别
    ├── tray.py                    系统托盘/右键菜单
    ├── probe.py                   显示器与 HID 探测工具
    ├── generate_icon.py           图标生成
    ├── build.spec                 PyInstaller 配置
    ├── config.example.json        带注释的配置模板
    ├── install.bat / probe.bat / start.bat
    ├── README.md / 使用说明.txt
    └── release/USB显示切换.exe    成品，约 8.3 MB
```

## 编译

**C 版**（需要 MinGW-w64，例如 `scoop install mingw`）：

```bat
cd usb-switch-c
build.bat
```

**Python 版**：

```bat
pip install pyinstaller monitorcontrol
cd usb-display-switch
python -m PyInstaller build.spec --noconfirm --clean
```

## 配置要点

C 版 `config.ini`（时序单位为毫秒）：

```ini
my_input=HDMI1          ; 本机视频线接的口
other_input=DP2         ; 切走时切到的口
monitor_index=0

watch_devices=          ; 留空=自动识别；填 VID_xxxx&PID_xxxx 则精确监听
auto_learn=1            ; 自动识别后写回配置
ignore_devices=         ; 排除固定 HID（如触控板）
min_gone=1              ; 至少几个 HID 消失才算切走

poll_interval=400
absent_debounce=1200
cooldown=8000
log_file=sync.log
```

支持 `;` / `#` 整行注释和行内注释。修改配置后需重启程序。

自动识别的工作方式：启动时记录在线 HID 作为基线 → 一批设备同时消失即判定键鼠被切走 → 切显示器并把 VID/PID 写回配置 → 之后转为精确监听，更稳。`ignore_devices` 和 `min_gone` 用来防止误判。

## 许可

MIT — 见 [LICENSE](LICENSE)。
