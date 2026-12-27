# Quick Start — from zero to your first useful agent in 15 minutes

## ⚡ Install in one line

The whole Pride lives on ONE small box next to your other apps. Copy ONE line into a fresh VPS (Ubuntu 22.04+ / Debian 12+ recommended, ~2 GB RAM, no Docker, no new open ports):

```bash
curl -fsSL https://raw.githubusercontent.com/TarelGo/tarelgo-aia/main/install.sh | bash
```

Press **Enter** at every question to accept the default. When it finishes, the installer prints:

- the panel URL (something like `http://127.0.0.1:8000/panel-xxxxxxxx`),
- the SSH-tunnel line,
- the update command.

Read before pipe (recommended):

```bash
curl -fsSL https://raw.githubusercontent.com/TarelGo/tarelgo-aia/main/install.sh -o install.sh && less install.sh && bash install.sh
```

With parameters (note `-s --`):

```bash
curl -fsSL https://raw.githubusercontent.com/TarelGo/tarelgo-aia/main/install.sh | bash -s -- \
  --path /opt/tarelgo-aia --port 8000 --timezone Europe/Berlin --no-demo
```

Full flags, env twins, exit codes, uninstall, production checklist, and troubleshooting: see the **Install on a VPS — one line** section in the main [README.md](README.md).

> **What it does, briefly:** pre-flight checks → refuses dangerous targets → clones the repo → builds `.venv` → writes `.env` (0600) → installs the hardened systemd unit (`MemoryMax=300M`) → waits up to 90 s for `/health` → prints the panel URL + SSH-tunnel line + update command.

---

This guide assumes you have:
- a small VPS (Ubuntu 22.04+ or Debian 12+ recommended, ~2 GB RAM is plenty),
- SSH access to it,
- a Telegram account.

You will end up with an AIKI agent that checks a public API every hour and pings you in Telegram when a price crosses a threshold. No Docker, no nginx, no external SaaS.

---

## Step 0 — Connect to your panel (≈ 1 minute)

The panel listens on `127.0.0.1:8000` by default — nothing is exposed. From **your laptop** (not the server) open an SSH tunnel:

```bash
ssh -L 8080:127.0.0.1:8000 you@your-server.example
```

Keep that terminal open. Open the panel URL printed by the installer in your browser, replacing `8000` with `8080`:

```
http://localhost:8080/panel-xxxxxxxx
```

Lost the path? On the server:

```bash
grep AIA_ADMIN_PATH /opt/tarelgo-aia/.env
```

---

## Step 1 — First-run wizard (≈ 1 minute)

The first time you open the panel, the wizard asks for:

1. a **passphrase** (16+ characters),
2. **TOTP 2FA** — scan the QR with any authenticator app (Google Authenticator, 1Password, Aegis, etc.).

That's it. Demo data is already in place — you'll see 2 AIKI, 1 NEURO, and 2 tasks. You can delete them later; for now, leave them alone.

---

## Step 2 — Add a Telegram bot (≈ 2 minutes)

1. In Telegram, open **@BotFather**, send `/newbot`, pick a name and username. Copy the token.
2. In the AIA panel, go to **Plugins → telegram-link** and paste the token.
3. Press **Enable**, then send `/start` to your bot in Telegram.
4. The plugin captures your `chat_id` automatically and shows it on the plugin page.

Now the panel can talk to you on Telegram, and you can approve/reject actions from your phone.

---

## Step 3 — Create a Connect (≈ 2 minutes)

Instead of a toy API, let's connect a real content source: **Dev.to's public API** (free, no key required). Your scout will pull the top articles of the day and use them as raw material for a post.

1. Go to **Connects → New**.
2. Fill in:
   - **Name:** `devto-signals`
   - **Protocol:** `https`
   - **Host:** `dev.to`
   - **Port:** `443`
   - **Path:** `/api/articles`
   - **Network type:** `public`
   - **API key:** leave empty
3. Save and press **Test connection**. You should see `200 OK` with a JSON array.

> Want another source later? Add RSS (`rss-reader`), a website (`visit_read`), or your own blog API — the Trail stays almost identical.

---

## Step 4 — Create a Scout agent (≈ 2 minutes)

1. Go to **Pride → New AIKI**.
2. Fill in:
   - **Name:** `content-scout`
   - **Squad:** `blogger`
   - **Daily limit:** `2`
   - **Persona:** `"Tech blogger. Short, punchy, first-person field style. No fluff, no invented facts."`
3. Save.

This agent is your field reporter. It does not publish on its own — it prepares drafts for you.

