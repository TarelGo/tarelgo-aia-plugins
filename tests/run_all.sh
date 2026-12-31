#!/usr/bin/env bash
# TarelGo AIA plugins — standalone test runner.
# Every suite loads the plugins directly (no kernel needed) and must
# print ALL GREEN. Non-zero exit on the first failing suite.
#
# test_eval_runner.py is the ONE kernel-integration suite: it auto-finds a
# sibling tarelgo-aia checkout (or $AIA_KERNEL_ROOT) and runs the real
# kernel path; without a kernel nearby it SKIPS cleanly so the battery
# stays green standalone.
set -uo pipefail
cd "$(dirname "$0")/.."   # repo root

SUITES=(
  tests/test_email_link_code.py
  tests/test_webhook_hub_hmac.py
  tests/test_audit_rotation.py
  tests/test_fail_closed_scan.py
  tests/test_p2_slack.py
  tests/test_p2_broadcast.py
  tests/test_p2_feedback.py
  tests/test_p2_oauth.py
  tests/test_p2_cross_plugins.py
  tests/test_fb_dolphin_connectors.py
  tests/test_connector_wave2.py
  tests/test_connector_wave3.py
  tests/test_connector_wave4.py
  tests/test_eval_runner.py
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
