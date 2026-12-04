---
name: mijia
description: >
  用技能脚本控制家里已经接入的设备：查看状态、列设备、读规格、读写属性、执行动作和手动场景。
  用户要开关设备、看空调温度、调节新风、跑手动场景时使用。先读后写。令牌只从环境变量读取。
  没有 MCP。
---

# 米家设备

笔记本上的 Codex / Claude Code 用系统里的 `python3` 跑本目录的脚本。脚本只向已经部署的服务发 HTTPS，带 `Authorization: Bearer`。不要自己拼 HTTP，不要改用项目虚拟环境，笔记本上也不要装服务端依赖。

`SKILL_DIR` 是本文件所在目录。

```bash
python3 "$SKILL_DIR/scripts/mijia.py" <命令>
```

## 环境

| 变量 | 用途 |
|---|---|
| `SMART_HOME_BASE_URL` | API 根，无尾部斜杠。远端必须是 `https://`。本机验收只允许精确的 `http://127.0.0.1:8300` |
| `SMART_HOME_TOKEN` | Bearer 令牌。只从环境变量读，不要写进仓库、命令行参数或对话 |

两个变量没设好，或地址不是上面两种时，脚本在打开连接之前失败，退出码 1，stdout 是 JSON。不要打印令牌，也不要打印响应头。

## 先读后写

先跑 `device` 或 `prop-get`，再 `prop-set` 或 `action`。规格里的 `siid`、`piid`、`aiid` 以这次读到的为准。

用户没给出具体温度时，空调一次只改 1℃，改完立刻 `prop-get`。用户给了具体温度时，仍然先读当前值，写完再读回，确认一致后再告诉用户。

大金空调和新风走云端规格属性。不要假设局域网，不要套用灯的 `siid=2`。从 `device` 的规格摘要里找目标温度、模式、风速，以及新风的开关和风量。`writable` 为假的项不要写。

「关掉家里的东西」先 `devices` 列出名称，等用户确认后再逐台写。不要一次关完。服务没有批量关闭接口，不要自己组一批一起写。

不操作摄像头、门锁、扫地机清扫。用户没提到这些设备时不要调用。即使用户直接要求清扫、开锁或看摄像头，也不要 `prop-set` 或 `action`，把这个限制告诉用户。服务器返回 `denied` 时把原因告诉用户。

`ambiguous` 时展示 `candidates`，不要自己挑一个重试。零个命中就告诉用户没找到，不要换一个拼出来的名字再写。

失败时转述 `error.code` 和 `error.message`。连接失败、401、403、404、409、503 都在 stdout 的 JSON 里，退出码是 1。用法错误在 stderr，退出码是 2。

## 命令

```bash
python3 "$SKILL_DIR/scripts/mijia.py" status
python3 "$SKILL_DIR/scripts/mijia.py" devices [--room 房间] [--name 关键词]
python3 "$SKILL_DIR/scripts/mijia.py" device <did>
python3 "$SKILL_DIR/scripts/mijia.py" prop-get (--did <did> | --name <名>) --siid N --piid N
python3 "$SKILL_DIR/scripts/mijia.py" prop-set (--did <did> | --name <名>) --siid N --piid N --value <json>
python3 "$SKILL_DIR/scripts/mijia.py" action (--did <did> | --name <名>) --siid N --aiid N [--in <json数组>]
python3 "$SKILL_DIR/scripts/mijia.py" scenes [--name 关键词]
python3 "$SKILL_DIR/scripts/mijia.py" scene-run (--scene-id <id> | --name <名>)
```

`--value` 和 `--in` 是 JSON。数值写成 `--value=26`，字符串写成 `--value='"cool"'`。`--in` 省略时按空数组发送。`--did` 和 `--name` 只能给一个，`--scene-id` 和 `--name` 也只能给一个。

`devices` 返回 `did`、`name`、`room`、`model`、`online`。`device` 返回规格摘要：`kind`（`prop` 或 `action`）、`siid`、`piid` 或 `aiid`、`description`、`format`、`readable`、`writable`、`unit`、`value_range`、`value_list`，动作还有 `in_params`。写属性的成功体含 `code`，动作的成功体含 `code` 和 `out`。`code` 不是 0 就不要说已经成功。

`status` 只说明进程、登录和 `refresh_ok`，里面没有令牌。`refresh_ok` 为 false 或接口返回 503 时，告诉用户服务暂时刷新失败，不要改设备。
