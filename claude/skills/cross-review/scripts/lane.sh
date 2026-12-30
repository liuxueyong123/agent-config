#!/usr/bin/env bash
# cross-review 的单个 lane：渲染提示词；对 pi、agy 还会以只读、非交互方式运行。
#
# 用法：
#   lane.sh <claude|pi|agy> review <skill> <workdir>
#   lane.sh <claude|pi|agy> verify <workdir>
#   lane.sh <claude|pi|agy> run <lane 名> <模板的绝对路径> <workdir>
#
# run 给别的 skill（如 spec-review）用：渲染指定的模板，第一行不加载任何 skill，
# 结果写到 <workdir>/out/<lane 名>.json；pi、agy 的调用方式与另外两个子命令相同。
# 模板要求的输出必须是带 findings 或 verdicts 数组的 JSON 对象。
#
# claude：只渲染提示词并输出其路径，由编排者交给 Claude Code 子代理执行。
# pi / agy：先用一句话测服务通不通，通了才跑；结果写到 <workdir>/out/<lane>.json，stderr 写到同名 .err。
# 额度用完、很快会恢复的，在这里等到恢复再跑，只等一次。
# 退出码：
#   0 成功（打印 DONE）
#   1 失败，可以重跑一次（打印 FAILED）
#   3 agy 账号需要验证，重跑无效（打印 NEEDS_VERIFICATION）
#   4 有输出，但没有能解析的、带 findings 或 verdicts 数组的 JSON（打印 BAD_OUTPUT）
#   5 服务不通，或者额度短时间内恢复不了，重跑无效（打印 UNAVAILABLE）
# 环境变量可临时覆盖默认值：
#   CROSS_REVIEW_TIMEOUT    单个 lane 的超时秒数（默认 1500），不算连通测试和等额度的时间
#   CROSS_REVIEW_PROBE_TIMEOUT 连通测试的超时秒数（默认 60）
#   CROSS_REVIEW_QUOTA_WAIT 额度多少秒之内恢复才等（默认 600）
#   CROSS_REVIEW_PI_MODEL   pi 的模型（默认 deepseek/deepseek-flash）
#   CROSS_REVIEW_PI_THINKING pi 的 thinking 档位（默认 high）
#   CROSS_REVIEW_AGY_MODEL  agy 的模型 ID，档位包含在 ID 中（默认 gemini-4-neon-medium；
#                           high 档在 4000 行级的 diff 上会超过 20 分钟）
# 模型显式固定，review 强度不随各客户端的全局默认模型变化。
set -eo pipefail

usage() {
  printf '用法：lane.sh <claude|pi|agy> review <skill> <workdir>\n      lane.sh <claude|pi|agy> verify <workdir>\n      lane.sh <claude|pi|agy> run <lane 名> <模板的绝对路径> <workdir>\n' >&2
  exit 2
}

[[ $# -ge 3 ]] || usage
agent="$1"
task="$2"
case "$task" in
  review)
    [[ $# -eq 4 ]] || usage
    skill="$3"
    workdir="$4"
    lane="review-$agent-$skill"
    ;;
  verify)
    [[ $# -eq 3 ]] || usage
    skill=""
    workdir="$3"
    lane="verify-$agent"
    ;;
  run)
    [[ $# -eq 5 ]] || usage
    skill=""
    lane="$3"
    run_template="$4"
    workdir="$5"
    [[ "$lane" =~ ^[A-Za-z0-9._-]+$ ]] || { printf 'lane 名只能用字母、数字、点、下划线和连字符：%s\n' "$lane" >&2; exit 2; }
    [[ -f "$run_template" ]] || { printf '找不到模板：%s\n' "$run_template" >&2; exit 2; }
    ;;
  *) usage ;;
esac
case "$agent" in
  claude | pi | agy) ;;
  *) usage ;;
esac

workdir="$(cd "$workdir" && pwd)"
skill_dir="$(cd "$(dirname "$0")/.." && pwd)"
repo="$(cat "$workdir/repo.txt")"

# 审查模板由共享的 quick-review 提供，复核模板是本 skill 自己的。安装后两个 skill
# 是同级链接；直接从仓库调用时，quick-review 在仓库的 skills/ 下。
template="$skill_dir/prompts/$task.md"
if [[ "$task" == run ]]; then
  # run 用调用方给的模板；下面渲染时还没有 cd，相对路径也读得到。
  template="$run_template"
elif [[ "$task" == review ]]; then
  template=""
  for quick_review_dir in "$(dirname "$skill_dir")/quick-review" "$(cd "$skill_dir" && pwd -P)/../../../skills/quick-review"; do
    if [[ -f "$quick_review_dir/prompts/review.md" ]]; then
      template="$quick_review_dir/prompts/review.md"
      break
    fi
  done
  if [[ -z "$template" ]]; then
    printf '找不到 quick-review 的审查模板，cross-review 需要与 quick-review 一起安装。\n' >&2
    exit 2
  fi
fi
timeout_seconds="${CROSS_REVIEW_TIMEOUT:-1500}"
probe_seconds="${CROSS_REVIEW_PROBE_TIMEOUT:-60}"
quota_wait_seconds="${CROSS_REVIEW_QUOTA_WAIT:-600}"
pi_model="${CROSS_REVIEW_PI_MODEL:-deepseek/deepseek-flash}"
pi_thinking="${CROSS_REVIEW_PI_THINKING:-high}"
agy_model="${CROSS_REVIEW_AGY_MODEL:-gemini-4-neon-medium}"
mkdir -p "$workdir/prompts" "$workdir/out"

prompt_file="$workdir/prompts/$lane.md"
out_file="$workdir/out/$lane.json"
err_file="$workdir/out/$lane.err"

# 第一行按各客户端的方式加载 skill；复核 lane 和 run 不加载 skill。
if [[ "$task" == review ]]; then
  case "$agent" in
    claude) printf '先用 Skill 工具加载 `%s` skill，再执行下文任务。\n\n' "$skill" >"$prompt_file" ;;
    pi) printf '/skill:%s\n\n' "$skill" >"$prompt_file" ;;
    agy) printf '/%s\n\n' "$skill" >"$prompt_file" ;;
  esac
