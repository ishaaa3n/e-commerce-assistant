"""Conversation state contains facts only. Decisions use the retrieved handbook."""
import re
from functools import cache

from ingest import embed, search
from processing import preference

# Days since delivery, then item name -> personalized flag. Fixed fictional account.
ORDERS = {
    "ORD-1001": (1, {"Mug": True}),
    "ORD-1002": (1, {"Headphones": False}),
    "ORD-1003": (14, {"Shoes": False}),
    "ORD-1004": (7, {"Charger": False}),
    "ORD-1005": (3, {"Headphones": False, "Phone case": False, "Charger": False}),
}
PRODUCTS = {name.lower(): name for _, products in ORDERS.values() for name in products}
QUESTION = "More information"


@cache
def examples():
    return embed([
        "I am unhappy with the product and want my money back",
        "I need to send my order back or get a replacement",
        "My purchase came broken or something is missing",
        "I cannot sign in to my account or reset my password",
        "I need help with billing or my payment method",
        "Can I cancel my subscription or change the delivery address?",
    ])


def outside_scope(text):
    # Semantic routing for free-form opening complaints. Never grant eligibility from similarity.
    scores = examples() @ embed([text])[0]
    return max(scores[3:]) > max(0.4, max(scores[:3]))


def delivery_age(text):
    """Extract elapsed delivery time, never the purchase or dispatch date."""
    numbers = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen".split()
    match = re.search(
        r"\b(?:delivered|arrived|received|got)\s+(?:(?:my|the|our)\s+)?"
        r"(?:(?:order|parcel|package|item|product|it|mug|shoes|charger|headphones)\s+)?"
        r"(?:(today|yesterday)|(\d{1,4}|[a-z]+)\s+days?\s+ago|(?:a|one)\s+week\s+ago)\b",
        text.lower())
    if not match:
        return None
    if match[1]:
        return 0 if match[1] == "today" else 1
    amount = match[2] or "7"
    if amount.isdigit():
        return int(amount)
    return numbers.index(amount) if amount in numbers else None


def ago(days):
    return "today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago"


def deadline_decision(age, docs):
    limit = next((p for p in docs if p["action"] == "return"), None)
    if limit and age > limit["days"]:
        return dict(status="Not eligible", ask=None, reason="expired",
                    refs=[limit] + [p for p in docs if p["action"] == "verify"],
                    message=f"Delivery was {age} days ago. The {limit['days']}-day window has closed. "
                            "Returns, refunds and replacements are unavailable, including for damaged items.")


def expired_case(state, message, docs=None):
    ids = set(re.findall(r"\bord[- ]?(\d+)\b", message, re.I))
    if len(ids) > 1:
        return None
    order = "ORD-" + ids.pop() if ids else state.get("order")
    if order not in ORDERS:
        return None
    age, products = ORDERS[order]
    decision = deadline_decision(age, docs if docs is not None else search("return deadline"))
    if not decision:
        return None
    if state.get("order") and state["order"] != order:
        state.clear()
    reported = delivery_age(message)
    if reported is not None:
        state["reported_age"] = reported
    state.pop("offer", None)
    state.update(order=order, ask=None)
    items = state.setdefault("items", {})
    if len(products) == 1:
        name = next(iter(products))
        items.setdefault(name, items.pop("Item", {})).update(age=age, personal=products[name])
        state["focus"] = name
        decision["item"] = name
    return {"ask": None, "results": [decision]}


