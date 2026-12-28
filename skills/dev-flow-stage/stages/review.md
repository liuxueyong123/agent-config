# code review

审自己仓库这次的全部改动，修完，跑提交前的检查，判断要不要部署。

**前提**：仓库表里自己那一行的阶段是 `review`，工作区已经提交干净。

## 步骤

进这个阶段之前上下文压缩过，先重新读 `flow.md`、spec 和 `decisions.md`，做过设计稿核对的再读 `<流程目录>/design-check/<仓库名>.md`，不凭记得的判断问题成不成立。

1. 先运行 `python3 -I <skill-dir>/scripts/flow.py round <流程目录> code:<仓库名> --reset`，让这个仓库的 review 循环从第 1 轮数（打回或退回写 spec 之后再来时，上一次的轮次不作数）。然后做第 1 轮 review，两件事同时做：
   - 用 Agent 工具在后台开一个 general-purpose 子 agent，prompt 是：“读取 `<skill-dir>/prompts/spec-check.md`，把其中的 `{{SPEC}}` 换成 `<spec 的绝对路径>`、`{{REPO}}` 换成 `<仓库根目录>`、`{{RANGE}}` 换成 `<默认分支和 HEAD 的 merge-base>..HEAD`，严格按要求执行，最终回复只包含要求的 JSON。”
   - 用 Skill 加载 `cross-review`，审当前分支相对默认分支的改动，在 `context.md` 里写上 spec 的路径；做过设计稿核对的，也写上 `<流程目录>/design-check/<仓库名>.md`，照设计稿改的地方不是多做的。它最后请用户指定修复编号的那一步跳过，由下面的规则决定修什么。
2. 合并两份结果，写进 `<流程目录>/code-review/<仓库名>/round-1.md`：
   - `cross-review` 的“必须修复”是阻塞项，“建议修复”是建议项，“待确认”“未采纳”“既有问题”照原样保留。
   - 对照 spec 核对的结果：`missing`（漏做）和 `mismatch`（做得和 spec 不一样）是阻塞项，`extra`（spec 没要求却做了）是建议项。核对的子 agent 给出的条目先自己读代码确认，不成立的列进“未采纳”。
3. 照 SKILL.md 的“review 循环”判轮次、修，循环名是 `code:<仓库名>`。每一轮修完都提交，并记下这一轮审过的提交。第 n 轮用 `review-recheck` 审代码：上一轮清单是 `round-<n-1>.md`，改动是上一轮审过的提交到 HEAD。清单写进 `round-<n>.md`。
4. 循环 `PASS` 后，照仓库的规矩跑提交前的检查（type-check、lint、相关测试），有失败就修，修完提交。
5. 判断要不要部署：`python3 -I <skill-dir>/scripts/deploy.py needs <仓库根目录>`。退出码 0 是要部署，3 是不用，2 是脚本出错（照 SKILL.md 停下）；把它打印的 `TRIGGERED` 行记进 `flow.md` 的记录。
6. 在仓库表自己那一行填上最新的本地提交。
   - 不用部署：照 `stages/e2e-env.md` 的格式写好 e2e 环境说明里自己仓库那一节，在本地启动测，把自己那一行的阶段改成 `ready`。
   - 要部署：阶段保持 `review`，部署时再写环境说明。

## 流程结果

| 流程结果 | 结语状态 | 什么时候 |
| --- | --- | --- |
| `review 通过，不用部署` | 完成 | 第 5 步的退出码是 3 |
| `review 通过，需要部署` | 完成 | 第 5 步的退出码是 0 |
| `review 停下：轮次用完` | 待回答 | `STOP rounds` |
| `review 停下：阻塞数没减少` | 待回答 | `STOP not-decreasing` |

停下时把原因写进 `flow.md` 的“停在”。