---

## Step 5 — Create the Trail: `trend-to-post` (≈ 3 minutes)

Go to **Tasks → New Task**, name it `trend-to-post`, and paste this tree:

```json
{
  "op": "THEN",
  "items": [
    {"act": "http_call", "params": {
      "connect": "devto-signals",
      "method": "GET",
      "path": "/api/articles",
      "query": "top=1&per_page=3"
    }},

    {"act": "generate_text", "params": {
      "prompt": "You are a sharp tech blogger. Pick the most interesting article from this JSON and write a 4-line post in my voice: hook, 2 facts, takeaway.\n\nArticle title: {response.0.title}\nDescription: {response.0.description}\nLink: {response.0.url}\n\nDo not invent facts. Keep it under 600 characters."
    }},

    {"act": "store", "params": {"var": "post_draft", "path": "text"}},
    {"act": "text_guard", "params": {"mode": "block"}},

    {"act": "utm_build", "params": {
      "url": "{response.0.url}",
      "source": "telegram",
      "medium": "channel",
      "campaign": "daily-scout"
    }},

    {"act": "wait_approval", "params": {
      "prompt": "Daily draft is ready. Approve posting?\n\n{post_draft}",
      "via": "telegram"
    }},

    {"act": "tg_post", "params": {
      "channel": "@your_blog_channel",
      "text": "{post_draft}\n\n{utm.link}"
    }},

    {"act": "log_event", "params": {
      "level": "info",
      "msg": "Scout post published: {utm.link}"
    }}
  ]
}
```

**What each line solves for a blogger:**
- `http_call` — pulls 3 fresh articles from Dev.to, no manual scrolling.
- `generate_text` — NEURO writes a tight post in your persona instead of a generic summary.
- `store` — keeps the draft for later steps.
- `text_guard` — blocks spam/banned words before anything leaves your server.
- `utm_build` — adds tracking tags deterministically.
- `wait_approval` — pauses the run and sends the draft to Telegram; silence = REJECT.
- `tg_post` — publishes only after you tap Approve.
- `log_event` — records the published link in the flight recorder.

> **No channel yet?** Replace `tg_post` with `telegram_send` (and enable `telegram-link` / `telegram-approval`) to receive the approved post in your DM instead.  
> **Publishing to a site?** Swap `tg_post` for `wordpress_post` or `ghost_post` with `"require_approval": "true"`.

---

## Step 6 — Bind and arm the Patrol (≈ 1 minute)

1. Open the AIKI card (`content-scout`).
2. Under **Bindings**, add:
   - **Connect:** `devto-signals`
   - **Task:** `trend-to-post`
   - **Window:** `09:00–11:00`
   - **Runs per day:** `1`
3. Save. The Patrol page now shows the binding scheduled — one morning run, human-like timing.

---

## Step 7 — Test it

On the Task page, press **Run now**. Watch the Journal:

- every action is logged with trace and duration,
- `text_guard` verdict is visible,
- the run pauses on `wait_approval` and sends the draft to Telegram.

In Telegram, reply `approve <id>` — the post goes out with its UTM link.  
Reply `reject <id>` or ignore it — nothing is published.

If anything fails, the Journal shows the **first failing action** with the exact reason. Use `log_health` / `log_search` for a quick self-check.

---

## What you just built

- A **Connect** to a real content source (`dev.to`).
- A **Scout AIKI** (`content-scout`) with daily quota and persona.
- A **Trail** (`trend-to-post`) that researches, writes, guards, tracks, and waits for approval.
- A **Binding** that runs it once every morning.
- A **HITL loop** in Telegram where the human remains the Leader.

The formula scales to any blogger workflow:

**Source (Connect) + Scout (AIKI) + Voice (NEURO) + Guard + HITL = content on autopilot with zero loss of control.**

---

## Next steps

- [RECIPES.md](RECIPES.md) — more Connects recipes (Notion, Google Sheets, page-watch, Telegram).
- [PLAYBOOKS.md](PLAYBOOKS.md) — **The Blogger Field Expedition**: multiple agents across locations, squad pause, editorial synthesis, and channel publishing.
- Main [README.md](README.md) — production checklist, security posture, troubleshooting.

---

## Clean up the demo data (optional)

If you want to start fresh:

1. **Pride** → delete the 2 demo AIKI and 1 NEURO.
2. **Connects** → delete the loopback demo connect.
3. **Tasks** → delete the 2 demo tasks.
4. **Patrol** → confirm the bindings are gone.

Nothing breaks — the panel stays up, and you can create your own from scratch.
