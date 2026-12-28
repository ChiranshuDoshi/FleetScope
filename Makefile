BAZEL ?= $(shell command -v bazelisk || command -v bazel || echo npx --yes @bazel/bazelisk)
PY ?= .venv/bin/python

# macOS can flag files under .venv in ~/Documents as hidden, and Python then skips the
# editable install's .pth file.
export PYTHONPATH := $(CURDIR)

.PHONY: setup native policy test demo airflow lint
setup:
	uv venv --python 3.12 .venv
	uv pip install -e ".[local,dev,airflow]"
native:
	$(BAZEL) build -c opt //cpp:fleetscope_injectors
	mkdir -p fleetscope/_native
	for ext in dylib so; do f=bazel-bin/cpp/libfleetscope_injectors.$$ext; if [ -f $$f ]; then cp -f $$f fleetscope/_native/; fi; done
policy:
	$(PY) scripts/fetch_policy.py
test:
	$(BAZEL) test //cpp:all
	$(PY) -m pytest -q
demo: native policy
	$(PY) -m fleetscope.cli run-all
airflow:
	./scripts/run_airflow_local.sh
lint:
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .
