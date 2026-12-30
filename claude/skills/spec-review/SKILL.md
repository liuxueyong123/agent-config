---
name: spec-review
description: 审一份 spec 或设计文档：子代理从“完整和一致”“能不能照着实现”两个视角只读审查，复核后输出阻塞项、建议项清单，不改文档。用户说 review spec、审一下这份方案或设计时用；默认单模型档，用户说跨模型、多模型或开发流程要求时用跨模型档（加 pi、agy，耗时和成本高）。
---

# Spec review

你是编排者：把一份 spec 交给几个审查 lane，对阻塞项证伪复核，亲自终审，最后输出清单。整个流程只读，不改 spec；修改由调用方决定。

下文 `<skill-dir>` 指本 skill 加载时给出的目录，`<lane>` 指 `<skill-dir>/../cross-review/scripts/lane.sh`（调用 pi、agy 的方式和 cross-review 共用）。各步骤开始时用一句话同步进度。

## 两档

| 档 | lane | 什么时候用 |
| --- | --- | --- |
| 单模型 | 2 个 Claude 子代理，各一个视角 | 默认 |
| 跨模型 | Claude、pi、agy 各审两个视角，共 6 个 | 用户说跨模型、多模型，或者开发流程的阶段文件要求 |

## 阻塞项的定义

一条发现算**阻塞项**，要同时满足：指得出 spec 的具体位置；说得出具体后果（照现在的写法去实现，会做错、做不出来，或者和决定清单、技术概要的关键取舍（K 开头）、需求、现有代码冲突）；复核后仍然成立。够不上的是**建议项**，证据不够判断不了的是**待确认项**。终审时严格照这条定义，“写得不够清楚”这类说不出后果的意见一律是建议项。

## 1. 准备工作目录

```bash
WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/spec-review.XXXXXX")"
```

- `$WORKDIR/spec.md`：把要审的 spec 复制进来，审查和复核都以这份快照为准。
- `$WORKDIR/repo.txt`：一行，主仓库根目录的绝对路径（spec 所在的仓库）。
- `$WORKDIR/context.md`：spec 原文件的绝对路径、决定清单和技术概要的路径（有的话；技术概要里只有 K 开头的关键取舍是定死的，其余和 spec 不一样不算问题）、需求出处、涉及的每个仓库的根目录、用户强调的关注点。都从当前对话和调用方给的信息里取，没有就写“无”。

完成标准：三个文件都在。

## 2. 并行审查

两个视角的模板是 `<skill-dir>/prompts/completeness.md` 和 `<skill-dir>/prompts/buildability.md`。

- **Claude 的 lane**：`bash <lane> claude run review-claude-<视角> <模板> "$WORKDIR"` 渲染提示词，输出 `PROMPT <路径>`；再用 Agent 工具开 general-purpose 子代理，prompt 为“读取 `<PROMPT 路径>`，严格按其中要求执行，最终回复只包含要求的 JSON。”
- **跨模型档另加 pi、agy**：后台 Bash（`run_in_background: true`）运行下面的命令，结果在 `$WORKDIR/out/review-<agent>-<视角>.json`：

  ```bash
  CROSS_REVIEW_AGY_MODEL=gemini-4-neon-high CROSS_REVIEW_PI_THINKING=max \
    bash <lane> <pi|agy> run review-<agent>-<视角> <模板> "$WORKDIR"
  ```

  审 spec 用 agy 的 high 档和 pi 的最高思考强度；lane.sh 的默认值是给审大 diff 定的，审 spec 不用。

视角写 `completeness` 或 `buildability`。所有 lane 在同一条消息里发出。没成的 lane 看它最后打印的是什么：

- **`FAILED`，或子代理没给出 JSON**：读对应的 `.err` 判断原因，重跑一次；仍失败的记为缺失。
- **`UNAVAILABLE`**：服务不通，或者额度短时间内恢复不了。不重跑，直接记为缺失，也不另外排队等恢复（10 分钟内能恢复的，lane 自己等过了）。
- **`BAD_OUTPUT`**：有输出，但不是能解析的 JSON。读那份输出，内容完整、只是格式错的直接用；被截断或者没给出结论的，照 `FAILED` 处理。
- **`NEEDS_VERIFICATION`**：不重跑，记为缺失，并把它打印的验证链接告诉用户。

有缺失就用其余结果继续，不停下来等用户。

完成标准：每个 lane 都有结果或记为缺失。

## 3. 合并去重

把指向同一处、同一个问题的发现合并成一条：保留证据最具体的描述，严重度取最高，用 `raised_by` 记录来源（如 `claude/completeness`、`agy/buildability`）。阻塞项排前面，编号 F1、F2…，写入 `$WORKDIR/findings.json`。

完成标准：每条原始发现都归入了某个 F 编号。

## 4. 复核阻塞项

建议项不送复核，留到终审直接判断。

- **跨模型档**：每条阻塞项分给一个没有提出它的 agent，三家都提出的交给 claude，尽量均衡；第 2 步里有 lane 记为缺失的 agent 不分，这样一来没有别的 agent 可分时，交给一个新的 claude 复核子代理。分配结果写成 `$WORKDIR/verify-<agent>.json`（数组，每项含 id、section、quote、title、evidence、suggestion），然后并行运行复核 lane，结果在 `$WORKDIR/out/verify-<agent>.json`：
  - pi、agy 用后台 Bash，模型档位和第 2 步一样：`CROSS_REVIEW_AGY_MODEL=gemini-4-neon-high CROSS_REVIEW_PI_THINKING=max bash <lane> <agent> run verify-<agent> <skill-dir>/prompts/verify.md "$WORKDIR"`。
  - claude 用同样的命令只渲染，再交给一个 general-purpose 子代理。

  复核 lane 没成时不重跑（`BAD_OUTPUT` 照第 2 步先看内容能不能用），把它的条目改交给一个新的 claude 复核子代理。
- **单模型档**：你自己逐条复核，做法同下一步。

完成标准：每条阻塞项都有 verdict。

## 5. 终审

对每条 confirmed 和 uncertain 的阻塞项，你亲自读 spec 原文，涉及代码时读真实代码：

- 照“阻塞项的定义”判断。成立的列入阻塞项；问题存在但说不出后果的降为建议项。
- uncertain 自己判断；仍判断不了的列入待确认，写明缺什么证据。
- rejected 核对复核理由，站不住时推翻，并写明依据。
- 建议项只保留有明确收益的，其余列入未采纳。

多家同时提出只是排序信号，不能代替证据。

完成标准：每个 F 编号都有归类和依据。

## 6. 输出清单

用简体中文按下面的结构输出，没有内容的小节省略：

```markdown
## 结论
档：<单模型|跨模型>。lane：<成功数>/<总数> 成功<，缺失 …>。原始发现 <a> 条，合并后 <b> 条。**阻塞项 <x> 条，建议项 <y> 条。**

## 阻塞项
### 1. <问题标题>
- 位置：<章节>，“<原句>”
- 后果：<照现在的写法实现会怎样>
- 改法：<建议>
- 来源：claude/completeness、agy/buildability；复核：pi 确认

## 建议项

## 待确认

## 未采纳
| 问题 | 来源 | 原因 |
| --- | --- | --- |
```

结尾注明 `$WORKDIR` 的绝对路径。调用方（例如开发流程的阶段文件）要求把清单写进某个文件时，照写。
