# QA report: Fernbrook Demo Shop

> The Fernbrook Demo Shop was built for this sample. Four bugs were seeded on purpose. It is not a client site. All data is synthetic.

**Result: 10 checks, 5 passed, 5 failed. Bugs by severity: 2 high, 2 medium, 1 low.**

- Run: 2026-11-28 17:22 UTC (4.1 s)
- Browser: Chromium 158.0.8127.36
- Viewports: Desktop 1366 x 900; Phone 375 x 812 (touch emulation)
- Target: demo-shop/ (four bugs seeded on purpose)
- Start page as tested: [desktop](screenshots/overview-desktop.png), [phone](screenshots/overview-phone.png)

## Fix these first

| Bug | Severity | Area | What is wrong | Check |
|---|---|---|---|---|
| B1 | High | Basket | Total does not update when the quantity changes | C3 |
| B2 | High | Mobile | Checkout button is cut off on phones | C9 |
| B3 | Medium | Newsletter | Incomplete email addresses are accepted | C6 |
| B4 | Medium | Basket | Quantity box accepts 0, negative and decimal values | C10 |
| B5 | Low | Links | 'Shipping & returns' link leads to a missing page | C8 |

## Scope and coverage

- Flows: product search, basket (add item, change quantity), newsletter sign-up, footer links, basket layout on a phone-sized screen.
- Checks are scripted with Playwright and run in a real browser engine. AI coding tools did most of the implementation of the checks and the report template; every result below is generated from the recorded run.
- Each check starts from a fresh browser context, so one failure cannot hide another.

| Area | Checks | Passed | Failed |
|---|---|---|---|
| Search | 1 | 1 | 0 |
| Basket | 3 | 1 | 2 |
| Newsletter | 3 | 2 | 1 |
| Links | 2 | 1 | 1 |
| Mobile | 1 | 0 | 1 |

## Bugs

### B1 · High · Total does not update when the quantity changes

Area: Basket. Viewport: Desktop 1366 x 900. Found by check C3.

Steps to reproduce:

1. Open the shop.
2. Click 'Add to basket' on Monstera deliciosa.
3. In 'Your basket', change its quantity from 1 to 2.

- Expected: The line and the basket total both show €48.00.
- Actual: The line shows €48.00, but the total stays at €24.00.
- Why it matters: Customers see a wrong total right before checkout; likely to cause abandoned orders and support tickets.

![B1: Total does not update when the quantity changes](screenshots/C3-basket.png)

### B2 · High · Checkout button is cut off on phones

Area: Mobile. Viewport: Phone 375 x 812 (touch emulation). Found by check C9.

Steps to reproduce:

1. Open the shop on a 375 px wide phone screen.
2. Tap 'Add to basket' on Golden pothos.
3. Scroll to 'Your basket'.

- Expected: 'Go to checkout' is fully visible and tappable.
- Actual: Only 75% of the button is visible; its label is cut off.
- Why it matters: Phone visitors cannot read or comfortably tap the button that starts checkout.

![B2: Checkout button is cut off on phones](screenshots/C9-mobile.png)

### B3 · Medium · Incomplete email addresses are accepted

Area: Newsletter. Viewport: Desktop 1366 x 900. Found by check C6.

Steps to reproduce:

1. Scroll to 'Plant care tips, monthly'.
2. Enter name@ (no domain).
3. Click Subscribe.

- Expected: An error asks for a valid email address.
- Actual: The success message appears: "Thanks! You're subscribed."
- Why it matters: Invalid addresses enter the mailing list; the welcome email bounces and the subscriber is lost.

![B3: Incomplete email addresses are accepted](screenshots/C6-newsletter.png)

### B4 · Medium · Quantity box accepts 0, negative and decimal values

Area: Basket. Viewport: Desktop 1366 x 900. Found by check C10.

Steps to reproduce:

1. Open the shop.
2. Click 'Add to basket' on Monstera deliciosa.
3. In 'Your basket', enter 0 as the quantity and click outside the box.
4. Repeat with 1.5, then with -1.

- Expected: Each entry is corrected to a whole number of 1 or more, and the line price matches the quantity shown (€24.00 per plant).
- Actual: Accepted without correction: 0 gives box 0 and line €24.00; 1.5 gives box 1.5 and line €36.00; -1 gives box -1 and line €-24.00.
- Why it matters: Orders with impossible quantities or negative amounts can reach checkout, and the line price disagrees with the quantity the customer sees.

![B4: Quantity box accepts 0, negative and decimal values](screenshots/C10-basket.png)

### B5 · Low · 'Shipping & returns' link leads to a missing page

Area: Links. Viewport: Desktop 1366 x 900. Found by check C8.

Steps to reproduce:

1. Scroll to the footer.
2. Click 'Shipping & returns'.

- Expected: The shipping and returns policy opens (HTTP 200).
- Actual: HTTP 404: page not found (shipping.html).
- Why it matters: Buyers cannot check delivery costs or return rules, a common reason to leave before paying.

![B5: 'Shipping & returns' link leads to a missing page](screenshots/C8-links.png)

## All checks

| ID | Area | Viewport | Check | Expected | Observed | Result | Severity |
|---|---|---|---|---|---|---|---|
| C1 | Search | Desktop 1366 x 900 | Typing 'snake' filters the product grid | Only 'Snake plant' is listed. | Listed: Snake plant | PASS | - |
| C2 | Basket | Desktop 1366 x 900 | Adding one item updates the total | The basket total shows €24.00. | Total €24.00 | PASS | - |
| C3 | Basket | Desktop 1366 x 900 | Changing the quantity to 2 updates the total | The line and the basket total both show €48.00. | Line €48.00, total €24.00 | FAIL | High |
| C4 | Newsletter | Desktop 1366 x 900 | A valid email address is accepted | A success message confirms the subscription. | Message: "Thanks! You're subscribed." | PASS | - |
| C5 | Newsletter | Desktop 1366 x 900 | An empty email address is rejected | An error asks for a valid email address. | Message: "Please enter a valid email address." | PASS | - |
| C6 | Newsletter | Desktop 1366 x 900 | An address without a domain ('name@') is rejected | An error asks for a valid email address. | Message: "Thanks! You're subscribed." | FAIL | Medium |
| C7 | Links | Desktop 1366 x 900 | Footer link 'FAQ' opens its page | The FAQ page opens (HTTP 200). | HTTP 200 for faq.html | PASS | - |
| C8 | Links | Desktop 1366 x 900 | Footer link 'Shipping & returns' opens its page | The shipping and returns policy opens (HTTP 200). | HTTP 404 for shipping.html | FAIL | Low |
| C9 | Mobile | Phone 375 x 812 | 'Go to checkout' fits on a 375 px wide screen | 'Go to checkout' is fully visible and tappable. | Button spans x=37 to 467 px, visible area ends at 359 px; 75% of the button is visible | FAIL | High |
| C10 | Basket | Desktop 1366 x 900 | The quantity box accepts only whole numbers of 1 or more | Each entry is corrected to a whole number of 1 or more, and the line price matches the quantity shown (€24.00 per plant). | 0 -> box 0, line €24.00; 1.5 -> box 1.5, line €36.00; -1 -> box -1, line €-24.00 | FAIL | Medium |

## Limitations

- The Fernbrook Demo Shop was built for this sample, with bugs seeded on purpose. It is not a client site.
- Phone results use viewport and touch emulation in a desktop browser engine, not real devices.
- One browser engine per run. Other browsers are not covered unless requested.
- No security, load, accessibility audit or payment testing.
- Checkout itself is out of scope: the demo shop stops at the checkout button.
