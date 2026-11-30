#!/usr/bin/env python3
"""Browser acceptance for Aether's public synthetic intake path.

The test runs against a local development API with synthetic-only documents.
It never uses real identities, real government systems, or production services.
"""

from __future__ import annotations

import os
import time
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright


API_URL = os.getenv("AETHER_BROWSER_API_URL", "http://127.0.0.1:8081")
APP_URL = os.getenv("AETHER_BROWSER_APP_URL", "http://127.0.0.1:4173")


def wait_for_api() -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{API_URL}/health", timeout=2) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError):
            time.sleep(1)
    raise RuntimeError("Aether API did not become healthy within 60 seconds")


def main() -> None:
    wait_for_api()
    page_errors: list[str] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.on("pageerror", lambda error: page_errors.append(str(error)))

        # The local no-auth test backend returns a demo principal. Present the
        # officer workspace role in the browser so the synthetic review controls
        # are exercised; the backend's no-auth mode remains isolated to CI.
        def present_officer_workspace(route):
            upstream = route.fetch()
            payload = upstream.json()
            payload["role"] = "officer"
            route.fulfill(response=upstream, json=payload)

        page.route("**/api/aether/v2/me", present_officer_workspace)
        response = page.goto(APP_URL, wait_until="networkidle", timeout=60000)
        if response is None or response.status >= 400:
            raise RuntimeError(f"Aether frontend failed to load: {response.status if response else 'no response'}")

        page.get_by_role("button", name="Open workspace", exact=True).click()
        page.get_by_role("heading", name="Start a case").wait_for(timeout=20000)

        page.locator("textarea").first.fill("I want to open a restaurant")
        page.get_by_role("button", name="Understand objective first").click()
        try:
            page.get_by_text("Aether understanding", exact=True).wait_for(timeout=20000)
        except Exception as exc:
            visible_text = page.locator("body").inner_text()[:5000]
            raise RuntimeError(
                "Objective understanding response did not render its result panel. "
                f"Visible page text: {visible_text}"
            ) from exc

        page.get_by_role("button", name="Start Aether execution").click()
        page.get_by_text("Guided document intake").wait_for(timeout=30000)
        page.get_by_text("Synthetic sandbox execution").wait_for(timeout=20000)

        # Select a real missing evidence type, generate the exact in-app
        # synthetic fixture, and submit it through the browser upload control.
        document_type_select = page.locator("select").last
        document_type_select.select_option(index=1)
        page.get_by_role("button", name="Generate synthetic sample file").click()
        page.get_by_text("Selected: AETHER-SYNTHETIC-", exact=False).wait_for(timeout=10000)
        page.get_by_role("button", name="Upload", exact=True).click()
        page.get_by_text("Document uploaded and hashed successfully.", exact=True).wait_for(timeout=30000)
        page.get_by_text("Document vault", exact=True).wait_for(timeout=10000)

        # Exercise the full synthetic graph and the officer-facing review controls
        # as a second case, using only the product's explicit fictional evidence.
        page.get_by_label("Use demo evidence for a full synthetic run").check()
        page.get_by_role("button", name="Run another case").click()
        page.get_by_text("Simulated human-review checkpoint", exact=True).wait_for(timeout=30000)
        approval = page.get_by_role("button", name="Record simulated approval", exact=True)
        for _ in range(8):
            if approval.count() == 0:
                break
            approval.first.click()
            page.wait_for_timeout(400)
        page.get_by_text("completed", exact=True).last.wait_for(timeout=20000)
        if approval.count() > 0:
            raise RuntimeError("Completed human actions still expose approval controls")
        page.get_by_text("Audit trail", exact=True).wait_for(timeout=10000)

        # Check the completed workspace at a narrow mobile viewport as well.
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(300)
        mobile_width = page.evaluate("document.documentElement.scrollWidth")
        if mobile_width > 392:
            offenders = page.evaluate("""() => Array.from(document.querySelectorAll('body *'))
              .map((element) => {
                const rect = element.getBoundingClientRect();
                return {
                  tag: element.tagName,
                  className: typeof element.className === 'string' ? element.className.slice(0, 180) : '',
                  text: (element.innerText || '').slice(0, 90),
                  left: Math.round(rect.left),
                  right: Math.round(rect.right),
                  width: Math.round(rect.width),
                  scrollWidth: element.scrollWidth
                };
              })
              .filter((item) => item.right > window.innerWidth + 2 || item.left < -2)
              .sort((a, b) => b.right - a.right)
              .slice(0, 12)""")
            raise RuntimeError(
                f"Mobile workspace overflows horizontally: {mobile_width}px; "
                f"offending elements: {offenders}"
            )

        if page_errors:
            raise RuntimeError("Browser runtime errors: " + " | ".join(page_errors))

        print("BROWSER_ACCEPTANCE=passed")
        print("RESPONSIVE_ACCEPTANCE=390px mobile viewport passed")
        print("FLOW=public overview -> workspace -> objective understanding -> synthetic case -> generated evidence -> upload -> document vault -> synthetic task graph -> simulated officer review -> completed case -> audit trail")
        print("GOVERNMENT_INTEGRATION=none")
        print("REAL_PERSONAL_DATA=none")
        browser.close()


if __name__ == "__main__":
    main()
