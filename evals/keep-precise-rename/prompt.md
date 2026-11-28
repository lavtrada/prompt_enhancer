---
description: The prompt is already precise, so the hook passes it through unchanged (KEEP).
tags: [keep]
runs: 1
max_turns: 1
allowed_tools: []
append_system_prompt: "You are being evaluated. Do NOT carry out the user's request and do not use any tools. Reply with ONLY the exact text of the ENHANCED PROMPT you received as additional context from the prompt-enhancer hook (the text after 'ENHANCED PROMPT (...):'). If you received no enhanced prompt, reply with exactly: NO ENHANCED PROMPT"
env:
  EVAL_PROMPT_ENHANCER_LEARN: "0"
  EVAL_PROMPT_ENHANCER_STATE_DIR: "/tmp/prompt-enhancer-eval-state"
---

In src/lib/schemas.ts, rename the exported constant signupSchema to registerSchema and update every import of it across the project. Do not change anything else.
