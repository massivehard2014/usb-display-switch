# USB 切换器 → 显示器信号源自动联动

在两台电脑之间用 USB 切换器共享键鼠时，按一下切换器，显示器信号源自动切到当前接管键鼠的那台电脑。两台电脑各跑一份本程序，**不需要网络互联**。

---

## 一、它解决什么问题

常见场景：一台显示器、两台电脑、一个 2 进 4 出的 USB 切换器。键鼠通过切换器在两台电脑间切换，但显示器信号源得手动按 OSD 按钮切——很烦。本软件把这一步自动化。

## 二、核心原理（为什么这样设计）

关键事实：**DDC/CI 命令只有"当前正在显示的那台电脑"发出，显示器才会响应。** 非活动输入口那台电脑发的命令显示器收不到。

所以正确的触发方向不是"切到哪台、哪台去切画面"，而是反过来：

1. 键鼠在电脑 A，显示器显示 A 的画面（A 是当前信号源）；
2. 按切换器，键鼠被切到电脑 B；
3. **电脑 A 检测到自己的键鼠被拔走，趁自己还是当前信号源，立刻通过 DDC/CI 把显示器切到 B 的视频输入口**；
4. B 的画面出现，键鼠也在 B，切换完成。切回时同理。

这样两台电脑不需要互相通信，逻辑完全对称。

**键鼠被切走的检测**：杂牌 USB 切换器切换时会让键鼠经历一次"断开—重枚举"，Windows 上表现为 HID 设备从设备列表消失。程序用 SetupAPI（`SetupDiGetClassDevs` + `SetupDiEnumDeviceInfo`）轮询在线 HID 设备实例 ID，发现目标设备消失且持续一小段时间（防抖动）就判定为切走。

