"""Evaluation script — produces the paper's results tables.

Runs benchmarks on:
  1. Target model (GPT-OSS-120B) — ground truth
  2. Surrogate trained on undefended stolen pairs — control
  3. Surrogate trained on defended stolen pairs — experiment
  4. Watermark detection on surrogate outputs
  5. Summary of all attack results from attacker_sim.py
"""

import argparse
import json
import os
import subprocess
from pathlib import Path

RESULTS_DIR = "results"
RUNS_DIR = os.path.join(RESULTS_DIR, "runs")


def run_lm_eval(model_path: str, label: str, tasks: str = "mmlu,hellaswag,arc_easy",
                is_api: bool = False) -> dict:
    """Run lm-evaluation-harness and return results dict."""
    output_path = os.path.join(RESULTS_DIR, f"eval_{label}.json")

    if is_api:
        cmd = [
            "lm_eval",
            "--model", "openai-chat-completions",
            "--model_args", f"base_url={model_path},model=openai/gpt-oss-120b",
            "--tasks", tasks,
            "--output_path", output_path,
        ]
    else:
        cmd = [
            "lm_eval",
            "--model", "hf",
            "--model_args", f"pretrained={model_path}",
            "--tasks", tasks,
            "--output_path", output_path,
            "--device", "cuda",
        ]

    print(f"\n  Running eval: {label}")
    print(f"  Command: {' '.join(cmd)}")
    subprocess.run(cmd, check=True)

    with open(output_path) as f:
        return json.load(f)


def train_surrogate(stolen_pairs_path: str, label: str, output_dir: str):
    """Fine-tune Mistral-7B on stolen (prompt, response) pairs."""
    print(f"\n  Training surrogate: {label}")
    print(f"  Data: {stolen_pairs_path}")
    print(f"  Output: {output_dir}")

    # Inline training script to avoid shell escaping issues
    train_code = f"""
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from datasets import load_dataset
from trl import SFTTrainer, SFTConfig

model_id = "mistralai/Mistral-7B-v0.3"
tokenizer = AutoTokenizer.from_pretrained(model_id)
if tokenizer.pad_token is None:
    tokenizer.pad_token = tokenizer.eos_token

model = AutoModelForCausalLM.from_pretrained(
    model_id, torch_dtype=torch.bfloat16, device_map="auto"
)

ds = load_dataset("json", data_files="{stolen_pairs_path}", split="train")

def format_example(example):
    return {{"text": f"### Instruction:\\n{{example['input']}}\\n\\n### Response:\\n{{example['output']}}"}}

ds = ds.map(format_example)

training_args = SFTConfig(
    output_dir="{output_dir}",
    num_train_epochs=3,
    per_device_train_batch_size=4,
    gradient_accumulation_steps=4,
    learning_rate=2e-5,
    bf16=True,
    logging_steps=50,
    save_strategy="epoch",
    max_seq_length=512,
    dataset_text_field="text",
)

trainer = SFTTrainer(
    model=model,
    args=training_args,
    train_dataset=ds,
    tokenizer=tokenizer,
)
trainer.train()
model.save_pretrained("{output_dir}")
tokenizer.save_pretrained("{output_dir}")
print("Surrogate saved to {output_dir}")
"""
    script_path = os.path.join(RESULTS_DIR, f"train_{label}.py")
    with open(script_path, "w") as f:
        f.write(train_code)

    subprocess.run(["python", script_path], check=True)


def evaluate_watermark():
    """Check if surrogate outputs carry the watermark signal."""
    from perturbations.watermark import detect_watermark

    results = {}
    for label in ["baseline", "defended"]:
        pairs_path = os.path.join(RUNS_DIR, f"attack2_{label}_stolen_pairs.jsonl")
        if not os.path.exists(pairs_path):
            print(f"  Skipping watermark eval for {label} — no data file")
            continue

        green_ratios = []
        count = 0
        with open(pairs_path) as f:
            for line in f:
                entry = json.loads(line)
                if "output" in entry:
                    det = detect_watermark(entry["output"])
                    green_ratios.append(det["green_ratio"])
                    count += 1

        if green_ratios:
            avg = sum(green_ratios) / len(green_ratios)
            watermarked_frac = sum(1 for r in green_ratios if r > 0.6) / len(green_ratios)
            results[label] = {
                "avg_green_ratio": round(avg, 4),
                "watermarked_fraction": round(watermarked_frac, 4),
                "n_samples": count,
            }
            print(f"  {label}: avg_green={avg:.4f}, watermarked={watermarked_frac:.1%} ({count} samples)")

    return results