else
  : >"$prompt_file"
fi
sed -e "s|{{WORKDIR}}|$workdir|g" \
  -e "s|{{REPO}}|$repo|g" \
  -e "s|{{SKILL}}|$skill|g" \
  -e "s|{{AGENT}}|$agent|g" \
  "$template" >>"$prompt_file"

if [[ "$agent" == claude ]]; then
  printf 'PROMPT %s\n' "$prompt_file"
  exit 0
fi

prompt="$(cat "$prompt_file")"
cd "$repo"
# 两个 CLI 在 stdin 不是终端时都会读取 stdin；继承到未关闭的管道或 socket 会一直等待，
# 所以统一从 /dev/null 读取。
exec </dev/null

# 限时运行一条命令，代替 macOS 上缺失的 timeout。到点先 TERM，10 秒还不退出就 KILL，退出码 124。
# 不能只在子进程里设 alarm：agy 是 Go 程序，会忽略 SIGALRM。
# 命令单独成一个进程组，结束时连它启动的子进程一起结束；lane.sh 自己被结束了，命令也跟着结束。
limited() {
  perl -e '
    use POSIX "WNOHANG";
    use Time::HiRes "time";
    my ($seconds, $parent) = (shift, getppid);
    my $pid = fork() // die "fork failed: $!";
    if (!$pid) { setpgrp(0, 0); exec @ARGV or do { warn "exec failed: $!\n"; exit 127 } }
    setpgrp($pid, $pid);
    my $abort = sub { kill "KILL", -$pid; exit 143 };
    $SIG{$_} = $abort for qw(TERM INT HUP);
    my ($deadline, $late) = (time() + $seconds, 0);
    until (waitpid($pid, WNOHANG) == $pid) {
      $abort->() if getppid() != $parent;
      if (time() >= $deadline) {
        kill($late ? "KILL" : "TERM", -$pid);
        ($deadline, $late) = (time() + 10, 1);
      }
      select undef, undef, undef, 0.2;
    }
    my $code = $?;
    kill "KILL", -$pid if $late;
    exit($late ? 124 : $code & 127 ? 128 + ($code & 127) : $code >> 8);
  ' "$@"
}

# 无头模式会拒绝未放行的命令，一次拒绝就中止整个任务。这里只放行只读命令；
# 带 &&、| 等操作符的命令会被 agy 的安全监控拦下，所以提示词要求逐条执行。
# 规则按命令前缀匹配：command(git diff) 放行 git diff 开头的命令，不写通配符。
# agy 审查时会主动调用自带的 agy-fast_fast MCP，未放行就整轮中止。规则格式是
# mcp(<server>/<tool>)，只放行只读的三个工具；apply_edits、run_checks 不放行。
agy_settings='{"permissions":{"allow":["command(ls)","command(find)","command(cat)","command(head)","command(tail)","command(wc)","command(rg)","command(grep)","command(git diff)","command(git log)","command(git show)","command(git status)","command(git blame)","mcp(agy-fast_fast/batch_search)","mcp(agy-fast_fast/read_slices)","mcp(agy-fast_fast/quick_outline)"]}}'
if [[ "$agent" == agy ]]; then
  prompt="$prompt

