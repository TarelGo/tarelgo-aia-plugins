#!/usr/bin/env bash
# TarelGo AIA plugins — standalone security-wave test runner.
# Every suite loads the plugins directly (no kernel needed) and must
# print ALL GREEN. Non-zero exit on the first failing suite.
set -uo pipefail
cd "$(dirname "$0")/.."   # repo root

SUITES=(
  tests/test_email_link_code.py
  tests/test_webhook_hub_hmac.py
  tests/test_audit_rotation.py
  tests/test_fail_closed_scan.py
  tests/test_null1_directory.py
  tests/test_null1_reputation.py
  tests/test_null1_security_wave.py
  tests/test_tarelgo_logs_v13.py
  tests/test_null1_core.py
)

FAILED=0
for suite in "${SUITES[@]}"; do
  echo "── running ${suite}"
  if ! python3 "${suite}"; then
    FAILED=1
    echo "── ${suite} FAILED"
  fi
  echo
done

if [ "${FAILED}" -ne 0 ]; then
  echo "RESULT: FAILED (see above)"
  exit 1
fi
echo "RESULT: ALL SUITES GREEN"
