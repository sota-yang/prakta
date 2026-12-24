# 整理记忆

## 需要什么

不需要填写。默认启用，每天 4:00 运行：主 Bot 从前一天的对话里更新 `USER.md`，记忆有变化的 Bot 整理自己的记忆。

主人只想现在整理一次时，不用改设置，直接按 `prakta plugin show memory_tidy` 里两段提示词的要求做。

## 先自己查

```sh
prakta plugin show memory_tidy
prakta automation list                 # job:memory_tidy:tidy 是它的定时任务
```

## 改运行时间

```sh
prakta automation update job:memory_tidy:tidy --cron "30 6 * * *"
```

时区不对时加 `--timezone Asia/Shanghai`。选主人不用 Prakta 的时间；整理会使用各个 Bot 自己的模型，消耗它的额度。

## 改整理的要求

- `prompt`：主 Bot 回顾前一天对话、更新 `USER.md` 的提示词。
- `memory_prompt`：每个 Bot 整理自己记忆的提示词。

在原文上按主人的要求增删，保留其余部分：两段里写着读取范围和文件格式，记忆页按这些格式显示。内容有多行时：

```sh
prakta plugin update memory_tidy "memory_prompt=$(cat /tmp/memory_prompt.txt)"
```

只要其中一项时，把另一项写成一句「不需要做任何修改。」；留空会恢复默认提示词。

## 怎样算成功

`prakta plugin enable memory_tidy` 返回成功，`prakta automation list` 里的 `job:memory_tidy:tidy` 已启用。运行之后，自动化页有它的记录。

## 常见问题

- 某个 Bot 没有整理：它的记忆不到两条，或上次整理后没有变化，会跳过。
- 群聊里说的内容没有进入 `USER.md`：只读主人自己的对话，这是有意的。
- 不想要了：`prakta plugin disable memory_tidy`，已有的记忆不受影响。
