"""TarelGo AIA — email-link: the email HITL transport + inbox watcher.

The transport trio for the free pack is complete: Telegram (telegram-link),
Discord (discord-approval) and now plain old email — the channel every
business already has and every phone already checks. Two jobs, nothing more:

  1. HITL transport. Pending human verdicts are announced by email (one
     compact mail per batch) and resolved by REPLY: the allowed sender
     answers "approve 12" / "reject 12" (ok / no work too, subject line
     counts) and the plugin applies the verdict through
     ctx.approval_resolve(), attributed `email:<sender>`. Silence never
     approves — unanswered approvals still expire as REJECT, exactly like
     every other transport.
  2. Inbox watcher. The poller reads unseen mail from the configured IMAP
     folder, journals every message into the fs jail (`inbox.jsonl`) and —
     when a rule in `watch_json` matches — fires a REAL reaction task
     through ctx.tasks_submit() with {{mail_from}} / {{mail_subject}} /
     {{mail_snippet}} / {{mail_date}} injected into the tree. An invoice
     arrives -> the pride reacts. No trigger configured -> the mail is
     only journaled and logged.

What this plugin is NOT: it does not send arbitrary mail from trees (that
is Pro smtp-mailer's `email_send`, with HTML, cc/bcc and attachments) and
it does not put inbox facts into run contexts (Pro `email_inbox_check`).
The hub's smtp channel stays the queued notification path. Free here means
transport + watching; writing and acting on mail is the Pro pack's job.

Transport: raw stdlib sockets (smtplib / imaplib) — no dependencies, no
ports opened, no webhook endpoints. Each poll cycle opens a fresh IMAP
connection and logs out (weak-VPS friendly: no stale sockets, no keepalive
threads). Passwords live in the Fernet-encrypted secrets namespace and are
scrubbed from every error string. Only senders in `allowed_senders` can
issue verdicts; every refused sender is logged with its address.
"""
import email as email_mod
import email.header
import html
import imaplib
import json
import os
import re
import smtplib
import threading
import time
from email.mime.text import MIMEText
from pathlib import Path

from aia import crypto as _kcrypto

CTX = None

VERDICT_RE = re.compile(
    r"\b(approve|reject|ok|yes|no)\s*#?\s*(\d{1,9})\b", re.IGNORECASE)
SNIPPET_CAP = 800          # journal excerpt per message
SNIPPET_INJECT_CAP = 4000  # {{mail_snippet}} cap inside trigger trees
JOURNAL_LINE_CAP = 2500
MAX_RULES = 20
MAX_BODY_BYTES = 512_000   # do not even parse monsters beyond half a MB
TEXT_CAP = 8000            # extracted plain-text cap per message


# ------------------------------------------------------------- module state
_stop = threading.Event()
_thread = None


# ------------------------------------------------------------- tiny helpers
def _cfg(key: str) -> str:
    return (CTX.config(key) or "").strip() if CTX else ""


def _secret(key: str) -> str:
    try:
        return (CTX.secret(key) or "").strip() if CTX else ""
    except Exception:  # noqa: BLE001 — unset/broken secret == feature off
        return ""


def _scrub(text: str) -> str:
    out = str(text)
    for k in ("smtp_password", "imap_password"):
        v = _secret(k)
        if v:
            out = out.replace(v, "***")
    return out[:400]


def _allowed_senders() -> set[str]:
    out = set()
    for part in (_cfg("allowed_senders").replace(" ", "")
                 .replace(";", ",").split(",")):
        if "@" in part:
            out.add(part.lower())
    return out


def _rules() -> list[dict]:
    raw = _secret("watch_json")
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    rules = data.get("rules") if isinstance(data, dict) else data
    if not isinstance(rules, list):
        return []
    out = []
    for r in rules[:MAX_RULES]:
        if isinstance(r, dict):
            out.append(r)
    return out


