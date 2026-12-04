# smart-home

家里设备的 HTTP 服务。笔记本上的 Codex / Claude Code 按 `skills/mijia/SKILL.md` 运行 `skills/mijia/scripts/mijia.py`。脚本用系统里的 `python3`，不进项目虚拟环境，只带 Bearer 调用本服务。

本仓库没有 MCP，不监听 `/mcp/`。服务只监听 `127.0.0.1:8300`。公网入口是入口机 TLS，反代到应用机的 `18300`，再由应用机反代到 `127.0.0.1:8300`。`18300` 只允许入口机访问。Bearer 校验在服务进程里，反代不做鉴权。

技能脚本读 `SMART_HOME_BASE_URL` 和 `SMART_HOME_TOKEN`。去掉尾部斜杠之后，远端只接受 `https://`，本机验收只接受精确的 `http://127.0.0.1:8300`。其它地址在打开连接之前失败，并且不打印令牌。

## 状态页

浏览器打开服务根路径。本机是 `http://127.0.0.1:8300/`，远端是部署好的 HTTPS。页面只读：按房间显示设备在线状态和可读属性的当前值，用来核对助手的修改。不在页面上登录小米，也不在页面上改设备。

进入时贴上 `SMART_HOME_TOKEN`，或贴一把在页面上签发的调用令牌。令牌只留在当前标签页。环境令牌不能在页面上查看或删除。签发出来的命名令牌明文只出现一次，撤回后立即失效。小米账号仍用应用机上的 `smart-home login`。

## 开发机

开发机没有家里的小米账号。登录写在应用机的第 1 步。

开发机可以做的测试不访问小米云，也不读取真实 oauth 文件。解释器是 uv 管理的 CPython 3.11.16，`.python-version` 把版本钉死，不改 pyenv 全局。

```bash
uv run pytest
```

覆盖三类：

1. 缺凭证。未设置 `SMART_HOME_TOKEN` 或 `SMART_HOME_HOME_ID` 时，`serve` 退出码为 1，并且没有监听套接字。`--host 0.0.0.0`、局域网地址、其它回环地址，或不是 `8300` 的端口，同样退出码为 1。
2. 错误凭证。不带 `Authorization`、Bearer 为空、Bearer 错误，都是 401。日志里没有 `Authorization`，也没有令牌明文。
3. 正确凭证。正确的 Bearer 调用 `GET /health` 和 `GET /api/status` 得到 200。没有 oauth 文件时，status 的已登录字段为 false，假云端客户端的方法不会被调用。

## 应用机

按下面的顺序做。前一步失败就停止。

1. SSH 到应用机，用已经同步了大金的小米账号跑 `uv run smart-home login`，把打印的家庭 id 写入 `/etc/smart-home.env` 的 `SMART_HOME_HOME_ID`。令牌写在同一份文件的 `SMART_HOME_TOKEN`，权限 `0600`。
2. 用 `deploy/smart-home.service` 把进程拉起来，确认它听在 `127.0.0.1:8300`。进程没起来就停。然后在应用机上把 `SMART_HOME_BASE_URL` 设为 `http://127.0.0.1:8300`，令牌只放在 `SMART_HOME_TOKEN` 环境变量里，用技能脚本跑 `devices`。JSON 里要同时有大金室内机和新风。如果没有大金，只记录与空调相关设备的 `did`、`name`、`model`、`urn`、`online`、`room_name`，逐字段摘取。不要记录原始字典或 token，不要改去接 miot-x。
3. `device` 能给出规格摘要。按摘要里的目标温度做 `prop-get`，能读回当前设定温度。
4. 从笔记本访问公网 HTTPS。示例域名是 `https://smarthome.aimo.plus`，以实际部署为准，仓库不假设这条 DNS 已经存在。不带令牌访问 `/api/status` 得到 401。带 `SMART_HOME_TOKEN` 则 `status` 成功。不要使用会打印请求头的参数，不要把令牌写进命令行。
5. 用 Claude Code 或 Codex 问「空调现在多少度」。只读不写。
6. 设定温度调高 1℃，读回的值与写入一致，再改回原值。
7. 对新风做一次开、读状态、关。

## 线上

镜像由 GitHub Actions 推到 `ghcr.io/ximing/smart-home:stable`，只构建 `linux/amd64`。应用机使用 `docker-compose.prod.yml`：容器走宿主机网络，进程只听 `127.0.0.1:8300`，同目录的 Caddy 把 `13018` 转到这个地址。入口机把 `https://smarthome.aimo.plus` 反代到应用机的 `13018`。源站地址只写在入口机本地的 upstream 文件里。

浏览器打开 `https://smarthome.aimo.plus`，先用统一账号登录，再授权小米。小米的回调地址是 SDK 固定的，授权完成后把地址栏整段贴回页面。

令牌、家庭 id 和 `oauth.json` 只在应用机上。状态目录是 `/var/lib/smart-home`，属主 `10001:10001`。命令行登录仍然可用：

```bash
docker compose -f docker-compose.prod.yml run --rm --no-deps -it smart-home smart-home login
```

登录打印的家庭 id 写进应用机的 `.env` 后，再 `docker compose -f docker-compose.prod.yml up -d`。

## 部署文件

| 文件 | 用途 |
|---|---|
| `deploy/smart-home.env.example` | `/etc/smart-home.env` 的例子。摄像头和门锁型号前缀由部署的人自己填 |
| `deploy/smart-home.service` | 专用系统用户，`EnvironmentFile=/etc/smart-home.env`，工作目录示例 `/opt/smart-home` |
| `deploy/Caddyfile.example` | 应用机同机反代，`18300` 转到 `127.0.0.1:8300`，不做鉴权 |
| `deploy/edge-openresty.example.conf` | 入口机 TLS。上游是占位符 `APP_HOST`，不写真实 IP |
