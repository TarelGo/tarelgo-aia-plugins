#!/usr/bin/env bash
# TarelGo AIA plugins — standalone test runner (security + composition waves).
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
  plugins/atlas/tests/test_atlas.py
  tests/test_p2_slack.py
  tests/test_p2_broadcast.py
  tests/test_p2_feedback.py
  tests/test_p2_oauth.py
  tests/test_p2_cross_plugins.py
  tests/test_mobile_bridge.py
  tests/test_eval_runner.py
  tests/test_null1_directory.py
  tests/test_null1_reputation.py
  tests/test_null1_security_wave.py
  tests/test_null1_nexus.py
  tests/test_tunnel_keeper.py
  tests/test_tarelgo_logs_v13.py
  tests/test_null1_core.py
  tests/test_nest_logging.py
  tests/test_issuer_service.py
  tests/test_nest_service.py
  tests/test_nest_port_mode.py
  tests/test_sso_gate.py
  tests/test_manifest_spec.py
  tests/test_behavioral_anomaly_detector.py
  tests/test_brand_mention_listener.py
  tests/test_diagnostics_station.py
  tests/test_discord_comments.py
  tests/test_discourse_bridge.py
  tests/test_discourse_lead_tracker.py
  tests/test_example_hello.py
  tests/test_files_io.py
  tests/test_ghost_publisher.py
  tests/test_hashtag_tracker.py
  tests/test_linkedin_publisher.py
  tests/test_mcp_bridge.py
  tests/test_medium_publisher.py
  tests/test_memory_guard.py
  tests/test_multimodal_preprocessor.py
  tests/test_page_watch.py
  tests/test_plugin_supply_chain_guard.py
  tests/test_reddit_commenter.py
  tests/test_reddit_publisher.py
  tests/test_resource_limiter.py
  tests/test_rss_reader.py
  tests/test_searxng_search.py
  tests/test_security_regression_runner.py
  tests/test_service_onboarder.py
  tests/test_session_isolation_guard.py
  tests/test_tarelgo_github.py
  tests/test_telegram_comments.py
  tests/test_tool_call_policy_enforcer.py
  tests/test_utm_link_builder.py
  tests/test_vk_publisher.py
  tests/test_wordpress_publisher.py
  tests/test_x_commenter.py
  tests/test_integration_suite.py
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

# temple's own offline suite (pytest) — needs the KERNEL package `aia` on
# the path (it imports aia.plugins.spec); run inside the core workspace.
echo "── running pytest suites for the fifteen *-connect plugins + the audit battery (offline)"
if ! python3 -m pytest -q \
    plugins/crm-connect/tests \
    plugins/calendar-connect/tests \
    plugins/chat-connect/tests \
    plugins/storage-connect/tests \
    plugins/meetings-connect/tests \
    plugins/collab-connect/tests; then
  FAILED=1
  echo "── pytest *-connect suites FAILED"
fi
echo

echo "── running tests/test_temple_remote_issuer.py (if temple >= 3.2 ships issuer_mode=remote)"
if grep -qE '^version: "3\.[2-9]' plugins/temple/plugin.yaml 2>/dev/null; then
  if ! python3 tests/test_temple_remote_issuer.py; then
    FAILED=1
    echo "── temple-remote FAILED"
  fi
else
  echo "── temple-remote SKIPPED (the shipped temple is < 3.2 — the remote-issuer"
  echo "   mode arrives with the temple 3.2 wave; the suite targets it)"
fi
echo

echo "── running pytest plugins/temple/tests (if the kernel is importable)"
if python3 -c "import aia.plugins.spec" 2>/dev/null; then
  if ! python3 -m pytest -q plugins/temple/tests; then
    FAILED=1
    echo "── pytest temple FAILED"
  fi
else
  echo "── pytest temple SKIPPED (kernel 'aia' not on PYTHONPATH — "
  echo "   run with PYTHONPATH=<tarelgo-aia checkout> for the full 71-check suite)"
fi
echo

if [ "${FAILED}" -ne 0 ]; then
  echo "RESULT: FAILED (see above)"
  exit 1
fi
echo "RESULT: ALL SUITES GREEN"