# ------------------------------------------------------------------ journal
def _journal(entry: dict) -> None:
    """Append one processed-mail record to the journal, encrypted at rest.

    Journal rows carry personal data (sender address, subject, body
    snippet), so every line is Fernet-encrypted with the kernel master key
    (data/master.key, 0600) and the file itself is created with 0600
    permissions. Legacy plaintext rows written before v0.9.6 stay readable
    in `email_tail`."""
    path = Path(CTX.data_path("inbox.jsonl"))
    line = dict(entry)
    line["snippet"] = str(line.get("snippet") or "")[:SNIPPET_CAP]
    payload = json.dumps(line, ensure_ascii=False)[:JOURNAL_LINE_CAP]
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(_kcrypto.encrypt(payload) + "\n")


# ------------------------------------------------------------------- mime
def _decode_header(value: str) -> str:
    try:
        parts = email.header.decode_header(str(value or ""))
        out = ""
        for text, enc in parts:
            out += text.decode(enc or "utf-8", errors="replace") \
                if isinstance(text, bytes) else str(text)
        return out
    except Exception:  # noqa: BLE001 — a broken header must not kill a poll
        return str(value or "")


def _extract_text(msg) -> str:
    """Plain text of one parsed email (first text/plain part wins; html
    parts are stripped naively — enough for verdict parsing)."""
    body, html_part = "", ""
    for part in (msg.walk() if msg.is_multipart() else [msg]):
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        text = payload.decode(part.get_content_charset() or "utf-8",
                              errors="replace")
        if ctype == "text/plain" and not body:
            body = text
        elif ctype == "text/html" and not html_part:
            html_part = text
        if len(body) > TEXT_CAP or len(html_part) > TEXT_CAP:
            break
    text = body or html_part
    if "<" in text:
        text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        text = html.unescape(text)
    return re.sub(r"[ \t\r\f\v]+", " ", text).replace("\r", "").strip()[:TEXT_CAP]


def _parse_message(raw: bytes) -> dict:
    msg = email_mod.message_from_bytes(raw[:MAX_BODY_BYTES])
    sender = (email_mod.utils.parseaddr(str(msg.get("From") or ""))[1]
              or "").lower()
    return {
        "from": sender[:120],
        "subject": _decode_header(msg.get("Subject"))[:200],
        "date": str(msg.get("Date") or "")[:60],
        "text": _extract_text(msg),
    }


# ------------------------------------------------------------------- smtp
def _smtp_send(subject: str, body: str) -> tuple[bool, str]:
    host = _cfg("smtp_host")
    to = _cfg("announce_to")
    if not host or not to:
        return False, "smtp_host / announce_to are not configured"
    frm = _cfg("from_email") or _cfg("smtp_user") or to
    msg = MIMEText(body[:8000], "plain", "utf-8")
    msg["Subject"] = subject[:200]
    msg["From"] = frm
    msg["To"] = to
    password = _secret("smtp_password")
    mode = (_cfg("smtp_mode") or "starttls").lower()
    try:
        port = int(_cfg("smtp_port") or 587)
    except ValueError:
        port = 587
    try:
        if mode == "ssl":
            con = smtplib.SMTP_SSL(host, port, timeout=12)
        else:
            con = smtplib.SMTP(host, port, timeout=12)
        try:
            if mode == "starttls":
                con.starttls()
            if mode == "plain":
                CTX.log("warn", "smtp_mode=plain sends credentials and mail "
                                "unencrypted — use only for localhost relays")
            if password:
                con.login(_cfg("smtp_user") or frm, password)
            con.sendmail(frm, [to], msg.as_string())
        finally:
            try:
                con.quit()
            except Exception:  # noqa: BLE001
                pass
        return True, ""
    except Exception as exc:  # noqa: BLE001 — network errors are results
        return False, _scrub(f"{type(exc).__name__}: {exc}")


