"""把一份较大的 diff 按模块拆成 2 批，每批生成一个可独立审查的工作目录。

用法：python3 -I split-diff.py <workdir> [--limit 行数]

<workdir> 由 collect-diff.sh 准备，需要 diff.patch、files.txt、repo.txt；context.md 存在时一并复制。
产物：<workdir>/batch-1、batch-2，各含 diff.patch、files.txt、repo.txt、context.md、
other-batch-files.txt（另一批负责的文件）和 meta.txt。lane.sh 与 prompt.sh 可以直接把它们当工作目录。

拆分单位从路径前两级目录开始（例如 apps/frontend）；单位超过 --limit 行时，再按下一级目录拆，
目录用尽后按文件拆。测试目录（__tests__、tests 等）并入上级目录，测试与源码留在同一批。
单位按行数从大到小依次放入当前较轻的一批。只有一个不可再拆的单位时以退出码 4 结束，不生成批次。
"""

import argparse
import re
import shutil
import sys
from pathlib import Path

TEST_DIRS = frozenset({"__tests__", "__mocks__", "tests", "test", "spec"})
START_DEPTH = 2


def strip_quotes(path: str) -> str:
    return path[1:-1] if len(path) >= 2 and path[0] == path[-1] == '"' else path


def header_path(line: str) -> str:
    """Path after the change from a `diff --git a/<old> b/<new>` header."""
    rest = line[len("diff --git "):]
    if rest.startswith('"'):
        token = re.findall(r'"(?:[^"\\]|\\.)*"|\S+', rest)[-1]
        return strip_quotes(token)[2:]
    return rest[rest.rfind(" b/") + 3:]


def parse_chunks(diff_text: str) -> list[tuple[str, list[str]]]:
    chunks: list[tuple[str, list[str]]] = []
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            chunks.append((header_path(line.rstrip("\n")), [line]))
        elif chunks:
            chunks[-1][1].append(line)
    return chunks


def unit_dirs(path: str) -> list[str]:
    dirs: list[str] = []
    for part in path.split("/")[:-1]:
        if part in TEST_DIRS:
            break
        dirs.append(part)
    return dirs


def unit_key(path: str, depth: int) -> str:
    dirs = unit_dirs(path)
    return "/".join(dirs[:depth]) if len(dirs) >= depth else path


def build_units(paths: list[str], sizes: dict[str, int], depth: int, limit: int) -> list[list[str]]:
    groups: dict[str, list[str]] = {}
    for path in paths:
        groups.setdefault(unit_key(path, depth), []).append(path)
    units: list[list[str]] = []
    for members in groups.values():
        if len(members) > 1 and sum(sizes[path] for path in members) > limit:
            units.extend(build_units(members, sizes, depth + 1, limit))
        else:
            units.append(members)
    return units


def pack_two(units: list[list[str]], sizes: dict[str, int]) -> list[set[str]]:
    batches: list[set[str]] = [set(), set()]
    totals = [0, 0]
    for members in sorted(units, key=lambda unit: -sum(sizes[path] for path in unit)):
        lighter = 0 if totals[0] <= totals[1] else 1
        batches[lighter].update(members)
        totals[lighter] += sum(sizes[path] for path in members)
    return batches


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--limit", type=int, default=6000)
    args = parser.parse_args()
    workdir: Path = args.workdir.resolve()

    chunks = parse_chunks((workdir / "diff.patch").read_text())
    sizes: dict[str, int] = {}
    for path, lines in chunks:
        sizes[path] = sizes.get(path, 0) + len(lines)
    paths = list(sizes)
    units = build_units(paths, sizes, START_DEPTH, args.limit)
    if len(units) < 2:
        print("改动只有一个不可再拆的单位，无法分批。", file=sys.stderr)
        return 4

    batches = pack_two(units, sizes)
    status_lines = (workdir / "files.txt").read_text().splitlines()
    for index, own in enumerate(batches, start=1):
        other = batches[1 - (index - 1)]
        batch_dir = workdir / f"batch-{index}"
        batch_dir.mkdir(exist_ok=True)
        batch_diff = [line for path, lines in chunks if path in own for line in lines]
        (batch_dir / "diff.patch").write_text("".join(batch_diff))
        own_status = [
            line for line in status_lines
            if strip_quotes(line.split("\t")[-1]) in own
            or (index == 1 and strip_quotes(line.split("\t")[-1]) not in sizes)
        ]
        (batch_dir / "files.txt").write_text("".join(f"{line}\n" for line in own_status))
        (batch_dir / "other-batch-files.txt").write_text(
            "".join(f"{path}\n" for path in paths if path in other)
        )
        for name in ("repo.txt", "context.md"):
            if (workdir / name).exists():
                shutil.copyfile(workdir / name, batch_dir / name)
        unit_names = sorted({unit_key(path, START_DEPTH) for path in own})
        meta = (
            f"批次：{index}/2\n文件数：{len(own_status)}\ndiff 行数：{len(batch_diff)}\n"
            f"模块：{', '.join(unit_names)}\n"
        )
        (batch_dir / "meta.txt").write_text(meta)
        print(f"batch-{index}  {batch_dir}\n{meta}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
