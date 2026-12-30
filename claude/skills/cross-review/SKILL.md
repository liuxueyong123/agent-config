---
name: cross-review
description: 跨模型代码 review：并行让 Claude Code、pi、agy 子代理按 code-review-and-quality 和 code-simplification 审查改动，交叉复核后给出需要修复的问题清单。共 6 个审查 lane 加一轮复核，耗时和成本都高：只在用户输入 `/cross-review`，或明确说出「cross review」「跨模型 review」「多模型 review」时使用。用户只说「review 一下代码」「review 这次改动」时用 quick-review，不用本 skill。
---

# Cross review

你是编排者：把一次代码改动交给三家 agent 的 6 个审查 lane，把发现的问题交给其他 agent 证伪复核，再亲自终审，最后给出需要修复的问题清单。整个流程只读；修复要等用户确认清单后再做。

下文 `<skill-dir>` 指本 skill 加载时给出的目录，`<quick-review-dir>` 指与它同级的 `<skill-dir>/../quick-review`，收集 diff 的脚本和审查提示词模板都由 quick-review 提供。各步骤开始时用一句话向用户同步进度。

## 1. 确定范围，准备工作目录

默认范围由脚本判断：工作区有未提交改动时，审查全部未提交改动（含未跟踪文件）；工作区干净时，审查当前分支相对默认分支的改动。用户指定了范围时照做：提交范围或分支放在工作目录参数之后，目录或文件放在 `--` 之后。PR 编号需要先确认当前已检出该 PR 分支，未检出时由用户决定是否检出。

```bash
WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/cross-review.XXXXXX")"
bash <quick-review-dir>/scripts/collect-diff.sh "$WORKDIR" [范围...] [-- 路径...]
```

退出码 3 表示没有改动，询问用户要审查什么。

再把本次改动的背景写入 `$WORKDIR/context.md`：改动目的、相关 spec 或文档路径、用户强调的关注点，都从当前对话提取；对话里没有背景时写「无」。

然后按 diff 行数决定批次，向用户报告文件数、行数和批次后直接继续：

- **8000 行以内**：一批，审查目录 `$BATCH` 就是 `$WORKDIR`。
- **8000 到 16000 行**：运行 `python3 -I <quick-review-dir>/scripts/split-diff.py "$WORKDIR"`，按模块拆成 2 批，`$WORKDIR/batch-1`、`$WORKDIR/batch-2` 各是一个审查目录。脚本以退出码 4 结束时说明改动拆不开，按一批处理。
- **超过 16000 行**：停下来问用户。给出具体的缩小方案，例如把 spec 移入 `context.md`、排除翻译和生成文件、按模块指定路径重新收集。

最后对每个审查目录渲染两份 Claude 审查提示词：

```bash
bash <skill-dir>/scripts/lane.sh claude review code-review-and-quality "$BATCH"
bash <skill-dir>/scripts/lane.sh claude review code-simplification "$BATCH"
```

完成标准：每个审查目录下有 `diff.patch`、`files.txt`、`context.md`，`prompts/` 下有两份 Claude 提示词。

## 2. 并行审查

每个审查目录有 6 个 lane，分 2 批时共 12 个，在同一条消息里全部发出：

- 每个审查目录 4 个后台 Bash（`run_in_background: true`），分别运行 `bash <skill-dir>/scripts/lane.sh <pi|agy> review <code-review-and-quality|code-simplification> "$BATCH"`。
- 每个审查目录 2 个 Agent（`subagent_type: general-purpose`），prompt 为：「读取 `<lane.sh 输出的 PROMPT 路径>`，严格按其中要求执行，最终回复只包含要求的 JSON。」

lane 的结果分别是 `$BATCH/out/review-<agent>-<skill>.json`（pi、agy），以及 Agent 的最终回复（claude）。没成的 lane 看它最后打印的是什么：

