import subprocess
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills/quick-review/scripts/split-diff.py"


def chunk(path, lines):
    header = [f"diff --git a/{path} b/{path}", "--- a/" + path, "+++ b/" + path, "@@ -1 +1 @@"]
    return header + [f"+line {i}" for i in range(lines - len(header))]


class SplitDiffTests(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory(prefix="split-diff-test-")
        self.addCleanup(self.workspace.cleanup)
        self.workdir = Path(self.workspace.name)
        (self.workdir / "repo.txt").write_text("/some/repo\n")

    def write_diff(self, files):
        lines = []
        for path, count in files:
            lines += chunk(path, count)
        (self.workdir / "diff.patch").write_text("\n".join(lines) + "\n")
        (self.workdir / "files.txt").write_text("".join(f"M\t{path}\n" for path, _ in files))

    def run_split(self, *options):
        return subprocess.run(
            ["python3", "-I", str(SCRIPT), str(self.workdir), *options],
            capture_output=True, text=True,
        )

    def batch_files(self, index):
        text = (self.workdir / f"batch-{index}/files.txt").read_text()
        return [line.split("\t")[-1] for line in text.splitlines()]

    def test_splits_by_module_and_keeps_tests_with_their_source(self):
        self.write_diff([
            ("apps/frontend/src/a.ts", 3000),
            ("apps/frontend/src/__tests__/a.test.ts", 1000),
            ("apps/server/src/b.ts", 2500),
            ("packages/common/src/c.ts", 1500),
            ("README.md", 100),
        ])
        (self.workdir / "context.md").write_text("背景")
        result = self.run_split()
        self.assertEqual(result.returncode, 0, result.stderr)
        first, second = self.batch_files(1), self.batch_files(2)
        self.assertEqual(sorted(first + second), sorted([
            "apps/frontend/src/a.ts", "apps/frontend/src/__tests__/a.test.ts",
            "apps/server/src/b.ts", "packages/common/src/c.ts", "README.md",
        ]))
        frontend = {"apps/frontend/src/a.ts", "apps/frontend/src/__tests__/a.test.ts"}
        self.assertTrue(frontend <= set(first) or frontend <= set(second))
        for index, own, other in [(1, first, second), (2, second, first)]:
            batch = self.workdir / f"batch-{index}"
            self.assertEqual((batch / "other-batch-files.txt").read_text().split(), other)
            self.assertEqual((batch / "repo.txt").read_text(), "/some/repo\n")
            self.assertEqual((batch / "context.md").read_text(), "背景")
            diff = (batch / "diff.patch").read_text()
            for path in own:
                self.assertIn(f"diff --git a/{path} b/{path}", diff)
            for path in other:
                self.assertNotIn(f"diff --git a/{path} b/{path}", diff)
        total = sum(len((self.workdir / f"batch-{i}/diff.patch").read_text().splitlines()) for i in (1, 2))
        self.assertEqual(total, len((self.workdir / "diff.patch").read_text().splitlines()))

    def test_oversized_module_is_split_one_level_deeper(self):
        self.write_diff([
            ("apps/frontend/canvas/a.ts", 4000),
            ("apps/frontend/canvas/__tests__/a.test.ts", 500),
            ("apps/frontend/timeline/b.ts", 4000),
            ("apps/server/c.ts", 500),
        ])
        result = self.run_split("--limit", "6000")
        self.assertEqual(result.returncode, 0, result.stderr)
        first, second = set(self.batch_files(1)), set(self.batch_files(2))
        canvas = {"apps/frontend/canvas/a.ts", "apps/frontend/canvas/__tests__/a.test.ts"}
        self.assertTrue(canvas <= first or canvas <= second)
        self.assertNotEqual(
            "apps/frontend/canvas/a.ts" in first, "apps/frontend/timeline/b.ts" in first
        )

    def test_oversized_directory_falls_back_to_files(self):
        self.write_diff([("apps/frontend/src/a.ts", 7000), ("apps/frontend/src/b.ts", 1000)])
        result = self.run_split()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted([self.batch_files(1), self.batch_files(2)]), [
            ["apps/frontend/src/a.ts"], ["apps/frontend/src/b.ts"],
        ])

    def test_single_file_cannot_be_split(self):
        self.write_diff([("apps/frontend/src/a.ts", 8000)])
        result = self.run_split()
        self.assertEqual(result.returncode, 4)
        self.assertFalse((self.workdir / "batch-1").exists())

    def test_untracked_and_renamed_entries_are_assigned(self):
        lines = chunk("apps/a/x.ts", 3000) + chunk("packages/b/y.ts", 3000)
        lines += ["diff --git a/apps/a/old.ts b/apps/a/new.ts", "similarity index 90%", "rename from apps/a/old.ts", "rename to apps/a/new.ts"]
        (self.workdir / "diff.patch").write_text("\n".join(lines) + "\n")
        (self.workdir / "files.txt").write_text("M\tapps/a/x.ts\nA\tpackages/b/y.ts\nR090\tapps/a/old.ts\tapps/a/new.ts\n")
        result = self.run_split()
        self.assertEqual(result.returncode, 0, result.stderr)
        assigned = self.batch_files(1) + self.batch_files(2)
        self.assertEqual(sorted(assigned), ["apps/a/new.ts", "apps/a/x.ts", "packages/b/y.ts"])


if __name__ == "__main__":
    unittest.main()