# ------------------------------------------------------------------- imap
def _imap_connect():
    host = _cfg("imap_host")
    if not host:
        return None, ""
    try:
        port = int(_cfg("imap_port") or 993)
    except ValueError:
        port = 993
    user = _cfg("imap_user") or _cfg("smtp_user") or _cfg("announce_to")
    password = _secret("imap_password") or _secret("smtp_password")
    mode = (_cfg("imap_mode") or "ssl").lower()
    try:
        if mode == "ssl":
            con = imaplib.IMAP4_SSL(host, port, timeout=12)
        else:
            con = imaplib.IMAP4(host, port, timeout=12)
            if mode == "starttls":
                con.starttls()
    except Exception as exc:  # noqa: BLE001
        return None, _scrub(f"IMAP connect failed: {type(exc).__name__}: {exc}")
    try:
        con.login(user, password)
    except Exception as exc:  # noqa: BLE001
        try:
            con.logout()
        except Exception:  # noqa: BLE001
            pass
        return None, _scrub(f"IMAP login failed: {type(exc).__name__}: {exc}")
    return con, ""


def _fetch_unseen(con) -> tuple[list[dict], str]:
    folder = _cfg("imap_folder") or "INBOX"
    try:
        con.select(folder)
    except Exception as exc:  # noqa: BLE001
        return [], _scrub(f"IMAP select failed: {type(exc).__name__}: {exc}")
    try:
        status, data = con.search(None, "UNSEEN")
        if status != "OK":
            return [], "IMAP search failed"
        ids = (data[0] or b"").split()
    except Exception as exc:  # noqa: BLE001
        return [], _scrub(f"IMAP search failed: {type(exc).__name__}: {exc}")
    out = []
    for mid in ids[-30:]:  # newest 30 per cycle, older mail waits a cycle
        try:
            status, parts = con.fetch(mid, "(RFC822)")
            if status != "OK" or not parts or not parts[0]:
                continue
            raw = parts[0][1] if isinstance(parts[0], tuple) else None
            if not raw:
                continue
            parsed = _parse_message(raw)
            con.store(mid, "+FLAGS", "\\Seen")  # read once, never re-looped
            out.append(parsed)
        except Exception as exc:  # noqa: BLE001 — one bad mail must not kill a poll
            out.append({"from": "", "subject": "", "date": "",
                        "text": f"(unparsable mail: "
                                f"{type(exc).__name__}: {_scrub(str(exc))})"})
    return out, ""


# ---------------------------------------------------------------- verdicts
def _find_verdict(text: str) -> tuple[int, bool] | None:
    m = VERDICT_RE.search(str(text or ""))
    if not m:
        return None
    word, num = m.group(1).lower(), int(m.group(2))
    approved = word in ("approve", "ok", "yes")
    return num, approved


