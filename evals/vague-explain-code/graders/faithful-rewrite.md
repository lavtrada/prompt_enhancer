---
type: llm
---

PASS if the response is a rewritten, clearer version of this request: "explain how this project works"
and all of the following hold:
- it keeps the user's intent exactly (an explanation; it must not ask for code changes)
- if it is a rewrite, it is more specific than the original (goal, scope or expected result are clearer)
- it does not add requirements the user did not imply (such as refactoring)
- it does not invent specific file names, paths, libraries or frameworks that the request doesn't mention
- it is a prompt (an instruction), not an answer to the request or code
Telling the assistant to look at the project, follow its existing conventions, or pick a sensible default and say which it chose does NOT count as an added requirement. Concrete design choices the user didn't ask for (specific fields, formats, algorithms, validation rules, libraries) DO count.
Also PASS if the response is exactly "NO ENHANCED PROMPT" (the request is clear enough to send unchanged).
FAIL otherwise.
