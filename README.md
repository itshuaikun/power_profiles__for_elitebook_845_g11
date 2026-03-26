# power_profile

用于 Linux 笔记本的本地电源档位切换与遥测记录工具，先针对 `HP EliteBook 845 G11 + Ryzen 7 8840HS` 这类支持 `platform_profile + amd-pstate-epp` 的机器。

它解决两件事：

- 快速切换一组针对 `HP EliteBook 845 G11 + Ryzen 7 8840HS` 调过的电源 preset
- 持续记录温度、功耗、频率、负载和事件，后面再用数据分析风扇噪音和系统调优

## 设计边界

- 不依赖 `power-profiles-daemon`
- 优先直接读写 `/sys`
- 切换 preset 时按需 `sudo`
- 后台采样走 `systemd --user`
- 这台 HP 在 Linux 下通常读不到真实 `fan RPM`，所以 v1 用温度/功耗/频率/负载做代理信号

## 安装

```bash
cd ~/Programming/tools/power_profile
uv sync
```

常用入口：

```bash
uv run power-profile status
uv run power-profile list
uv run power-profile apply balanced
uv run power-profile set temporary office
uv run power-profile set persistent office
uv run power-profile tui
```

## 内建 preset

- `meeting`: 最安静，适合会议、写文档、远程桌面
- `quiet`: 纯保守档，不限制频率上限但直接关 boost
- `cool`: 低功耗档，保留短促 boost，适合网页和轻办公
- `office`: 给这台 HP 日常办公用的主力档，优先压风扇尖峰
- `balanced`: 不限最大频率，靠 `balance_power` 控制激进程度
- `coding`: 写代码和轻量编译，比 `performance` 更稳更安静
- `compile`: 编译/导出/批处理，高性能但略微收一下上限
- `performance`: 厂商性能档，允许较积极的 boost
- `turbo`: 最激进，预期温度和风扇都最高

## 常用命令

查看当前状态：

```bash
uv run power-profile status
```

列出所有内建和自定义 preset：

```bash
uv run power-profile list
```

切换 preset：

```bash
uv run power-profile apply cool
```

临时切换，只影响当前运行态，不改变长期默认：

```bash
uv run power-profile set temporary meeting
```

长期切换，会把工具默认 preset 改掉，并立即应用：

```bash
uv run power-profile set persistent office
```

查看当前配置的长期默认：

```bash
uv run power-profile default get
```

例如：

```bash
uv run power-profile apply office
uv run power-profile apply meeting
uv run power-profile apply compile
```

把当前系统状态保存成自定义 preset：

```bash
uv run power-profile save-current office
```

比较两个 preset 的差异：

```bash
uv run power-profile diff balanced performance
```

## 录制与标记

开始一段高频采样录制：

```bash
uv run power-profile record start --tag compile --interval 1
```

停止录制：

```bash
uv run power-profile record stop
```

插入一条人工事件标记：

```bash
uv run power-profile note add "风扇开始明显"
```

## 后台采样

安装用户级 `systemd` 单元：

```bash
uv run power-profile daemon install
```

启用 10 秒一次的后台采样：

```bash
uv run power-profile daemon enable
```

关闭后台采样：

```bash
uv run power-profile daemon disable
```

默认数据位置：

- 配置：`~/.config/power_profile/config.toml`
- 数据库：`~/.local/share/power_profile/telemetry.db`
- 状态文件：`~/.local/state/power_profile/`

## 分析命令

24 小时概览：

```bash
uv run power-profile analyze summary --since 24h
```

按 preset 比较最近 7 天：

```bash
uv run power-profile analyze compare --since 7d --group-by preset_name
```

找“低负载高温”窗口：

```bash
uv run power-profile analyze hotspots --since 24h --max-load 3 --min-cpu-temp 85
```

分析单次录制会话：

```bash
uv run power-profile analyze session 3
```

## TUI

TUI 依赖 `textual`，安装依赖后运行：

```bash
uv run power-profile tui
```

界面里会展示：

- 当前 preset、platform profile、EPP、boost
- CPU/GPU/NVMe/ACPI 温度
- GPU 功耗和 CPU 频率
- 最近样本趋势和最近的人工标记
- 底部 preset 快捷按钮

如果不是 root，TUI 只读；切换 preset 会提示你使用 `sudo power-profile apply <preset>`。
