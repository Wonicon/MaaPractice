# Techcronoss 日常

在 MaaIntegrated 目录运行。首次在新机器使用时，按文末说明准备运行环境。游戏使用已登录 DMM 的当前账号。不要同时运行其他操作该游戏的工具。

| 命令 | 行为 |
| --- | --- |
| `.\Tech.cmd daily --launch` | 游戏没开时走 DMM，执行一轮六项日常 |
| `.\Tech.cmd resume` | 从保存的队列续跑，队列为空时退出 |
| `.\Tech.cmd restart` | **结束当前已核实的 Techcronoss 进程**，经 DMM 重开，恢复未完成队列。空队列只登录 |
| `.\Tech.cmd` | 校准已打开的游戏窗口到 1280×720，不发点击 |
| `.\Tech.cmd login --launch` | 启动并登录到大厅 |
| `.\Tech.cmd raid --restarts 0` | 仅跑一场团本，禁用自动重启 |

日常顺序为 `login` 登录、`stone` 免费石、`reinforce` 领票强化、`raid` 一场团本、`expedition` 远征、`mission` 日周领奖。均可单独指定。无尽团本、剧情和活动仍是普通前端里的手动任务。

## 操作和恢复

- 启动协议为 `dmmgameplayer://play/ACL/techcronossx_cl/cl/win`。进程为 `techcronoss.exe`，窗口类为 `UnityWndClass`，标题为「テクロノスX」。出现多个同名游戏窗口时停止。结束游戏前再核对 PID、创建时间、进程路径和唯一窗口，不关闭 DMM 或其他游戏。
- 使用原生 FramePool 截图和 LegacyEvent 鼠标，和 MGG 共用互斥锁。开着窗口且不遮住待点击的位置。提示出现后等待输入空闲，点击前重新截图，操作后尝试恢复鼠标和焦点。若已由用户接手则让出控制。按住 Esc 可停止后续操作。
- 全程优先识别 FLASH SALE 标题与 TAP TO CLOSE，点击底部。RANK UP 同时核对彩色标题和玩家等级行，点击底部继续。两者均需再次截屏验证。关闭后重读当前步骤，保留未确认的消费。任务达成横幅和 LOADING 等待消失。
- 认出通信错误且没有待确认提交时尝试回标题。自动重启默认每次命令至多一次，`--restarts 0` 禁用，最大 3 次。已发送且结果不明的提交需要在新进程中核对。未知界面、用户占用鼠标或 OCR 不确定时保留现场并停止。
- `debug/tech/checkpoint.json` 保存当前队列、待核实操作和各项结果。新任务会备份未完成的旧队列到 `previous.json`。待核实提交存在时禁止覆盖。恢复时请保持同一账号和同一个游戏日。日志在 `events.jsonl`。设置环境变量 `TECH_TRACE=1` 可额外保留点击前的页面，仅供本地诊断，截图可能包含账号信息。

## 六项日常的判断方式

| 步骤 | Tech.cmd 的操作与核对 |
| --- | --- |
| 登录 | 等待标题，处理已识别的公告和登录奖励，回到大厅后再次核对。 |
| 免费石头 | 检查推荐和「デイリー」的首屏完整商品卡。仅在品名为「デイリー無料ミラクルストーン」、标有「無料」、余次为 1/1 且确认框的 DMM 价格为 0 时提交。核对无偿石增加 10。没有符合条件的可见商品就跳过，不滚动到下方。 |
| 领票强化 | 只选「通常受取」。在等级、好感、突破和技能四类地图分别核对倒数第二关的通关标志，按原流程各扫荡 2 回。已有 2 回时不再加次。票不足跳过，结算后核对同种票的余量。 |
| 团本 | 只跑 85,000 档，要求消耗为 3 票，快速匹配一次。未选中时检查列表中的档位，必要时切换花系。票不足就退出。匹配后如断线，重登只读余票，不再次出击。`debit only` 表示只验证了扣票，无法确认奖励。 |
| 远征 | 「一括受取」可用时领取奖励，选择原编队再次派遣，核对工作中状态。仍在远征时直接返回。 |
| 日常领奖 | 分别核对日、周页和「一括受取」，只点亮起的按钮，领取后检查回执和按钮状态。不会为补进度追加战斗。 |

`daily` 每次都会开始新一轮，可能再次消耗免费票。中断后使用 `resume`。队列清空表示各步骤均已处理，具体领取、消耗和跳过原因见 `completed` 中各项的 `verified` 和 `observations`。

## 普通前端

`interface_tech.json` 的 Techcronoss 预设使用相同六项顺序。九个任务入口及所有带后继的节点均优先检查两条 `[JumpBack]` 弹窗规则。关闭后返回被中断的识别分支。新增节点时应保留这一顺序，可用 `test_pipeline.py` 检查覆盖情况。普通前端直接运行 JSON Pipeline，独立客户端的启动、输入保护、逐项票数核对和断点恢复仅在 `Tech.cmd` 生效。

## 本轮实机验收

在已登录的当前账号上分段执行了一轮。期间按画面调整识别，最终版本再用保存的实机画面离线回放。尚未从冷启动到收尾连续无人值守跑完整轮。没有付费或补充体力。

- DMM 协议启动、登录和 FLASH SALE 关闭已实测。RANK UP 使用历史实机画面回放。跨日登录奖励和免费石到账分支本轮未在实机触发。
- 商店两个首屏只有付费商品，本轮跳过。领取普通票后，四类强化均在 HARD 4 完成 2 回，各扣 320 张对应票。
- 花系 85,000 团本进入 10 人匹配，结算时被通信错误 1003 遮挡。重启后两次读取余票均为 458，出击前为 461。未重打，未核实奖励。
- 收取远征奖励后，五队均按原编队重新出发。日任务显示 8/8，日奖和可领的周奖均有回执，两个一键领取按钮均已变灰。结束时回到大厅，待办和待核实提交均为空。
- 本机可查看 [检查点](../../debug/tech/checkpoint.json)、[团本断线画面](../../debug/tech/result2.png)、[再次派遣](../../debug/tech/trace_slot1_exp_home.png)、[日奖领取后](../../debug/tech/day_after.png) 和 [周奖领取后](../../debug/tech/week_after.png)。运行记录可能含账号信息，保存在被 Git 忽略的本地目录。后续运行会更新检查点和同名截图。

## 新机器安装与离线测试

使用 Windows x64、Python 3.11 或更高版本及已登录的 DMM Game Player。保留仓库的 `resource` 和 `resource_tech`，在 `resource_tech/model/ocr` 下准备 `det.onnx`、`rec.onnx` 和 `keys.txt`。与 MGG 共用已有的 `.mgg-lib`。仅在缺少独立依赖时从仓库根目录安装。

```powershell
python -m pip install --target .mgg-lib -r tools\mgg\requirements.txt
```

以下命令使用模拟输入或 MaaFW 自定义控制器，不会向游戏发送操作。依赖本地历史截图的用例需要保留对应素材。

```powershell
$env:PYTHONPATH = ".mgg-lib;tools\mgg"
$env:PYTHONUTF8 = "1"
python -B -m unittest discover -s tools/tech -p "test_*.py"
if (Test-Path tools/mgg/test_recovery.py) {
    python -B tools/mgg/test_recovery.py
}
```
