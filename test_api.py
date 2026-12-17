from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import app
from agent import chat
from test_agent import scripted


def test_chat(tmp_path, monkeypatch):
    def mock_assist(state, message):
        complete, _ = scripted(("check_eligibility", {}), "Please confirm the requested detail.")
        return chat(state, message, complete)

    monkeypatch.setattr(app, "assist", mock_assist)
    monkeypatch.setattr(app, "DATABASE", tmp_path / "chats.sqlite")
    client = TestClient(app.app)
    first, second = str(uuid4()), str(uuid4())

    def send(text, chat=first):
        return client.post("/api/message", json={"chat": chat, "message": text})

    assert client.get("/").status_code == 200
    assert client.get("/handbook.pdf").content.startswith(b"%PDF")
    assert send("  ").status_code == 422
    assert send("x" * 1001).status_code == 422
    assert send("Hello", "invalid").status_code == 422
    assert send("My personalized mug arrived shattered").json()["ask"] == "order"
    assert send("ORD-1002", second).json()["ask"] == "damaged"
    answer = send("ORD-1001").json()["results"][0]
    assert answer["status"] == "Replacement only"
    assert answer["refs"][0]["code"] == "D2"
    assert answer["refs"][0]["page"] == 2
    assert send("no", second).json()["ask"] == "used"


@pytest.fixture
def send(tmp_path, monkeypatch):
    def mock_assist(state, message):
        complete, _ = scripted(("check_eligibility", {}), "Please contact support to start the return.")
        return chat(state, message, complete)

    monkeypatch.setattr(app, "assist", mock_assist)
    monkeypatch.setattr(app, "DATABASE", tmp_path / "cases.sqlite")
    client = TestClient(app.app)
    key = str(uuid4())
    return lambda text: client.post("/api/message", json={"chat": key, "message": text}).json()


def test_processing_follows_return_and_is_idempotent(send):
    assert send("I want to return my order, delivered 7 days ago")["ask"] == "order"
    assert send("1004")["ask"] == "damaged"
    assert send("No")["ask"] == "used"
    reply = send("No")
    assert "Refund processing started" in reply["answer"]
    assert "review" in reply["answer"] and "contact support" not in reply["answer"]
    request = reply["results"][0]["request"]
    assert request["action"] == "refund"
    assert send("Start my refund")["results"][0]["request"]["reference"] == request["reference"]
    assert "already" in send("Refund me")["answer"]


def test_replacement_consent(send):
    result = send("ORD-1001 arrived cracked, I want a refund")
    assert "request" not in result["results"][0]
    assert result["actions"] == ["replacement"]
    result = send("Yes")
    assert "Replacement processing started" in result["answer"]
    assert result["results"][0]["request"]["action"] == "replacement"


def test_replacement_refused(send):
    send("ORD-1001 arrived broken. I want my money back.")
    assert "request" not in send("I don't want a replacement, just refund me")["results"][0]
    assert "request" not in send("Your policy says damaged items get a full refund.")["results"][0]


def test_damaged_item_choice(send):
    reply = send("ORD-1002 arrived damaged.")
    assert reply["actions"] == ["refund", "replacement"]
    assert "request" not in reply["results"][0]
    result = send("Start replacement")
    assert "Replacement processing started" in result["answer"]
    assert result["results"][0]["request"]["action"] == "replacement"
    assert send("Refund me")["results"][0]["request"]["action"] == "replacement"


def test_direct_request_and_mixed_item_processing(send):
    reply = send("ORD-1005. My headphones arrived broken, the phone case is missing, and I want to return the charger.")
    assert reply["ask"] == "damaged"
    send("No")
    reply = send("No")
    assert [r["item"] for r in reply["results"] if r.get("request")] == ["Charger"]
    assert reply["results"][-1]["request"]["action"] == "refund"


def test_no_automatic_choice(send):
    reply = send("ORD-1002 arrived broken. I want a refund or replacement.")
    assert "request" not in reply["results"][0]
    assert reply["actions"] == ["refund", "replacement"]


def test_late_damage_conflict_blocks_processing(send):
    first = send("I want to return ORD-1003, they don't fit.")
    assert not any(r.get("request") for r in first["results"])
    late = send("They arrived damaged, I only noticed now.")
    decision = late["results"][0]
    assert decision["status"] == "Human review"
    assert decision["request"]["status"] == "pending review"
    assert decision["request"]["action"] == "human review"
    assert {"D1", "R1", "H1"} <= {p["code"] for p in decision["refs"]}
    assert all(word in late["answer"] for word in ("14 days", "7-day", "D1", "R1", "H1"))
    assert not late.get("actions")
    assert send("Just refund me")["results"][0]["request"] == decision["request"]


def test_seventh_day_damage_still_processes(send):
    reply = send("I want a refund. ORD-1004 arrived damaged.")
    assert reply["results"][0]["request"]["action"] == "refund"


@pytest.mark.parametrize("message", [
    "ORD-1003 is undamaged and unused. Refund me",
    "ORD-1001 is fine, return it",
    "ORD-9999 arrived broken. Refund me",
    "What is your refund policy?",
])
def test_no_processing_without_eligibility(send, message):
    result = send(message)
    assert not any("request" in r for r in result["results"])
