# 连接模型中转站

`$P` 是 `"${PRAKTA_CLI:-prakta}"`。

## 需要什么

- `address`：中转站或模型厂商的 Base URL，如 `https://relay.example.com/v1`。
- `API_KEY`：它的 API Key。

接口协议和模型列表会自动识别，不要问主人。

## 先自己查

```sh
$P plugin show model_relay
env | grep -oE '^(OPENAI|ANTHROPIC)_[A-Z_]*(URL|KEY|TOKEN)='     # 只看变量名，不显示值
```

已经填好就直接连接。环境变量里有现成的地址和 Key 时，告诉主人并直接用，不要把值显示出来：

```sh
$P plugin set model_relay address="$OPENAI_BASE_URL"
printf %s "$OPENAI_API_KEY" | $P plugin set model_relay --secret API_KEY
```

## 问主人

用 `ask_owner` 带 `fields: {plugin_id: "model_relay", keys: ["address", "API_KEY"]}`。主人说的是厂商名时，由你填地址，
只问 API Key：

| 厂商 | `address` | API Key 页面 |
| --- | --- | --- |
| OpenAI | `https://api.openai.com/v1` | https://platform.openai.com/api-keys |
| Anthropic | `https://api.anthropic.com` | https://platform.claude.com/settings/keys |
| OpenRouter | `https://openrouter.ai/api/v1` | https://openrouter.ai/settings/keys |
| DeepSeek | `https://api.deepseek.com` | https://platform.deepseek.com/api_keys |

本机的 Ollama 填 `http://127.0.0.1:11434/v1`，API Key 随意填一个。

## 可以改的设置

- `format`：接口协议，默认 `auto`。同一个地址支持几种协议时按 `openai_responses`、`openai_compat`、`anthropic` 的
  顺序选第一个可用的；所选协议有问题时再指定。
- `extra_models`：服务没有列出的模型名，用逗号分隔。这条命令替换整个列表，要保留原有的。

## 怎样算成功

`$P plugin connect model_relay` 返回成功和可用模型的数量。Bot 和 noeta 之后都能选这些模型；默认模型在
设置 → 模型 里选。模型列表每小时更新一次。

## 常见问题

- API Key 不正确或没有权限：Key 复制不完整、已失效，或属于另一个平台。
- 不是模型接口：Base URL 多半是网站首页，或多写了 `/chat/completions`；去掉后面的路径，或加上 `/v1`。
- 没有返回模型列表：服务不提供列表，把模型名填进 `extra_models`。
- 能连接但对话报错：服务列出了这个 Key 不能用的模型，换一个模型试；仍然报错时改 `format`。
- 无法连接：先在这台机器上 `curl -sS -m 10 -o /dev/null -w '%{http_code}\n' <Base URL>`，确认网络和代理。