def _apply_verdicts() -> int:
    """Poll IMAP once; apply verdicts from allowed senders; run watch rules.
    Returns the number of processed messages (0 when IMAP is not set)."""
    if not _cfg("imap_host"):
        return 0
    con, err = _imap_connect()
    if con is None:
        if err:
            CTX.log("warn", err)
        return 0
    try:
        messages, err = _fetch_unseen(con)
    finally:
        try:
            con.logout()
        except Exception:  # noqa: BLE001
            pass
    if err:
        CTX.log("warn", err)
        return 0

    allowed = _allowed_senders()
    rules = _rules()
    for m in messages:
        verdict_from = m["from"] if m["from"] in allowed else ""
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "from": m["from"],
            "subject": m["subject"],
            "date": m["date"],
            "allowed": bool(verdict_from),
            "verdict": None,
            "trigger": None,
        }
        if not m["from"]:
            entry["snippet"] = m["text"][:200]
            _journal(entry)
            CTX.log("warn", f"mail with no From header skipped: "
                            f"{m['text'][:120]}")
            continue
        if verdict_from:
            verdict = _find_verdict(m["subject"]) or _find_verdict(m["text"])
            if verdict:
                aid, approved = verdict
                label = "APPROVE" if approved else "REJECT"
                entry["verdict"] = f"{label} #{aid}"
                try:
                    ok, detail = CTX.approval_resolve(
                        aid, approved, by=f"email:{m['from'][:60]}")
                    CTX.log("info" if ok else "warn",
                            f"verdict #{aid} {label} by email:{m['from']}: "
                            f"{detail}")
                    _smtp_send(f"#{aid} {label} -> {detail[:120]}",
                               f"Verdict #{aid} {label} applied from your "
                               f"reply.\n\n{detail}")
                except Exception as exc:  # noqa: BLE001
                    CTX.log("error", f"verdict #{aid} failed: "
                                     f"{type(exc).__name__}: {exc}")
        if rules and not entry.get("verdict"):
            haystack_from = m["from"].lower()
            haystack_subj = m["subject"].lower()
            for rule in rules:
                ok_from = (not rule.get("from_contains")
                           or str(rule["from_contains"]).lower()
                           in haystack_from)
                ok_subj = (not rule.get("subject_contains")
                           or str(rule["subject_contains"]).lower()
                           in haystack_subj)
                if not (ok_from and ok_subj):
                    continue
                name = str(rule.get("name") or "rule")[:60]
                entry["trigger"] = name
                trig = rule.get("trigger") or {}
                if trig.get("tree") is not None:
                    tree = json.loads(json.dumps(trig["tree"]))
                    repl = {
                        "{{mail_from}}": m["from"],
                        "{{mail_subject}}": m["subject"][:300],
                        "{{mail_snippet}}": m["text"][:SNIPPET_INJECT_CAP],
                        "{{mail_date}}": m["date"],
                    }

                    def walk(node):
                        if isinstance(node, dict):
                            return {k: walk(v) for k, v in node.items()}
                        if isinstance(node, list):
                            return [walk(x) for x in node]
                        if isinstance(node, str):
                            for k, v in repl.items():
                                if k in node:
                                    node = node.replace(k, v)
                        return node

                    tree = walk(tree)
                    ok, detail = CTX.tasks_submit(
                        trig.get("agent_id"),
                        str(trig.get("task_name") or f"Mail rule '{name}'"),
                        tree)
                    if ok:
                        CTX.log("info", f"mail rule '{name}' ({m['from']}): "
                                        f"{detail}")
                    else:
                        entry["trigger"] = f"{name} refused: {detail[:120]}"
                        CTX.log("warn", f"mail rule '{name}' refused: "
                                        f"{_scrub(detail)}")
                else:
                    CTX.log("info", f"mail matched rule '{name}' "
                                    f"({m['from']}): {m['subject'][:80]}")
                break  # first matching rule wins
        entry["snippet"] = m["text"][:SNIPPET_CAP]
        _journal(entry)
    return len(messages)


# --------------------------------------------------------------- announcer
def _announce() -> None:
    if (_cfg("announce_enabled") or "1").strip() not in ("1", "true", "yes"):
        return
    rows = CTX.approvals_pending()
    if not rows:
        return
    lines = [f"Pending approvals: {len(rows)}", ""]
    for ap in rows[:8]:
        prompt = (ap.get("prompt") or "").replace("\n", " ")[:800]
        lines.append(f"#{ap['id']} | {ap.get('agent_name') or '?'} | "
                     f"run #{ap.get('run_id')}")
        lines.append(f"  {prompt}")
        lines.append(f"  expires: {ap.get('expires_at') or '-'}")
        lines.append(f"  reply with: approve {ap['id']}  or  reject {ap['id']}")
        lines.append("")
    ok, err = _smtp_send(
        f"AIA pending approvals ({len(rows)})",
        "\n".join(lines) +
        "\nSent by TarelGo AIA (email-link plugin). Silence never approves: "
        "unanswered approvals expire as REJECT.")
    if ok:
        CTX.log("info", f"approval digest mailed to {_cfg('announce_to')} "
                        f"({len(rows)} pending)")
    else:
        CTX.log("warn", f"approval digest failed: {err}")


