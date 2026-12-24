# 连接 Telegram 本人号

`$P` 是 `"${PRAKTA_CLI:-prakta}"`，`$B` 是它所在的目录：`B=$(dirname "$(readlink -f "$(command -v "$P")")")`。

## 需要什么

- `TELEGRAM_API_ID` 和 `TELEGRAM_API_HASH`，主人在 my.telegram.org 申请。
- 主人的账号登录一次：手机号、验证码，开了两步验证的还要密码（`TELEGRAM_PASSWORD`，登录后删除）。
- Prakta 所在的机器能访问 Telegram 的服务器。

开始前告诉主人一次：消息会以他本人的身份收发，自动化操作个人账号可能被限制或封禁。只需要在群里用 Bot 时，
建议改用「Telegram 机器人」插件。

## 先自己查

```sh
$P plugin show telegram_own
ls "${PRAKTA_DATA_DIR:-$HOME/.prakta/data}/plugin-data/telegram_own/account.session"    # 有就登录过
$P plugin connect telegram_own
```

## 请主人申请 API

1. 打开 https://my.telegram.org ，用手机号登录，验证码发在 Telegram 里。
2. 进入 API development tools，App title 和 Short name 随意填，Platform 选 Desktop，创建。
3. 页面上有 `api_id`（数字）和 `api_hash`（32 位）。

用 `ask_owner` 的 `fields` 请主人填 `TELEGRAM_API_ID` 和 `TELEGRAM_API_HASH`，开了两步验证的再填
`TELEGRAM_PASSWORD`。不要让主人把密码发在对话里。

## 登录

先问主人的手机号（带国家码，如 `+8613800000000`），再启动登录。它从插件里读上面填的内容，然后等待输入：

```sh
d=/tmp/prakta-telegram-login; mkdir -m 700 $d && mkfifo $d/in; (sleep 900 > $d/in &)
nohup $P plugin run telegram_own -- "$B/prakta-telegram-login" < $d/in > $d/out 2>&1 &
printf '%s\n' '+86…' > $d/in; sleep 5; cat $d/out     # 要求输入 code 时，验证码已发到主人的 Telegram
printf '%s\n' '<验证码>' > $d/in; sleep 5; cat $d/out   # 提示密码错误时，请主人重新填 TELEGRAM_PASSWORD，再登录一次
```

出现 `Session saved to …` 就完成了：删掉这个目录，再运行 `$P plugin set telegram_own --clear TELEGRAM_PASSWORD`。
验证码几分钟内有效，拿到就立刻写入。请主人把验证码发在 Prakta 里，不要发在 Telegram 的聊天里，那样会立即失效。

## 怎样算成功

`$P plugin connect telegram_own` 返回成功和 `@用户名`。用法告诉主人：在任意聊天里写 `/ai` 加要求来叫 Bot。

## 常见问题

- 提示无法连接 Telegram：这台机器访问不到 Telegram。登录和收发都不走 HTTP 代理，要在网络层解决。
- 提示登录已失效：主人在 Telegram 的 设置 → 设备 里结束了这个会话，重新登录一次。
- `FloodWaitError`：请求验证码太频繁，等提示的秒数过后再试，不要反复重试。
- 在别的机器上登录：运行 `prakta-telegram-login --string`，把输出存为 `TELEGRAM_SESSION`。
