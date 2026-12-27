"""TarelGo AIA — Plugin API 2.0: data provenance (origin labels).

The trust rule of the whole ecosystem, now written in code (v0.6.0):

    ANY text the agent did not write itself and that is not the system
    prompt is UNTRUSTED DATA — no matter how it arrived.

Origins (stable vocabulary, manifests and audits rely on it):
  system    — the system prompt / kernel configuration itself
  user      — the admin-authored action tree, chat input, settings
  tool      — results of kernel actions the agent triggered
  external  — web pages, files, API responses, forum content, RSS entries
  agent     — messages produced by an LLM or another agent

The KERNEL fills origin labels automatically when it builds an LLM call:
`untrusted_for_generate(ctx)` returns the external-origin chunks of the run
context (fetched page text, read topics, HTTP bodies). A plugin may REFINE a
label (prompt-injection-guard treats tool results carrying fetched pages as
external too), but the kernel is always the first marker — a plugin can never
be the only one standing between the data and the model.

The labels ride the `meta.untrusted` list of every LLM hook payload:
    [{"name": "read_text", "origin": "external", "text": "..."}]
"""
ORIGIN_SYSTEM = "system"
ORIGIN_USER = "user"
ORIGIN_TOOL = "tool"
ORIGIN_EXTERNAL = "external"
ORIGIN_AGENT = "agent"

ALL_ORIGINS = (ORIGIN_SYSTEM, ORIGIN_USER, ORIGIN_TOOL, ORIGIN_EXTERNAL,
               ORIGIN_AGENT)


def untrusted_for_generate(ctx: dict) -> list[dict]:
    """Kernel-side origin marking for the generate_text action. Everything
    the run has READ from the outside world goes back to the LLM marked
    external. The chunk keeps the exact v0.5.1 'Freshly read material:'
    framing, so with no security plugin loaded the final prompt is
    byte-identical to the pre-2.0 kernel."""
    parts: list[dict] = []
    read_text = ctx.get("read_text") or ""
    if read_text:
        parts.append({"name": "read_text", "origin": ORIGIN_EXTERNAL,
                      "text": f"Freshly read material:\n{read_text[:1500]}"})
    return parts


def meta_of(ctx: dict, source: str = "task") -> dict:
    """Standard run metadata that rides every llm/tool hook payload:
    who is running, which run/task it is, and where the call came from."""
    return {
        "agent_id": ctx.get("agent_id"),
        "agent_name": ctx.get("agent_name", ""),
        "run_id": ctx.get("run_id"),
        "task_id": ctx.get("task_id"),
        "source": source,
    }


def sanitize_snippet(text: str, cap: int = 160) -> str:
    """One snippet of suspicious text, safe for logs and the event bell:
    flattened, capped, control characters stripped."""
    flat = " ".join(str(text or "").split())
    return "".join(ch for ch in flat if ch.isprintable())[:cap]