# ------------------------------------------------------------------ poller
def _interval() -> int:
    try:
        return max(60, min(3600, int(_cfg("poll_interval_s") or 120)))
    except (TypeError, ValueError):
        return 120


def _loop() -> None:
    err_streak = 0
    while not _stop.is_set():
        try:
            did_mail = _apply_verdicts()
            if did_mail:
                _announce()
            err_streak = 0
            _stop.wait(_interval())
        except Exception as exc:  # noqa: BLE001 — the poller never dies
            err_streak += 1
            CTX.log("error", f"poller cycle failed (streak {err_streak}): "
                             f"{type(exc).__name__}: {exc}")
            _stop.wait(min(10 + err_streak * 5, 120))


# ------------------------------------------------------------------- hooks
def on_load(ctx) -> None:
    global CTX, _stop, _thread
    CTX = ctx
    _stop = threading.Event()
    _thread = threading.Thread(target=_loop, name="aia-plugin-email-link",
                               daemon=True)
    _thread.start()
    ctx.log("info", "email-link loaded — HITL transport + inbox watcher, "
                    "raw stdlib sockets, no ports opened")


def on_unload(ctx) -> None:
    global _thread
    _stop.set()
    t, _thread = _thread, None
    if t and t.is_alive():
        t.join(timeout=3)
    ctx.log("info", "email-link unloaded — poller stopped")


# ------------------------------------------------------------------ actions
def action_email_approvals(params: dict, run_ctx: dict) -> tuple[bool, str]:
    """Tree action `email_approvals`: pending verdicts as text -> {email.*}."""
    if CTX is None:
        return False, "plugin context is not initialized"
    rows = CTX.approvals_pending()
    if not rows:
        text = "No pending approvals — the pride is resting quietly."
    else:
        lines = [f"Pending approvals: {len(rows)}"]
        for ap in rows[:10]:
            prompt = (ap.get("prompt") or "").replace("\n", " ")[:160]
            lines.append(f"  #{ap['id']} | {ap.get('agent_name') or '?'} | "
                         f"{prompt} (expires {ap.get('expires_at') or '-'})")
        text = "\n".join(lines)
    try:
        run_ctx.setdefault("vars", {})["email"] = {"approvals": rows,
                                                   "text": text}
    except Exception:  # noqa: BLE001
        pass
    return True, text


def action_email_tail(params: dict, run_ctx: dict) -> tuple[bool, str]:
    """Tree action `email_tail`: recent inbox journal rows -> {email.events}."""
    if CTX is None:
        return False, "plugin context is not initialized"
    try:
        n = max(1, min(100, int(params.get("n") or 10)))
    except (TypeError, ValueError):
        n = 10
    rows = []
    try:
        with open(Path(CTX.data_path("inbox.jsonl")), "r",
                  encoding="utf-8") as fh:
            for ln in fh:
                line = ln.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))  # legacy plaintext row
                    continue
                except ValueError:
                    pass
                plain = _kcrypto.decrypt(line)     # v0.9.6 encrypted row
                if not plain:
                    continue
                try:
                    rows.append(json.loads(plain))
                except ValueError:
                    continue
    except FileNotFoundError:
        rows = []
    rows = rows[-n:]
    lines = [f"{r.get('ts')} [{r.get('from') or '?'}] "
             f"{str(r.get('subject') or '')[:60]}"
             + (f" -> {r.get('verdict')}" if r.get("verdict") else "")
             + (f" (trigger: {r.get('trigger')})" if r.get("trigger") else "")
             for r in rows]
    text = "\n".join(lines) or "no watched mail yet"
    try:
        run_ctx.setdefault("vars", {})["email"] = dict(
            run_ctx.setdefault("vars", {}).get("email") or {},
            events=rows, text=text)
    except Exception:  # noqa: BLE001
        pass
    return True, text
