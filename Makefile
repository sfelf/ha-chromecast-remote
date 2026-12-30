PIN = "$$(cat .python-version)"
RUN := uv run --locked --offline --python $(PIN)
UV_VERSION := 0.14.0
GITLEAKS_VERSION := 8.30.1
CHECK_UV = test "$$(uv --version 2>/dev/null | cut -d ' ' -f 2)" = "$(UV_VERSION)"

.PHONY: setup verify-environment
# Only setup may provision the pinned interpreter for the standard-library scan.
setup: BOOTSTRAP_FLAGS =
setup: privacy
	@{ $(CHECK_UV) && uv sync --locked --python $(PIN); } >/dev/null 2>&1 || { echo SETUP_FAILED; exit 1; }
	@$(MAKE) --no-print-directory verify-environment

verify-environment:
	@{ $(CHECK_UV) && $(RUN) python -c \
		'import platform, sys; sys.exit(platform.python_version() != sys.argv[1])' $(PIN); } \
		>/dev/null 2>&1 || { echo ENVIRONMENT_INVALID; exit 1; }

.PHONY: format format-check lint typecheck
format:
	$(RUN) ruff format .
format-check:
	$(RUN) ruff format --check .
lint:
	$(RUN) ruff check .
typecheck:
	$(RUN) python -m scripts.check_types

.PHONY: test
test:
	$(RUN) python -m pytest tests --require-smoke

.PHONY: coverage
coverage:
	$(RUN) python -m scripts.check_coverage

.PHONY: privacy
BOOTSTRAP_FLAGS := --offline
privacy:
	@test "$$(gitleaks version 2>/dev/null)" = "$(GITLEAKS_VERSION)" || { echo SCAN_INCOMPLETE; exit 1; }
	@test ! -L .python-version && test -f .python-version && \
		grep -Eq '^3\.[0-9]+\.[0-9]+$$' .python-version 2>/dev/null || { echo SCAN_INCOMPLETE; exit 1; }
	@status=0; result=$$(uv run --no-config --no-project --no-env-file $(BOOTSTRAP_FLAGS) \
		--python $(PIN) python -BS -m scripts.check_privacy 2>/dev/null) || status=$$?; \
	case "$$status:$$result" in \
		0:PRIVACY_OK) echo PRIVACY_OK ;; \
		1:SECRET_DETECTED|1:PROHIBITED_FILE) echo "$$result"; exit 1 ;; \
		*) echo SCAN_INCOMPLETE; exit 1 ;; \
	esac

.PHONY: check
check: privacy
	@$(MAKE) --no-print-directory verify-environment
	@$(MAKE) --no-print-directory format-check
	@$(MAKE) --no-print-directory lint
	@$(MAKE) --no-print-directory typecheck
	@$(MAKE) --no-print-directory coverage
