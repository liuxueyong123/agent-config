import datetime
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "skills/friction-review/scripts"
FLOW = "2026-12-25-画布"


class FrictionTestBase(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="friction-test-")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.projects = self.root / "projects"
        self.env = {
            **os.environ,
            "FRICTION_PROJECTS": str(self.projects),
            "FRICTION_FLOWS": str(self.root / "flows"),
        }
        self.count = 0

    def session(self, name, *records):
        path = self.projects / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for group in records for r in group))

    def call(self, command, output="", day=27, seconds=1, error=False):
        self.count += 1
        key = f"t{self.count}"
        end = f"2026-12-{day}T04:{seconds // 60:02}:{seconds % 60:02}.000Z"
        return [
            {"type": "assistant", "timestamp": f"2026-12-{day}T04:00:00.000Z", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": key, "name": "Bash", "input": {"command": command}}]}},
            {"type": "user", "timestamp": end, "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": key, "is_error": error, "content": output}]}},
        ]

    def said(self, text):
        return [{"type": "user", "timestamp": "2026-12-27T03:00:00.000Z", "message": {"role": "user", "content": text}}]

    def run_script(self, script, *args, **env):
        return subprocess.run(
            ["python3", "-I", str(SCRIPTS / script), *args], capture_output=True, text=True, env={**self.env, **env},
        )

    def friction(self, *args):
        result = self.run_script("friction.py", *args, "--until", "2026-12-28")
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout


class ReportTests(FrictionTestBase):
    def test_compares_with_the_previous_week_and_blames_the_slow_part(self):
        slow = "cd /repo && git status; timeout 90 npx tsc --noEmit | tail -3"
        self.session("-x-deevid-frontend-v2-1/a", self.call(slow, seconds=120), self.call(slow, day=18, seconds=60))
        heredoc = "ego-browser nodejs <<'EOF'\nnpx fake\nEOF"
        self.session("-x-deevid-frontend-v2-2/b", self.call(slow, seconds=180), self.call(heredoc, seconds=60))
        report = self.friction("report")
        self.assertIn("| deevid-frontend-v2 | npx tsc | 2 | 2 | 5 | 1/1 |", report)
        self.assertIn("| deevid-frontend-v2 | ego-browser nodejs | 1 | 1 | 1 | 0/0 |", report)

    def test_slow_commands_are_named_by_the_program_not_by_quoted_text_or_option_values(self):
        commands = {
            'grep -rnE "foo|bar baz" src; npx tsc --noEmit': "npx tsc",
            'FOO="a b" npx vitest run': "npx vitest",
            "timeout -k 5 600 pnpm --filter webapp test": "pnpm test",
        }
        self.session("-x-a/a", *(self.call(command, seconds=60) for command in commands))
        report = self.friction("report")
        for name in commands.values():
            self.assertIn(f"| 其他 | {name} | 1 |", report)

    def test_errors_far_into_a_long_output_are_named_and_found(self):
        output = "第一行\n" + "x\n" * 5000 + "Error: 真正的原因\n"
        self.session("-x-a/a", self.call("pnpm build", output, error=True))
        self.assertIn("| Bash | Error: 真正的原因 | 1 | 1 |", self.friction("report"))
        shown = self.friction("show", "真正的原因")
        self.assertIn("共 1 次", shown)
        self.assertIn("Error: 真正的原因", shown)

    def test_shell_errors_hidden_in_a_successful_command_are_counted(self):
        self.session("-x-a/a", self.call("grep x --include=*.ts; ls", "(eval):1: no matches found: --include=*.ts\nsrc"))
        # 别的文件里正好写着同样的话，不算。
        self.session("-x-b/b", self.call("cat notes.md", "常见报错：command not found: foo"))
        report = self.friction("report")
        self.assertIn("| (eval):N: no matches found: <通配符> | 1 | 1 | 0/0 |", report)
        self.assertNotIn("command not found: foo", report)

    def test_flow_filter_takes_dispatched_sessions_and_their_subagents_only(self):
        dispatch = f"按 dev-flow-stage skill 做「编码」阶段。流程目录：~/docs/dev-flow/{FLOW}/"
        # “讨论”那条的两句之间隔一个空行。
        discuss = f"按 dev-flow-stage skill 做「讨论」阶段。\n\n流程目录：~/docs/dev-flow/{FLOW}/\n主题：画布"
        self.session("-x-a/main", self.said(discuss), self.call("one", "boom error", error=True))
        # 名字以它开头的另一个流程，不算。
        self.session("-x-c/main", self.said(dispatch.replace(FLOW, f"{FLOW}引导")), self.call("four"))
        self.session("-x-a/main/subagents/agent-1", self.call("two", "boom error", error=True))
        self.session("-x-b/other", self.said(f"看看 {FLOW} 做到哪了"), self.call("cat", dispatch), self.call("three"))
        report = self.friction("report", "--flow", f"/docs/dev-flow/{FLOW}/")
        self.assertIn("| 会话 | 2 |", report)
        self.assertIn("| Bash | boom error | 2 | 2 |", report)

    def test_notes_read_new_and_old_flow_folders_and_open_reusables(self):
        written = datetime.datetime(2026, 12, 27, 12).timestamp()
        for folder, text in (("items", "新流程卡在登录"), ("dev-flow", "老流程卡在部署")):
            path = self.root / folder / FLOW / "friction.md"
            path.parent.mkdir(parents=True)
            path.write_text(text)
            os.utime(path, (written, written))
        (self.root / "items" / FLOW / "followups.md").write_text(
            "## 上线后\n\n- [ ] 看失败率\n\n## 沉淀\n\n- [ ] 挪走 lib.mjs\n- [x] 已经挪走的\n\n## 其他\n\n- [ ] 别的事\n"
        )
        folders = f"{self.root / 'items'}:{self.root / 'dev-flow'}:{self.root / 'missing'}"
        result = self.run_script("friction.py", "notes", "--until", "2026-12-28", FRICTION_FLOWS=folders)
        self.assertEqual(result.returncode, 0, result.stderr)
        for text in ("新流程卡在登录", "老流程卡在部署", "- [ ] 挪走 lib.mjs"):
            self.assertIn(text, result.stdout)
        for text in ("看失败率", "已经挪走的", "别的事"):
            self.assertNotIn(text, result.stdout)

    def test_secrets_never_reach_the_output(self):
        secrets = ["sk-abcdefghij0123456789", "hunter2hunter2", "s3cretpass"]
        command = f"curl -H 'Authorization: Bearer {secrets[0]}' https://me:{secrets[2]}@host; PASSWORD={secrets[1]}"
        self.session("-x-a/a", self.call(command, f"error password: {secrets[1]}", error=True))
        shown = self.friction("show", "curl") + self.friction("report")
        self.assertIn("curl", shown)
        for secret in secrets:
            self.assertNotIn(secret, shown)

    def test_secrets_in_other_common_forms_are_masked(self):
        secret = "Zx9Zx9Zx9Zx9Zx9Zx9"
        lines = [
            f"Authorization: token {secret}",
            f"Cookie: theme=dark; session={secret}",
            f"curl -u admin:{secret} https://h",
            f"redis://:{secret}@h",
            f"tool --token {secret}",
            f"MYSQL_PWD={secret}",
            f'PASSWORD="two words {secret}"',
            f'{{\\"password\\":\\"{secret}\\"}}',
            f"glpat-{secret}",
            f"-----BEGIN RSA PRIVATE KEY-----\n{secret}\n-----END RSA PRIVATE KEY-----",
        ]
        self.session("-x-a/a", *(self.call(f"look {n}", f"MARK {line}") for n, line in enumerate(lines)))
        shown = self.friction("show", "MARK", "--limit", "99")
        self.assertIn(f"共 {len(lines)} 次", shown)
        for part in shown.split("\n## ")[1:]:
            self.assertNotIn(secret, part)

    def test_secrets_are_masked_before_text_is_cut(self):
        secret = "s3cretpass" * 60
        # 归类会去掉“://”，show 只打印搜到的文字附近：都不能把密码的特征切掉。
        self.session("-x-a/a", self.call(f"psql postgres://u:{secret}@h", seconds=60),
                     self.call("x", f"{'y' * 500}\npassword={secret} MARK"))
        shown = self.friction("report") + self.friction("show", "MARK")
        self.assertIn("psql", shown)
        self.assertNotIn("s3cretpass", shown)


