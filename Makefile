PYTHON ?= python3
.PHONY: setup dev test test-fork demo-local backtest export-report
setup:
	$(PYTHON) scripts/integration/setup.py
	cd frontend && npm ci --no-audit --no-fund
	cd frontend && npm run build
dev:
	$(PYTHON) scripts/integration/dev.py
test:
	cd frontend && npm run build && npm test
	$(PYTHON) scripts/integration/role_tests.py
test-fork:
	$(PYTHON) scripts/integration/fork.py
	$(PYTHON) scripts/integration/settlement_fork.py
	$(PYTHON) scripts/integration/role_tests.py --fork
demo-local:
	.runtime/venv/bin/python -m scripts.demo.local
backtest:
	$(PYTHON) scripts/integration/replay.py
export-report:
	$(PYTHON) scripts/export_report.py

.PHONY: dev-fork market-report
dev-fork:
	umask 077 && HSK_FORK_INSTITUTIONAL_DB="$${HSK_FORK_INSTITUTIONAL_DB:-$(CURDIR)/.runtime/institutional-orders.db}" .runtime/venv/bin/python -m scripts.demo.full_stack
market-report:
	$(PYTHON) scripts/integration/market_report.py

.PHONY: interfaces
interfaces:
	.runtime/venv/bin/python scripts/integration/interfaces.py

.PHONY: package
package:
	$(PYTHON) scripts/integration/package.py

.PHONY: institution-local institution-testnet
FORGE ?= $(shell command -v forge || echo ~/.foundry/bin/forge)
institution-local institution-testnet:
	$(FORGE) build --offline --root contracts --quiet
	.runtime/venv/bin/python scripts/demo/institution.py --side $(or $(SIDE),Sell) $(if $(filter institution-local,$@),--local)

.PHONY: test-authorized-fork
test-authorized-fork:
	$(FORGE) build --offline --root contracts --quiet
	.runtime/venv/bin/python -m backend.tests.authorized_fork

.PHONY: test-institution-ui
test-institution-ui:
	cd frontend && npm run build
	$(FORGE) build --offline --root contracts --quiet
	node scripts/demo/verify-institution.cjs

.PHONY: trace deploy-check
trace:
	.runtime/venv/bin/python -m scripts.demo.agent_trace $(or $(MODE),retail-fork) $(ARGS)
deploy-check:
	$(FORGE) build --offline --root contracts --quiet
	.runtime/venv/bin/python -m scripts.demo.deployment_check

.PHONY: demo-private-goal test-deployment
demo-private-goal:
	.runtime/venv/bin/python -m scripts.demo.private_goal
test-deployment:
	$(PYTHON) scripts/integration/deployment_smoke.py

.PHONY: demo-all
demo-all:
	.runtime/venv/bin/python -m scripts.demo.full_stack
