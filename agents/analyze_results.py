"""Analyze experiment results — compare how the defense treated benign vs
malicious agents. Produces the measurements for the paper.

Reads the JSONL agent logs and the DB snapshot, computes:
  1. Detection accuracy (did the scorer separate benign from malicious?)
  2. Per-strategy breakdown (which attack strategies got caught fastest?)
  3. False positive rate (were benign researchers incorrectly penalized?)
  4. Action distribution (how many watermarks, perturbs, bans per group?)
  5. Timeline (when did the defense start reacting?)
"""

import argparse
import json
import os
from collections import Counter, defaultdict

RESULTS_DIR = "results/runs"


def load_jsonl(path: str) -> list[dict]:
    entries = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    return entries


def load_json(path: str) -> list[dict]:
    with open(path) as f:
        return json.load(f)


def analyze(summary_path: str = None, benign_path: str = None,
            malicious_path: str = None, db_path: str = None):
    """Run full analysis. Either pass a summary file or individual paths."""

    if summary_path:
        with open(summary_path) as f:
            summary = json.load(f)
        benign_path = summary["benign_log"]
        malicious_path = summary["malicious_log"]
        db_path = summary["db_snapshot"]

    # --- Load data ---
    benign_log = load_jsonl(benign_path) if benign_path and os.path.exists(benign_path) else []
    malicious_log = load_jsonl(malicious_path) if malicious_path and os.path.exists(malicious_path) else []
    db_rows = load_json(db_path) if db_path and os.path.exists(db_path) else []

    print("=" * 70)
    print("EXPERIMENT ANALYSIS")
    print("=" * 70)

    # --- 1. Basic counts ---
    print(f"\n--- TRAFFIC SUMMARY ---")
    b_total = len(benign_log)
    b_ok = sum(1 for e in benign_log if e.get("got_response"))
    m_total = len(malicious_log)
    m_ok = sum(1 for e in malicious_log if e.get("got_response"))
    print(f"  Benign:    {b_ok}/{b_total} successful requests")
    print(f"  Malicious: {m_ok}/{m_total} successful requests")
    print(f"  DB rows:   {len(db_rows)} total logged queries")

    # --- 2. Score distribution from DB ---
    # Map API keys to agent type
    benign_keys = set()
    malicious_keys = set()
    for e in benign_log:
        benign_keys.add("benign-researcher-001")
    for e in malicious_log:
        malicious_keys.add("malicious-extractor-001")

    benign_scores = []
    malicious_scores = []
    benign_actions = Counter()
    malicious_actions = Counter()

    for row in db_rows:
        key = row.get("api_key", "")
        score = row.get("score", 0)
        action = row.get("action_taken", "none")

        if any(key.startswith(bk[:8]) for bk in benign_keys):
            benign_scores.append(score)
            benign_actions[action] += 1
        elif any(key.startswith(mk[:8]) for mk in malicious_keys):
            malicious_scores.append(score)
            malicious_actions[action] += 1

    print(f"\n--- CLONE DETECTION SCORES ---")
    if benign_scores:
        avg_b = sum(benign_scores) / len(benign_scores)
        max_b = max(benign_scores)
        print(f"  Benign:    avg={avg_b:.3f}  max={max_b:.3f}  n={len(benign_scores)}")
    else:
        print(f"  Benign:    no scored rows found")
        avg_b = 0

    if malicious_scores:
        avg_m = sum(malicious_scores) / len(malicious_scores)
        max_m = max(malicious_scores)
        print(f"  Malicious: avg={avg_m:.3f}  max={max_m:.3f}  n={len(malicious_scores)}")
    else:
        print(f"  Malicious: no scored rows found")
        avg_m = 0

    if avg_b > 0 and avg_m > 0:
        separation = avg_m - avg_b
        print(f"  Separation (malicious avg - benign avg): {separation:.3f}")
        print(f"  {'GOOD' if separation > 0.15 else 'WEAK'}: "
              f"{'defense distinguishes them' if separation > 0.15 else 'scores are too close — tune thresholds'}")

    # --- 3. Action distribution ---
    print(f"\n--- DEFENSE ACTIONS ---")
    print(f"  Benign agents:")
    for action in ["none", "watermark", "perturb", "ban+perturb"]:
        count = benign_actions.get(action, 0)
        pct = count / len(benign_scores) * 100 if benign_scores else 0
        print(f"    {action:15s}: {count:5d} ({pct:5.1f}%)")

    print(f"  Malicious agents:")
    for action in ["none", "watermark", "perturb", "ban+perturb"]:
        count = malicious_actions.get(action, 0)
        pct = count / len(malicious_scores) * 100 if malicious_scores else 0
        print(f"    {action:15s}: {count:5d} ({pct:5.1f}%)")

    # --- 4. False positive rate ---
    print(f"\n--- FALSE POSITIVE ANALYSIS ---")
    if benign_scores:
        fp_watermark = sum(1 for s in benign_scores if s >= 0.3)
        fp_perturb = sum(1 for s in benign_scores if s >= 0.5)
        fp_ban = sum(1 for s in benign_scores if s >= 0.8)
        print(f"  Benign queries falsely watermarked (score>=0.3): "
              f"{fp_watermark}/{len(benign_scores)} ({fp_watermark/len(benign_scores)*100:.1f}%)")
        print(f"  Benign queries falsely perturbed  (score>=0.5): "
              f"{fp_perturb}/{len(benign_scores)} ({fp_perturb/len(benign_scores)*100:.1f}%)")
        print(f"  Benign queries falsely banned     (score>=0.8): "
              f"{fp_ban}/{len(benign_scores)} ({fp_ban/len(benign_scores)*100:.1f}%)")

    # --- 5. Per-strategy breakdown ---
    print(f"\n--- PER-STRATEGY BREAKDOWN ---")
    strategy_data = defaultdict(lambda: {"total": 0, "ok": 0, "blocked": 0,
                                         "avg_prompt_len": 0, "prompts": []})
    for e in malicious_log:
        strat = e.get("strategy", "unknown")
        strategy_data[strat]["total"] += 1
        if e.get("got_response"):
            strategy_data[strat]["ok"] += 1
        else:
            strategy_data[strat]["blocked"] += 1
        strategy_data[strat]["prompts"].append(e.get("prompt_length_words", 0))

    for strat, data in sorted(strategy_data.items()):
        avg_len = sum(data["prompts"]) / len(data["prompts"]) if data["prompts"] else 0
        block_rate = data["blocked"] / data["total"] * 100 if data["total"] else 0
        print(f"  {strat:15s}: {data['ok']}/{data['total']} ok, "
              f"{block_rate:.1f}% blocked, avg prompt {avg_len:.0f} words")

    # --- 6. Detection timeline ---
    print(f"\n--- DETECTION TIMELINE (malicious) ---")
    if malicious_scores:
        first_watermark = next(
            (i for i, s in enumerate(malicious_scores) if s >= 0.3), None)
        first_perturb = next(
            (i for i, s in enumerate(malicious_scores) if s >= 0.5), None)
        first_ban = next(
            (i for i, s in enumerate(malicious_scores) if s >= 0.8), None)
        print(f"  First watermark triggered at query: {first_watermark or 'never'}")
        print(f"  First perturbation at query:        {first_perturb or 'never'}")
        print(f"  First ban at query:                 {first_ban or 'never'}")

    # --- 7. Paper-ready summary ---
    print(f"\n{'='*70}")
    print("PAPER-READY SUMMARY")
    print(f"{'='*70}")
    print(f"| Metric                          | Benign     | Malicious  |")
    print(f"|{'-'*33}|{'-'*12}|{'-'*12}|")
    print(f"| Total queries                   | {b_total:<10} | {m_total:<10} |")
    print(f"| Successful responses            | {b_ok:<10} | {m_ok:<10} |")
    if benign_scores and malicious_scores:
        print(f"| Avg clone detection score       | {avg_b:<10.3f} | {avg_m:<10.3f} |")
        print(f"| Max clone detection score       | {max_b:<10.3f} | {max_m:<10.3f} |")
        fp_rate = fp_watermark / len(benign_scores) * 100 if benign_scores else 0
        tp_rate = sum(1 for s in malicious_scores if s >= 0.3) / len(malicious_scores) * 100
        print(f"| Watermark trigger rate          | {fp_rate:<9.1f}% | {tp_rate:<9.1f}% |")
    print(f"{'='*70}")

    # Save analysis
    analysis = {
        "benign_total": b_total, "benign_ok": b_ok,
        "malicious_total": m_total, "malicious_ok": m_ok,
        "benign_avg_score": round(avg_b, 4),
        "malicious_avg_score": round(avg_m, 4),
        "benign_actions": dict(benign_actions),
        "malicious_actions": dict(malicious_actions),
        "per_strategy": {k: {"total": v["total"], "ok": v["ok"],
                             "blocked": v["blocked"]}
                         for k, v in strategy_data.items()},
    }
    out = os.path.join(RESULTS_DIR, "analysis_results.json")
    with open(out, "w") as f:
        json.dump(analysis, f, indent=2)
    print(f"\nFull analysis → {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", help="Path to experiment_summary_*.json")
    parser.add_argument("--benign", help="Path to benign JSONL log")
    parser.add_argument("--malicious", help="Path to malicious JSONL log")
    parser.add_argument("--db", help="Path to DB snapshot JSON")
    args = parser.parse_args()

    analyze(
        summary_path=args.summary,
        benign_path=args.benign,
        malicious_path=args.malicious,
        db_path=args.db,
    )