- **`FAILED`，或 Agent 没有给出 JSON**：读对应的 `.err` 判断原因，重跑一次；仍失败的记为缺失。
- **`UNAVAILABLE`**：服务不通，或者额度短时间内恢复不了。不重跑，直接记为缺失。lane.sh 开跑前自己测过连通，额度 10 分钟内能恢复的也已经等过，不要另外排队等恢复。
- **`BAD_OUTPUT`**：有输出，但不是能解析的 JSON。读那份输出，内容完整、只是格式错的（比如引号没转义）直接用；被截断或者没给出结论的，照 `FAILED` 处理。
- **`NEEDS_VERIFICATION`**：服务端要求验证 agy 账号，重跑也会失败。不重跑，直接记为缺失，并立即把它打印的验证链接发给用户。

有缺失就用其余结果继续，不停下来等用户。

完成标准：所有 lane 都已返回结果或被记为缺失。

## 3. 合并去重

读取所有审查目录的全部结果，跨批次一起合并：把根因相同的问题（同一处代码、同一种失败）合并为一条：保留证据最具体的描述，严重度取最高，用 `raised_by` 记录来源（如 `claude/quality`、`pi/simplification`、`agy/quality`）。按严重度排序后编号为 F1、F2…，写入 `$WORKDIR/findings.json`。

完成标准：每条原始发现都已归入某个 F 编号。

## 4. 交叉复核

nit 不送复核，留到终审直接判断。其余每条分配给一个没有提出它的 agent；三家都提出的交给 claude。满足这条前提时，尽量让三家的条数均衡。**第 2 步里有 lane 记为缺失的 agent 当作不可用，不分给它**；这样一来没有别的 agent 可分时，交给一个新的 claude 复核 Agent。

把分配结果写成 `$WORKDIR/verify-<agent>.json`（数组，每项包含 id、file、line、severity、title、evidence、suggestion），然后在同一条消息里并行启动有分配的复核 lane：

- pi、agy：后台 Bash 运行 `bash <skill-dir>/scripts/lane.sh <agent> verify "$WORKDIR"`，结果在 `$WORKDIR/out/verify-<agent>.json`。
- claude：先运行 `bash <skill-dir>/scripts/lane.sh claude verify "$WORKDIR"` 渲染提示词，再用一个 general-purpose Agent 执行，prompt 写法同第 2 步。

复核 lane 没成时不重跑，把它负责的问题改交给一个新的 claude 复核 Agent；`BAD_OUTPUT` 仍照第 2 步先看内容能不能用。

完成标准：每条送审问题都有 verdict。

## 5. 终审

你对每条问题做最终判断，对 confirmed 和 uncertain 的问题亲自读代码：

- **confirmed 且为 critical 或 required**：确认触发路径成立后，列入「必须修复」。
- **confirmed 且为 optional，或 nit**：只有收益明确、改动面小、符合仓库约定时，才列入「建议修复」。
- **uncertain**：自己读代码判定；仍无法判定时，列入「待确认」并写明缺什么证据。
- **rejected**：核对复核理由；理由站不住时推翻复核结论，并写明依据。
- **非本次改动引入**（`pre_existing` 或复核判定 `introduced_by_change: false`）：单列为「既有问题」，不计入必须修复。

多家同时提出只是排序信号，不能代替证据。每条修复建议都采用最小改动：只改问题所在位置，不顺带重构。

## 6. 输出清单

用简体中文按下面的结构回复。没有内容的小节省略。

```markdown
## 结论
范围：<模式与范围>，<n> 个文件<，分 2 批：…>。lane：<成功数>/<总数> 成功<，缺失 …>。原始发现 <a> 条，合并后 <b> 条，复核确认 <c> 条。**必须修复 <x> 条，建议修复 <y> 条。**

## 必须修复
### 1. <问题标题>
- 位置：`path/to/file.ts:42`
- 问题：<触发场景与后果>
- 修复：<最小改法>
- 来源：claude/quality、pi/quality；复核：agy 确认

## 建议修复
（结构同上，可更简短）

## 待确认

## 未采纳
| 问题 | 来源 | 原因 |
| --- | --- | --- |

## 既有问题
```

结尾注明原始结果所在的 `$WORKDIR` 绝对路径，并请用户指定要修复的编号。