def evaluate(f, docs, reported_age=None):
    def result(status, message, refs, ask=None):
        return dict(status=status, message=message, refs=refs, ask=ask)

    def review():
        evidence = [p for p in docs if "unsupported" in p["scope"]]
        return result("Human review", "A specialist should review this case before any action.", evidence)

    expired = deadline_decision(f.get("age", 0), docs)
    if expired:
        return expired
    verify = [p for p in docs if p["action"] == "verify"]
    if not verify or f.get("review"):
        return review()
    if "age" not in f:
        return result(QUESTION, "What’s your order ID? You can find it in your confirmation email.", verify, "order")
    if f.get("claim") is not None and f["claim"] != f["personal"]:
        kind = "personalized" if f["personal"] else "standard"
        return result(QUESTION, f"The order lists this item as {kind}. Is the order detail correct?", verify, "identity")
    if f.get("missing"):
        tags = {"missing"}
    elif f.get("damaged") is None:
        return result(QUESTION, "Did it arrive damaged?", verify, "damaged")
    else:
        tags = {"personalized" if f["personal"] else "standard",
                "damaged" if f["damaged"] else "undamaged"}

    # Rank by vector distance, then check every applicable exception, even a low-ranked one.
    matches = [p for p in docs if set(p["scope"]) <= tags]
    superseded = {p["overrides"] for p in matches}
    active = [p for p in matches if p["code"] not in superseded]
    if len({p["action"] for p in active}) != 1:
        r = review()
        r["refs"] += matches
        return r
    policy = active[0]
    refs = [policy] + [p for p in matches if p != policy] + verify
    action = policy["action"]
    if action == "return":
        days = policy["days"]
        if reported_age is not None and (reported_age > days) != (f["age"] > days):
            return result("Human review",
                          f"You reported delivery {ago(reported_age)}, but the order shows {ago(f['age'])}. "
                          f"A specialist should confirm the date because it changes eligibility under the {days}-day rule.",
                          refs + review()["refs"]) | {"reason": "delivery_conflict"}
        if f.get("used") is None:
            return result(QUESTION, "Have you used it?", refs, "used")
        if f["used"]:
            return result("Not eligible", "Only unused items qualify for a standard return.", refs)
        return result("Return eligible", f"Your unused item is within the {days}-day window. You can start a return for refund review.", refs)
    labels = {"choice": "Refund or replacement", "replace": "Replacement only",
              "review": "Human review", "decline": "Not eligible"}
    if action not in labels:
        return review()
    intro = "I’m sorry it arrived damaged. " if f.get("damaged") else ""
    return result(labels[action], intro + policy["text"], refs)


def facts(text, pending=None):
    """Extract explicit facts only. A bare 'damaged' doesn't establish when it happened."""
    out = {}
    if re.search(r"\b(not sure|unsure|don't know|cannot tell|can't tell)\b", text):
        return {"review": True}
    text = re.sub(r"(didn't|did not|never) (arrive|come) (damaged|broken)", "undamaged", text)
    if re.search(r"\b(not damaged|no damage|undamaged|intact|perfect condition|nothing wrong|not broken|isn't damaged|wasn't damaged|not at all damaged|arrived fine|was fine|(?:ord[- ]?\d+|it|item|product|mug|charger|case) is fine)\b", text):
        out["damaged"] = False
    elif re.search(r"\b(i broke|i damaged|broke yesterday|(?:broke|damaged|cracked).*after (?:i |using|use|\w+ days?))\b", text):
        out["review"] = True
    elif re.search(r"\b(damag\w*|broken|smashed|shattered|cracked|dented|torn|scratched|defective|in pieces)\b", text):
        if pending == "damaged" or re.search(r"\b(arriv\w+|came|received|got|delivered|delivery|unboxed|on arrival|out of the box)\b", text):
            out["damaged"] = True
    if re.search(r"\b(unused|unopened|sealed|never (?:been )?used|not (?:been )?used|haven't used|hasn't been used|didn't use|have not used|brand new)\b", text):
        out["used"] = False
    elif re.search(r"\b(used|wore|worn|tried it|using it)\b", text):
        out["used"] = True
    if re.search(r"\b(standard|regular|not (?:a )?(?:custom\w*|personali[sz]ed)|non[- ]personali[sz]ed)\b", text):
        out["claim"] = False
    elif re.search(r"\b(personali[sz]ed|custom|customi[sz]ed|engraved|monogrammed)\b", text):
        out["claim"] = True
    if re.search(r"\b(missing|never (?:arrived|came|received|turned up)|didn't (?:arrive|come|receive)|wasn't in the (?:package|box))\b", text) and "not missing" not in text:
        out["missing"] = True
    if re.search(r"\b(compensation|charged twice|billed twice|specialist|human|manager|fraud|late delivery|delivery delay\w*|(?:lost|don't have|can't find) (?:my |the )?order id)\b", text):
        out["review"] = True
    if pending in ("damaged", "used", "identity") and pending not in out:
        answer = re.fullmatch(r"(yes|yep|yeah|correct|no|nope|nah)(?:[,.! ]*(?:it (?:is|was|did)|i (?:have|haven't|did|didn't)))?[.! ]*", text)
        if answer:
            out[pending] = answer[1] in ("yes", "yep", "yeah", "correct")
    return out