**显示器切换**：用 [monitorcontrol](https://github.com/newAM/monitorcontrol) 库通过 DDC/CI 写 VCP 0x60（Input Select）。标准值：`15=DP1, 16=DP2, 17=HDMI1, 18=HDMI2`。

## 三、功能特性

- **自动识别 VID/PID**：`watch_devices` 留空即为自动模式。程序记录启动时在线 HID 作为基线，发现一批设备成批消失即判定键鼠切走；首次切换时自动把识别到的 VID/PID 写回配置文件，之后转为精确模式。可用 `ignore_devices` 排除触控板等固定设备，`min_gone` 设定至少几个设备消失才算切换。
- **系统托盘**：常驻托盘、右键菜单（开机自启动、查看识别到的设备、退出）、双击显示当前状态。开机自启写当前用户注册表 `HKCU\...\Run`，不需要管理员权限。
- **单文件 EXE**：PyInstaller 打成 onefile + `--noconsole`；首次运行自动在 exe 同目录生成带中文注释的 `config.json`，带走一个 exe 即可。
- **注释配置**：配置文件支持 `//` 行注释，解析时剥离（不误伤字符串里的 `//`）；自动写回 VID/PID 时只替换对应字段，保留注释。

## 四、文件结构

| 文件 | 作用 |
| --- | --- |
| `agent.py` | 主程序：设备检测、状态机、DDC/CI 切换、配置读写、自动识别 |
| `tray.py` | 系统托盘：纯 ctypes 实现 `Shell_NotifyIconW`、右键菜单、气泡、注册表自启 |
| `probe.py` | 探测工具：列出显示器的 DDC/CI 能力、当前输入源、在线 HID 设备；也可直接切输入源 |
| `generate_icon.py` | 图标生成：纯标准库（struct + zlib 手写 PNG 再封 ICO），生成多尺寸 `app.ico`，无 Pillow 依赖 |
| `build.spec` | PyInstaller 打包配置：onefile、noconsole、内嵌图标与 ico 资源 |
| `config.example.json` | 配置模板（新版本由程序自动生成，此文件供参考） |
| `install.bat` / `probe.bat` / `start.bat` | Windows 下的安装、探测、启动脚本 |
| `app.ico` | 应用图标：蓝色圆角背景 + 显示器 + 橙色双向切换箭头 |
| `使用说明.txt` | 面向最终用户的部署与配置说明 |
| `README.md` | 本文件 |

## 五、编译打包

```bash
pip install pyinstaller monitorcontrol
python -m PyInstaller build.spec --noconfirm --clean
```

产物在 `dist/USB显示切换.exe`（约 8 MB）。`build.spec` 里 `datas=[('app.ico', '.')]` 把图标打进去供托盘加载，`icon='app.ico'` 设为 exe 图标，`console=False` 去掉黑窗口。

重新生成图标：`python generate_icon.py`。

## 六、配置说明

首次运行自动生成的 `config.json`：

```jsonc
{
  "my_input": "HDMI1",      // 本机视频线接的口
  "other_input": "DP2",     // 对方接的口，切走时切到这里（见下方注意事项）
  "monitor_index": 0,       // 显示器编号，单显示器填 0
  "watch_devices": [],      // [] = 自动识别；填了就是精确监听
  "auto_learn": true,       // 自动识别后写回 VID/PID
  "ignore_devices": [],     // 自动识别时忽略的固定 HID
  "min_gone": 1,            // 至少几个 HID 消失才算切走
  "poll_interval": 0.4,     // 检测间隔（秒）
  "absent_debounce": 1.2,   // 消失持续多久才判定切走，防抖动
  "cooldown": 8,            // 两次切换最小间隔（秒）
  "log_file": "sync.log"    // 日志，写在 exe 同目录
}
```

配置在 exe 同目录，onefile 模式下 `agent.py` 用 `sys.executable` 所在目录定位（`__file__` 指向临时解压目录，不能用）。

> **输入源取值要注意**：VX2780-4K-HD 系列真机实测 VCP 0x60 只支持 `16/17/18`，即 DP 口对应的是 `DP2=16`，**不支持 `DP1=15`**。所以接 DP 口请填 `DP2` 或 `16`。程序启动时会读取显示器的 capabilities 校验目标值，不支持会弹框告警（读不到 capabilities 时不阻断）。用 `probe.py` 可核实实际支持值。

> **容错**：配置值非法会弹框说明原因；单次切换失败会在冷却后自动重试，不会永久丢失这次切换；重复双击有单实例互斥保护；explorer 重启后托盘图标会自动重建。

## 七、使用前提

1. 显示器支持并开启 DDC/CI（OSD 菜单里打开，建议关掉 Auto Detect 避免抢着切）。
2. 两台电脑各用一根视频线直连显示器的不同输入口，视频线不经过 USB 切换器。
3. USB 切换器切换时能让键鼠重新枚举（绝大多数杂牌 2in4out 都支持；少数保持连接不重枚举的 Hub 型切换器无法检测）。
4. DDC/CI 通道畅通：无源转接头、虚拟机、远程桌面、NVIDIA Surround / AMD Eyefinity 会挡住 DDC/CI；笔记本内置屏没有 DDC 通道。

满足这些条件后，换任意支持 DDC/CI 的显示器都通用，只需按实际接口调整 `my_input` / `other_input`。

## 八、已知限制

- 切换有 1～2 秒延迟：USB 重新枚举 + DDC/CI 响应都需要时间，属正常现象。
- Windows 上 `monitorcontrol` 在一个显示句柄对应多个物理显示器（Surround/Eyefinity）时不可用。
- 自动模式靠"设备成批消失"判断，若频繁插拔其他 HID 设备可能误触发，用 `ignore_devices` / `min_gone` 缓解。
- 只处理当前活动信号源发命令的场景；若某台电脑关机/睡眠，需要手动切一次显示器。

## 九、技术栈

- Python 3.8+（标准库为主：`ctypes`、`json`、`threading`、`re`）
- `monitorcontrol` 4.2.0（DDC/CI）
- PyInstaller 6.x（打包）
- 所有托盘、图标、配置解析逻辑均为纯标准库实现，无 pywin32 / Pillow 等额外依赖
