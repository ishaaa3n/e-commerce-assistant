"""Local demo requests, scoped to one conversation and one order item."""
import re
from uuid import uuid4


OPTIONS = {
    "Return eligible": ["refund"],
    "Refund or replacement": ["refund", "replacement"],
    "Replacement only": ["replacement"],
}


def preference(text):
    """A request is different from a policy question or an eligibility quote."""
    if re.search(r"\b(don't|do not|never|cancel|no)\s+(?:want\s+)?(?:a\s+)?(?:refund|replacement|return)\b", text):
        return "declined"
    if re.search(r"\b(policy|rules|eligible|eligibility|agent said|what if|can i|could i)\b", text):
        return None
    if re.search(r"\b(refund|replacement) or (?:a )?(replacement|refund)\b", text):
        return None
    intent = r"\b(?:want|need|prefer|like|start|request|process|give me|send me|please|choose|take|get me|issue)\s+(?:a |the |my )?"
    if re.search(intent + r"replacement\b|\breplace (?:it|my|the)\b|^replacement(?: please)?[.!]?$", text):
        return "replacement"
    if re.search(intent + r"(?:full )?(?:refund|money back|return)\b|\brefund me\b|\breturn (?:my|the|it|this)\b|^refund(?: please)?[.!]?$", text):
        return "refund"
    return None


def process(db, chat, state, reply, message):
    order = state.get("order")
    if not order or not any(r["status"] in OPTIONS for r in reply["results"]):
        return
    results = reply["results"]
    offer = state.pop("offer", None)
    answer = message.strip(".! ").lower()
    lines = []
    for result in results:
        item, status = result.get("item"), result["status"]
        options = OPTIONS.get(status)
        if not options or item not in state["items"]:
            lines.append(result["message"])
            continue

        facts = state["items"][item]
        if offer and offer["item"] == item:
            if answer in ("yes", "yes please", "go ahead"):
                facts["requested"] = offer["action"]
            elif answer in ("no", "no thanks"):
                facts["requested"] = "declined"
        choice = facts.get("requested")
        db.execute("""CREATE TABLE IF NOT EXISTS demo_requests(
            chat TEXT, order_id TEXT, item TEXT, action TEXT, reference TEXT,
            PRIMARY KEY(chat, order_id, item))""")
        key = (chat, order, item)
        created = False
        if choice in options:
            reference = ("RF-" if choice == "refund" else "RP-") + uuid4().hex[:8].upper()
            created = db.execute("INSERT OR IGNORE INTO demo_requests VALUES(?,?,?,?,?)",
                                 (*key, choice, reference)).rowcount == 1
        row = db.execute("SELECT action,reference FROM demo_requests WHERE chat=? AND order_id=? AND item=?",
                         key).fetchone()
        if row:
            action, reference = row
            result["request"] = dict(action=action, reference=reference, status="processing", demo=True)
            progress = "processing started" if created else "is already processing"
            line = f"{action.title()} {progress} for your {item.lower()} ({order})."
            if status == "Return eligible" and action == "refund":
                line += " Your refund is pending return review."
            if choice in options and choice != action:
                line += " No second request was created."
            lines.append(line)
        elif choice == "declined":
            lines.append("No request was started." if answer.startswith("no") else result["message"])
        else:
            if len(results) == 1:
                reply["actions"] = options
                if len(options) == 1:
                    state["offer"] = {"item": item, "action": options[0]}
            if status == "Replacement only":
                lines.append((reply["answer"] if len(results) == 1 else result["message"]) +
                             " Would you like to start a replacement?")
            elif len(options) == 2:
                lines.append(f"Your {item.lower()} qualifies for a full refund or a replacement. Which would you prefer?")
            else:
                lines.append(f"Your {item.lower()} qualifies for a return. Would you like to start a refund review?")

    if any(r.get("request") for r in results) or reply.get("actions") or offer or len(results) > 1:
        reply["answer"] = " ".join(lines)
        if reply.get("delivery") and reply["delivery"] not in reply["answer"]:
            reply["answer"] = reply["delivery"] + " " + reply["answer"]
        state["history"][-1]["content"] = reply["answer"]