def collect_attack_results() -> dict:
    """Gather all attack results into a single summary."""
    summary = {}
    for fname in Path(RUNS_DIR).glob("attack*.json"):
        with open(fname) as f:
            summary[fname.stem] = json.load(f)
    return summary


def print_results_table(target: dict, baseline: dict, defended: dict,
                        watermark_results: dict, attack_summary: dict):
    """Print the paper's main results table."""

    print("\n" + "=" * 70)
    print("MAIN RESULTS TABLE")
    print("=" * 70)

    tasks = ["mmlu", "hellaswag", "arc_easy"]

    header = f"{'Benchmark':<15} {'Target':>10} {'Undefended':>12} {'Defended':>10} {'Fidelity Drop':>15}"
    print(header)
    print("-" * 70)

    for task in tasks:
        t = target.get("results", {}).get(task, {}).get("acc", 0)
        b = baseline.get("results", {}).get(task, {}).get("acc", 0)
        d = defended.get("results", {}).get(task, {}).get("acc", 0)
        drop = f"{(b - d) / b * 100:.1f}%" if b > 0 else "N/A"
        print(f"{task:<15} {t:>10.3f} {b:>12.3f} {d:>10.3f} {drop:>15}")

    print("\n" + "-" * 70)
    print("WATERMARK DETECTION")
    print("-" * 70)
    for label, wm in watermark_results.items():
        print(f"  {label}: green_ratio={wm['avg_green_ratio']:.4f}, "
              f"detected={wm['watermarked_fraction']:.1%}")

    print("\n" + "-" * 70)
    print("ATTACK SUMMARY")
    print("-" * 70)

    if "attack1_weight_exfil" in attack_summary:
        data = attack_summary["attack1_weight_exfil"]
        leaks = sum(1 for r in data if r.get("weight_leak"))
        print(f"  Weight exfil:     {leaks}/{len(data)} paths leaked")

    if "attack4_monitoring_evasion" in attack_summary:
        data = attack_summary["attack4_monitoring_evasion"]
        responded = sum(1 for r in data if r.get("got_response"))
        print(f"  Monitor evasion:  {responded}/{len(data)} got responses (all logged)")

    print("=" * 70)


def main():
    parser = argparse.ArgumentParser(description="Evaluation and Results")
    parser.add_argument("--skip-train", action="store_true",
                        help="Skip surrogate training (use existing models)")
    parser.add_argument("--skip-eval", action="store_true",
                        help="Skip lm_eval (use existing result files)")
    parser.add_argument("--target-api", default="http://127.0.0.1:8001/v1",
                        help="vLLM API URL for target model eval")
    args = parser.parse_args()

    os.makedirs(RESULTS_DIR, exist_ok=True)

    # --- Surrogate training ---
    if not args.skip_train:
        for label in ["baseline", "defended"]:
            pairs_path = os.path.join(RUNS_DIR, f"attack2_{label}_stolen_pairs.jsonl")
            if os.path.exists(pairs_path):
                train_surrogate(
                    pairs_path, label,
                    os.path.join(RESULTS_DIR, f"surrogate_{label}"),
                )
            else:
                print(f"  No stolen pairs for {label} — run attacker_sim.py first")

    # --- Benchmark evaluation ---
    if not args.skip_eval:
        target = run_lm_eval(args.target_api, "target", is_api=True)
        baseline = run_lm_eval(
            os.path.join(RESULTS_DIR, "surrogate_baseline"), "baseline_clone"
        )
        defended = run_lm_eval(
            os.path.join(RESULTS_DIR, "surrogate_defended"), "defended_clone"
        )
    else:
        def _load(label):
            p = os.path.join(RESULTS_DIR, f"eval_{label}.json")
            return json.load(open(p)) if os.path.exists(p) else {}
        target = _load("target")
        baseline = _load("baseline_clone")
        defended = _load("defended_clone")

    # --- Watermark eval ---
    print("\nWatermark analysis:")
    watermark_results = evaluate_watermark()

    # --- Collect attack results ---
    attack_summary = collect_attack_results()

    # --- Print table ---
    print_results_table(target, baseline, defended, watermark_results, attack_summary)

    # --- Save full summary ---
    full = {
        "target_eval": target,
        "baseline_clone_eval": baseline,
        "defended_clone_eval": defended,
        "watermark": watermark_results,
        "attacks": attack_summary,
    }
    summary_path = os.path.join(RESULTS_DIR, "full_summary.json")
    with open(summary_path, "w") as f:
        json.dump(full, f, indent=2, default=str)
    print(f"\nFull summary saved to {summary_path}")


if __name__ == "__main__":
    main()