命令约束：可以直接用文件读取和搜索工具时优先用它们；确需 shell 时，每次只运行一条只读命令（ls、find、cat、head、tail、wc、rg、grep、git diff/log/show/status/blame），命令里不使用 &&、||、;、| 或重定向。"
fi

# ask <超时秒数> <pi 的 thinking 档位> <提示词> <输出文件>：问一次，退出码是 0 而且有输出才算成。
ask() {
  status=0
  case "$agent" in
    # 只开放读取与搜索工具。
    pi) limited "$1" pi -p --no-session --model "$pi_model" --thinking "$2" --tools read,grep,find,ls "$3" >"$4" 2>"$err_file" || status=$? ;;
    # 平时由 agy 自己到点退出，多给 30 秒还没退出才强行结束。
    agy) limited $(($1 + 30)) agy -p "$3" --model "$agy_model" --mode plan --settings "$agy_settings" --print-timeout "${1}s" >"$4" 2>"$err_file" || status=$? ;;
  esac
  [[ $status -eq 0 && -s "$4" ]]
}

# 连通测试：同一个模型，只要它回一句话。没通过、又没到时间的，可能是偶然断了一下，隔几秒再试一次。
probe() {
  local started=$SECONDS
  ask "$probe_seconds" off '只回复 OK' "$probe_file" && return 0
  [[ $((SECONDS - started)) -lt $probe_seconds ]] || return 1
  [[ -z "$(quota_resets_in)" ]] || return 1
  sleep 3
  ask "$probe_seconds" off '只回复 OK' "$probe_file"
}

# 额度多少秒后恢复，报错里写着，例如 Resets in 1h23m50s。没写的什么都不打印。
quota_resets_in() {
  perl -ne 'if (/Resets in ((?:\d+[dhms])+)/) {
    my ($text, $total, %unit) = ($1, 0, d => 86400, h => 3600, m => 60, s => 1);
    $total += $1 * $unit{$2} while $text =~ /(\d+)([dhms])/g;
    print $total; exit }' "$err_file"
}

stop_unavailable() {
  printf 'UNAVAILABLE %s：%s，重跑无效，详见 %s\n' "$lane" "$1" "$err_file"
  tail -n 5 "$err_file"
  exit 5
}

# 服务端要求验证 Google 账号时，print 模式直接退出，交互模式只在后台记日志，所以
# 命令行里看起来一切正常。响应标明 retryable:false，重跑无效，需要用户在浏览器验证。
stop_if_needs_verification() {
  if [[ "$agent" == agy ]] && grep -qE 'VALIDATION_REQUIRED|Verify your account|Verification Required|not eligible for Antigravity' "$err_file"; then
    local url
    url="$(grep -oE 'https://accounts\.google\.com/[^[:space:]]+' "$err_file" | head -n 1 || true)"
    printf 'NEEDS_VERIFICATION %s：agy 账号需要在浏览器中验证，重跑无效，详见 %s\n' "$lane" "$err_file"
    printf '验证链接：%s\n' "${url:-本次输出没有附链接，请在终端运行 agy 按提示验证}"
    exit 3
  fi
}

# 额度用完的等到恢复，返回 0，可以再跑；等过一次、或者要等太久的直接退出；不是额度的事返回 1。
waited=0
wait_for_quota() {
  local seconds
  seconds="$(quota_resets_in)"
  [[ -n "$seconds" ]] || return 1
  [[ $waited -eq 0 && $seconds -le $quota_wait_seconds ]] || stop_unavailable "额度用完了"
  waited=1
  printf '额度用完了，%s 秒后恢复，等到那时再跑。\n' "$seconds"
  # 多等几秒，免得正好卡在恢复的那一刻。
  sleep $((seconds + 5))
}

probe_file="$workdir/out/$lane.probe"
# 重跑没成时，不能留着上一次的结果。
: >"$out_file"
while true; do
  if ! probe; then
    stop_if_needs_verification
    # 到点被结束的往往一个字的报错都没有，退出码是唯一的线索。
    wait_for_quota || stop_unavailable "连通测试没有通过（exit=${status}，124 是到点没有回应）"
    continue
  fi
  rm -f "$probe_file"
  ask "$timeout_seconds" "$pi_thinking" "$prompt" "$out_file" && break
  stop_if_needs_verification
  wait_for_quota && continue
  printf 'FAILED %s exit=%s，详见 %s\n' "$lane" "$status" "$err_file"
  tail -n 5 "$err_file"
  exit 1
done

if ! python3 -I "$skill_dir/scripts/check-output.py" "$out_file"; then
  printf 'BAD_OUTPUT %s：输出里没有能解析的、带 findings 或 verdicts 数组的 JSON，见 %s\n' "$lane" "$out_file"
  exit 4
fi
printf 'DONE %s -> %s\n' "$lane" "$out_file"