def split_items(text):
    names = list(re.finditer(r"\b(headphones|mug|shoes|phone case|charger)\b", text))
    start = 0
    for i, match in enumerate(names):
        end = len(text)
        if i+1 < len(names):
            gap = text[match.end():names[i+1].start()]
            delimiters = list(re.finditer(r"[,;.!]|\band\b|\bbut\b", gap))
            end = match.end() + (delimiters[-1].end() if delimiters else len(gap))
        yield PRODUCTS[match[0]], text[start:end].strip()
        start = end


def policy_lookup(docs, question):
    # A broad returns section can be the closest semantic match even when an
    # amendment is the exact match for the conditions in the question.
    text = question.lower().replace("’", "'")
    details = facts(text, "damaged")
    tags = set()
    if "damaged" in details:
        tags.add("damaged" if details["damaged"] else "undamaged")
    if "claim" in details:
        tags.add("personalized" if details["claim"] else "standard")
    top = docs[:2]
    if len(tags) == 2:
        matches = [p for p in docs if set(p["scope"]) == tags]
        if matches:
            top = matches + [p for p in top if p not in matches]
    refs = top + [p for p in docs if p not in top and p["overrides"] in {r["code"] for r in top}]
    return {"ask": None, "results": [dict(status="Policy lookup", message=refs[0]["text"], refs=refs)]}


def normalize_order_id(message, expecting_id=False):
    """Only treat bare digits as an ID in answer to an order prompt."""
    if expecting_id:
        match = re.fullmatch(r"#?([0-9]{4})[.!]?", message.strip())
        if match:
            return "ORD-" + match[1]
    return re.sub(r"\border(?:\s*(?:id|number|no\.?))?(?:\s+is)?[\s:#-]+([0-9]{4})\b",
                  r"ORD-\1", message, flags=re.I)


def case_request(state, message):
    """Keep disputes about a known purchase tied to the verified case."""
    has_order = state.get("order") or re.search(r"\bord[- ]?\d+\b", message, re.I)
    return bool(has_order and re.search(
        r"\b(refunds?|replacements?|money back|return it|my return|return my|exchange it)\b",
        message, re.I))


