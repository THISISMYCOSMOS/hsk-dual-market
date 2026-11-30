PYTHON ?= python3
.PHONY: setup dev test test-fork demo-local backtest export-report
setup:
	$(PYTHON) scripts/integration/setup.py
	cd frontend && npm ci --no-audit --no-fund
	$(PYTHON) scripts/integration/replay.py
	cd frontend && npm run build
dev:
	$(PYTHON) scripts/integration/dev.py
test:
	cd frontend && npm run build && npm test
	$(PYTHON) scripts/integration/contract_test.py
	$(PYTHON) scripts/integration/role_tests.py
test-fork:
	$(PYTHON) scripts/integration/fork.py
	$(PYTHON) scripts/integration/settlement_fork.py
	$(PYTHON) scripts/integration/role_tests.py --fork
demo-local:
	$(PYTHON) scripts/demo/local.py
backtest:
	$(PYTHON) scripts/integration/replay.py
export-report:
	$(PYTHON) scripts/export_report.py

.PHONY: dev-fork market-report
dev-fork:
	.runtime/venv/bin/python scripts/integration/fork_app.py
market-report:
	$(PYTHON) scripts/integration/market_report.py

.PHONY: interfaces record-demo
interfaces:
	.runtime/venv/bin/python scripts/integration/interfaces.py
record-demo:
	node scripts/demo/record.cjs

.PHONY: package
package:
	$(PYTHON) scripts/integration/package.py

.PHONY: institution-local institution-testnet
FORGE ?= $(shell command -v forge || echo ~/.foundry/bin/forge)
institution-local institution-testnet:
	$(FORGE) build --offline --root contracts --quiet
	.runtime/venv/bin/python scripts/demo/institution.py --side $(or $(SIDE),Sell) $(if $(filter institution-local,$@),--local)

.PHONY: record-dual test-authorized-fork test-testnet-retail-fork disclosure
record-dual:
	node scripts/demo/record.cjs --dual
test-authorized-fork:
	$(FORGE) build --offline --root contracts --quiet
	.runtime/venv/bin/python -m backend.tests.authorized_fork
test-testnet-retail-fork:
	$(FORGE) build --offline --root contracts --quiet
	.runtime/venv/bin/python -m backend.tests.testnet_retail_fork
disclosure:
	.runtime/venv/bin/python scripts/demo/compare_institution.py

.PHONY: dev-institution-local dev-institution-testnet
dev-institution-local dev-institution-testnet:
	cd frontend && npm run build
	$(FORGE) build --offline --root contracts --quiet
	.runtime/venv/bin/python scripts/demo/institution.py --serve --side $(or $(SIDE),Sell) $(if $(filter dev-institution-local,$@),--local)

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
