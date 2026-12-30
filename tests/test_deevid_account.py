import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit


REPO = Path(__file__).resolve().parents[1]
ACCOUNT = REPO / "skills/deevid-test-account/scripts/account.py"

# 假的 ego-browser：把收到的 INPUT 原样放进结果里打印到标准错误，和真的一样。
FAKE_EGO = f"""#!{sys.executable}
import json, sys
line = sys.stdin.readline()
given = json.loads(line[len("const INPUT = "):].rstrip().rstrip(";"))
result = {{"ok": given["id"] != "broken", "given": given}}
if not given["email"]:
    result["visitorId"] = "v-" + given["url"].split("/")[2]  # 每个域名一个访客
print("@@RESULT@@" + json.dumps(result), file=sys.stderr)
"""


class FakeAdminApi:
    """假的管理接口：返回结构照测试环境的真实响应，改分组只对已有的分组生效。"""

    TESTS = ["USER_TEST", "VISITOR_TEST", "WINNER_TEST", "UNASSIGNED_TEST"]

    def __init__(self, case):
        self.assigned = {
            ("USER_TEST", "u-free@example.com"): "a",
            ("VISITOR_TEST", "v-free@example.com"): "a",
        }
        self.created = []  # 收到的新建实验请求
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, data, status=200):
                self.send_response(status)
                self.end_headers()
                self.wfile.write(json.dumps({"error": {"code": 0}, "data": {"data": data}}).encode())

            def do_GET(self):
                parts = urlsplit(self.path)
                query = dict(parse_qsl(parts.query))
                if self.headers["Authorization"] != "Bearer test-key":
                    return self.reply(None, 401)
                if parts.path == "/admin/ab-tests":
                    options = [{"variant": item, "weight": 1} for item in "abc"]
                    existing = [{"id": str(i), "name": name, "variants": options} for i, name in enumerate(api.TESTS)]
                    return self.reply(
                        existing + [{"id": str(100 + i), **body} for i, body in enumerate(api.created)]
                    )
                if parts.path == "/admin/ab-test/subject-by-email":
                    return self.reply({"userId": f"u-{query['email']}", "visitorId": None})
                if parts.path == "/admin/ab-test/subject-by-user":
                    return self.reply({"accountVisitorId": query["userId"].replace("u-", "v-", 1)})
                name = query["abTestName"]
                subject = query.get("userId") or query.get("visitorId")
                self.reply(
                    {
                        "abTestId": api.TESTS.index(name),
                        "winningVariant": "a" if name == "WINNER_TEST" else None,
                        "isOffline": False,
                        "variant": api.assigned.get((name, subject)),
                    }
                )

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/admin/ab-test/create":
                    api.created.append(body)
                    return self.reply(None)
                key = (body["abTestName"], body.get("userId") or body.get("visitorId"))
                if key not in api.assigned:
                    return self.reply(None, 404)
                api.assigned[key] = body["variant"]
                self.reply(None)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        case.addCleanup(server.server_close)
        case.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"


class DeevidAccountTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        ego = self.root / "ego-browser"
        ego.write_text(FAKE_EGO, encoding="utf-8")
        ego.chmod(0o755)
        self.accounts = self.root / "accounts.json"
        self.accounts.write_text(
            json.dumps(
                {
                    "accounts": [
                        {"id": "pro", "email": "pro@example.com"},
                        {"id": "free", "email": "free@example.com"},
                        {"id": "low", "email": "free@example.com"},
                        {"id": "guest"},
                        {"id": "broken", "email": "broken@example.com"},
                    ]
                }
            ),
            encoding="utf-8",
        )

    def open(self, account, *args):
        return subprocess.run(
            [sys.executable, "-I", str(ACCOUNT), "--accounts", str(self.accounts),
             "open", account, "--space", "s", *args],
            capture_output=True,
            text=True,
            env={**os.environ, "PATH": f"{self.root}:{os.environ['PATH']}"},
        )

    def test_only_test_environments_are_allowed(self):
        for url in (
            "https://deevid-dev.deepjoy.me/app",
            "https://pr-deevid-frontend-v2.deepjoy.me/select?pr=1",
            "http://localhost:3112/app",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.open("pro", "--url", url).returncode, 0)
        for url in (
            "https://deevid.ai/app",
            "http://deevid-dev.deepjoy.me/app",
            "https://deevid-dev.deepjoy.me.evil.com/app",
            "https://deevid-dev.deepjoy.me@evil.com/app",
            "http://localhost.evil.com/app",
            "http://localhost:3000@evil.com/app",
        ):
            with self.subTest(url=url):
                done = self.open("pro", "--url", url)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")

    def test_tokens_and_admin_key_go_to_the_test_api(self):
        """登录令牌和管理密钥发给这个地址。它登记在 projects.json 里，这里另写一份，改错了会失败。"""
        given = json.loads(self.open("pro").stdout)["given"]
        self.assertEqual(given["api"], "https://deevid-api-dev.deepjoy.me")
        self.assertEqual(given["url"], "https://deevid-dev.deepjoy.me/app")

    def test_profiles_sharing_an_email_count_as_one_account(self):
        def shared(account):
            return json.loads(self.open(account).stdout)["given"]["sameAccount"]

        self.assertEqual(shared("low"), ["free", "low"])
        self.assertEqual(shared("pro"), ["pro"])
        self.assertEqual(shared("guest"), [])

    def test_failed_login_exits_nonzero(self):
        self.assertEqual(self.open("broken").returncode, 1)

    def run_groups(self, *args):
        return subprocess.run(
            [sys.executable, "-I", str(ACCOUNT), "--accounts", str(self.accounts), *args],
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "DEEVID_E2E_API": self.api.url,
                "DEEVID_E2E_ADMIN_KEY": "test-key",
            },
        )

    def test_groups_change_and_restore_to_the_first_state(self):
        self.api = FakeAdminApi(self)
        for variant in ("b", "c"):
            done = self.run_groups("set-group", "free", "--ab", f"USER_TEST={variant}", "--ab", "VISITOR_TEST=b")
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.api.assigned,
            {("USER_TEST", "u-free@example.com"): "c", ("VISITOR_TEST", "v-free@example.com"): "b"},
        )
        # 同一个邮箱的另一个 profile 看得到改动，也能恢复。
        listed = {row["id"]: row for row in json.loads(self.run_groups("list").stdout)}
        self.assertEqual(listed["low"]["changedGroups"], ["USER_TEST", "VISITOR_TEST"])
        self.assertEqual(self.run_groups("restore-group", "low").returncode, 0)
        self.assertEqual(set(self.api.assigned.values()), {"a"})
        self.assertNotIn("changedGroups", self.run_groups("list").stdout)

    def test_guest_cannot_switch_domain_before_restoring(self):
        self.api = FakeAdminApi(self)
        self.api.assigned[("VISITOR_TEST", "v-localhost:3000")] = "a"
        local = ("--url", "http://localhost:3000/app")
        self.assertEqual(self.open("guest", *local).returncode, 0)
        done = self.run_groups("set-group", "guest", "--ab", "VISITOR_TEST=b")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.open("guest").returncode, 1)
        self.assertEqual(self.open("guest", *local).returncode, 0)
        self.assertEqual(self.run_groups("restore-group", "guest").returncode, 0)
        self.assertEqual(self.api.assigned[("VISITOR_TEST", "v-localhost:3000")], "a")
        self.assertEqual(self.open("guest").returncode, 0)

    def test_nothing_changes_when_one_experiment_cannot(self):
        self.api = FakeAdminApi(self)
        for bad in ("WINNER_TEST=b", "USER_TEST=zzz", "UNASSIGNED_TEST=b"):
            with self.subTest(bad=bad):
                done = self.run_groups("set-group", "free", "--ab", "VISITOR_TEST=b", "--ab", bad)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(set(self.api.assigned.values()), {"a"})
        self.assertNotIn("changedGroups", self.run_groups("list").stdout)

    def create(self, name, *variants, default=()):
        options = [part for item in variants for part in ("--variant", item)]
        return self.run_groups("create-experiment", name, *options, *default, "--description", "新首页")

    def test_new_experiment_puts_everyone_in_the_first_group(self):
        self.api = FakeAdminApi(self)
        done = self.create("NEW_TEST", "a", "b")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.api.created,
            [
                {
                    "name": "NEW_TEST",
                    "description": "新首页",
                    "variants": [{"variant": "a", "weight": 100}, {"variant": "b", "weight": 0}],
                    "defaultVariant": "a",
                }
            ],
        )
        result = json.loads(done.stdout)
        self.assertTrue(result["created"])
        self.assertEqual(result["variants"], {"a": 100, "b": 0})

    def test_explicit_weights_and_default_group_are_sent_as_given(self):
        self.api = FakeAdminApi(self)
        done = self.create("NEW_TEST", "a=30", "b=70", default=("--default", "b"))
        self.assertEqual(done.returncode, 0, done.stderr)
        [sent] = self.api.created
        self.assertEqual(sent["variants"], [{"variant": "a", "weight": 30}, {"variant": "b", "weight": 70}])
        self.assertEqual(sent["defaultVariant"], "b")

    def test_existing_experiment_is_shown_and_left_alone(self):
        self.api = FakeAdminApi(self)
        done = self.create("USER_TEST", "a", "b")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.api.created, [])
        result = json.loads(done.stdout)
        self.assertFalse(result["created"])
        self.assertEqual(result["variants"], {"a": 1, "b": 1, "c": 1})

    def test_bad_weights_are_refused_before_creating(self):
        self.api = FakeAdminApi(self)
        for variants in (("a=50", "b=40"), ("a=100", "b"), ("a=150", "b=-50"), ("a=100", "a=0")):
            with self.subTest(variants=variants):
                self.assertNotEqual(self.create("NEW_TEST", *variants).returncode, 0)
                self.assertEqual(self.api.created, [])

    def test_unknown_account_lists_the_known_ones(self):
        done = self.open("vip")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("pro", done.stderr)


if __name__ == "__main__":
    unittest.main()
