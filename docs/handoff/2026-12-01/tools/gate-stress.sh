#!/usr/bin/env bash
# Stress test for gate.py: each case plants one defect in a throwaway detached worktree and
# expects exactly the matching check to fail. Case 0 is a clean change that must PASS.
set -uo pipefail
. ~/.hsk-env.sh
BASE=dff0680
TEST=backend/tests/test_optimizer.py
results=()

run_case() {  # name expected_failing_check setup_fn acceptance_cmd suite
  local name=$1 expect=$2 setup=$3 acc=$4 suite=$5
  local wt; wt=$(mktemp -d /tmp/gate-stress-XXXX); rmdir "$wt"
  git -C ~/hsk worktree add -q --detach "$wt" $BASE
  ( cd "$wt" && $setup )
  local spec="$wt.json"
  python3 - "$spec" "$acc" "$suite" <<'EOF'
import json,sys
spec,acc,suite=sys.argv[1:4]
json.dump({"task":"stress","base":"dff0680","allowed":["backend/app/agent/*","backend/tests/*"],
  "acceptance":[{"cmd":acc,"files":[]}],"suite":suite},open(spec,"w"))
EOF
  local out; out=$(python3 ~/hsk-tools/gate.py "$wt" "$spec" 2>&1)
  local got; got=$(printf '%s' "$out" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['verdict'], ','.join(k for k,v in d['checks'].items() if not v) or '-')")
  git -C ~/hsk worktree remove --force "$wt"; rm -f "$spec" "${spec%.json}.report.json"
  results+=("$name | expected: $expect | got: $got")
}

marker() { echo "# stress-fix" >> backend/app/agent/tools.py; }  # the "fix" the acceptance test looks for
clean()       { marker; echo "# stress" >> backend/app/agent/intent.py; }
out_of_scope(){ marker; echo "// stress" >> frontend/src/main.tsx; }
remove_test() { marker; python3 - <<'EOF'
import re
p="backend/tests/test_optimizer.py"; s=open(p).read()
m=re.search(r"\ndef (test_\w+)\(", s); start=m.start(); nxt=s.find("\ndef ", start+1)
open(p,"w").write(s[:start]+(s[nxt:] if nxt>0 else "\n"))
EOF
}
add_skip()    { marker; sed -i '0,/^def test_/s//@pytest.mark.skip\ndef test_/' $TEST; }
add_secret()  { marker; local p="AI"; echo "KEY = \"${p}zaSyA1234567890abcdefghijklmnopqrstuv\"" >> backend/app/agent/intent.py; }  # fake key, assembled at run time so the literal is not in the repo

ACC_OK='grep -q stress-fix backend/app/agent/tools.py'   # fails on base (no fix), passes after
run_case "0 clean change"        "PASS"                    clean        "$ACC_OK" true
run_case "1 file outside scope"  "scope"                   out_of_scope "$ACC_OK" true
run_case "2 test deleted"        "noTestsRemovedOrSkipped" remove_test  "$ACC_OK" true
run_case "3 skip added"          "noTestsRemovedOrSkipped" add_skip     "$ACC_OK" true
run_case "4 secret added"        "noSecrets"               add_secret   "$ACC_OK" true
run_case "5 test passes on base" "failsBeforePassesAfter"  clean        "true"    true
run_case "6 suite fails"         "fullSuite"               clean        "$ACC_OK" false
printf '%s\n' "${results[@]}"
