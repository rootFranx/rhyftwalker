"""Writes requirements*.txt with exact versions and hashes. Needs the internet.

    docker run --rm -v "$PWD:/src" -w /src python:3.12-slim python lock.py

Resolves pyproject.toml afresh, so review the difference before committing it.
Also lists known vulnerabilities in what was resolved.
"""
import json
import re
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path


def resolve(requirements: list[str]) -> dict[str, str]:
    pip = [sys.executable, "-m", "pip", "install", "--dry-run", "--ignore-installed", "--quiet", "--report", "-"]
    report = json.loads(subprocess.run([*pip, *requirements], check=True, capture_output=True, text=True).stdout)
    names = (item["metadata"] for item in report["install"])
    return {re.sub(r"[-_.]+", "-", item["name"]).lower(): item["version"] for item in names}


def fetch(url: str, body: object = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def write(path: str, versions: dict[str, str]) -> None:
    lines = ["# Written by lock.py from pyproject.toml. Do not edit by hand."]
    for name, version in sorted(versions.items()):
        files = fetch(f"https://pypi.org/pypi/{name}/{version}/json")["urls"]
        hashes = sorted({file["digests"]["sha256"] for file in files})
        lines.append(" \\\n".join([f"{name}=={version}", *(f"    --hash=sha256:{item}" for item in hashes)]))
    Path(path).write_text("\n".join(lines) + "\n", "utf-8")


project = tomllib.loads(Path("pyproject.toml").read_text("utf-8"))["project"]
runtime = resolve(project["dependencies"])
everything = resolve([*project["dependencies"], *project["optional-dependencies"]["dev"]])
write("requirements.txt", runtime)
write("requirements-dev.txt", everything)

queries = [{"package": {"name": n, "ecosystem": "PyPI"}, "version": v} for n, v in everything.items()]
answers = fetch("https://api.osv.dev/v1/querybatch", {"queries": queries})["results"]
known = [(n, v, item["id"]) for (n, v), a in zip(everything.items(), answers) for item in a.get("vulns", [])]
print(f"{len(runtime)} runtime packages, {len(everything)} in all. Known vulnerabilities: {known or 'none'}")