def respond(state, message, updates=None, *, docs=None):
    message = normalize_order_id(message, state.get("ask") == "order")
    text = message.lower().strip().replace("’", "'")
    ids = re.findall(r"\bord[- ]?(\d+)\b", text)
    if docs is None:
        docs = search(text + " " + state.get("concern", ""))
    expired = expired_case(state, message, docs)
    if expired:
        return expired
    verify = [p for p in docs if p["action"] == "verify"]

    def question(message, field):
        state["ask"] = field
        return {"ask": field, "results": [dict(status=QUESTION, message=message, refs=verify)]}

    if len(set(ids)) > 1:
        return question("Please send one order per conversation. Which order should we start with?", "order")
    if ids:
        order = "ORD-" + ids[0]
        if order != state.get("order") and state.get("order"):
            state.clear()
        if order in ORDERS:
            state["order"] = order
    items = state.setdefault("items", {})
    if not items and not ids and re.fullmatch(r"(hi|hello|hey|help)[!. ]*", text):
        return question("Hi! What went wrong with your order?", "concern")
    dispute = case_request(state, text)
    if not ids and not dispute and re.search(r"\b(policy|policies|rules|return window)\b", text) and "ignore" not in text:
        return policy_lookup(docs, text)
    if updates is None and not items and not ids and outside_scope(text):
        return dict(ask=None, results=[evaluate({"review": True}, docs)])
    if not state.get("concern"):
        state["concern"] = text
    reported = delivery_age(text)
    if reported is not None:
        state["reported_age"] = reported
    elif "reported_age" not in state:
        # Recover explicit delivery details from conversations started before this field existed.
        reported = delivery_age(state["concern"])
        if reported is not None:
            state["reported_age"] = reported
    pending = state.get("ask")
    focus = state.get("focus", "Item")
    # A quotation about refund entitlement is not evidence of product condition.
    quoted_rule = dispute and re.search(
        r"\b(?:policy|rules?|agent|representative|support|manager)\b.*\b(?:says?|said|states?|told|promised|allows?)\b", text)
    parts = list(split_items(text)) or [(focus, text)]
    if updates and len(parts) == 1 and not list(split_items(text)):
        parts = [(u.get("item") or focus, text if len(updates) == 1 else u["evidence"]) for u in updates]
    if quoted_rule and items and state.get("order"):
        parts = []
    for name, clause in parts:
        if name != "Item" and "Item" in items and len(parts) == 1:
            items[name] = items.pop("Item")
        f = items.setdefault(name, {})
        update = {}
        for u in updates or []:
            if u.get("item") == name or len(parts) == len(updates) == 1:
                update.update({k: v for k, v in u.items() if k not in ("item", "evidence")})
        # Explicit negations and short answers take precedence over model inference.
        explicit = facts(clause, pending if name == focus else None)
        update.update(explicit)
        requested = preference(clause)
        if requested:
            update["requested"] = requested
        if "identity" in update:
            if update.pop("identity"):
                f.pop("claim", None)
            else:
                update["review"] = True
        if pending in ("order", "damaged", "used", "identity") and re.search(r"\b(can't find|don't have|cannot find|no idea)\b", text):
            update["review"] = True
        # Keep a verified case intact when a customer simply asks for a different remedy.
        if dispute and f.get("damaged") is not None and "damaged" not in explicit:
            update.pop("damaged", None)
        f.update(update)

    if ids and not state.get("order"):
        return question("I couldn’t verify that order. Check the number and send it again.", "order")
    if state.get("order"):
        age, products = ORDERS[state["order"]]
        if "Item" in items and len(products) == 1:
            items[next(iter(products))] = items.pop("Item")
        if len(items) == 1:
            state["focus"] = next(iter(items))
        if any(name not in products for name in items):
            if len(products) > 1 and "Item" in items:
                return question("Which item is this about? " + ", ".join(products) + "?", "product")
            state.pop("order")
            return question("That product doesn’t match this order. Please check the order ID.", "order")
        for name, f in items.items():
            f.update(age=age, personal=products[name])

    results = []
    state["ask"] = None
    for name, f in items.items():
        r = evaluate(f, docs, state.get("reported_age"))
        if r["ask"]:
            if state["ask"]:
                continue
            state.update(ask=r["ask"], focus=name)
        results.append(dict(item=name, **r))
    reply = {"ask": state["ask"], "results": results}
    if "reported_age" in state:
        reported = state["reported_age"]
        if not state.get("order"):
            reply["delivery"] = f"You mentioned delivery {ago(reported)}."
        else:
            age = ORDERS[state["order"]][0]
            note = (f"The order confirms delivery {ago(age)}." if age == reported else
                    f"You mentioned delivery {ago(reported)}, but the order shows {ago(age)}.")
            standard = next((d for d in docs if d["action"] == "return"), None)
            if standard and age == reported == standard["days"]:
                if any(f.get("damaged") for f in items.values()):
                    note += " Today is the last eligible day, including for damage on arrival."
                else:
                    note += " Today is the last day for returns, refunds and replacements."
                if standard not in results[0]["refs"]:
                    results[0]["refs"].append(standard)
            reply["delivery"] = note
    return reply
