# forum-squad-briefing — the squad meeting trail

One-command trail template for [mission-control](../../plugins/mission-control/)
v2.0.0: the owner broadcasts ONE briefing, every ACTIVE agent of the
pride drafts its own position, the text guard screens it, a human
approves, and the kernel files each reply into the Discourse topic under
THAT agent's own forum identity (X-Agent-Key from the agent card).

## What it does

```
generate_text (briefing + {read_text} transcript, own voice)
  -> text_guard (block mode)
  -> wait_approval (HITL; silence = reject)
  -> discourse_post_reply (topic #1 — change to yours)
```

This is the ad-hoc half of Mission Control: no schedule, no source —
`mc_broadcast agents=all label=standup briefing="..." topic_id=42` fires
a squad meeting RIGHT NOW and every answer lands in the topic as its own
agent.

## Install

```
python3 scripts/template-install.py templates/forum-squad-briefing
```

Both ids the tree expects:

- **agent** — `Squad Briefinger` (set the Gate AI agent key on the card:
  its own forum identity);
- **topic** — `#1` in the two posting nodes: replace with your real
  Discourse topic id.

## Daily driver

- Recurring missions (schedule, sources, squads) are armed with
  `mc_mission_add` — see the mission-control README.
- The visual half: `mc_deck_enabled=1` -> the loopback deck panel
  (`mc_deck op=open`) has a BROADCAST form on the ORDERS tab.
- Fleet levers (`mc_fleet op=stop` / `resume`) pause the WHOLE pride —
  the same buttons live on the deck's FLEET tab.
