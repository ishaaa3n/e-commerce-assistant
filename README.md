# Nurche · Customer support assistant

A local order-support demo. Ask for a refund, report damage, or describe several issues in one order. The assistant checks a fictional order, asks for missing facts and links decisions to individual pages of [the handbook](handbook.pdf). Eligible requests receive a simulated processing status and reference. No payments, shipments or live handoffs occur.

Refund and replacement requests are recorded in the SQLite `demo_requests` table. Each chat can start one request per order item. Retrying shows the same reference. New chats are independent demos. A standard return starts refund review. If only a replacement is allowed and the customer requested a refund, the assistant waits for consent.

[Architecture and key decisions](ARCHITECTURE.md) · [See screenshots](#screenshots) · [Run locally](#run-locally) · [Try the demo scenarios](#demonstration)

## Run locally

Tested on Windows with Python 3.13 and Chrome. Use a Python build that supports loading SQLite extensions. The first run downloads MiniLM from Hugging Face unless cached. Create a local `.env` using `.env.example` and set `GROQ_API_KEY` to a [Groq key](https://console.groq.com/keys). Keep it server-side. The live demo sends messages, recent context and tool results to Groq. Use fictional data only.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python ingest.py
python -m uvicorn app:app --host 127.0.0.1 --port 8030
```

On Linux, activate the virtual environment with `source .venv/bin/activate`. Open [the demo](http://127.0.0.1:8030). The first message loads the model into memory. Use **New chat** between scenarios. Click a sample order to insert an ID and press Enter to send it.

## Demonstration

| Customer message | Follow-up | Expected recommendation |
|---|---|---|
| I received my order yesterday and want my money back. | Send ORD-1002, then answer No to both questions. | Unused headphones qualify for a return and refund review. R1 and V1 |
| My personalized mug arrived broken. I want a refund. ORD-1001 | Open policy references. | Replacement only. Page 2, D2 overrides D1. |
| ORD-1003. The shoes are unused and undamaged. | None | Outside the seven-day window. R1 |
| ORD-1004. The charger is unused and undamaged. | None | Day seven qualifies. R1 |
| ORD-1005. My headphones arrived broken, the phone case is missing, and I want to return the charger. | Answer No twice about the charger. | Headphones qualify for refund or replacement, case needs investigation, charger qualifies for return. D1, M1 and R1 |
| I was billed twice. | None | Human review. H1 |

## Screenshots

### Refund processing for one item in a larger order

The customer selects the phone case from ORD-1005 and confirms it arrived damaged. The assistant starts a simulated refund for that item and shows a reference number.

![The assistant identifies the phone case and displays a refund processing receipt](screenshots/Screenshot%202026-12-17%20224619.png)

### Personalized item exception

The customer asks twice for a refund on a cracked mug. The assistant applies D2, which overrides the general damage rule D1, and offers a replacement.

![Two refund requests for the personalized mug in ORD-1001 receive the same replacement-only decision](screenshots/Screenshot%202026-12-17%20222540.png)

### Correcting an invalid order ID

After ORD-9999 fails verification, the customer replies with just `1001`. The assistant identifies the mug and checks its condition before applying R2.

![The assistant accepts the corrected order number and declines a return for an undamaged personalized mug](screenshots/Screenshot%202026-12-17%20224722.png)

<details>
<summary>Earlier version · Conflicting delivery dates</summary>

This screenshot predates the strict seven-day cutoff. The earlier version referred a delivery-date discrepancy to a specialist. Under the [current policy](handbook.pdf#page=1), the verified delivery date controls. ORD-1003 is 14 days old, so the assistant immediately declines the request.

![Earlier version referring ORD-1003 for human review after comparing the reported and verified delivery dates](screenshots/Screenshot%202026-12-17%20222112.png)

</details>

## Architecture and policy updates

1. **One source of policy content.** The three-page PDF combines order verification, returns, damage, amendments and specialist guidance. Each numbered section includes readable terms and a structured scope, action and optional window or override. The sample generator is `make_handbook.py`. The running assistant never imports it.
2. **Ingestion.** `ingest.py` reads the PDF with pypdf, splits it by section, and embeds the title and body with `sentence-transformers/all-MiniLM-L6-v2`. It stores normalized 384-dimensional vectors, text, page and decision fields together in a local sqlite-vec database named `policies.sqlite`.
3. **Tool calling.** Groq hosts `openai/gpt-oss-120b`. In `agent.py` the model chooses from `lookup_order`, `search_policies`, `check_eligibility` and `welcome` using [native tool calls](https://console.groq.com/docs/tool-use/local-tool-calling). Python executes local tools and returns their results with the corresponding call IDs. The model drafts the answer. Each turn is limited to five rounds. Expand **Groq · Tools used** to inspect a turn.
4. **Conversation and retrieval.** FastAPI saves the last six exchanges, facts by item and pending question in `conversations.sqlite`. Model fact updates require quotes from the latest customer message. Explicit negations and short answers are cross-checked. Policy queries return the two nearest sections and amendments. Eligibility checks search all seven ranked records to include low-ranked exceptions. The browser keeps the transcript through refresh.
5. **Resolution.** The evaluator filters retrieved scopes against known facts, removes overridden rules and checks for incompatible remaining actions. Missing evidence prompts a clarification or review. Citations contain the retrieved text and PDF page. A valid order is required for item-specific outcomes.

To update the sample, edit the relevant section in `make_handbook.py`, run `python make_handbook.py`, then `python ingest.py`. Alternatively replace the PDF using the same section and metadata format and run only ingestion. A changed PDF invalidates the old index until re-ingestion. The script expects a text PDF in this format. A new action type also needs evaluator support.

## Verification

After ingestion, run `python -m pytest -q tests` from the project root. Tests cover PDF extraction, semantic top-three retrieval, a temporary PDF change from seven to ten days, stale-index rejection, policy conflicts, clarification, corrections, multiple items, validation and conversation isolation.

Unit tests simulate Groq calls and need no key. The optional browser check uses live Groq requests and consumes API quota. Keep the server running, install Google Chrome and run in a second activated terminal:

```powershell
python -m pip install playwright
python tests/browser_check.py
```

The check covers the expired-order cutoff, three sample chats, the PDF page link, refresh and mobile layout. Run `python tests/browser_check.py --deadline-only` to check just the cutoff. It saves generated screenshots in `test-results/`. The images shown above live in `screenshots/`.

## Assumptions and limits

- This is a local demo for a single simulated account. Delivery ages are fixed for repeatable tests. Delivery is day zero. Day seven is included. After day seven, the verified delivery age blocks every return, refund and replacement under R1, including damage and personalization exceptions. No review or processing request is opened for an expired order.
- V1 extends verification to replacements. M1 and H1 are fictional procedures for the assignment. The current handbook applies to all demo orders.
- Use one order per chat and the product names in the sample list. English is the tested language. The model may misinterpret ambiguous wording or paraphrase a tool result incorrectly. Review the decision labels and linked policy pages. A missing key, provider error or exhausted quota stops the chat and displays a retry message.
- Use fictional details only. The local demo has no authentication, automated data expiry or live handoff. Keep it on localhost.

## Development notes

Built with OpenAI Codex for design, implementation and testing. Groq provides language understanding and tool selection. MiniLM provides local embeddings. The initial build took about 20 minutes, plus approximately 10 minutes for the Groq integration and tests.
