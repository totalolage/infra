"""Offline checks. No Docker daemon, VPS, GitHub or Pangolin connection."""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

repo = Path(__file__).resolve().parents[1]
blueprint = Path("stacks/vps2/pangolin/config/blueprints/truenas-gateway.yml")
traefik = Path("stacks/vps2/pangolin/config/traefik/traefik_config.yml")
placeholders = {"PANGOLIN_SSO_EMAIL": ("pangolin-sso@example.invalid", blueprint, 2),
                "TRAEFIK_ACME_EMAIL": ("traefik-acme@example.invalid", traefik, 1)}


def workflow_steps():
    return json.loads(subprocess.check_output([
        "ruby", "-ryaml", "-rjson", "-e",
        'puts JSON.generate(YAML.safe_load(File.read(ARGV[0])).fetch("jobs").fetch("deploy").fetch("steps"))',
        repo / ".github/workflows/deploy.yml",
    ]))


# The API double accepts only a child of the current head.
gh_stub = """
from pathlib import Path
import base64, json, sys
assert sys.argv[1] == "api"
if sys.argv[2:] == ["--paginate", "--slurp", "repos/{owner}/{repo}/rules/branches/alchemy-state"]:
    Path("rules-requested").touch()
    if not Path("rules.json").exists():
        sys.exit(1)
    print(Path("rules.json").read_text())
    sys.exit()
Path("git-requested").touch()
route = sys.argv[2].split("/git/")[1]
args = json.load(sys.stdin) if "--input" in sys.argv else {}
head = Path("ref")
if route == "ref/heads/alchemy-state":
    result = {"object":{"sha":head.read_text()}}
elif route == "commits/"+head.read_text():
    result = {"tree":{"sha":"tree"}}
elif route == "trees/tree":
    result = json.loads(Path("tree.json").read_text())
elif route == "blobs/file":
    Path("blob-requested").touch()
    result = {"content":base64.b64encode(Path("prod.json.age").read_bytes()).decode()}
elif route == "trees":
    entry, = args["tree"]
    assert entry["mode"] == "100644" and entry["path"] == "prod.json.age"
    assert entry["content"].startswith("-----BEGIN AGE ENCRYPTED FILE-----")
    assert "private-fixture" not in entry["content"]
    Path("pending").write_text(entry["content"])
    result = {"sha":"new-tree"}
elif route == "commits":
    assert args["tree"] == "new-tree"
    parent, = args["parents"]
    Path("parent").write_text(parent)
    result = {"sha":"new-commit"}
elif route == "refs/heads/alchemy-state":
    assert "PATCH" in sys.argv and args == {"sha":"new-commit","force":False}
    if head.read_text() != Path("parent").read_text():
        sys.exit(1)
    head.write_text(args["sha"])
    Path("pending").replace("prod.json.age")
    result = {}
else:
    sys.exit(2)
print(json.dumps(result))
"""
keygen_stub = """
import sys
assert sys.argv[1:] == ["-y"] and sys.stdin.read().strip() == "fixture"
print("age1"+"x"*58)
"""
age_stub = """
import base64, sys
from pathlib import Path
if sys.argv[1] == "-d":
    assert sys.argv[2:4] == ["-i","-"] and sys.stdin.read().strip() == "fixture"
    print(base64.b64decode(Path(sys.argv[4]).read_text().splitlines()[1]).decode())
else:
    assert sys.argv[1:] == ["--armor","-r","age1"+"x"*58]
    print("-----BEGIN AGE ENCRYPTED FILE-----")
    print(base64.b64encode(sys.stdin.buffer.read()).decode())
"""
rules = [[{"type": "deletion"}, {"type": "non_fast_forward"}]]


