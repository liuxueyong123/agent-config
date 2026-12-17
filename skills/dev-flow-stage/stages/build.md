# 编码

照 spec 实现自己仓库的部分，过 code review 循环，判断要不要部署。

**前提**：`rounds.tsv` 里 `spec` 循环最后的结果是 `PASS` 或 `resolved`；`flow.md` 的阶段是 `spec` 或 `build`（另一个仓库的会话可能先改成了 `build`）。

## 步骤

1. `flow.md` 的阶段是 `spec` 时改成 `build`。仓库表里自己那一行的阶段改成 `build`；涉及两个仓库时，辅仓库的会话先把自己那一行的副本、分支、编码会话填上。
2. 主仓库已经在写 spec 时开好功能分支。辅仓库从最新的默认分支开功能分支，名字和主仓库的保持一致。
3. 读 spec，只做自己仓库的部分。实现，照仓库的规矩补测试，提交在功能分支上。
4. 先运行 `python3 -I <skill-dir>/scripts/flow.py round <流程目录> code:<仓库名> --reset`，让这个仓库的 review 循环从第 1 轮数（打回或退回写 spec 之后再编码时，上一次的轮次不作数）。然后做第 1 轮 review，两件事同时做：
   - 用 Agent 工具在后台开一个 general-purpose 子 agent，prompt 是：“读取 `<skill-dir>/prompts/spec-check.md`，把其中的 `{{SPEC}}` 换成 `<spec 的绝对路径>`、`{{REPO}}` 换成 `<仓库根目录>`、`{{RANGE}}` 换成 `<默认分支和 HEAD 的 merge-base>..HEAD`，严格按要求执行，最终回复只包含要求的 JSON。”
   - 用 Skill 加载 `cross-review`，审当前分支相对默认分支的改动（工作区要先提交干净），在 `context.md` 里写上 spec 的路径。它最后请用户指定修复编号的那一步跳过，由下面的规则决定修什么。
5. 合并两份结果，写进 `<流程目录>/code-review/<仓库名>/round-1.md`：
   - `cross-review` 的“必须修复”是阻塞项，“建议修复”是建议项，“待确认”“未采纳”“既有问题”照原样保留。
   - 对照 spec 核对的结果：`missing`（漏做）和 `mismatch`（做得和 spec 不一样）是阻塞项，`extra`（spec 没要求却做了）是建议项。核对的子 agent 给出的条目先自己读代码确认，不成立的列进“未采纳”。
6. 照 SKILL.md 的“review 循环”判轮次、修，循环名是 `code:<仓库名>`。每一轮修完都提交，并记下这一轮审过的提交。第 n 轮用 `review-recheck` 审代码：上一轮清单是 `round-<n-1>.md`，改动是上一轮审过的提交到 HEAD。清单写进 `round-<n>.md`。
7. 循环 `PASS` 后，照仓库的规矩跑提交前的检查（type-check、lint、相关测试），有失败就修，修完提交。
8. 判断要不要部署：`python3 -I <skill-dir>/scripts/deploy.py needs <仓库根目录>`。退出码 0 是要部署，3 是不用，2 是脚本出错（照 SKILL.md 停下）；把它打印的 `TRIGGERED` 行记进 `flow.md` 的记录。
9. 在仓库表自己那一行填上最新的本地提交。
   - 不用部署：照 `stages/e2e-env.md` 的格式写好 e2e 环境说明里自己仓库那一节，在本地启动测，把自己那一行的阶段改成 `ready`。
   - 要部署：阶段保持 `build`，部署时再写环境说明。

## 流程结果

| 流程结果 | 结语状态 | 什么时候 |
| --- | --- | --- |
| `build 通过，不用部署` | 完成 | 第 9 步，退出码 3 |
| `build 通过，需要部署` | 完成 | 第 9 步，退出码 0 |
| `build 停下：轮次用完` | 待回答 | `STOP rounds` |
| `build 停下：阻塞数没减少` | 待回答 | `STOP not-decreasing` |

停下时把原因写进 `flow.md` 的“停在”。
