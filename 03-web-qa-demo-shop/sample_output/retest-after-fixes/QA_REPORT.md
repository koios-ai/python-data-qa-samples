# Retest after fixes: Fernbrook Demo Shop

> The Fernbrook Demo Shop was built for this sample. Four bugs were seeded on purpose. It is not a client site. All data is synthetic.

**Result: 10 checks, 10 passed, 0 failed.**

- Run: 2026-11-28 17:22 UTC (3.4 s)
- Browser: Chromium 158.0.8127.36
- Viewports: Desktop 1366 x 900; Phone 375 x 812 (touch emulation)
- Target: demo-shop-fixed/ (same shop with the five reported bugs fixed)
- Start page as tested: [desktop](screenshots/overview-desktop.png), [phone](screenshots/overview-phone.png)

## Fix these first

No open bugs. All 10 checks passed.

## Scope and coverage

- Flows: product search, basket (add item, change quantity), newsletter sign-up, footer links, basket layout on a phone-sized screen.
- Checks are scripted with Playwright and run in a real browser engine. AI coding tools did most of the implementation of the checks and the report template; every result below is generated from the recorded run.
- Each check starts from a fresh browser context, so one failure cannot hide another.

| Area | Checks | Passed | Failed |
|---|---|---|---|
| Search | 1 | 1 | 0 |
| Basket | 3 | 3 | 0 |
| Newsletter | 3 | 3 | 0 |
| Links | 2 | 2 | 0 |
| Mobile | 1 | 1 | 0 |

## All checks

| ID | Area | Viewport | Check | Expected | Observed | Result | Severity |
|---|---|---|---|---|---|---|---|
| C1 | Search | Desktop 1366 x 900 | Typing 'snake' filters the product grid | Only 'Snake plant' is listed. | Listed: Snake plant | PASS | - |
| C2 | Basket | Desktop 1366 x 900 | Adding one item updates the total | The basket total shows €24.00. | Total €24.00 | PASS | - |
| C3 | Basket | Desktop 1366 x 900 | Changing the quantity to 2 updates the total | The line and the basket total both show €48.00. | Line €48.00, total €48.00 | PASS | - |
| C4 | Newsletter | Desktop 1366 x 900 | A valid email address is accepted | A success message confirms the subscription. | Message: "Thanks! You're subscribed." | PASS | - |
| C5 | Newsletter | Desktop 1366 x 900 | An empty email address is rejected | An error asks for a valid email address. | Message: "Please enter a valid email address." | PASS | - |
| C6 | Newsletter | Desktop 1366 x 900 | An address without a domain ('name@') is rejected | An error asks for a valid email address. | Message: "Please enter a valid email address." | PASS | - |
| C7 | Links | Desktop 1366 x 900 | Footer link 'FAQ' opens its page | The FAQ page opens (HTTP 200). | HTTP 200 for faq.html | PASS | - |
| C8 | Links | Desktop 1366 x 900 | Footer link 'Shipping & returns' opens its page | The shipping and returns policy opens (HTTP 200). | HTTP 200 for shipping.html | PASS | - |
| C9 | Mobile | Phone 375 x 812 | 'Go to checkout' fits on a 375 px wide screen | 'Go to checkout' is fully visible and tappable. | Button spans x=37 to 338 px, visible area ends at 359 px; 100% of the button is visible | PASS | - |
| C10 | Basket | Desktop 1366 x 900 | The quantity box accepts only whole numbers of 1 or more | Each entry is corrected to a whole number of 1 or more, and the line price matches the quantity shown (€24.00 per plant). | 0 -> box 1, line €24.00; 1.5 -> box 1, line €24.00; -1 -> box 1, line €24.00 | PASS | - |

## Limitations

- The Fernbrook Demo Shop was built for this sample, with bugs seeded on purpose. It is not a client site.
- Phone results use viewport and touch emulation in a desktop browser engine, not real devices.
- One browser engine per run. Other browsers are not covered unless requested.
- No security, load, accessibility audit or payment testing.
- Checkout itself is out of scope: the demo shop stops at the checkout button.
