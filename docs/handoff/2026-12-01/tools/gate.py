#!/usr/bin/env python3
"""Mechanical gate for delegated changes. Owned by the reviewer; implementers must not edit it.

Usage:  hsk-heavy python3 ~/hsk-tools/gate.py <worktree> <spec.json>

spec.json:
{
  "task": "short name",
  "base": "dff0680",                       # commit the change is judged against
  "allowed": ["backend/app/agent/*", ...], # fnmatch globs; every changed or new file must match one
  "acceptance": [                          # each must FAIL on base (with its test files copied in) and PASS on the worktree
    {"cmd": "forge test --root contracts --match-contract X", "files": ["contracts/test/X.t.sol"]}
  ],
  "suite": "make test"                     # full regression run on the worktree; must exit 0
}
Exit code 0 only if every check passes. A JSON report is written next to the spec.
"""

import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ENV_PREFIX = ". ~/.hsk-env.sh && "
IGNORE = {"frontend/node_modules"}
SECRET = re.compile(r"AIza[0-9A-Za-z_\-]{35}|AQ\.[A-Za-z0-9_\-]{30,}|sk-[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY")
TEST_DEF = re.compile(r"^\s*(?:async\s+)?(?:def\s+(test\w*)|function\s+(test\w*)|test\(\s*['\"]([^'\"]+))")
WEAKEN = re.compile(r"pytest\.mark\.skip|pytest\.skip\(|test\.skip\(|\.only\(|vm\.skip\(|xfail|it\.skip\(|describe\.skip\(")


def sh(cmd, cwd, timeout=3600):
    p = subprocess.run(["bash", "-lc", ENV_PREFIX + cmd], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)


def git(wt, *args):
    return subprocess.run(["git", "-C", wt, *args], capture_output=True, text=True, check=True).stdout


def changed_files(wt, base):
    files = set(git(wt, "diff", "--name-only", base).split())
    files |= set(git(wt, "ls-files", "--others", "--exclude-standard").split())
    return sorted(f for f in files if f not in IGNORE)


def test_names(text, sign):
    names = set()
    for line in text.splitlines():
        if line.startswith(sign) and not line.startswith(sign * 3):
            m = TEST_DEF.match(line[1:])
            if m:
                names.add(next(g for g in m.groups() if g))
    return names


def acceptance(wt, base, item, log):
    tmp = Path(tempfile.mkdtemp(prefix="gate-base-"))
    try:
        subprocess.run(["git", "-C", wt, "worktree", "add", "--detach", str(tmp), base], capture_output=True, check=True)
        (tmp / ".runtime").mkdir(exist_ok=True)
        for link in (".runtime/venv", "frontend/node_modules"):
            src = Path(wt) / link
            if src.exists():
                os.symlink(os.path.realpath(src), tmp / link)
        for f in item.get("files", []):
            dst = tmp / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(wt) / f, dst)
        rc_base, out_base = sh(item["cmd"], tmp)
    finally:
        subprocess.run(["git", "-C", wt, "worktree", "remove", "--force", str(tmp)], capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)
    rc_new, out_new = sh(item["cmd"], wt)
    log.append({"cmd": item["cmd"], "baseExit": rc_base, "baseTail": out_base[-600:], "newExit": rc_new, "newTail": out_new[-600:]})
    return rc_base != 0 and rc_new == 0


def main():
    wt, spec_path = os.path.abspath(sys.argv[1]), Path(sys.argv[2])
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    base = spec["base"]
    report = {"task": spec["task"], "worktree": wt, "base": base, "checks": {}, "details": {}}

    files = changed_files(wt, base)
    outside = [f for f in files if not any(fnmatch.fnmatch(f, g) for g in spec["allowed"])]
    report["checks"]["scope"] = not outside
    report["details"]["changedFiles"] = len(files)
    report["details"]["outsideAllowed"] = outside

    diff = git(wt, "diff", base)
    untracked = [f for f in git(wt, "ls-files", "--others", "--exclude-standard").split() if f not in IGNORE]
    added_text = diff + "".join("+" + l + "\n" for f in untracked
                               for l in Path(wt, f).read_text(errors="ignore").splitlines()
                               if Path(wt, f).is_file())
    removed = test_names(diff, "-") - test_names(added_text, "+")
    weakened = [l[:160] for l in added_text.splitlines() if l.startswith("+") and WEAKEN.search(l)]
    report["checks"]["noTestsRemovedOrSkipped"] = not removed and not weakened
    report["details"]["removedTests"] = sorted(removed)
    report["details"]["skipOrOnlyAdded"] = weakened
    secrets = sorted({m.group(0)[:8] + "…" for m in SECRET.finditer(added_text)})
    report["checks"]["noSecrets"] = not secrets
    report["details"]["secretPrefixes"] = secrets

    log = []
    report["checks"]["failsBeforePassesAfter"] = all(acceptance(wt, base, it, log) for it in spec["acceptance"]) if spec["acceptance"] else False
    report["details"]["acceptance"] = log

    rc, out = sh(spec["suite"], wt)
    report["checks"]["fullSuite"] = rc == 0
    report["details"]["suiteTail"] = out[-1500:]

    report["verdict"] = "PASS" if all(report["checks"].values()) else "FAIL"
    out_path = spec_path.with_suffix(".report.json")
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"verdict": report["verdict"], "checks": report["checks"],
                      "outsideAllowed": outside, "removedTests": sorted(removed), "skipOrOnlyAdded": weakened,
                      "acceptance": [{k: v for k, v in a.items() if k.endswith("Exit") or k == "cmd"} for a in log],
                      "report": str(out_path)}, ensure_ascii=False, indent=2))
    sys.exit(0 if report["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
