# 部署

推功能分支，把还没部署的提交 cherry-pick 到测试分支 `dev` 并推送，等部署完成。主人启动开发流程时就同意了这些推送；推送只在这个阶段做。

**前提**：仓库表里自己那一行的阶段是 `build`，`deploy.py needs` 判过要部署。e2e 退回修复时由 `stages/fix.md` 进到这里，那时阶段是 `fix`。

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

   - cherry-pick 冲突：`git cherry-pick --abort`，`git switch <功能分支>`，停下（流程结果见下表）。
   - 推送被拒：`git switch <功能分支>`，从 `git fetch origin dev` 起再做一次；第二次还被拒就停下。不强推。
   - 推送成功：记下 `git rev-parse HEAD`（dev 上的提交），然后 `git switch <功能分支>`。
5. 列出这次触发的流水线：`python3 -I <skill-dir>/scripts/deploy.py needs <仓库根目录> --base <base>`，取它打印的全部 `TRIGGERED` 行里的流水线文件，要部署和不要部署的都算。一行 `TRIGGERED` 都没有时，这次的改动不触发部署，跳过第 7 步。
6. 写 e2e 环境说明里自己仓库那一节，格式见 `stages/e2e-env.md`。
7. 等部署：

   ```bash
   python3 -I <skill-dir>/scripts/deploy.py wait <仓库根目录> <dev 上的提交> <流水线文件>...
   ```

   一次调用最多等 9 分钟，Bash 工具的超时要设成 600000 毫秒，在前台运行。看退出码：
   - `75`：还在等，原样再运行一次。
   - `0`：部署完成，往下做。
   - `1`：有部署 job 失败，停下，回复里附它打印的链接。
   - `4`：等不下去了（30 分钟没有任何进展，或者推上去 5 分钟后流水线还没出现），停下。
   - `2`：脚本出错，停下，回复里附报错原文。
8. 在自己那一行把“已部署”改成功能分支当前的提交，阶段改成 `ready`（从 `fix.md` 进来时由它接着往下做），记录里追加“已部署到 dev：<dev 上的提交>”。

## 流程结果

| 流程结果 | 结语状态 | 什么时候 |
| --- | --- | --- |
| `deploy 完成` | 完成 | 第 8 步做完 |
| `deploy 停下：cherry-pick 冲突` | 待回答 | 第 4 步；已经 abort 并切回功能分支，这次没有推任何东西到 dev |
| `deploy 停下：dev 推不上去` | 待回答 | 第 4 步第二次被拒 |
| `deploy 停下：部署失败` | 未完成 | 退出码 1 |
| `deploy 停下：等部署超时` | 未完成 | 退出码 4 |
| `deploy 停下：脚本出错` | 未完成 | 退出码 2 |

停下时把原因写进 `flow.md` 的“停在”；已经推上 dev 的，同时写下 dev 上的提交号。主人处理好以后，从第 2 步重新做：第 4 步的 `git cherry` 会跳过 dev 上已经有的提交，不会重复推。
