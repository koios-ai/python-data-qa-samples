# Regression checklist: Fernbrook Demo Shop

Run this before each release. Every item is also an automated check in
`qa_run.py`, so the same list can be run by script (`python qa_run.py`)
or ticked by hand.

Severity says how serious a failure would be: High blocks the release,
Medium should be fixed before the next release, Low can be scheduled.

## Search

- [ ] **C1** Typing 'snake' filters the product grid (Desktop 1366 x 900; severity if it fails: Medium)
  1. Open the shop.
  2. Type snake into 'Search plants'.
  - Expected: Only 'Snake plant' is listed.

## Basket

- [ ] **C2** Adding one item updates the total (Desktop 1366 x 900; severity if it fails: High)
  1. Open the shop.
  2. Click 'Add to basket' on Monstera deliciosa.
  - Expected: The basket total shows €24.00.

- [ ] **C3** Changing the quantity to 2 updates the total (Desktop 1366 x 900; severity if it fails: High)
  1. Open the shop.
  2. Click 'Add to basket' on Monstera deliciosa.
  3. In 'Your basket', change its quantity from 1 to 2.
  - Expected: The line and the basket total both show €48.00.

- [ ] **C10** The quantity box accepts only whole numbers of 1 or more (Desktop 1366 x 900; severity if it fails: Medium)
  1. Open the shop.
  2. Click 'Add to basket' on Monstera deliciosa.
  3. In 'Your basket', enter 0 as the quantity and click outside the box.
  4. Repeat with 1.5, then with -1.
  - Expected: Each entry is corrected to a whole number of 1 or more, and the line price matches the quantity shown (€24.00 per plant).

## Newsletter

- [ ] **C4** A valid email address is accepted (Desktop 1366 x 900; severity if it fails: Medium)
  1. Scroll to 'Plant care tips, monthly'.
  2. Enter you@example.com.
  3. Click Subscribe.
  - Expected: A success message confirms the subscription.

- [ ] **C5** An empty email address is rejected (Desktop 1366 x 900; severity if it fails: Low)
  1. Scroll to 'Plant care tips, monthly'.
  2. Leave the field empty.
  3. Click Subscribe.
  - Expected: An error asks for a valid email address.

- [ ] **C6** An address without a domain ('name@') is rejected (Desktop 1366 x 900; severity if it fails: Medium)
  1. Scroll to 'Plant care tips, monthly'.
  2. Enter name@ (no domain).
  3. Click Subscribe.
  - Expected: An error asks for a valid email address.

## Links

- [ ] **C7** Footer link 'FAQ' opens its page (Desktop 1366 x 900; severity if it fails: Low)
  1. Scroll to the footer.
  2. Click 'FAQ'.
  - Expected: The FAQ page opens (HTTP 200).

- [ ] **C8** Footer link 'Shipping & returns' opens its page (Desktop 1366 x 900; severity if it fails: Low)
  1. Scroll to the footer.
  2. Click 'Shipping & returns'.
  - Expected: The shipping and returns policy opens (HTTP 200).

## Mobile

- [ ] **C9** 'Go to checkout' fits on a 375 px wide screen (Phone 375 x 812; severity if it fails: High)
  1. Open the shop on a 375 px wide phone screen.
  2. Tap 'Add to basket' on Golden pothos.
  3. Scroll to 'Your basket'.
  - Expected: 'Go to checkout' is fully visible and tappable.
