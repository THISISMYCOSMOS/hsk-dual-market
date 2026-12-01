# Task spec (written by the reviewer, given to the implementer)

- Task: <one line>
- Worktree / branch: <path> / <branch>, base <commit>
- Goal: <what must be true when done, in one or two sentences, with a measurable result>
- Design decisions already made by the reviewer: <interfaces, data shapes, contract functions; the implementer does not change these>
- Allowed files (globs): <list; anything else fails the gate>
- Forbidden: deleting or skipping tests, editing ~/hsk-tools, adding dependencies, commits/pushes, any testnet or mainnet broadcast, LLM API keys in files
- Acceptance tests (must fail on base, pass after): <file paths + exact command>
- Full suite: `make test` (plus any target named here)
- Heavy commands: always `hsk-heavy <cmd>`
- Renamed or replaced tests: if an interface change forces a test to be rewritten under a new name, list `old name -> new name` with the assertion that carries over. The gate flags every removed name; an unlisted removal is a rejection.
- Report: per acceptance test, the before/after command output tail; full-suite counts; files changed; anything unverified
- Done means: `hsk-heavy python3 ~/hsk-tools/gate.py <worktree> <spec.json>` prints PASS. Run it yourself before reporting; paste its JSON.
- Rework limit: two rounds. After that the reviewer takes over.
