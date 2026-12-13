"""One age-encrypted Alchemy snapshot per commit on an independent GitHub branch."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(".alchemy/state/InfraVps2/prod")
names = {"PangolinConfiguration", "PangolinCompose", "WatchtowerCompose", "__stack_output__"}
branch = "alchemy-state"
filename = "prod.json.age"


def validate(records):
    if not isinstance(records, dict) or set(records) != names:
        raise ValueError("Missing or unexpected state records")
    for name, record in records.items():
        if not isinstance(record, dict) or not record:
            raise ValueError("Invalid production state")
        if name != "__stack_output__" and (record.get("logicalId") != name or not record.get("status")):
            raise ValueError("Invalid resource record")
    return records


def bundle():
    return validate({p.stem: json.loads(p.read_bytes()) for p in root.glob("*.json")})


def rebase_paths(record):
    # Alchemy stores absolute input paths, including the original Mac checkout.
    for field in ("sourceDirectory", "composeFile", "envFile"):
        props = record.get("props", {})
        if field in props:
            parts = Path(props[field]).parts
            suffix = parts[parts.index("stacks"):]
            if suffix[:2] != ("stacks", "vps2") or ".." in suffix:
                raise ValueError("Unexpected stack input path")
            props[field] = str(Path.cwd().joinpath(*suffix))
    if "old" in record:
        rebase_paths(record["old"])


def restore(records):
    validate(records)
    for name in names - {"__stack_output__"}:
        rebase_paths(records[name])
    root.mkdir(parents=True, exist_ok=False)
    for name, record in records.items():
        (root / (name + ".json")).write_text(json.dumps(record))


def api(endpoint, payload=None, method="POST"):
    args = ["gh", "api", "repos/{owner}/{repo}/git/" + endpoint]
    if payload is not None:
        args += ["--method", method, "--input", "-"]
    return json.loads(subprocess.check_output(
        args, input=None if payload is None else json.dumps(payload).encode()))


def check_rules():
    # put fast-forwards the branch directly, so every active rule must allow that write.
    pages = json.loads(subprocess.check_output([
        "gh", "api", "--paginate", "--slurp", "repos/{owner}/{repo}/rules/branches/" + branch]))
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        raise ValueError("Unexpected rules response")
    rules = [rule for page in pages for rule in page]
    if not all(isinstance(rule, dict) and isinstance(rule.get("type"), str) for rule in rules):
        raise ValueError("Unexpected rules response")
    types = {rule["type"] for rule in rules}
    if "update" in types:
        raise ValueError("State branch is frozen")
    if types != {"deletion", "non_fast_forward"}:
        raise ValueError("State branch rules must be exactly deletion and non_fast_forward")


def encrypt(recipient):
    if not re.fullmatch(r"age1[a-z0-9]{58}", recipient):
        raise ValueError("Expected one native age X25519 recipient")
    return subprocess.check_output(
        ["age", "--armor", "-r", recipient], input=json.dumps(bundle()).encode()
    ).decode()


def get():
    key = (os.environ.pop("STATE_AGE_IDENTITY").strip() + "\n").encode()
    recipient = subprocess.check_output(["age-keygen", "-y"], input=key).decode().strip()
    if not re.fullmatch(r"age1[a-z0-9]{58}", recipient):
        raise ValueError("Expected one native age X25519 identity")
    check_rules()
    head = api("ref/heads/" + branch)["object"]["sha"]
    tree = api("trees/" + api("commits/" + head)["tree"]["sha"])
    entry, = tree["tree"]
    if tree.get("truncated") or entry["path"] != filename or entry["mode"] != "100644":
        raise ValueError("Unexpected state branch contents")
    blob = api("blobs/" + entry["sha"])
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / filename
        path.write_bytes(base64.b64decode(blob["content"]))
        clear = subprocess.check_output(["age", "-d", "-i", "-", str(path)], input=key)
    restore(json.loads(clear))
    with (Path(os.environ["RUNNER_TEMP"]) / "state-base").open("x") as f:
        json.dump([head, recipient], f)


def put():
    parent, recipient = json.loads((Path(os.environ["RUNNER_TEMP"]) / "state-base").read_text())
    tree = api("trees", {"tree": [
        {"path": filename, "mode": "100644", "type": "blob", "content": encrypt(recipient)}
    ]})
    commit = api("commits", {
        "message": "VPS2 state for " + os.environ["GITHUB_SHA"],
        "tree": tree["sha"], "parents": [parent],
    })
    # The sole parent is the revision read before deployment. Concurrent writes diverge.
    api("refs/heads/" + branch, {"sha": commit["sha"], "force": False}, "PATCH")


def check_plan(lines):
    rows = [line.strip() for line in lines if line.startswith("[")]
    actions = r"\[([A-Za-z0-9_-]+)\] (update|noop|create|replace|delete)"
    parsed = [re.fullmatch(actions, row) for row in rows]
    expected = names - {"__stack_output__"}
    if len(rows) != len(expected) or {m[1] for m in parsed if m} != expected:
        raise ValueError("Unexpected resources or plan format. Review the state schema before deploying.")
    print("\n".join(rows))


def main(command):
    os.umask(0o077)
    if command == "check-plan":
        check_plan(sys.stdin)
    elif command == "seed":
        ciphertext = encrypt(os.environ["STATE_AGE_RECIPIENT"])
        with Path(filename).open("x") as file:
            file.write(ciphertext)
    elif command == "import":
        restore(json.load(sys.stdin))
    elif command == "get":
        get()
    elif command == "put":
        put()
    else:
        raise ValueError("Unknown command")


if __name__ == "__main__":
    main(sys.argv[1])
