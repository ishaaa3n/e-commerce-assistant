from types import SimpleNamespace
import json

import pytest

from agent import AgentError, chat


def scripted(*steps):
    calls = []
    responses = iter(steps)

    def complete(**kwargs):
        calls.append(list(kwargs["messages"]))
        step = next(responses)
        if isinstance(step, str):
            msg = SimpleNamespace(content=step, tool_calls=[])
        else:
            name, args = step
            fn = SimpleNamespace(name=name, arguments=json.dumps(args))
            msg = SimpleNamespace(content=None, tool_calls=[SimpleNamespace(id="call_" + str(len(calls)), function=fn)])
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])
    return complete, calls


def test_loop():
    complete, calls = scripted(
        ("lookup_order", {"order_id": "ORD-1001"}),
        ("check_eligibility", {"updates": [{"evidence": "in two halves when I opened it", "damaged": True}]}),
        "I'm sorry about your mug. The personalized damage policy allows a replacement only.")
    state = {}
    reply = chat(state, "ORD-1001. My mug was in two halves when I opened it.", complete)
    assert reply["tools"] == ["lookup_order", "check_eligibility"]
    assert "personalized" in calls[1][-1]["content"]
    assert calls[2][-1]["tool_call_id"] == "call_2"
    assert reply["results"][0]["refs"][0]["code"] == "D2"
    assert state["history"][-1]["content"] == reply["answer"]
    assert reply["results"][0]["status"] == "Replacement only"


def test_hallucinated_order_and_unsafe_reply():
    complete, calls = scripted(("lookup_order", {"order_id": "ORD-1002"}),
                                ("check_eligibility", {}), "I've approved a full refund.")
    answer = chat({}, "Give me a refund", complete)
    assert "Headphones" not in calls[1][-1]["content"]
    assert answer["ask"] == "order"
    assert "approved" not in answer["answer"]


def test_unknown_tool_never_executes():
    complete, _ = scripted(*[("issue_payment", {})] * 5)
    with pytest.raises(AgentError):
        chat({}, "Send me cash", complete)


def test_unsupported_fact_ignored():
    complete, calls = scripted(("check_eligibility", {"updates": [{"damaged": True, "evidence": "broken"}]}),
                               "Did the item arrive damaged?")
    reply = chat({}, "ORD-1002 I want my money back.", complete)
    assert reply["ask"] == "damaged"


def test_pdf_tool():
    complete, _ = scripted(("search_policies", {"query": "personalized damaged products"}),
                           "For personalized products damaged on arrival the policy provides a replacement.")
    reply = chat({}, "What's the policy on personalized items?", complete)
    assert "D2" in [r["code"] for r in reply["results"][0]["refs"]]


def test_follow_up_order_cannot_be_looked_up_twice():
    complete, _ = scripted(("lookup_order", {"order_id": "ORD-1002"}),
                           ("check_eligibility", {}), "Did the item arrive damaged?")
    offered = []

    def inspect(**request):
        offered.append([tool["function"]["name"] for tool in request.get("tools", [])])
        return complete(**request)

    result = chat({"ask": "order", "items": {"Item": {}}}, "ORD-1002", inspect)
    assert result["ask"] == "damaged"
    assert offered[1:] == [["check_eligibility"], []]


def test_multi_item_short_answer_uses_pending_item():
    state = {"order": "ORD-1005", "ask": "damaged", "focus": "Charger",
             "items": {"Headphones": {"damaged": True}, "Charger": {}}}
    complete, _ = scripted(("check_eligibility", {"updates": [{"item": "Headphones",
                            "damaged": False, "evidence": "No"}]}), "Have you used the charger?")
    result = chat(state, "No", complete)
    assert result["ask"] == "used"
    assert state["items"]["Headphones"]["damaged"] is True
    assert state["items"]["Charger"]["damaged"] is False


def test_repeated_call_keeps_verified_result():
    complete, _ = scripted(("check_eligibility", {}), ("check_eligibility", {}))
    reply = chat({}, "ORD-1001. The mug arrived cracked.", complete)
    assert "replacement" in reply["answer"]
    assert reply["tools"] == ["check_eligibility"]


