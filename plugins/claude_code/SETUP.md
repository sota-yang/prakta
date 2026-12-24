# 连接 Claude Code

`$P` 是 `"${PRAKTA_CLI:-prakta}"`。

## 需要什么

- 运行 Worker 的机器上有 `claude` 命令。
- 一个登录：默认用这台机器上已有的 Claude Code 登录（`~/.claude`，机器设置里另指定了目录就用那个），
  不需要填任何东西。没有登录时才需要 API Key 或中转站。

## 先自己查

```sh
claude --version                 # 没有就装：npm install -g @anthropic-ai/claude-code@latest
claude auth status --json        # 看 loggedIn 和 authMethod
$P plugin connect claude_code
```

`loggedIn` 是 `true`，连接就会成功，到此结束，不要再问主人。在 Claude Code 自己的会话里查时，先去掉继承
来的变量：`env -u CLAUDE_CONFIG_DIR -u ANTHROPIC_API_KEY claude auth status --json`。

## 没有登录时问主人

用 `ask_owner` 给三个选项：用 Claude 账号登录（推荐）、填 API Key、用中转站。

**用 Claude 账号登录**：登录命令会给出网址，并等一个验证码。

```sh
d=/tmp/prakta-claude-login; mkdir -m 700 $d && mkfifo $d/in
(sleep 900 > $d/in &) ; nohup claude auth login < $d/in > $d/out 2>&1 &
sleep 5; grep -o 'https://[^ ]*' $d/out
```

把网址原样发给主人，请他登录后把页面上的代码发回来，再写进去：`printf '%s\n' '代码' > $d/in`。
按 API 用量付费的账号，把命令换成 `claude auth login --console`。

**填 API Key**：`ask_owner` 带 `fields: {plugin_id: "claude_code", keys: ["ANTHROPIC_API_KEY"]}`。
Key 在 https://platform.claude.com/settings/keys 创建。

**用中转站**：地址要支持 Anthropic 协议。`fields` 的 `keys` 写 `["base_url", "ANTHROPIC_AUTH_TOKEN"]`；
中转站的模型名不是 opus、sonnet 这些时，再加上 `model`。

填了 Key 或 Base URL，Worker 就改用 Prakta 自己的目录 `~/.prakta/workers/claude-code`，不再读主人的登录和
设置。清空这些值就恢复成用机器上的登录。

## 可以改的设置

- `model`：默认模型。留空时用 Claude Code 自己的默认，一般不用填。
- `effort`：推理强度，`low` 到 `max`，留空同上。
- `command`：`claude` 不在服务的 PATH 里时填完整路径（`command -v claude`）。

## 怎样算成功

`$P plugin connect claude_code` 返回成功，`$P plugin show claude_code` 里能看到版本和模型列表。

## 常见问题

- 终端里能用，这里说没有找到命令：服务的 PATH 比终端短，把完整路径填进 `command`。
- 说已登录，运行却报 401：登录过期了，重新登录；用 Key 的，请主人换一个。
- 主人自己的 Claude Code 装了 hooks 和插件：用机器上的登录时，它们在 Worker 里也会生效。
- 多台机器：登录和命令按机器各算各的，要在运行 Worker 的那台上查。
