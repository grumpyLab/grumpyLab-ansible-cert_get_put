SHELL := /bin/bash
.DEFAULT_GOAL := help

WORKDIR := $(CURDIR)
VENV := $(WORKDIR)/.venv
BIN := $(VENV)/bin
PY ?= python3
BUILD := $(WORKDIR)/build
COLLECTIONS := $(BUILD)/collections
STAMP := $(VENV)/.installed
GITLEAKS := $(BUILD)/gitleaks/gitleaks

# Lint and tests use the built and installed collection, as a consumer would,
# and never the collections or the configuration of the current user.
export ANSIBLE_HOME := $(BUILD)/ansible-home
export ANSIBLE_COLLECTIONS_PATH := $(COLLECTIONS)
export ANSIBLE_CONFIG := $(WORKDIR)/tests/ansible.cfg
export PYTHONDONTWRITEBYTECODE := 1
# The pinned gitleaks before any that the machine has.
export PATH := $(dir $(GITLEAKS)):$(PATH)

# The files with integration tests. GitHub Actions runs each on its own runner.
INTEGRATION ?= test*.py

PLAYBOOKS := get put check put_and_check site rollback

.PHONY: help venv collection yaml-lint ansible-lint ansible-syntax test-unit test-integration list-integration secret-scan gitleaks \
	check-static check clean

help:
	@echo "make check             every validation gate (needs podman; contacts no CA and no DNS provider)"
	@echo "make yaml-lint | ansible-lint | ansible-syntax | secret-scan"
	@echo "make test-unit         certificate list, validation and install logic"
	@echo "make test-integration  get, put, check, rollback and timer in local containers;"
	@echo "                       one file only with INTEGRATION=test_get.py"
	@echo "make check-static      every gate but test-integration"
	@echo "make clean             remove the virtual environment and the build directory"

$(STAMP): requirements-dev.txt requirements-dev.yml
	$(PY) -m venv $(VENV)
	$(BIN)/python -m pip install --quiet --disable-pip-version-check -r requirements-dev.txt
	$(BIN)/ansible-galaxy collection install --force -r requirements-dev.yml -p $(COLLECTIONS)
	touch $@

venv: $(STAMP)

$(GITLEAKS): tests/get_gitleaks.py
	$(PY) tests/get_gitleaks.py $@

gitleaks: $(GITLEAKS)

collection: venv
	@rm -rf $(BUILD)/dist $(COLLECTIONS)/ansible_collections/grumpylab
	@$(BIN)/ansible-galaxy collection build --force --output-path $(BUILD)/dist . >/dev/null
	@$(BIN)/ansible-galaxy collection install --offline --force $(BUILD)/dist/*.tar.gz -p $(COLLECTIONS) >/dev/null
	@echo "Built and installed the collection in $(COLLECTIONS)."

yaml-lint: venv
	$(BIN)/yamllint --strict .

ansible-lint: collection
	$(BIN)/ansible-lint --offline

ansible-syntax: collection
	@set -euo pipefail; for name in $(PLAYBOOKS); do \
		$(BIN)/ansible-playbook -i examples/inventory.yml --syntax-check grumpylab.cert_get_put.$$name >/dev/null; \
		echo "syntax ok: $$name"; \
	done

test-unit: collection gitleaks
	$(BIN)/python -m unittest discover -s tests/unit

test-integration: collection
	$(BIN)/python -m unittest discover -s tests/integration -p '$(INTEGRATION)' --failfast

list-integration:
	@cd tests/integration && ls -1 $(INTEGRATION)

secret-scan: gitleaks
	$(GITLEAKS) git --config .gitleaks.toml --redact=100 --no-banner .
	$(GITLEAKS) git --staged --config .gitleaks.toml --redact=100 --no-banner .

check-static: yaml-lint ansible-lint ansible-syntax test-unit secret-scan

check: check-static test-integration
	@echo "All validation gates passed."

clean:
	rm -rf $(VENV) $(BUILD)