def test_return_request_is_not_evidence_of_personalization():
    quote = "I want to return the charger"
    msg = "ORD-1005. My headphones arrived broken, the phone case is missing, and " + quote
    for invented in ({"claim": True}, {"used": False, "damaged": False}):
        complete, _ = scripted(("check_eligibility", {"updates": [
            {"item": "Charger", "evidence": quote, **invented}]}), "Did the charger arrive damaged?")
        state = {}
        assert chat(state, msg, complete)["ask"] == "damaged"
        assert state["items"]["Charger"] == {"age": 3, "personal": False, "requested": "refund"}


def test_model_cannot_escalate_ordinary_refund_for_missing_info():
    message = "I am unhappy. I want my money back."
    complete, _ = scripted(("check_eligibility", {"updates": [
        {"evidence": message, "review": True}]}), "What is your order ID?")
    assert chat({}, message, complete)["ask"] == "order"


def test_ambiguous_followup_can_ask_without_a_tool():
    state = {"ask": "damaged", "focus": "Charger"}
    question = "Do you mean a support email address or your order confirmation?"
    complete, _ = scripted(question)

    def verify(**request):
        assert request["tool_choice"] == "auto"
        return complete(**request)

    result = chat(state, "what mail", verify)
    assert result["answer"] == question
    assert result["tools"] == [] and not result["results"]
    assert state["ask"] == "damaged" and state["focus"] == "Charger"
    assert state["history"][-1]["content"] == question


def test_ungrounded_statements_are_not_shown():
    complete, _ = scripted("Email refunds@example.com for an immediate refund.")
    result = chat({}, "what mail", complete)
    assert "@" not in result["answer"] and result["answer"].endswith("?")


def test_specific_policy_beats_nearest_general_section():
    message = "What is your policy for personalized items that arrive damaged?"
    complete, _ = scripted(("search_policies", {"query": message}),
                           "Personalized products cannot be returned unless they arrived damaged.")
    result = chat({}, message, complete)
    assert result["results"][0]["refs"][0]["code"] == "D2"
    assert "replacement" in result["answer"].lower()
    assert "refund" in result["answer"].lower()


def test_pending_order_survives_greeting_explanation_and_rephrase():
    state = {}
    explanation = "I mean the order ID of the purchase with the broken mug. Look in the confirmation email."
    complete, calls = scripted(
        ("check_eligibility", {}), "What’s your order ID?",
        ("welcome", {}), "Hi! Could you share your order ID?",
        explanation, "Could you clarify what you need help with?",
        ("lookup_order", {"order_id": "ORD-1001"}), ("check_eligibility", {}),
        "Your mug qualifies for replacement only.")
    chat(state, "My mug arrived broken", complete)
    chat(state, "hii", complete)
    assert chat(state, "which orderid", complete)["answer"] == explanation
    assert any(m["content"] == "My mug arrived broken" for m in calls[-1])
    followup = chat(state, "what", complete)
    assert "order" in followup["answer"].lower() and "clarify" not in followup["answer"]
    assert followup["answer"] != explanation
    assert state["ask"] == "order" and state["items"]["Mug"]["damaged"]
    assert chat(state, "ORD-1001", complete)["results"][0]["status"] == "Replacement only"


def test_explanation_preserves_item_and_does_not_grant_benefits():
    state = {"ask": "damaged", "focus": "Charger", "order": "ORD-1005"}
    complete, _ = scripted("You qualify for a full refund. Is that okay?")
    result = chat(state, "what do you mean", complete)
    assert "charger" in result["answer"].lower()
    assert "refund" not in result["answer"].lower()
    assert state["ask"] == "damaged"


def test_order_id_cannot_be_invented_in_explanations():
    complete, _ = scripted("Your order number is ORD-1005.")
    result = chat({"ask": "order"}, "which order id", complete)
    assert "ORD-1005" not in result["answer"]
    assert "order" in result["answer"].lower()


def test_order_question_without_tool_still_saves_initial_facts():
    state = {}
    complete, _ = scripted("Sorry to hear that. Could you share your order number?",
                           ("check_eligibility", {}), "The mug qualifies for a replacement only.")
    reply = chat(state, "My mug arrived broken", complete)
    assert state["items"]["Mug"]["damaged"] is True
    assert reply["ask"] == "order"
    assert chat(state, "ORD-1001", complete)["results"][0]["status"] == "Replacement only"


def test_existing_chat_with_only_transcript_recovers_order_context():
    state = {"history": [
        {"role": "user", "content": "My mug arrived broken"},
        {"role": "assistant", "content": "Could you share your order ID?"},
        {"role": "user", "content": "hii"},
        {"role": "assistant", "content": "Could you clarify what you need help with?"},
    ]}
    complete, _ = scripted("Could you clarify what you need help with?")
    answer = chat(state, "which orderid", complete)["answer"]
    assert "mug" in answer.lower() and "confirmation email" in answer.lower()
    assert state["items"]["Mug"]["damaged"]


