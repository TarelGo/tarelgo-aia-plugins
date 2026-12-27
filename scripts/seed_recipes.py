#!/usr/bin/env python3
"""TarelGo AIA — seed the two REFERENCE trails as one-click templates.

The two reference scenarios of TarelGo AIA (see RECIPES.md):

  1. Monitor & React            — a watched page changes, NEURO drafts the
                                  digest, the text guard screens it, the
                                  admin gets one Telegram message.
  2. Content pipeline with HITL — RSS item in, a draft is written, screened
                                  by the text guard, a HUMAN approves on the
                                  phone, only then the post goes out.

The trails live here as DATA and are inserted into the kernel `templates`
table (the Trails page in the panel). The seeder is IDEMPOTENT: a template
with the same name is never created twice, nothing is ever overwritten or
deleted — running it twice is a no-op. Every action referenced exists in
the kernel or in a bundled plugin manifest; tests/test_recipes.py enforces
that fail-closed, so a recipe can never reference a hallucinated action.

Usage (from the repository root or anywhere):

    python scripts/seed_recipes.py            # seed into the configured AIA_DATA_DIR
    python scripts/seed_recipes.py --list     # just show what would be seeded

Stdlib only, no network. Audited in the event bell.
"""
import json
import sys

# --------------------------------------------------------------------- trees

MONITOR_REACT = {
    "op": "THEN",
    "items": [
        {"act": "generate_text", "params": {
            "prompt": "A watched page changed. Here is the NEW page text:\n\n"
                      "{page_text}\n\n"
                      "Write a 2-3 sentence digest of WHAT changed. Plain text, "
                      "no HTML, no markdown headers."}},
        {"act": "text_guard", "params": {"mode": "block"}},
        {"act": "notify_send", "params": {
            "channel": "telegram",
            "title": "Page changed: {page_url}",
            "text": "{text}"}},
    ],
}

CONTENT_HITL = {
    "op": "THEN",
    "items": [
        {"act": "rss_poll", "params": {"feed": "my-feed", "fresh_only": True}},
        {"act": "generate_text", "params": {
            "prompt": "Write a short Telegram post (max 3 sentences) about this "
                      "news item.\n\nTitle: {item_title}\nSummary: {item_summary}\n"
                      "Link: {item_link}"}},
        {"act": "text_guard", "params": {"mode": "block"}},
        {"act": "wait_approval", "params": {
            "prompt": "Publish to the channel?\n\n{text}",
            "via": "telegram",
            "timeout_hours": 24}},
        {"act": "tg_post", "params": {
            "channel": "@yourchannel",
            "text": "{text}\n\n{item_link}"}},
    ],
}

RECIPES = [
    {
        "name": "REFERENCE 1 — Monitor & React (page-change digest)",
        "description": "The monitoring & reaction scenario. Fired by the "
                       "page-watch plugin when a watched page changes "
                       "({{page_url}} / {{page_text}} injected). NEURO drafts "
                       "the digest, text_guard screens it (block mode — a "
                       "dirty draft fails the run loudly, nothing is sent), "
                       "notify-hub delivers one Telegram message. Setup: "
                       "enable page-watch, text-guard, notify-hub; point "
                       "page-watch at the trigger task built from this trail.",
        "tree": MONITOR_REACT,
    },
    {
        "name": "REFERENCE 2 — Content pipeline with HITL (RSS -> Telegram)",
        "description": "The content publishing scenario. rss_poll brings a "
                       "fresh item, NEURO drafts the post, text_guard screens "
                       "it, wait_approval pauses the run until a human verdict "
                       "on the phone (silence never approves), only then "
                       "tg_post publishes. Setup: enable rss-reader, "
                       "telegram-publisher, text-guard; set the bot token and "
                       "channel on the plugin page.",
        "tree": CONTENT_HITL,
    },
]

# ---------------------------------------------------------------------- seed


def main(argv: list[str]) -> int:
    repo = __file__.rsplit("/scripts/", 1)[0]
    sys.path.insert(0, repo)
    from aia import config, db  # noqa: E402 — after sys.path fix

    if "--list" in argv:
        for r in RECIPES:
            print(f"- {r['name']}\n    {r['description'][:100]}...")
        return 0

    db.init()  # ready DB even on a brand-new deployment
    created, kept = [], []
    for r in RECIPES:
        row = db.one("SELECT id FROM templates WHERE name=?", [r["name"]])
        if row:
            kept.append(r["name"])
            continue
        db.ex("INSERT INTO templates(name,description,tree) VALUES(?,?,?)",
              [r["name"], r["description"], json.dumps(r["tree"])])
        created.append(r["name"])
    db.event("info", "system",
             f"Reference trails seeded: +{len(created)} created, "
             f"{len(kept)} already present (idempotent).")
    print(f"TarelGo AIA {config.VERSION} — reference trails seeded:")
    for n in created:
        print(f"  + created: {n}")
    for n in kept:
        print(f"  = present: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
