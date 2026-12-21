# TarelGo AIA plugins — free pack developer tasks.
# The plugin itself installs through the AIA admin panel (Plugins page);
# this Makefile is for working ON the pack: install locally, test, check.

PYTHON ?= python3
PLUGINS_DIR ?= $(HOME)/tarelgo-aia/plugins

.PHONY: install test scan help

help:
        @echo "make install   — copy every plugin folder into AIA_PLUGINS_DIR (default $(PLUGINS_DIR))"
        @echo "make test      — run the full suite battery (24 suites, no kernel required; the eval-runner suite auto-skips without a kernel)"
        @echo "make scan      — fail-closed source scan only (verify_hmac / TLS / allowlist contract)"

install:
        @test -d "$(PLUGINS_DIR)" || { echo "AIA plugins dir not found: $(PLUGINS_DIR) (set PLUGINS_DIR=...)"; exit 1; }
        for d in plugins/*/; do \
                name=$$(basename "$$d"); \
                rm -rf "$(PLUGINS_DIR)/$$name"; \
                cp -r "$$d" "$(PLUGINS_DIR)/$$name"; \
                echo "installed $$name"; \
        done
        @echo "Done. Restart the AIA service (or reload plugins) and check the Plugins page."

test:
        bash tests/run_all.sh

scan:
        $(PYTHON) tests/test_fail_closed_scan.py
