# Cat Video Relay — the cargo Trail

**Source channel scan -> NEURO caption -> guard -> HITL in Telegram -> relay into my channel.**

The scenario from the channel-relay plugin: scan a Telegram or MAX
channel (public preview or a bot-admin channel), pick the best post, write
a caption, and deliver it to YOUR channel on the other network — videos
and photos included (server-side `copyMessage` on Telegram; the capped
download + MAX two-step upload for the cross-network route).

## Install (one command)

```bash
python3 scripts/template-install.py cat-video-relay \
    --url http://127.0.0.1:8000/<your-hidden-admin-path> \
    --passphrase '<panel-passphrase>'
```

The script imports the agent (`Cat Relay Editor`, breed NEURO) with the
task below. Then register the cargo route (one action call):

```
relay_source op=add name=catvideos kind=telegram_public \
    channel=@daily_cat_clips target_kind=max target_chat=-100555 \
    caption_tpl="From {channel}: {text}\n{url}" mode=auto interval_min=30
```

Set the `tg_bot_token` / `max_bot_token` secrets on the Plugins page, then
either keep the curated pipeline (this task: the LLM writes the caption, a
human approves) or flip the background conveyor for fully automatic
template captions:

- config `relay_poll_enabled=1` — the conveyor delivers every new post on
  the source's `interval_min`;
- `relay_run` — one manual conveyor sweep;
- `relay_status` — counters + the flight log.

## Files

| File | What it is |
|---|---|
| `template.yaml` | the agent + the kernel task (the tree below) |
| `trail.json` | the same chain as a `tarelgo-trail/1.0` export |

## Safety rails already inside the chain

- `text_guard` (block) screens the caption; `wait_approval` gates the
  curated post (silence never approves);
- dedup by (channel, post id) — a post never relays twice;
- per-source and fleet-wide daily caps bound the firehose;
- media downloads are size-capped and host-allowlisted to Telegram CDN
  suffixes only;
- the scanned posts enter the prompt as untrusted external data.
