"""The numbers quoted in README.md. Both test files assert against these."""

CHECK_COUNT = 10
SEEDED = {"checks": 10, "passed": 5, "failed": 5, "errors": 0}
SEEDED_BY_SEVERITY = {"High": 2, "Medium": 2, "Low": 1}
# Bug order in the report (most severe first) and the check that found each bug.
BUG_CHECKS = ["C3", "C9", "C6", "C10", "C8"]
BUG_SEVERITY = {"C3": "High", "C9": "High", "C6": "Medium", "C10": "Medium", "C8": "Low"}
CHECKOUT_VISIBLE = "75% of the button is visible"
FIXED = {"checks": 10, "passed": 10, "failed": 0, "errors": 0}
