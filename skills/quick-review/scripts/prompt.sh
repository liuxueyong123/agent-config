#!/usr/bin/env bash
# 渲染 quick-review 的审查提示词。
#
# 用法：prompt.sh <skill> <workdir>
#
# 正文来自本 skill 的 prompts/review.md，审查要求和输出格式与 cross-review 的同名模板一致。
# 首行让子代理按路径读取 skill 正文，不依赖某个客户端特有的 skill 加载方式，
# 所以同一份提示词可以交给任意客户端的子代理。
# workdir 需要先由同目录的 collect-diff.sh 准备好。
set -eo pipefail

if [[ $# -ne 2 ]]; then
  printf '用法：prompt.sh <skill> <workdir>\n' >&2
  exit 2
fi

skill="$1"
workdir="$(cd "$2" && pwd)"
skill_dir="$(cd "$(dirname "$0")/.." && pwd)"
# 两个审查 skill 与本 skill 安装在同一个目录下。
skill_file="$(dirname "$skill_dir")/$skill/SKILL.md"
template="$skill_dir/prompts/review.md"

for required in "$skill_file" "$template" "$workdir/repo.txt"; do
  if [[ ! -f "$required" ]]; then
    printf '缺少文件：%s\n' "$required" >&2
    exit 2
  fi
done

repo="$(cat "$workdir/repo.txt")"
mkdir -p "$workdir/prompts"
prompt_file="$workdir/prompts/review-$skill.md"

printf '先完整读取 `%s`，它就是下文所说的 `%s` skill；其中引用的相对路径以该文件所在目录为准。读完后执行下文任务。\n\n' "$skill_file" "$skill" >"$prompt_file"
sed -e "s|{{WORKDIR}}|$workdir|g" \
  -e "s|{{REPO}}|$repo|g" \
  -e "s|{{SKILL}}|$skill|g" \
  "$template" >>"$prompt_file"

printf 'PROMPT %s\n' "$prompt_file"
