# How Nurche works

Nurche combines a conversational AI with a Python policy checker. The AI interprets what the customer says and asks follow-up questions. The policy checker decides which options the company can offer.

## A refund request, step by step

> My mug arrived cracked. I want my money back.

1. The browser sends the message to the FastAPI server. The server loads the conversation from SQLite.
2. The assistant asks for the missing order ID. When the customer replies `1001`, it connects that answer to the earlier complaint and finds order `ORD-1001`.
3. The order shows a personalized mug delivered yesterday. The general damage policy allows a refund or replacement, but the [personalized damage rule on page 2](handbook.pdf#page=2) takes priority.
4. The assistant explains why only a replacement is available and asks whether the customer wants one. If they agree, the demo records the request and displays a reference number.

## Key technical decisions

| Decision | Why we chose it |
|---|---|
| One FastAPI server | It serves the chat page and runs the support logic, so the demo needs only one local service. |
| A language model with four tools | Groq hosts GPT-OSS 120B. The model can greet customers, look up orders, search policies and check eligibility by calling Python functions. |
| One searchable policy PDF | MiniLM turns each section into a list of numbers that represents its meaning. SQLite with sqlite-vec uses these numbers to find relevant passages even when customers use different words. |
| Separate facts for each item | SQLite stores the last six exchanges, the pending question and facts for each product. A short answer like “yes” can apply to the charger without changing the complaint about the headphones. |
| Policy checks in Python | The checker considers all seven sections so search ranking cannot hide an exception. The verified delivery date takes priority. Day seven is included. After that, all returns, refunds and replacements are denied. |

The demo uses fictional orders. It sends chat context and tool results to Groq. Refunds and replacements are simulated, and repeat requests for the same item in one chat reuse the original reference.