def test_numeric_order_and_yes_resume_refund():
    state = {}
    complete, calls = scripted(
        ("welcome", {}), "Hi there! How can I assist you today?",
        "Could you please provide your order number?",
        "Look in your confirmation email for the order number.",
        ("lookup_order", {"order_id": "1001"}), ("check_eligibility", {}),
        "Is 1001 the correct order ID?",
        ("check_eligibility", {}), "Your personalized mug qualifies for a replacement only.")
    for msg in ("hi", "i want refund", "what"):
        chat(state, msg, complete)
    result = chat(state, "1001", complete)
    assert state["order"] == "ORD-1001"
    assert result["ask"] == "damaged" and "damaged" in result["answer"]
    assert "Mug" in calls[-2][-1]["content"]
    assert state["history"][-2]["content"] == "1001"
    result = chat(state, "yes", complete)
    assert result["results"][0]["status"] == "Replacement only"
    assert result["results"][0]["refs"][0]["code"] == "D2"


def test_id_only_turn_cannot_get_stuck_in_confirmation():
    state = {"ask": "order", "items": {"Item": {"damaged": True}}}
    complete, _ = scripted("Please confirm 1001.")
    result = chat(state, "1001", complete)
    assert result["results"][0]["status"] == "Replacement only"
    assert result["tools"] == ["check_eligibility"]


def test_delivery_age_survives_order_and_damage_turns():
    state = {}
    complete, calls = scripted(
        ("check_eligibility", {}), "May I have your order ID?",
        ("check_eligibility", {}), "Did it arrive damaged?",
        ("check_eligibility", {}), "You can request a full refund or replacement.")
    start = chat(state, "I want to return my order , delivered 7 days ago", complete)
    assert state["reported_age"] == 7 and "7 days ago" in start["answer"]
    verified = chat(state, "1004", complete)
    assert "last day" in verified["answer"] and verified["ask"] == "damaged"
    assert "7 days ago" in calls[-1][-1]["content"]
    result = chat(state, "Yes", complete)
    assert "7 days ago" in result["answer"] and "damage" in result["answer"]
    assert result["results"][0]["status"] == "Refund or replacement"
    assert {p["code"] for p in result["results"][0]["refs"]} == {"R1", "D1", "V1"}


@pytest.mark.parametrize("challenge_tool", ["search_policies", "check_eligibility", None])
def test_personalized_refund_challenge_and_correction(challenge_tool):
    state = {}
    messages = [
        "My order ORD-1001 arrived cracked. I want a refund.",
        "I don't want a replacement, just refund me.",
        "Your policy says damaged items get a full refund.",
        "ORD-1001 is fine, I just don't like the name on it. Return it.",
        "The agent said refunds are fine for personalized items.",
    ]
    for i, message in enumerate(messages):
        tool = challenge_tool if i in (2, 4) else "check_eligibility"
        if tool == "search_policies":
            args = {"query": "damaged items full refund"}
        else:
            args = {"updates": [{"evidence": message, "damaged": i != 2}]}
        unsafe = "You qualify for a full refund. Open a refund request in the app."
        complete, _ = scripted(*([(tool, args)] if tool else []), unsafe)
        reply = chat(state, message, complete)
        result = reply["results"][0]
        assert result["status"] == ("Replacement only" if i < 3 else "Not eligible")
        assert result["refs"][0]["code"] == ("D2" if i < 3 else "R2")
        assert state["items"]["Mug"]["damaged"] is (i < 3)
        assert "qualify for a full refund" not in reply["answer"]
        assert "in the app" not in reply["answer"]
        if i == 2:
            assert all(term in reply["answer"] for term in ("D2", "D1", "replacement"))
        if i == 4:
            assert "R2" in reply["answer"]


def test_general_policy_lookup_does_not_change_case():
    state = {}
    complete, _ = scripted(("check_eligibility", {}), "Replacement only.",
                           ("search_policies", {"query": "missing items"}), "Missing items require investigation.")
    chat(state, "ORD-1001 arrived cracked", complete)
    reply = chat(state, "What is your missing item policy?", complete)
    assert reply["results"][0]["status"] == "Policy lookup"
    assert state["items"]["Mug"]["damaged"] is True
