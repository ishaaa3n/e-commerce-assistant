"""Author the sample handbook. Only ingest.py reads policy content for the app."""
from pathlib import Path

from fpdf import FPDF

pages = [
    ("Orders and returns", [
        ("V1", "Verify the order", "verification", "verify",
         "A refund requires a valid order ID belonging to the customer. Verify the item before recommending a return or replacement.", ""),
        ("R1", "Seven-day limit for all remedies", "undamaged standard", "return",
         "After day 7 from verified delivery, no returns, refunds or replacements are allowed, even for damaged or personalized items. This limit overrides all exceptions. Unused standard items may be returned through day 7 for refund review.", "Window: 7 days"),
        ("R2", "Personalized items", "undamaged personalized", "decline",
         "Personalized products cannot be returned unless they arrived damaged. For damaged items, see the amendment on page 2.", "")
    ]),
    ("Damage on arrival", [
        ("D1", "General damage policy", "damaged", "choice",
         "Within the R1 window, products delivered broken, cracked or otherwise damaged are eligible for a full refund or replacement, subject to D2.", ""),
        ("D2", "Personalized damage - v2", "damaged personalized", "replace",
         "Within the R1 window, a damaged personalized product qualifies only for replacement. A refund is unavailable. This amendment overrides the general damage policy.", "Overrides: D1")
    ]),
    ("Specialist review", [
        ("M1", "Missing items", "missing", "review",
         "An item missing from the package requires a delivery investigation. A specialist must review it before any refund or reshipment.", ""),
        ("H1", "Human review", "unsupported", "review",
         "Refer unresolved conflicts, uncertain evidence, damage after delivery and requests outside these policies to a human specialist. Never promise a resolution during review.", "")
    ])
]

pdf = FPDF()
pdf.set_auto_page_break(False)
pdf.set_title("Nurche | Customer care handbook")
for page, (title, entries) in enumerate(pages, 1):
    pdf.add_page()
    pdf.set_fill_color(22, 53, 50)
    pdf.rect(0, 0, 210, 62, "F")
    pdf.set_text_color(162, 232, 200)
    pdf.set_font("Helvetica", "B", 11)
    pdf.text(18, 19, "NURCHE    /    CUSTOMER CARE HANDBOOK                                      2026.2")
    pdf.set_text_color(255)
    pdf.set_font("Helvetica", "B", 30)
    pdf.text(18, 44, title)
    for i, (code, name, scope, action, body, extra) in enumerate(entries):
        y = 81 + 64*i
        pdf.set_text_color(18, 91, 76)
        pdf.set_font("Helvetica", "B", 16)
        pdf.text(18, y, f"{code}   |   {name}")
        pdf.set_text_color(31, 50, 52)
        pdf.set_font("Helvetica", size=12)
        pdf.set_xy(17, y+5)
        pdf.multi_cell(174, 6, body)
        pdf.set_text_color(60, 95, 89)
        pdf.set_font("Courier", "B", 10)
        pdf.text(18, y+34, f"Scope: {scope}   |   Action: {action}" + (f"   |   {extra}" if extra else ""))
        pdf.set_draw_color(209, 222, 216)
        pdf.line(18, y+45, 192, y+45)
    pdf.text(18, 281, f"Sample company policies  /  Active edition                              {page} / 3")
pdf.output(Path(__file__).with_name("handbook.pdf"))
