"""Render production contact addresses into the Pangolin configuration.

The committed configuration carries harmless example.invalid placeholders.
`render` replaces them in place with production-only environment secrets so
the deployed bytes match the original files exactly. `verify` proves that no
placeholder remains before anything reaches production. Neither command ever
prints an address.
"""
from pathlib import Path
import re
import sys

config = Path("stacks/vps2/pangolin/config")
blueprint = config / "blueprints/truenas-gateway.yml"
traefik = config / "traefik/traefik_config.yml"

# (environment variable, placeholder, {file: expected occurrences})
CONTACTS = (
    ("PANGOLIN_SSO_EMAIL", "pangolin-sso@example.invalid", {blueprint: 2}),
    ("TRAEFIK_ACME_EMAIL", "traefik-acme@example.invalid", {traefik: 1}),
)
ADDRESS = re.compile(r"[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
PLACEHOLDER_DOMAIN = "example.invalid"


def fail(message):
    print("contacts: " + message, file=sys.stderr)
    sys.exit(1)


def address(name, environ):
    value = environ.get(name, "")
    if not value:
        fail(name + " is not set")
    if not ADDRESS.fullmatch(value):
        fail(name + " is not a plain email address")
    labels = value.rsplit("@", 1)[1].lower().split(".")
    if labels[-1] in ("invalid", "example", "test") or "example" in labels[-2:]:
        fail(name + " is a placeholder address")
    return value


def render(environ):
    rendered = {}
    for name, placeholder, files in CONTACTS:
        value = address(name, environ)
        for path, count in files.items():
            text = rendered.get(path) or path.read_text(encoding="utf-8")
            if text.count(placeholder) != count:
                fail(f"{path} does not hold {count} {name} placeholder(s)")
            rendered[path] = text.replace(placeholder, value)
    for path, text in rendered.items():
        if PLACEHOLDER_DOMAIN in text:
            fail(f"{path} still holds a placeholder")
    # Write only after every file has rendered, so a failure changes nothing.
    for path, text in rendered.items():
        path.write_bytes(text.encode("utf-8"))


def verify():
    for path in sorted(p for p in config.rglob("*") if p.is_file()):
        if PLACEHOLDER_DOMAIN.encode() in path.read_bytes():
            fail(f"{path} still holds a placeholder")
    for _, _, files in CONTACTS:
        for path in files:
            if not ADDRESS.search(path.read_text(encoding="utf-8")):
                fail(f"{path} holds no contact address")


if __name__ == "__main__":
    import os
    command = sys.argv[1:]
    if command == ["render"]:
        render(os.environ)
        verify()
    elif command == ["verify"]:
        verify()
    else:
        fail("usage: contacts.py render|verify")
