# 连接 Codex

`$P` 是 `"${PRAKTA_CLI:-prakta}"`。

## 需要什么

- 运行 Worker 的机器上有 `codex` 命令。
- 一个登录：默认用这台机器上已有的 Codex 登录和配置（`~/.codex`，或服务环境里的 `CODEX_HOME`），不需要填
  任何东西。没有登录时才需要登录一次或填 API Key。

## 先自己查

```sh
codex --version          # 没有就装：npm install -g @openai/codex@latest
codex login status       # 退出码 0 是已登录
$P plugin connect codex
```

连接成功就到此结束，不要再问主人。`~/.codex/config.toml` 里配了自己的 `model_provider` 时，`login status` 可能说
没有登录，但连接照样能成功，以连接的结果为准。

## 没有登录时问主人

用 `ask_owner` 给三个选项：用 ChatGPT 账号登录（推荐）、填 API Key、用别的机器上的登录。

**用 ChatGPT 账号登录**：设备码登录不需要这台机器有浏览器。

```sh
nohup codex login --device-auth > /tmp/codex-login.txt 2>&1 &
sleep 5; cat /tmp/codex-login.txt
```

把里面的网址和一次性代码原样发给主人，请他打开网址、登录、输入代码。之后 `codex login status` 会变成已登录，
再删掉 `/tmp/codex-login.txt`。返回 403 或提示未开启时，请主人在 ChatGPT 的 设置 → 安全 里打开 Codex 的
设备码登录；公司账号要由管理员打开。开不了就换另外两种。

**填 API Key**：`ask_owner` 带 `fields: {plugin_id: "codex", keys: ["OPENAI_API_KEY"]}`。
Key 在 https://platform.openai.com/api-keys 创建，按 API 用量计费。

**用别的机器上的登录**：`fields` 的 `keys` 写 `["CODEX_AUTH_JSON"]`，请主人粘贴那台机器上
`~/.codex/auth.json` 的全部内容。

填了 Key 或 auth.json，Worker 就改用 Prakta 自己的目录 `~/.prakta/workers/codex`，不再读主人的登录和配置；
正在进行的会话不受影响。主人的 `~/.codex` 从不写入。
清空后恢复成用机器上的登录。

## 可以改的设置

- `model`：默认模型。留空时用 Codex 自己的默认，一般不用填。
- `effort`：推理强度，`minimal` 到 `ultra`，留空同上。
- `command`：`codex` 不在服务的 PATH 里时填完整路径（`command -v codex`）。用 nvm 装的多半要填。

## 怎样算成功

`$P plugin connect codex` 返回成功，`$P plugin show codex` 里能看到版本和模型列表。

## 常见问题

- 终端里能用，这里说没有找到命令：服务的 PATH 比终端短，把完整路径填进 `command`。`codex` 是 node 脚本，
  报 `node: not found` 时填 `env PATH=<node 所在目录>:/usr/bin:/bin codex`。
- 报 `Refusing to create helper binaries under temporary dir`：`home` 指到了临时目录，换一个位置或清空。
- 运行时报 401：登录过期了，重新登录；用 Key 的，请主人换一个。
- 多台机器：登录和命令按机器各算各的，要在运行 Worker 的那台上查。
