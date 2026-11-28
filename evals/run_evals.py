#!/usr/bin/env python3
"""Measure rewrite quality: run every eval case through the real hook, then
grade the result with an LLM judge (or a regex) using the case's graders.

    python3 evals/run_evals.py                  # all cases
    python3 evals/run_evals.py --tag rewrite    # only one tag
    python3 evals/run_evals.py --case vague-*   # glob on case names
    python3 evals/run_evals.py --runs 3         # average over 3 runs (recommended)
    python3 evals/run_evals.py --judge-model sonnet --threshold 0.9

Cases use the `claude plugin eval` layout (evals/<case>/prompt.md +
graders/*.md). `claude plugin eval` itself can't score this plugin: its sandbox
gives hooks no login, so the hook's own `claude -p` rewrite call fails there.
This runner uses your normal `claude` login instead. Each case costs one
rewrite + one judge call (a few cents in total with haiku).
"""

import argparse
import concurrent.futures as cf
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVALS = os.path.join(ROOT, "evals")
RUN_SH = os.path.join(ROOT, "hooks", "run.sh")
SH = shutil.which("sh") or shutil.which("bash")
HEADER = "ENHANCED PROMPT (follow this as the user's actual request; the raw text above is the original):"
JUDGE_SYSTEM = ("You are a strict grader. Read the rubric and the response. Reply with PASS or FAIL "
                "on the first line, then one short sentence explaining why.")


def parse_md(path):
    text = open(path, encoding="utf-8").read()
    meta, body = {}, text
    m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
    if m:
        body = m.group(2)
        for line in m.group(1).splitlines():
            km = re.match(r"(\w+):\s*(.*)", line)
            if km:
                meta[km.group(1)] = km.group(2).strip()
    return meta, body.strip()


def load_cases(args):
    cases = []
    for name in sorted(os.listdir(EVALS)):
        d = os.path.join(EVALS, name)
        if not os.path.isfile(os.path.join(d, "prompt.md")):
            continue
        if args.case and not fnmatch.fnmatch(name, args.case):
            continue
        meta, prompt = parse_md(os.path.join(d, "prompt.md"))
        if args.tag and args.tag not in meta.get("tags", ""):
            continue
        graders = [parse_md(os.path.join(d, "graders", g))
                   for g in sorted(os.listdir(os.path.join(d, "graders")))]
        cases.append({"name": name, "prompt": prompt, "graders": graders})
    return cases


def enhance(prompt, state_dir):
    env = dict(os.environ, PROMPT_ENHANCER_LEARN="0", PROMPT_ENHANCER_STATE_DIR=state_dir)
    env.pop("PROMPT_ENHANCER_ACTIVE", None)
    payload = json.dumps({"prompt": prompt, "cwd": tempfile.gettempdir(), "session_id": "eval"})
    out = subprocess.run([SH, RUN_SH], input=payload.encode("utf-8"), capture_output=True,
                         env=env, timeout=60).stdout.decode("utf-8").strip()
    if not out:
        return "NO ENHANCED PROMPT"
    ctx = json.loads(out).get("hookSpecificOutput", {}).get("additionalContext", "")
    return ctx.split(HEADER, 1)[1].strip() if HEADER in ctx else "NO ENHANCED PROMPT"


def judge(rubric, response, model, votes=3):
    """Majority of `votes` independent verdicts (like `claude plugin eval`)."""
    with cf.ThreadPoolExecutor(votes) as ex:
        results = list(ex.map(lambda _: judge_once(rubric, response, model), range(votes)))
    passes = sum(ok for ok, _ in results)
    ok = passes * 2 > votes
    why = next((w for good, w in results if good == ok), results[0][1])
    return ok, f"{passes}/{votes} PASS votes: {why}"


def judge_once(rubric, response, model):
    msg = f"<rubric>\n{rubric}\n</rubric>\n\n<response>\n{response}\n</response>"
    env = dict(os.environ, PROMPT_ENHANCER_ACTIVE="1")  # don't enhance the judge's prompt
    r = subprocess.run(["claude", "-p", "--model", model, "--system-prompt", JUDGE_SYSTEM,
                        "--tools", "", "--strict-mcp-config", "--no-session-persistence"],
                       input=msg, capture_output=True, text=True, encoding="utf-8",
                       env=env, timeout=120, cwd=tempfile.gettempdir())
    verdict = (r.stdout or "").strip()
    return verdict.upper().startswith("PASS"), verdict.splitlines()[-1] if verdict else r.stderr.strip()


def run_case(case, args):
    state = tempfile.mkdtemp(prefix="pe-eval-")
    try:
        response = enhance(case["prompt"], state)
    finally:
        shutil.rmtree(state, ignore_errors=True)
    results = []
    for meta, body in case["graders"]:
        if meta.get("type") == "regex":
            pattern = meta.get("pattern", "").strip("'\"")
            results.append((bool(re.search(pattern, response)), f"regex {pattern!r}"))
        elif meta.get("type") == "llm":
            results.append(judge(body, response, args.judge_model))
    return case, response, results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", help="glob on case names")
    ap.add_argument("--tag")
    ap.add_argument("--judge-model", default="haiku")
    ap.add_argument("--threshold", type=float, default=0.8)
    ap.add_argument("-j", "--concurrency", type=int, default=4)
    ap.add_argument("--runs", type=int, default=1,
                    help="run each case N times and average (rewrites vary run to run)")
    ap.add_argument("-v", "--verbose", action="store_true", help="print every rewrite")
    args = ap.parse_args()
    cases = load_cases(args)
    if not cases:
        sys.exit("no cases matched")
    jobs = [c for c in cases for _ in range(args.runs)]
    scores = {}
    with cf.ThreadPoolExecutor(args.concurrency) as ex:
        for case, response, results in ex.map(lambda c: run_case(c, args), jobs):
            ok = all(r[0] for r in results)
            scores.setdefault(case["name"], []).append(ok)
            if args.verbose or not ok:
                print(f"{'PASS' if ok else 'FAIL'}  {case['name']}")
                print("      prompt:   " + case["prompt"][:120])
                print("      rewrite:  " + response.replace("\n", " ")[:400])
                for good, why in results:
                    print(f"      {'ok ' if good else 'BAD'} {why[:200]}")
    print()
    for name in sorted(scores):
        runs = scores[name]
        print(f"{sum(runs)}/{len(runs)}  {name}")
    rate = sum(sum(r) / len(r) for r in scores.values()) / len(scores)
    print(f"\nScore: {rate:.0%} over {len(scores)} cases x {args.runs} run(s), threshold {args.threshold:.0%}")
    sys.exit(0 if rate >= args.threshold else 1)


if __name__ == "__main__":
    main()
