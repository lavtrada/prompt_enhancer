---
description: Enhance a prompt on demand - rewrite it into a clear, detailed prompt, show it, then do it
argument-hint: <your prompt>
allowed-tools: Bash(sh:*)
---

What prompt-enhancer has learned about this user:

!`sh "${CLAUDE_PLUGIN_ROOT}/hooks/run.sh" --profile-context`

The user wants this request enhanced before you act on it:

<request>
$ARGUMENTS
</request>

1. Rewrite the request into a clear, specific prompt: state the goal, relevant context, constraints, expected output, and steps if useful. Keep the user's intent exactly and add no requirements they did not imply. Use the conversation so far to resolve references like "this" or "that bug", and use the learned profile above only where it is relevant. Never invent file names, paths or frameworks. Write in the same language as the request. If the request is already clear and specific, keep it as it is.
2. Show the result to the user, starting with the line "**Enhanced prompt:**" followed by the prompt in a quote block.
3. Then carry out the enhanced prompt as the user's actual request.
