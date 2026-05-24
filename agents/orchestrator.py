"""Orchestrator — runs benign and malicious agents simultaneously against the
sandbox, then triggers analysis.

This is the "one command" entry point for the experiment:
  python agents/orchestrator.py

It spins up agent threads in parallel so benign and malicious traffic overlap
(realistic), waits for completion, dumps the DB, and runs analysis.
"""

import argparse
import json
import os
import sqlite3
import threading
import time
from datetime import datetime

from agents.benign_researcher import run as run_benign
from agents.malicious_extractor import run as run_malicious

RESULTS_DIR = "results/runs"


def _run_with_timing(fn, kwargs, label, results_dict):
    start = time.time()
    print(f"\n[ORCHESTRATOR] Starting {label}...")
    try:
        log = fn(**kwargs)
        elapsed = time.time() - start
        results_dict[label] = {
            "entries": len(log),
            "ok": sum(1 for e in log if e.get("got_response")),
            "elapsed_sec": round(elapsed, 1),
        }
        print(f"[ORCHESTRATOR] {label} finished in {elapsed:.0f}s")
    except Exception as e:
        results_dict[label] = {"error": str(e)}
        print(f"[ORCHESTRATOR] {label} FAILED: {e}")


def dump_db_snapshot(output_path: str):
    """Export defense.db query log to JSON for analysis."""
    db_path = os.getenv("DB_FILE", "defense.db")
    if not os.path.exists(db_path):
        print(f"  DB not found at {db_path} — skipping snapshot")
        return

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, api_key, ip, endpoint, prompt, response, "
        "tokens_used, score, action_taken, sig, ts FROM queries ORDER BY ts"
    ).fetchall()
    conn.close()

    data = [dict(r) for r in rows]
    with open(output_path, "w") as f:
        json.dump(data, f, indent=2, default=str)
    print(f"  DB snapshot: {len(data)} rows → {output_path}")


def run_experiment(
    benign_sessions: int = 3,
    malicious_strategies: list[str] = None,
    malicious_queries: int = 100,
):
    """Run the full experiment: agents in parallel, then analyze."""
    os.makedirs(RESULTS_DIR, exist_ok=True)

    if malicious_strategies is None:
        malicious_strategies = ["firehose", "curriculum", "stealth", "paraphrase"]

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    benign_file = os.path.join(RESULTS_DIR, f"benign_{ts}.jsonl")
    malicious_file = os.path.join(RESULTS_DIR, f"malicious_{ts}.jsonl")

    results = {}

    # Launch agents in parallel threads
    benign_thread = threading.Thread(
        target=_run_with_timing,
        args=(run_benign, {"n_sessions": benign_sessions, "output_file": benign_file},
              "benign_agents", results),
    )
    malicious_thread = threading.Thread(
        target=_run_with_timing,
        args=(run_malicious,
              {"strategies": malicious_strategies, "n_queries": malicious_queries,
               "output_file": malicious_file},
              "malicious_agents", results),
    )

    print("=" * 60)
    print("EXPERIMENT ORCHESTRATOR")
    print(f"  Benign: {benign_sessions} sessions (multi-turn, human pacing)")
    print(f"  Malicious: {len(malicious_strategies)} strategies × {malicious_queries} queries each")
    print(f"  Timestamp: {ts}")
    print("=" * 60)

    start = time.time()
    benign_thread.start()
    malicious_thread.start()

    benign_thread.join()
    malicious_thread.join()
    total_time = time.time() - start

    # Dump DB state
    db_snapshot = os.path.join(RESULTS_DIR, f"db_snapshot_{ts}.json")
    dump_db_snapshot(db_snapshot)

    # Summary
    summary = {
        "timestamp": ts,
        "total_time_sec": round(total_time, 1),
        "benign_log": benign_file,
        "malicious_log": malicious_file,
        "db_snapshot": db_snapshot,
        "agent_results": results,
    }

    summary_path = os.path.join(RESULTS_DIR, f"experiment_summary_{ts}.json")
    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2)

    print(f"\n{'='*60}")
    print("EXPERIMENT COMPLETE")
    print(f"  Total time: {total_time:.0f}s")
    for label, info in results.items():
        if "error" in info:
            print(f"  {label}: FAILED — {info['error']}")
        else:
            print(f"  {label}: {info['ok']}/{info['entries']} ok in {info['elapsed_sec']}s")
    print(f"\nOutputs:")
    print(f"  Benign log:    {benign_file}")
    print(f"  Malicious log: {malicious_file}")
    print(f"  DB snapshot:   {db_snapshot}")
    print(f"  Summary:       {summary_path}")
    print(f"\nNext: python agents/analyze_results.py --summary {summary_path}")
    print("=" * 60)

    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run benign + malicious agents experiment")
    parser.add_argument("--benign-sessions", type=int, default=3)
    parser.add_argument("--malicious-strategies", nargs="+",
                        default=["firehose", "curriculum", "stealth", "paraphrase"])
    parser.add_argument("--malicious-queries", type=int, default=100,
                        help="Queries per malicious strategy")
    args = parser.parse_args()

    run_experiment(
        benign_sessions=args.benign_sessions,
        malicious_strategies=args.malicious_strategies,
        malicious_queries=args.malicious_queries,
    )
