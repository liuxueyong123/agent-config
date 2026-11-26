#!/usr/bin/env bash
# 收集待审查的改动，写入工作目录。quick-review 和 Claude Code 专有的 cross-review 共用本脚本，
# 所以它放在四个客户端都会安装的 quick-review 中。
#
# 用法：collect-diff.sh <workdir> [<git diff 范围>...] [-- <路径>...]
#   不给范围：工作区有改动时审查全部未提交改动（含未跟踪文件）；
#             工作区干净时审查当前分支相对默认分支 merge-base 的改动。
#   给范围：原样传给 git diff，例如 main...HEAD、HEAD~3、abc123 def456。
#
# 产物：diff.patch、files.txt、repo.txt、meta.txt。diff 为空时以退出码 3 结束。
set -eo pipefail

if [[ $# -lt 1 ]]; then
  printf '用法：collect-diff.sh <workdir> [<git diff 范围>...] [-- <路径>...]\n' >&2
  exit 2
fi

workdir="$1"
shift
range=()
paths=()
while [[ $# -gt 0 ]]; do
  if [[ "$1" == "--" ]]; then
    shift
    paths=("$@")
    break
  fi
  range+=("$1")
  shift
done

mkdir -p "$workdir"
workdir="$(cd "$workdir" && pwd)"
repo="$(git rev-parse --show-toplevel)"
cd "$repo"

# 锁文件体积大、审查价值低，统一排除。
pathspec=()
if [[ ${#paths[@]} -gt 0 ]]; then
  pathspec=("${paths[@]}")
else
  pathspec=(.)
fi
pathspec+=(':(exclude)pnpm-lock.yaml' ':(exclude)package-lock.json' ':(exclude)yarn.lock' ':(exclude)*.lock')

default_base() {
  local remote_head
  remote_head="$(git symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null || true)"
  for candidate in "$remote_head" origin/main main origin/master master; do
    [[ -n "$candidate" ]] || continue
    if git rev-parse --verify --quiet "$candidate^{commit}" >/dev/null; then
      git merge-base HEAD "$candidate"
      return 0
    fi
  done
  return 1
}

include_untracked=0
if [[ ${#range[@]} -eq 0 ]]; then
  if [[ -n "$(git status --porcelain -- "${pathspec[@]}")" ]]; then
    mode="未提交改动"
    range=(HEAD)
    include_untracked=1
  else
    base="$(default_base)" || {
      printf '找不到默认分支，请显式传入审查范围。\n' >&2
      exit 2
    }
    mode="当前分支相对默认分支"
    range=("$base")
  fi
else
  mode="指定范围"
fi

diff_file="$workdir/diff.patch"
files_file="$workdir/files.txt"

git diff --no-color "${range[@]}" -- "${pathspec[@]}" >"$diff_file"
git diff --name-status "${range[@]}" -- "${pathspec[@]}" >"$files_file"

if [[ $include_untracked -eq 1 ]]; then
  while IFS= read -r untracked; do
    # 与空文件比较时 git diff --no-index 以退出码 1 表示存在差异，属于正常情况。
    git diff --no-color --no-index -- /dev/null "$untracked" >>"$diff_file" || true
    printf 'A\t%s\n' "$untracked" >>"$files_file"
  done < <(git ls-files --others --exclude-standard -- "${pathspec[@]}")
fi

printf '%s\n' "$repo" >"$workdir/repo.txt"

file_count="$(wc -l <"$files_file" | tr -d ' ')"
line_count="$(wc -l <"$diff_file" | tr -d ' ')"
{
  printf '模式：%s\n' "$mode"
  printf '范围：git diff %s\n' "${range[*]}"
  [[ ${#paths[@]} -gt 0 ]] && printf '路径：%s\n' "${paths[*]}"
  printf '文件数：%s\n' "$file_count"
  printf 'diff 行数：%s\n' "$line_count"
} | tee "$workdir/meta.txt"

if [[ "$line_count" -eq 0 ]]; then
  printf '没有可审查的改动。\n' >&2
  exit 3
fi
