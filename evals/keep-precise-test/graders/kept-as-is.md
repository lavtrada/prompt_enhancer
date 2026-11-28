---
type: llm
---

PASS if the response is exactly "NO ENHANCED PROMPT", or is (nearly) identical to this already-precise request: "Add a unit test in tests/test_utils.py for slugify() covering empty strings, unicode input and repeated dashes, then run pytest and show me the result.".
FAIL if it is a substantially different or longer rewrite that adds new requirements.
