PIN = "$$(cat .python-version)"
RUN := uv run --locked --offline --python $(PIN)
GITLEAKS_VERSION := 8.30.1

.PHONY: setup prerequisites verify-environment
setup: prerequisites
	uv sync --locked --python $(PIN)
	@$(MAKE) --no-print-directory verify-environment

prerequisites:
	@test -n $(PIN) && test -f uv.lock
	@test "$$(gitleaks version 2>/dev/null)" = "$(GITLEAKS_VERSION)" || { echo "SCAN_INCOMPLETE"; exit 1; }

verify-environment:
	@$(RUN) python -c 'import platform, sys; sys.exit(platform.python_version() != sys.argv[1])' $(PIN)

.PHONY: format format-check lint typecheck
format:
	$(RUN) ruff format .
format-check:
	$(RUN) ruff format --check .
lint:
	$(RUN) ruff check .
typecheck:
	$(RUN) mypy .

.PHONY: test
test:
	$(RUN) python -m pytest tests --require-smoke

.PHONY: coverage
coverage:
	$(RUN) python -m scripts.check_coverage

.PHONY: privacy
privacy: prerequisites
	@$(RUN) python -m scripts.check_privacy

.PHONY: check
check: privacy
	@$(MAKE) --no-print-directory verify-environment
	@$(MAKE) --no-print-directory format-check
	@$(MAKE) --no-print-directory lint
	@$(MAKE) --no-print-directory typecheck
	@$(MAKE) --no-print-directory coverage
