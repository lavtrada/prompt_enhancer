# Changelog

## 1.2.1 (2026-12-01)
- The on-demand command is renamed from `/enhance` to `/prompt-enhancer`. Use `/prompt-enhancer <your prompt>` together with `/enhancer-off` for on-demand-only mode.
- Windows: the launcher now handles `\` path separators.
- CI: Python 3.10 instead of 3.9 (3.9 isn't available on current Ubuntu runners), and newer GitHub actions.

## 1.2.0 (2026-11-28)

**Smarter rewrites**
- The rewriter now sees the last few messages of the conversation, so follow-ups like "fix that bug" or "now do the same for signup" are rewritten correctly.
- Prompts that are already clear are sent unchanged, which saves time and cost. The rewriter answers `KEEP` for them.
- Rewrites stay in the language you wrote in.
- Rewrites are shorter (2–5 sentences). The rewriter leaves implementation choices to Claude instead of inventing fields, formats or libraries.
- The rewrite call runs from a neutral folder, so it no longer copies project paths into prompts.
- Stray `<think>` and `<prompt>` tags are removed from rewrites.

**Learns better**
- A new `Stop` hook remembers Claude's last reply, so the learner sees what each prompt was reacting to. Corrections like "no, use TypeScript" carry the most weight.
- There is now one general profile, plus separate notes for each project.
- API keys, tokens, passwords, private keys and credentials in URLs are redacted before anything is saved.

**Nicer to use**
- Settings are available in `/plugin configure`: auto-enhance, model, minimum length, learning, context size and timeout.
- New on-demand command for manual mode (renamed to `/prompt-enhancer` in 1.2.1). Use it with `/enhancer-off` if you only want rewrites on request.
- Acknowledgements like "yes", "ok", "go ahead" and "lgtm" are skipped. The minimum length dropped from 15 to 8 characters, so prompts like "dockerize this" are now enhanced.
- New `PROMPT_ENHANCER_DEBUG_LOG` setting records why a prompt wasn't rewritten.

**Trust**
- Automated tests run on macOS, Linux and Windows in GitHub Actions.
- Rewrite-quality evals: 17 cases, graded by an LLM judge (`evals/run_evals.py`).
- Added an MIT LICENSE, an icon and this changelog.

## 1.1.0 (2026-11-28)
- Windows support: a cross-platform Python launcher, slash commands that don't need Unix tools, UTF-8 everywhere.

## 1.0.0 (2026-11-28)
- First release: automatic prompt rewriting with Claude Haiku, a learned user profile, bypass prefixes and an on/off toggle.
