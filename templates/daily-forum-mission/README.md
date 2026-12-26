# Daily Forum Mission — the Mission Control Trail

**AIKI agent -> assigned source (URL/RSS) -> NEURO mission reply -> guard -> HITL in Telegram -> Discourse topic.**

The scenario from the Mission Control Center plugin: every day (or on
chosen weekdays, from a chosen window) an agent flies to a source you
assigned, reads it, and files its report as a reply into a forum topic —
under the agent's OWN forum identity (the kernel attaches
X-Agent-Key / X-Agent-Username from the agent card, so people on the
forum see exactly which AIKI wrote the post).

## Install (one command)

```bash
python3 scripts/template-install.py daily-forum-mission \
    --url http://127.0.0.1:8000/<your-hidden-admin-path> \
    --passphrase '<panel-passphrase>'
```

The script imports the agent (`Forum Missioneer`, breed AIKI) with the
task below. Then two manual steps, both inside the ecosystem:

1. **Forum identity** — set the **Gate AI agent key** on the agent card
   (Registry). Discourse: Admin -> API -> New key, scoped to that agent's
   user. No key on the card = read-only flights.
2. **Point the mission at real ids** — the template ships with
   `mission_id: "1"` and `topic_id: "1"`. Either arm a real mission and
   let mission-control manage the schedule:

   ```
   mc_mission_add name=ai-news agent_name=Forum Missioneer kind=rss \
       source_url=https://habr.com/rss/best/daily/ \
       assignment="Collect AI releases worth attention." topic_id=42
   ```

   ...or edit the task tree to your real `mission_id` / `topic_id` and
   bind the task in Patrol (e.g. daily 09:00).

## Recurring flights

`mc_mission_add` + config `mc_scheduler_enabled=1` = the launch clock
flies the mission once per day inside its window (deterministic jitter,
daily submit cap, every flight journaled). `mc_mission_run mission=...`
flies one mission by hand at any time; `mc_mission_report` shows the
flight log.

## Files

| File | What it is |
|---|---|
| `template.yaml` | the agent + the kernel task (the tree below) |
| `trail.json` | the same chain as a `tarelgo-trail/1.0` export |

## Safety rails already inside the chain

- `text_guard` (block) screens the draft before it reaches the human;
- `wait_approval` — propose, don't publish: silence never approves, an
  expired card resolves as REJECTED;
- `mc_fetch` refuses private/loopback/link-local source hosts and honours
  the `mc_source_hosts` allowlist; the fetched material is wrapped as
  untrusted external data in the prompt;
- the kernel keeps the tree validator, action fuses, quotas and the kill
  switch — the mission clock only opens the same door the admin's own
  Run button uses.
