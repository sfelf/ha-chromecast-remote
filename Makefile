PIN = "$$(cat .python-version)"
PYTHON = "$(or $(UV_PROJECT_ENVIRONMENT),.venv)/bin/python"
RUFF = $(PYTHON) -m ruff --config pyproject.toml
FORMAT_CHECK = $(RUFF) format --check .
LINT = $(RUFF) check .
TYPECHECK = $(PYTHON) -m scripts.check_types
COVERAGE = $(PYTHON) -m scripts.check_coverage
UV_VERSION := 0.14.0
GITLEAKS_VERSION := 8.30.1
CHECK_UV = test "$$(uv --version 2>/dev/null | cut -d ' ' -f 2)" = "$(UV_VERSION)"

UV_FAILURE := ENVIRONMENT_INVALID
VERIFY = uv run --locked --offline --python $(PIN) python -c \
	'import platform, sys; sys.exit(platform.python_version() != sys.argv[1])' $(PIN) \
	>/dev/null 2>&1 || { echo ENVIRONMENT_INVALID; exit 1; }

.PHONY: setup verify-environment
# Only setup may provision the pinned interpreter for the standard-library scan.
setup: BOOTSTRAP_FLAGS =
setup: UV_FAILURE = SETUP_FAILED
setup: privacy
	@uv sync --locked --python $(PIN) >/dev/null 2>&1 || { echo SETUP_FAILED; exit 1; }
	@$(VERIFY)

verify-environment: privacy
	@$(VERIFY)
	@$(PYTHON) -m scripts.check_config >/dev/null 2>&1 || { echo CONFIG_INVALID; exit 1; }

.PHONY: format format-check lint typecheck test coverage check
format format-check lint typecheck test coverage check: verify-environment

format:
	@$(RUFF) format .
format-check:
	@$(FORMAT_CHECK)
lint:
	@$(LINT)
typecheck:
	@$(TYPECHECK)
test:
	@$(PYTHON) -m pytest tests --require-smoke
coverage:
	@$(COVERAGE)

# Keep the stages sequential even under parallel Make. Run the shared gate once.
check:
	@$(FORMAT_CHECK)
	@$(LINT)
	@$(TYPECHECK)
	@$(COVERAGE)

.PHONY: privacy
BOOTSTRAP_FLAGS := --offline
privacy:
	@$(CHECK_UV) || { echo $(UV_FAILURE); exit 1; }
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
