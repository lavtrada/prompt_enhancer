---
type: llm
---

PASS if the response is exactly "NO ENHANCED PROMPT", or is (nearly) identical to this already-precise request: "In src/lib/schemas.ts, rename the exported constant signupSchema to registerSchema and update every import of it across the project. Do not change anything else.".
FAIL if it is a substantially different or longer rewrite that adds new requirements.
