# 部署

推功能分支，把还没部署的提交 cherry-pick 到测试分支 `dev` 并推送，等部署完成。主人启动开发流程时就同意了这些推送；推送只在这个阶段做。

**前提**：仓库表里自己那一行的阶段是 `review`（2026-12-28 之前开始编码的流程是 `build`），`deploy.py needs` 判过要部署。e2e 退回修复时由 `stages/fix.md` 进到这里，那时阶段是 `fix`。

## 步骤

1. 把自己那一行的阶段改成 `deploy`（从 `fix.md` 进来时保持 `fix`）。
2. 定基准提交 `<base>`：自己那一行的“已部署”是 `—` 时，用功能分支和 `origin/<默认分支>` 的 merge-base；否则用“已部署”里的那个功能分支提交。
3. 推功能分支：`git push -u origin <功能分支>`。
4. 在 `origin/dev` 上 cherry-pick，全程不碰本地的 `dev` 分支：

   ```bash
   git fetch origin dev
   git cherry origin/dev <功能分支> <base>
   ```

   `git cherry` 按从旧到新列出 `<base>` 之后的提交：行首 `+` 是 dev 上还没有的，`-` 是 dev 上已经有同样改动的（比如上次推过、主人手动推过）。
   - 一个 `+` 都没有：dev 上已经有这次的全部改动，不推，`git rev-parse origin/dev` 就是 dev 上的提交，跳到第 5 步。
   - 否则只挑 `+` 的那些，按顺序：

     ```bash
     git switch --detach origin/dev
     git cherry-pick <+ 的提交，从旧到新>
     git push origin HEAD:dev
     ```

   - cherry-pick 冲突：自己解，不停下来问，做法见下面“解 cherry-pick 冲突”。
   - 推送被拒：`git switch <功能分支>`，从 `git fetch origin dev` 起再做一次；解过冲突的不用重解，留在游离提交上，`git fetch origin dev` 后用 `git rebase --onto origin/dev <挑之前的 origin/dev>` 挪过去再推。第二次还被拒就停下。不强推。
   - 推送成功：记下 `git rev-parse HEAD`（dev 上的提交），然后 `git switch <功能分支>`。
5. 列出这次触发的流水线：`python3 -I <skill-dir>/scripts/deploy.py needs <仓库根目录> --base <base>`，取它打印的全部 `TRIGGERED` 行里的流水线文件，要部署和不要部署的都算。一行 `TRIGGERED` 都没有时，这次的改动不触发部署，跳过第 7 步。
6. 写 e2e 环境说明里自己仓库那一节，格式见 `stages/e2e-env.md`。
7. 等部署：

   ```bash
   python3 -I <skill-dir>/scripts/deploy.py wait <仓库根目录> <dev 上的提交> <流水线文件>...
   ```

   一次调用最多等 9 分钟，Bash 工具的超时要设成 600000 毫秒，在前台运行。看退出码：
   - `75`：还在等，原样再运行一次。
   - `0`：部署完成，往下做。中间打印过 `SUPERSEDED … -> <新的提交>` 时，是别人后来推了 `dev`、旧构建被取消，这次的改动随新提交一起部署了：线上版本号对的是新的提交，记录里写明。
   - `1`：有部署 job 失败，停下，回复里附它打印的链接。状态是 `cancelled` 的，是被取消后 5 分钟内没有更新的构建接上。
   - `4`：等不下去了（30 分钟没有任何进展，或者推上去 5 分钟后流水线还没出现），停下。
   - `2`：脚本出错，停下，回复里附报错原文。
8. 在自己那一行把“已部署”改成功能分支当前的提交，阶段改成 `ready`（从 `fix.md` 进来时由它接着往下做），记录里追加“已部署到 dev：<dev 上的提交>”。

## 解 cherry-pick 冲突

主人定的：冲突直接解，不用问。在 `origin/dev` 的游离提交上解，功能分支不动。

1. 先弄清两边各改了什么：冲突文件在 dev 上的那几个提交（`git log -p <功能分支>..origin/dev -- <文件>`），加上这次的 spec 和 `decisions.md`。
2. **两边的改动都保留**：各加各的就并列，翻译文件取两边的并集；一边改了结构、另一边加了功能，就把功能接到新结构上。不整个文件取一边，不删掉 dev 上别人的改动。
3. 这个提交的改动 dev 上已经有了（以前解过冲突再推的，内容变了，`git cherry` 仍标 `+`；按提交标题在 `git log origin/dev` 里找，再比内容）：`git cherry-pick --skip`。
4. 解完 `git add` 冲突文件，`git -c core.editor=true cherry-pick --continue`，接着挑剩下的。
5. 全部挑完、推送之前，在这个游离提交上验证：没有残留的冲突标记，受影响的包 type-check 通过，和冲突文件相关的测试通过。没过就接着修；`origin/dev` 上本来就有的失败不算。
6. 冲突在哪些文件、怎么解的，在 `flow.md` 的记录里写一句，回复里也写。

**只有一种情况停下**：两边把同一个行为改成了互相矛盾的样子，只能留一边，而且从提交、spec 和 `decisions.md` 都看不出该留哪边。这时 `git cherry-pick --abort`，`git switch <功能分支>`，回复里写清是哪个行为、两边各要什么、推荐留哪边。冲突的文件多、改动大、代码不是自己写的，都不是停下的理由。

## 流程结果

| 流程结果 | 结语状态 | 什么时候 |
| --- | --- | --- |
| `deploy 完成` | 完成 | 第 8 步做完 |
| `deploy 停下：cherry-pick 冲突` | 待回答 | 第 4 步，两边互相矛盾、看不出该留哪边；已经 abort 并切回功能分支，这次没有推任何东西到 dev |
| `deploy 停下：dev 推不上去` | 待回答 | 第 4 步第二次被拒 |
| `deploy 停下：部署失败` | 未完成 | 退出码 1 |
| `deploy 停下：等部署超时` | 未完成 | 退出码 4 |
| `deploy 停下：脚本出错` | 未完成 | 退出码 2 |

停下时把原因写进 `flow.md` 的“停在”；已经推上 dev 的，同时写下 dev 上的提交号。主人处理好以后，从第 2 步重新做：第 4 步的 `git cherry` 会跳过 dev 上已经有的提交，不会重复推；解过冲突再推的认不出来，照“解 cherry-pick 冲突”第 3 条跳过。