class Delivery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.env = dict(PATH=str(self.work) + os.pathsep + os.environ["PATH"],
                        RUNNER_TEMP=temp.name,
                        PANGOLIN_ORG_API_KEY="fixture")
        for path in (blueprint, traefik):
            (self.work / path.parent).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(repo / path, self.work / path)

    def stub(self, name, script):
        path = self.work / name
        path.write_text("#!/usr/bin/env python3\n" + script)
        path.chmod(0o700)

    def command(self, *args):
        return subprocess.run(args, cwd=self.work, env=self.env, capture_output=True)

    def test_gateway(self):
        self.stub("curl", """
from pathlib import Path
import sys
a = sys.argv
assert Path(a[a.index('-H')+1][1:]).read_text() == 'Authorization: Bearer fixture\\n'
assert 'fixture' not in str(a)
if 'PUT' in a:
    assert a[-1] == 'https://pangolin-api.nas.kalny.net/v1/org/personal/blueprint'
    Path('sent').write_bytes(Path(a[a.index('--data-binary')+1][1:]).read_bytes())
else:
    assert any(arg.endswith('/v1/org/personal/sites') for arg in a)
print('201' if 'PUT' in a else '200')
Path(a[a.index('-o')+1]).write_text('{"success":true,"error":false}')
""")
        run = self.command("bash", repo / "ci/blueprint.sh", "apply")
        self.assertEqual(run.returncode, 0, run.stderr)
        sent = json.loads((self.work / "sent").read_bytes())
        resources = json.loads(base64.b64decode(sent["blueprint"]))["public-resources"]
        self.assertEqual(resources["namko"]["full-domain"], "namko.f8y.dev")
        turbo = resources["turbo-cache"]
        self.assertEqual(turbo["full-domain"], "turbo.nas.kalny.net")
        self.assertTrue(turbo["ssl"])
        self.assertFalse(turbo["auth"]["sso-enabled"])
        self.assertEqual(turbo["targets"], [{"site": "truenas-gateway", "hostname": "192.168.0.134",
                                             "port": 30449, "method": "http", "enabled": True}])
        self.assertIn("hermes-agent", resources)
        (self.work / "sent").unlink()
        file = self.work / blueprint
        file.write_text(file.read_text().replace("  t3-code:", "  omitted:"))
        self.assertNotEqual(self.command("bash", repo / "ci/blueprint.sh", "apply").returncode, 0)
        self.assertFalse((self.work / "sent").exists())

    def test_gateway_failure_diagnostics(self):
        self.stub("curl", """
from pathlib import Path
import os, sys
args = sys.argv
operation = "blueprint" if "PUT" in args else "sites"
with Path("calls").open("a") as f:
    print(operation, file=f)
if operation == "blueprint":
    assert "--retry" not in args and "--retry-all-errors" not in args
failed = operation == os.environ["FAIL"]
Path(args[args.index("-o")+1]).write_text(os.environ["BODY"] if failed else '{"success":true,"error":false}')
print(os.environ["CODE"] if failed else "200")
sys.exit(int(os.environ["EXIT"]) if failed else 0)
""")
        calls = self.work / "calls"
        for operation, code, status, message, expected in (
            ("sites", "403", "22", "", "blueprint not sent"),
            ("sites", "200", "0", "", "unexpected API response"),
            ("blueprint", "403", "0", "", "access denied"),
            ("blueprint", "400", "0", "Domain not found for full-domain: namko.f8y.dev in org",
             "no matching Pangolin domain for namko.f8y.dev"),
            ("blueprint", "201", "0", "Resource already exists:", "resource conflict"),
            ("blueprint", "200", "0", "", "unexpected API response"),
            ("blueprint", "000", "28", "", "apply outcome unknown"),
        ):
            with self.subTest(operation=operation, code=code):
                self.env.update(FAIL=operation, CODE=code, EXIT=status,
                                BODY=json.dumps({"message": message + " private-response"}))
                run = self.command("bash", repo / "ci/blueprint.sh", "apply")
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(operation.encode(), run.stderr)
                self.assertIn(expected.encode(), run.stderr)
                if status != "28":
                    self.assertIn(("HTTP " + code).encode(), run.stderr)
                self.assertNotIn(b"private-response", run.stdout + run.stderr)
                self.assertEqual(calls.read_text().splitlines(),
                                 ["sites"] if operation == "sites" else ["sites", "blueprint"])
                calls.unlink()

    def test_deploy_saves_before_apply(self):
        steps = workflow_steps()
        commands = [step.get("run", "").strip() for step in steps]
        ordered = ["python3 ci/state.py get", "deno task deploy:vps2 --yes",
                   "python3 ci/state.py put", "bash ci/blueprint.sh apply"]
        self.assertEqual([cmd for cmd in commands if cmd in ordered], ordered)
        _, reconcile, save, apply = (steps[commands.index(cmd)] for cmd in ordered)
        self.assertEqual(reconcile["id"], "reconcile")
        self.assertEqual(save["if"], "always() && (steps.reconcile.outcome == 'success' || "
                         "steps.reconcile.outcome == 'failure')")
        for step in (reconcile, save):
            self.assertFalse(step.get("continue-on-error", False))
        self.assertNotIn("if", apply)  # Implicit success() blocks apply after a failed save.

    def test_committed_contacts_are_placeholders(self):
        import re
        found = {}
        for path in (repo / "stacks/vps2/pangolin/config").rglob("*"):
            if path.is_file():
                for match in re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]+",
                                        path.read_text()):
                    self.assertTrue(match.endswith("@example.invalid"))
                    found[match] = found.get(match, 0) + 1
        self.assertEqual(found, {ph: n for ph, _, n in placeholders.values()})

    def test_contacts_render(self):
        sso, acme = "sso.fixture@mail.fixture.dev", "acme.fixture@mail.fixture.dev"
        good = dict(PANGOLIN_SSO_EMAIL=sso, TRAEFIK_ACME_EMAIL=acme)
        originals = {p: (self.work / p).read_bytes() for p in (blueprint, traefik)}
        helper = repo / "ci/contacts.py"

        def run(*args, **env):
            self.env = {k: v for k, v in self.env.items() if k not in good}
            self.env.update(env)
            result = self.command("python3", helper, *args)
            output = result.stdout + result.stderr
            for value in filter(None, (v.strip() for v in env.values())):
                self.assertNotIn(value.encode(), output)
            return result

        self.assertNotEqual(run("verify").returncode, 0)
        for env in ({}, dict(good, PANGOLIN_SSO_EMAIL=""), dict(good, TRAEFIK_ACME_EMAIL=None),
                    dict(good, PANGOLIN_SSO_EMAIL="pangolin-sso@example.invalid"),
                    dict(good, TRAEFIK_ACME_EMAIL="someone@example.com"),
                    dict(good, PANGOLIN_SSO_EMAIL=sso + "\n        - extra@mail.fixture.dev"),
                    dict(good, TRAEFIK_ACME_EMAIL="not-an-address")):
            with self.subTest(env=env):
                env = {k: v for k, v in env.items() if v is not None}
                self.assertNotEqual(run("render", **env).returncode, 0)
                for path, data in originals.items():
                    self.assertEqual((self.work / path).read_bytes(), data)

        result = run("render", **good)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((result.stdout, result.stderr), (b"", b""))
        values = dict(good)
        for name, (placeholder, path, _) in placeholders.items():
            originals[path] = originals[path].replace(placeholder.encode(), values[name].encode())
        for path, data in originals.items():
            self.assertEqual((self.work / path).read_bytes(), data)
        resources = json.loads(subprocess.check_output([
            "ruby", "-ryaml", "-rjson", "-e", "puts JSON.generate(YAML.safe_load(File.read(ARGV[0])))",
            self.work / blueprint]))["public-resources"]
        for name in ("t3-code", "hermes-agent"):
            self.assertEqual(resources[name]["auth"]["sso-users"], [sso])
        self.assertEqual(resources["namko"]["full-domain"], "namko.f8y.dev")
        self.assertEqual(run("verify").returncode, 0)
        # A second render finds no placeholders and fails without touching the files.
        self.assertNotEqual(run("render", **good).returncode, 0)
        for path, data in originals.items():
            self.assertEqual((self.work / path).read_bytes(), data)

    def test_deploy_renders_contacts_only_for_production(self):
        workflow = repo / ".github/workflows/deploy.yml"
        steps = workflow_steps()
        commands = [step.get("run", "").strip() for step in steps]
        render = commands.index("python3 ci/contacts.py render")
        plan = next(i for i, cmd in enumerate(commands) if "deno task plan:vps2" in cmd)
        reconcile = commands.index("deno task deploy:vps2 --yes")
        apply = commands.index("bash ci/blueprint.sh apply")
        self.assertLess(render, plan)
        self.assertLess(plan, reconcile)
        self.assertEqual(commands[apply - 1], "python3 ci/contacts.py verify")
        self.assertEqual(steps[render]["env"], {
            name: "${{ secrets.%s }}" % name for name in placeholders})
        self.assertNotIn("if", steps[render])
        self.assertNotIn("if", steps[apply - 1])
        for i, step in enumerate(steps):
            if i != render:
                for name in placeholders:
                    self.assertNotIn(name, json.dumps(step))
        text = workflow.read_text()
        self.assertIn("environment: production", text)
        for name in placeholders:
            self.assertEqual(text.count(name), 2)
            for other in (repo / ".github/workflows").iterdir():
                if other.name != workflow.name:
                    self.assertNotIn(name, other.read_text())

    def test_plan_guard(self):
        plan = b"[PangolinCompose] noop\n[PangolinConfiguration] update\n[WatchtowerCompose] noop\n"
        for data, valid in ((plan, True), (plan + b"[Unexpected] create\n", False),
                            (plan + plan.splitlines(keepends=True)[0], False),
                            (plan.replace(b"WatchtowerCompose", b"PangolinCompose"), False),
                            (plan.splitlines()[0], False)):
            result = subprocess.run(["python3", repo / "ci/state.py", "check-plan"],
                                    input=data, capture_output=True)
            self.assertEqual(result.returncode == 0, valid)

    def test_nested_old_paths(self):
        source = {"sourceDirectory": "pangolin/config", "composeFile": "pangolin/compose.yaml",
                  "envFile": "pangolin/.env"}
        props = {k: "/mac/stacks/vps2/" + v for k, v in source.items()}
        nested = {"props": props, "old": {"props": props, "old": {"props": props}}}
        records = {name: {"logicalId": name, "status": "updated"}
                   for name in ("PangolinCompose", "PangolinConfiguration", "WatchtowerCompose")}
        records["PangolinCompose"].update(nested)
        records["__stack_output__"] = {"value": "fixture"}
        subprocess.run(["python3", repo / "ci/state.py", "import"], cwd=self.work,
                       input=json.dumps(records).encode(), check=True)
        path = self.work / ".alchemy/state/InfraVps2/prod/PangolinCompose.json"
        record = json.loads(path.read_text())
        expected = {k: str(self.work.resolve() / "stacks/vps2" / v) for k, v in source.items()}
        for version in (record, record["old"], record["old"]["old"]):
            self.assertEqual(version["props"], expected)

    def test_state(self):
        (self.work / "rules.json").write_text(json.dumps(rules))
        self.stub("gh", gh_stub)
        vector = os.environ.get("CCTV_X25519")
        if vector:
            import hashlib
            data = Path(vector).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(),
                             "b8ae31af64f6a16718233844b77f117663753157c57238c8a30f0cdb4f1f434a")
            identity = data.split(b"identity: ")[1].splitlines()[0].decode()
        else:
            identity = "fixture"
            self.stub("age-keygen", keygen_stub)
            self.stub("age", age_stub)
        recipient = subprocess.check_output(["age-keygen", "-y"], env=self.env,
                                            input=(identity+"\n").encode()).decode().strip()
        self.env.update(STATE_AGE_IDENTITY=identity, STATE_AGE_RECIPIENT=recipient,
                        GITHUB_SHA="source-commit")
        args = ["python3", repo / "ci/state.py"]
        root = self.work / ".alchemy/state/InfraVps2/prod"
        self.assertNotEqual(self.command(*args, "get").returncode, 0)
        root.mkdir(parents=True)
        for name in ("PangolinCompose", "PangolinConfiguration", "WatchtowerCompose", "__stack_output__"):
            (root / (name+".json")).write_text(json.dumps(
                {"logicalId": name, "status": "updated", "value": "private-fixture",
                 "props": {"composeFile": "/mac/stacks/vps2/pangolin/compose.yaml"}}))
        self.assertEqual(self.command(*args, "seed").returncode, 0)
        self.assertNotEqual(self.command(*args, "seed").returncode, 0)
        shutil.rmtree(root)
        head = self.work / "ref"
        head.write_text("original")
        tree = self.work / "tree.json"
        entry = {"path": "prod.json.age", "mode": "100644", "sha": "file"}
        for invalid in ({"tree": []}, {"tree": [entry, dict(entry, path="extra")]},
                        {"tree": [dict(entry, path="other.age")]},
                        {"tree": [dict(entry, mode="120000")]},
                        {"tree": [entry], "truncated": True}):
            with self.subTest(tree=invalid):
                tree.write_text(json.dumps(invalid))
                self.assertNotEqual(self.command(*args, "get").returncode, 0)
                self.assertFalse((self.work / "blob-requested").exists())
                self.assertFalse(root.exists())
                self.assertFalse((self.work / "state-base").exists())
        tree.write_text(json.dumps({"tree": [entry]}))
        cipher = self.work / "prod.json.age"
        old = cipher.read_bytes()
        cipher.write_bytes(b"corrupt")
        self.assertNotEqual(self.command(*args, "get").returncode, 0)
        self.assertTrue((self.work / "blob-requested").exists())
        self.assertFalse(root.exists())
        cipher.write_bytes(old)
        self.assertEqual(self.command(*args, "get").returncode, 0)
        self.assertNotEqual(self.command(*args, "get").returncode, 0)
        record = root / "PangolinCompose.json"
        self.assertEqual(json.loads(record.read_text())["props"]["composeFile"],
                         str(self.work.resolve() / "stacks/vps2/pangolin/compose.yaml"))
        record.write_text(record.read_text().replace("updated", "updating"))
        head.write_text("other-writer")
        self.assertNotEqual(self.command(*args, "put").returncode, 0)
        self.assertEqual(head.read_text(), "other-writer")
        self.assertEqual(cipher.read_bytes(), old)
        head.write_text("original")
        self.assertEqual(self.command(*args, "put").returncode, 0)
        self.assertEqual(head.read_text(), "new-commit")
        shutil.rmtree(root)
        (self.work / "state-base").unlink()
        self.assertEqual(self.command(*args, "get").returncode, 0)
        self.assertEqual(json.loads(record.read_text())["status"], "updating")
        record.unlink()
        self.assertNotEqual(self.command(*args, "put").returncode, 0)

    def test_state_branch_rules(self):
        for name, script in (("gh", gh_stub), ("age-keygen", keygen_stub), ("age", age_stub)):
            self.stub(name, script)
        self.env.update(STATE_AGE_IDENTITY="fixture")
        records = {name: {"logicalId": name, "status": "updated"}
                   for name in ("PangolinCompose", "PangolinConfiguration", "WatchtowerCompose")}
        records["__stack_output__"] = {"value": "fixture"}
        (self.work / "prod.json.age").write_text("-----BEGIN AGE ENCRYPTED FILE-----\n" +
                                                 base64.b64encode(json.dumps(records).encode()).decode())
        (self.work / "ref").write_text("original")
        (self.work / "tree.json").write_text(json.dumps(
            {"tree": [{"path": "prod.json.age", "mode": "100644", "sha": "file"}]}))
        root = self.work / ".alchemy/state/InfraVps2/prod"
        flags = [self.work / name for name in ("rules-requested", "git-requested")]
        deletion, linear = rules[0]
        freeze = {"type": "update", "parameters": {"update_allows_fetch_and_merge": False}}
        for invalid in ([[deletion, linear, freeze]], [[deletion], [linear], [freeze]],
                        [[deletion]], [[linear]], [], [[]],
                        [[deletion, linear, {"type": "pull_request", "parameters": {}}]],
                        [[deletion, linear, {"type": "required_signatures"}]],
                        [[deletion, linear, {"type": "required_status_checks"}]],
                        [[deletion, linear, {"ruleset_id": 1}]], rules[0], {"rules": rules[0]},
                        None):  # None: the rules API call fails.
            with self.subTest(rules=invalid):
                for flag in flags:
                    flag.unlink(missing_ok=True)
                if invalid is None:
                    (self.work / "rules.json").unlink()
                else:
                    (self.work / "rules.json").write_text(json.dumps(invalid))
                self.assertNotEqual(self.command("python3", repo / "ci/state.py", "get").returncode, 0)
                self.assertTrue(flags[0].exists())
                self.assertFalse(flags[1].exists())
                self.assertFalse(root.exists())
                self.assertFalse((self.work / "state-base").exists())
        # Rules from several rulesets and pages may repeat a type.
        (self.work / "rules.json").write_text(json.dumps([[rules[0][0]], rules[0] + [rules[0][1]]]))
        run = self.command("python3", repo / "ci/state.py", "get")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads((root / "WatchtowerCompose.json").read_text()),
                         records["WatchtowerCompose"])
        self.assertEqual(json.loads((self.work / "state-base").read_text())[0], "original")


if __name__ == "__main__":
    unittest.main()