class WeeklyTests(FrictionTestBase):
    def weekly(self, reply, **env):
        claude = self.root / "claude"
        claude.write_text(f"#!/bin/sh\ncat > '{self.root}/prompt'\ncat <<'EOF'\n{json.dumps(reply, ensure_ascii=False)}\nEOF\n")
        claude.chmod(0o755)
        return self.run_script("weekly.py", **{"FRICTION_CLAUDE": str(claude), "FRICTION_PROXY": "off",
                                               "FRICTION_REPORTS": str(self.root / "reports"), **env})

    def test_saves_the_list_without_overwriting_and_hands_over_earlier_ones(self):
        self.projects.mkdir()
        reply = {"is_error": False, "result": "好的，下面是清单。\n\n# 摩擦清单\n\n## 1. 修它"}
        first, second = self.weekly(reply), self.weekly(reply)
        self.assertEqual((first.returncode, second.returncode), (0, 0), first.stdout + second.stdout)
        self.assertTrue(first.stdout.startswith("# 摩擦清单"))
        saved = sorted((self.root / "reports").iterdir())
        self.assertEqual(len(saved), 2)
        self.assertIn("## 处理记录", saved[0].read_text())
        self.assertEqual(self.weekly(reply).returncode, 0)
        # 同一天的第二份比第一份新，排在前面。
        prompt = (self.root / "prompt").read_text()
        first_path, second_path = sorted((str(path) for path in saved), key=len)
        self.assertLess(prompt.index(second_path), prompt.index(first_path))

    def test_failures_save_nothing_and_say_why(self):
        self.projects.mkdir()
        for reply in ({"is_error": True, "result": "Not logged in"}, {"is_error": False, "result": "我没法读文件"}):
            result = self.weekly(reply)
            self.assertEqual(result.returncode, 1)
            self.assertIn("没有出成清单：", result.stdout)
            self.assertIn(reply["result"], result.stdout)
        for proxy in ("127.0.0.1:7897", "http://127.0.0.1:abc"):
            result = self.weekly({"is_error": False, "result": "# 摩擦清单"}, FRICTION_PROXY=proxy)
            self.assertEqual(result.returncode, 1)
            self.assertIn("没有出成清单：FRICTION_PROXY", result.stdout)
        self.assertFalse((self.root / "reports").exists())


if __name__ == "__main__":
    unittest.main()
