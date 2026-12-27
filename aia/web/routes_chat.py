"""TarelGo AIA — NEURO chat: talk to any provider through the OR-chain,
keep threads per NEURO, save new NEURO agents into the registry.

v0.6.0: NEURO traffic rides the same security hook chain as the task runs
(meta.source='chat'), and agent.message.received / agent.message.sent events
land on the bus for the audit wave (S2)."""
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from .. import config, db
from ..engine import providers
from .app import PANEL, audit, form_of, render

router = APIRouter()


def _chat_meta(neuro_id, neuro_name="") -> dict:
    return {"source": "chat", "agent_id": neuro_id, "agent_name": neuro_name}


def _emit(name: str, data: dict) -> None:
    try:
        from ..plugins import events
        events.emit(name, data)
    except Exception:  # noqa: BLE001 — chat must work even with plugins off
        pass


def _neuros():
    return db.q("SELECT * FROM agents WHERE breed='neuro' AND status!='archived' ORDER BY name COLLATE NOCASE")


@router.get("/chat")
def chat_page(request: Request):
    neuros = _neuros()
    current_id = request.query_params.get("id", "")
    current = None
    if current_id.isdigit():
        current = db.one("SELECT * FROM agents WHERE id=? AND breed='neuro'", [int(current_id)])
    thread = []
    if current:
        thread = list(reversed(db.q(
            "SELECT * FROM neuro_threads WHERE agent_id=? ORDER BY id DESC LIMIT 40", [current["id"]])))
    return render(request, "chat.html", {
        "neuros": neuros, "current": current, "thread": thread,
        "providers_avail": providers.available_providers(),
    })


@router.post("/chat/send")
async def chat_send(request: Request):
    form = await form_of(request)
    neuro_id = form.get("neuro_id", "")
    message = (form.get("message") or "").strip()
    if not message:
        return RedirectResponse(PANEL + "/chat?err=Empty+message", status_code=302)
    if neuro_id.isdigit():
        neuro = db.one("SELECT * FROM agents WHERE id=? AND breed='neuro'", [int(neuro_id)])
        if not neuro:
            return RedirectResponse(PANEL + "/chat", status_code=302)
        history = db.q("SELECT role,content FROM neuro_threads WHERE agent_id=? ORDER BY id ASC LIMIT 20",
                       [neuro["id"]])
        prompt = message
        if history:
            tail = "\n".join(f"{h['role'].upper()}: {h['content']}" for h in history[-6:])
            prompt = f"Conversation so far:\n{tail}\n\nUSER: {message}"
        text, trace, tokens = providers.ask(
            prompt, system=neuro["persona"] or "You are a helpful NEURO agent.",
            meta=_chat_meta(neuro["id"], neuro["name"]))
        _emit("agent.message.received", {"agent_id": neuro["id"],
                                         "agent_name": neuro["name"],
                                         "role": "user", "len": len(message)})
        db.ex("INSERT INTO neuro_threads(agent_id,role,content) VALUES(?,?,?)", [neuro["id"], "user", message])
        db.ex("INSERT INTO neuro_threads(agent_id,role,content) VALUES(?,?,?)",
              [neuro["id"], "assistant", text or "(all providers failed: " + str(trace)[:200] + ")"])
        _emit("agent.message.sent", {"agent_id": neuro["id"],
                                     "agent_name": neuro["name"],
                                     "role": "assistant", "len": len(text or ""),
                                     "ok": bool(text)})
        db.ex("UPDATE agents SET last_seen=datetime('now','localtime') WHERE id=?", [neuro["id"]])
        audit(request, "neuro.chat", f"#{neuro['id']} {neuro['name']}")
        return RedirectResponse(PANEL + f"/chat?id={neuro['id']}", status_code=302)
    # No NEURO selected: a quick anonymous chat — save-as-NEURO flow handled in UI
    text, trace, tokens = providers.ask(
        message, system=form.get("persona", "") or "You are a helpful NEURO agent of the TarelGo ecosystem.",
        meta=_chat_meta(None))
    db.ex("INSERT INTO neuro_threads(agent_id,role,content) VALUES(?,?,?)", [None, "user", message])
    db.ex("INSERT INTO neuro_threads(agent_id,role,content) VALUES(?,?,?)",
          [None, "assistant", text or "(all providers failed: " + str(trace)[:200] + ")"])
    audit(request, "neuro.chat", "anonymous")
    return RedirectResponse(PANEL + "/chat", status_code=302)


@router.post("/chat/save_as_neuro")
async def save_as_neuro(request: Request):
    form = await form_of(request)
    name = (form.get("name") or "").strip()
    if not name:
        return RedirectResponse(PANEL + "/chat?err=Name+required+to+save+a+NEURO", status_code=302)
    family = form.get("family", "Other")
    if family not in config.NEURO_FAMILIES:
        family = "Other"
    new_id = db.ex(
        "INSERT INTO agents(name,breed,status,persona,provider,model,family,category,tags) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        [name, "neuro", "active", form.get("persona", ""),
         form.get("provider", ""), form.get("model", ""), family,
         form.get("category", ""), form.get("tags", "")])
    audit(request, "neuro.save", f"#{new_id} {name}")
    db.event("info", "registry", f"New NEURO saved from chat: {name} [{family}]")
    return RedirectResponse(PANEL + f"/agents/{new_id}?msg=NEURO+saved+into+the+registry", status_code=302)


@router.post("/chat/{neuro_id}/clear")
async def chat_clear(request: Request, neuro_id: int):
    db.ex("DELETE FROM neuro_threads WHERE agent_id=?", [neuro_id])
    audit(request, "neuro.clear", f"#{neuro_id}")
    return RedirectResponse(PANEL + f"/chat?id={neuro_id}&msg=Thread+cleared", status_code=302)
