import html, threading
from pathlib import Path
from playwright.sync_api import sync_playwright

TEMPLATE = Path(__file__).parent / "templates" / "fiche_template.html"
LOCK = threading.Lock()  # un seul Chromium à la fois (512 Mo de RAM)

def make_pdf(title, body):
    page_html = TEMPLATE.read_text("utf-8").replace("{{title}}", html.escape(title)).replace("{{body}}", body)
    with LOCK, sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
        try:
            page = browser.new_page()
            page.set_content(page_html, wait_until="networkidle", timeout=60000)
            page.wait_for_function("window.ready === true", timeout=30000)
            return page.pdf(format="A4", print_background=True,
                            margin={"top": "16mm", "bottom": "16mm", "left": "15mm", "right": "15mm"})
        finally:
            browser.close()
