# 连接飞书本人号

`$P` 是 `"${PRAKTA_CLI:-prakta}"`。

## 需要什么

Prakta 所在的机器上有 `lark-cli`，并且以主人本人的身份登录。不需要填任何密钥，登录由 `lark-cli` 保管。

开始前告诉主人一次：消息会以他本人的身份收发，自动化操作个人账号可能违反平台规则。只需要在群里用 Bot 时，
建议改用「飞书机器人」插件。

## 先自己查

```sh
lark-cli auth status             # identities.user.status 是 ready 就已登录
$P plugin connect feishu_own
```

连接成功就到此结束。没有 `lark-cli` 时：`npm install -g @larksuite/cli`。

## 没有登录时

**第一次用 lark-cli**（`lark-cli config show` 报没有配置）：先创建它自己的应用。命令会等主人在浏览器里确认：

```sh
nohup lark-cli config init --new > /tmp/lark-init.txt 2>&1 &
sleep 5; cat /tmp/lark-init.txt
```

把网址发给主人，确认后命令自己结束，删掉 `/tmp/lark-init.txt`。Lark 国际版加 `--brand lark`。

**登录本人**：分两步，中间不用占着终端。

```sh
lark-cli auth login --domain im,contact --no-wait --json     # 给出网址和 device code
lark-cli auth login --device-code '<device code>'            # 主人确认后执行
```

把网址原样发给主人，请他打开并同意授权，得到回复后再执行第二条。

## 可以改的设置

- `lark_cli_profile`：登录在某个命名配置里时填它的名字（`lark-cli profile list`），留空用当前配置。
- `lark_cli`：`lark-cli` 不在服务的 PATH 里时填完整路径（`command -v lark-cli`）。
- `poll_seconds`、`max_chats`：检查间隔和检查的聊天数。飞书提示请求过多时把间隔调大。

## 怎样算成功

`$P plugin connect feishu_own` 返回成功和主人的名字。用法告诉主人：在任意聊天里写 `/ai` 加要求来叫 Bot；
收到消息最多晚一个检查间隔（默认 20 秒）。

## 常见问题

- 说没有以本人身份登录，但终端里正常：服务用的是另一个配置或另一个用户，填 `lark_cli_profile`。
- 说不能读取聊天：登录时没有包含聊天权限，按上面的命令重新登录。
- 能读不能发：缺少以本人身份发送的权限，登录时加 `--scope im:message.send_as_user`。
- 报 `node: not found`：`lark-cli` 是 node 脚本，服务的 PATH 里没有 node，把 node 链接到 `~/.local/bin` 或
  `/usr/local/bin`，再重启服务。
