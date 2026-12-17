# Spec: wechat-adapter (P0)

> The original customer spec (unchanged). Implementation — `plugins/wechat-adapter/`.

Goal: let AIKI agents send messages and request confirmation in WeChat via the Official Account / Service Account API.

Stack and dependencies: Python, httpx; an XML parser for incoming webhooks.

Authorization: two-step — AppID + AppSecret → access_token (TTL 7200 s), then the access_token is passed as a query parameter in every call.

Webhook: a GET request with echostr — return it as-is to confirm; incoming events arrive in XML.

Sending messages:

- Passive reply (within 5 seconds of an inbound message) — text, menu.
- Customer service message — proactive messages within the 48-hour window.
- Template messages — for notifications; the template must be pre-configured in the console first.

Interactivity: menu buttons and msgmenu in customer service messages; a menu click arrives as an event with EventKey.

HITL integration: the hitl.request action → the adapter sends the menu/template → waits for the click event → returns the verdict to the kernel.

Limits (important):

- access_token — 2000 calls/day (for verified accounts; 200 for test ones).
- Customer service messages — 500 000/day (a test account — 50 000).
- On exceeding — errcode 45009; backoff and quota monitoring are needed.

Testing: a test Official Account with limited quotas (up to 100 followers). Production requires a verified account (a Chinese legal entity).

Deliverables: plugin.yaml, main.py (webhook + sending), tests for XML events and the menu, a Trail example hitl.wechat.

## Implementation deviations from the spec (deliberate)

- GET verification of `echostr` requires returning it as-is — the kernel's ingest door answers JSON only, so a FastAPI bridge is brought up (`python main.py serve`) that echo-verifies and forwards the XML to the ingest door with a query signature.
- The passive reply "within 5 seconds" is impossible in the plugin's out-of-band architecture (the kernel calls actions asynchronously) — all sending goes through the customer service API / templates; the passive path is left to the bridge (v1 returns `success`).
- The msgmenu item id is an integer, so the `id → (approval, verdict)` registry is persisted in `menu_map.json` (72 h); clicks by EventKey are resolved through it; it duplicates the text commands `approve N` / `reject N`.
