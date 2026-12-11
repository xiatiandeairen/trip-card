# trip-card

一个只在 Claude 里按名字调用的旅行规划 skill（`skill/`）：讨论写回 `trip.json` 和议题记录，脚本把它渲染成行程黑板、目的地图册和每日实用图。权威文档：[skill/SKILL.md](skill/SKILL.md)（行为），[skill/assets/example.json](skill/assets/example.json) 和 [skill/assets/profile.example.json](skill/assets/profile.example.json)（数据结构），[README.zh-CN.md](README.zh-CN.md)（介绍、安装）。

## 完成标准

`python3 evals/check.py` 全部通过才算完成（不联网、只用 `evals/fixtures` 的临时副本）。

## 硬约束

- 仓库是公开的：`evals/fixtures` 里不放真实个人信息；要拦的新真实值只以 sha256 前 16 位加进黑名单，不写明文（由 `evals/check.py` 的"样本里没有真实个人信息"兜底；它只扫 fixtures 下的 `.json`、`.jsonl`，图片和 `evals/scenarios.json` 无检查）。
- 生成物里只放打码后的订单截图，不出现护照号、PIN、完整卡号（截图打码由 `evals/check.py` 的"订单截图：PIN 区域涂黑"兜底；文字里的证件号、卡号无检查）。

## 先问人

- 改数据格式（`trip.json`、`profile.json` 的结构，XDG 目录布局）：用户真实的行程和档案在 XDG 数据目录里，`build.py` 校验不认旧格式。

## 做什么读什么

| 任务 | 读 |
| --- | --- |
| 改 skill 的行为 | `skill/SKILL.md` 和它链接的 `skill/references/flow.md`、`sources.md`；行为场景在 `evals/scenarios.json` |
| 改黑板、图册、实用图、社媒图的布局 | `skill/references/board.md` |
| 改数据结构或校验 | `skill/assets/example.json`、`skill/assets/profile.example.json`、`skill/scripts/build.py` |

## 坑

- 本机 `/Applications` 下没有 Google Chrome：两条渲染检查记为不通过，不是代码坏了。
- 手动跑 `build.py` 试样例：给了行程目录就会把它记成 `$XDG_STATE_HOME/trip-card/current`，生成物写进 `$XDG_CACHE_HOME`；先把 `XDG_DATA_HOME`、`XDG_STATE_HOME`、`XDG_CACHE_HOME` 指到临时目录（照 `evals/check.py` 的 `env()`），否则会改掉用户真实的当前行程。
