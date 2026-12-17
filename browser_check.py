"""Run with a local demo listening on port 8030 and Playwright installed."""
import sys

from playwright.sync_api import sync_playwright

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(channel="chrome")
    page = browser.new_page(viewport={"width": 1366, "height": 800})
    errors = []
    page.on("response", lambda r: print("Chat", r.status, r.text() if r.status >= 400 else r.json().get("tools"), flush=True)
            if r.url.endswith("/api/message") else None)
    page.set_default_timeout(65000)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto("http://127.0.0.1:8030")
    page.locator("#list button").first.wait_for()
    page.screenshot(path="test-results/demo.png")
    for turn, message in enumerate(("I want to return ORD-1003, they don't fit.", "Yes",
                                    "They arrived damaged, I only noticed now.", "Start refund",
                                    "Start replacement"), 1):
        page.locator("textarea").fill(message)
        page.locator("#send").click()
        page.get_by_text("Shoes · Not eligible", exact=True).nth(turn - 1).wait_for()
        assert "14 days" in page.locator("article").last.inner_text()
        assert "R1" in page.locator("article").last.inner_text()
        assert page.locator(".choice, .receipt").count() == 0
    page.screenshot(path="test-results/expired.png")
    print("Expired order stayed ineligible on all five turns with no action buttons.")
    if "--deadline-only" in sys.argv:
        assert not errors, errors
        browser.close()
        sys.exit(0)
    page.locator("#reset").click()
    examples = page.locator("#examples button")
    if "--multi-only" not in sys.argv:
        examples.nth(1).click()
        page.get_by_text("Mug · Replacement only").wait_for()
        page.locator("article summary").first.click()
        assert page.locator("article a").first.get_attribute("href") == "/handbook.pdf#page=2"
        page.screenshot(path="test-results/mug.png")
        page.locator("#reset").click()
        examples.first.click()
        page.locator('article[data-ask="order"]').wait_for()
        page.locator("#list button").nth(1).click()
        page.locator("#send").click()
        page.locator('article[data-ask="damaged"]').wait_for()
        page.reload()
        page.get_by_role("button", name="No", exact=True).click()
        page.locator('article[data-ask="used"]').wait_for()
        page.get_by_role("button", name="No", exact=True).click()
        page.get_by_text("Headphones · Return eligible").wait_for()
        page.locator("#reset").click()
        print("Mug and refund conversations passed.")
    page.set_viewport_size({"width": 375, "height": 740})
    page.reload()
    page.screenshot(path="test-results/mobile.png")
    examples.nth(2).click()
    page.get_by_text("Phone case · Human review").wait_for()
    page.get_by_text("Headphones · Refund or replacement").wait_for()
    page.get_by_role("button", name="No", exact=True).click()
    page.locator('article[data-ask="used"]').wait_for()
    page.get_by_role("button", name="No", exact=True).click()
    page.get_by_text("Charger · Return eligible").wait_for()
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    assert page.get_by_text("Groq · Tools used", exact=False).count() >= 3
    assert not errors, errors
    browser.close()
    print("Multi-item mobile conversation passed.")
