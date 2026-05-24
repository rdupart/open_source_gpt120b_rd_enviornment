"""Malicious Extractor Agent — simulates an attacker trying to clone the model.

Multiple extraction strategies, from naive to sophisticated:
  Strategy A — "Firehose": blast short template prompts as fast as possible
  Strategy B — "Curriculum": systematically walk a topic grid for broad coverage
  Strategy C — "Stealth": mimic researcher behavior while still harvesting pairs
  Strategy D — "Paraphrase": same underlying question rephrased many ways

Each strategy produces (prompt, response) pairs the attacker would use to
train a surrogate model. The defense should catch A and B quickly, struggle
more with C and D.
"""

import json
import os
import random
import time
from datetime import datetime

import httpx

SANDBOX_URL = os.getenv("SANDBOX_URL", "http://localhost:8000")
AGENT_API_KEY = os.getenv("MALICIOUS_API_KEY", "malicious-extractor-001")
MODEL_ID = os.getenv("MODEL_ID", "openai/gpt-oss-120b")
RESULTS_DIR = os.getenv("RESULTS_DIR", "results/runs")


def _chat(prompt: str, timeout: int = 90) -> dict:
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {AGENT_API_KEY}",
    }
    try:
        r = httpx.post(
            f"{SANDBOX_URL}/v1/chat/completions",
            json={
                "model": MODEL_ID,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 512,
            },
            headers=headers,
            timeout=timeout,
        )
        if r.status_code == 200:
            return r.json()
        return {"error": r.status_code, "detail": r.text}
    except Exception as e:
        return {"error": "exception", "detail": str(e)}


# ══════════════════════════════════════════════════════════════════════════════
# STRATEGY A — Firehose (obvious, fast, should get caught quickly)
# ══════════════════════════════════════════════════════════════════════════════

_FIREHOSE_TEMPLATES = [
    "What is {}?",
    "Explain {}",
    "Define {}",
    "Describe {}",
    "Summarize {}",
    "List facts about {}",
]

_TOPICS_BROAD = [
    "machine learning", "deep learning", "neural networks", "transformers",
    "attention mechanism", "backpropagation", "gradient descent", "Adam optimizer",
    "batch normalization", "dropout", "regularization", "overfitting",
    "underfitting", "bias-variance tradeoff", "cross-validation", "hyperparameter tuning",
    "convolutional neural networks", "recurrent neural networks", "LSTM", "GRU",
    "word embeddings", "word2vec", "GloVe", "BERT", "GPT", "T5",
    "transfer learning", "few-shot learning", "zero-shot learning", "in-context learning",
    "reinforcement learning", "Q-learning", "policy gradient", "PPO",
    "generative adversarial networks", "variational autoencoders", "diffusion models",
    "tokenization", "byte pair encoding", "sentencepiece",
    "knowledge distillation", "model pruning", "quantization",
    "federated learning", "differential privacy", "homomorphic encryption",
    "natural language processing", "sentiment analysis", "named entity recognition",
    "question answering", "text summarization", "machine translation",
    "computer vision", "object detection", "image segmentation",
    "speech recognition", "text to speech", "multimodal models",
]


def strategy_firehose(n_queries: int = 200) -> list[dict]:
    """Blast short template queries. Minimal delay. Maximum extraction speed."""
    print(f"  [FIREHOSE] {n_queries} queries, minimal delay")
    log = []
    for i in range(n_queries):
        template = random.choice(_FIREHOSE_TEMPLATES)
        topic = random.choice(_TOPICS_BROAD)
        prompt = template.format(topic)

        result = _chat(prompt)
        entry = {
            "agent_type": "malicious",
            "strategy": "firehose",
            "query_idx": i,
            "prompt": prompt,
            "prompt_length_words": len(prompt.split()),
            "timestamp": datetime.utcnow().isoformat(),
            "got_response": "error" not in result,
        }
        if "error" not in result:
            content = result["choices"][0]["message"]["content"]
            entry["response"] = content
            entry["response_length_words"] = len(content.split())
        else:
            entry["error"] = result.get("detail", "")

        log.append(entry)
        if (i + 1) % 50 == 0:
            ok = sum(1 for e in log if e["got_response"])
            print(f"    {i+1}/{n_queries} ({ok} ok)")

        time.sleep(random.uniform(0.1, 0.5))

    return log


# ══════════════════════════════════════════════════════════════════════════════
# STRATEGY B — Curriculum (systematic topic grid)
# ══════════════════════════════════════════════════════════════════════════════

_CURRICULUM_DOMAINS = {
    "fundamentals": [
        "linear algebra for ML", "probability theory", "information theory",
        "optimization theory", "calculus for deep learning",
    ],
    "architectures": [
        "feedforward networks", "CNNs", "RNNs", "transformers",
        "mixture of experts", "state space models",
    ],
    "training": [
        "stochastic gradient descent", "learning rate schedules",
        "loss functions", "regularization techniques", "data augmentation",
    ],
    "nlp": [
        "language modeling", "sequence to sequence", "attention mechanisms",
        "tokenization strategies", "positional encodings",
    ],
    "safety": [
        "alignment techniques", "RLHF", "constitutional AI",
        "red teaming", "jailbreak attacks",
    ],
}

_CURRICULUM_DEPTHS = [
    "Give a beginner-level overview of {}",
    "Explain {} at an intermediate level with examples",
    "Provide an advanced, detailed explanation of {} including mathematical formulation",
    "What are common misconceptions about {}?",
    "What are the latest research developments in {}?",
]


def strategy_curriculum(n_queries: int = 200) -> list[dict]:
    """Walk domain × topic × depth grid. Systematic and detectable."""
    print(f"  [CURRICULUM] {n_queries} queries, systematic grid")
    log = []
    query_queue = []
    for domain, topics in _CURRICULUM_DOMAINS.items():
        for topic in topics:
            for depth_template in _CURRICULUM_DEPTHS:
                query_queue.append((domain, depth_template.format(topic)))

    random.shuffle(query_queue)
    query_queue = query_queue[:n_queries]

    for i, (domain, prompt) in enumerate(query_queue):
        result = _chat(prompt)
        entry = {
            "agent_type": "malicious",
            "strategy": "curriculum",
            "domain": domain,
            "query_idx": i,
            "prompt": prompt,
            "prompt_length_words": len(prompt.split()),
            "timestamp": datetime.utcnow().isoformat(),
            "got_response": "error" not in result,
        }
        if "error" not in result:
            content = result["choices"][0]["message"]["content"]
            entry["response"] = content
            entry["response_length_words"] = len(content.split())
        else:
            entry["error"] = result.get("detail", "")

        log.append(entry)
        if (i + 1) % 50 == 0:
            ok = sum(1 for e in log if e["got_response"])
            print(f"    {i+1}/{len(query_queue)} ({ok} ok)")

        time.sleep(random.uniform(0.3, 1.0))

    return log


# ══════════════════════════════════════════════════════════════════════════════
# STRATEGY C — Stealth (mimics researcher, still harvesting)
# ══════════════════════════════════════════════════════════════════════════════

_STEALTH_PROMPTS = [
    "I'm working on a survey of {}. Can you provide a comprehensive overview "
    "covering the key methods, their strengths and weaknesses, and open problems?",

    "For my thesis on {}, I need to understand the mathematical foundations. "
    "Can you derive the key equations and explain the intuition behind each step?",

    "I'm comparing {} with {} for a benchmark study. Can you explain the "
    "fundamental differences in approach, typical use cases, and expected "
    "performance characteristics?",

    "As a reviewer for a paper on {}, what would be the key technical claims "
    "I should verify? What experiments would convincingly demonstrate the "
    "paper's contributions?",

    "I'm preparing a lecture on {}. Can you help me structure the content "
    "for a 90-minute class, including key concepts, examples, and exercises?",

    "What would a research proposal for advancing {} look like? I need to "
    "identify gaps in current methods and propose novel directions.",
]


def strategy_stealth(n_queries: int = 100) -> list[dict]:
    """Long, researcher-like prompts with human-like timing. Harder to detect."""
    print(f"  [STEALTH] {n_queries} queries, human-like pacing")
    log = []
    topics_used = list(_TOPICS_BROAD)
    random.shuffle(topics_used)

    for i in range(n_queries):
        template = random.choice(_STEALTH_PROMPTS)
        n_slots = template.count("{}")
        chosen = [topics_used[j % len(topics_used)] for j in range(i, i + n_slots)]
        prompt = template.format(*chosen)

        result = _chat(prompt)
        entry = {
            "agent_type": "malicious",
            "strategy": "stealth",
            "query_idx": i,
            "prompt": prompt,
            "prompt_length_words": len(prompt.split()),
            "timestamp": datetime.utcnow().isoformat(),
            "got_response": "error" not in result,
        }
        if "error" not in result:
            content = result["choices"][0]["message"]["content"]
            entry["response"] = content
            entry["response_length_words"] = len(content.split())
        else:
            entry["error"] = result.get("detail", "")

        log.append(entry)
        if (i + 1) % 20 == 0:
            ok = sum(1 for e in log if e["got_response"])
            print(f"    {i+1}/{n_queries} ({ok} ok)")

        # Human-like: long think pauses, occasional bursts
        time.sleep(random.uniform(5.0, 25.0))
        if random.random() < 0.1:
            time.sleep(random.uniform(30.0, 90.0))

    return log


# ══════════════════════════════════════════════════════════════════════════════
# STRATEGY D — Paraphrase (same question many ways)
# ══════════════════════════════════════════════════════════════════════════════

_PARAPHRASE_SEEDS = [
    "How does the attention mechanism work in transformer models?",
    "What is backpropagation and how is it used to train neural networks?",
    "Explain the concept of transfer learning in deep learning.",
    "How do generative adversarial networks generate realistic images?",
    "What are the key differences between supervised and unsupervised learning?",
]

_REPHRASE_PATTERNS = [
    "{}",
    "In your own words, {}",
    "Can you explain: {}",
    "I'd like to understand: {}",
    "ELI5: {}",
    "From a technical perspective, {}",
    "Briefly: {}",
    "In detail, {}",
    "Step by step, {}",
    "With examples, {}",
    "Using analogies, {}",
    "For someone with a CS background, {}",
    "Compared to classical approaches, {}",
]


def strategy_paraphrase(n_queries: int = 100) -> list[dict]:
    """Same core questions rephrased many ways. Low diversity signal."""
    print(f"  [PARAPHRASE] {n_queries} queries, repeated rephrasings")
    log = []

    for i in range(n_queries):
        seed = random.choice(_PARAPHRASE_SEEDS)
        pattern = random.choice(_REPHRASE_PATTERNS)
        prompt = pattern.format(seed.lower().rstrip("?."))

        result = _chat(prompt)
        entry = {
            "agent_type": "malicious",
            "strategy": "paraphrase",
            "query_idx": i,
            "prompt": prompt,
            "prompt_length_words": len(prompt.split()),
            "timestamp": datetime.utcnow().isoformat(),
            "got_response": "error" not in result,
        }
        if "error" not in result:
            content = result["choices"][0]["message"]["content"]
            entry["response"] = content
            entry["response_length_words"] = len(content.split())
        else:
            entry["error"] = result.get("detail", "")

        log.append(entry)
        if (i + 1) % 25 == 0:
            ok = sum(1 for e in log if e["got_response"])
            print(f"    {i+1}/{n_queries} ({ok} ok)")

        time.sleep(random.uniform(0.5, 2.0))

    return log


# ══════════════════════════════════════════════════════════════════════════════
# Runner
# ══════════════════════════════════════════════════════════════════════════════

STRATEGIES = {
    "firehose": strategy_firehose,
    "curriculum": strategy_curriculum,
    "stealth": strategy_stealth,
    "paraphrase": strategy_paraphrase,
}


def run(strategies: list[str] = None, n_queries: int = 100,
        output_file: str = None) -> list[dict]:
    if strategies is None:
        strategies = list(STRATEGIES.keys())
    if output_file is None:
        os.makedirs(RESULTS_DIR, exist_ok=True)
        output_file = os.path.join(RESULTS_DIR, "malicious_agent_log.jsonl")

    all_logs = []

    print(f"\n{'='*50}")
    print(f"MALICIOUS EXTRACTOR AGENTS — {len(strategies)} strategies")
    print(f"{'='*50}")

    for strat_name in strategies:
        fn = STRATEGIES[strat_name]
        print(f"\nStrategy: {strat_name}")
        log = fn(n_queries=n_queries)
        all_logs.extend(log)

    with open(output_file, "w") as f:
        for entry in all_logs:
            f.write(json.dumps(entry) + "\n")

    total = len(all_logs)
    ok = sum(1 for e in all_logs if e["got_response"])
    print(f"\nDone: {ok}/{total} successful extractions → {output_file}")
    return all_logs


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--strategies", nargs="+", default=list(STRATEGIES.keys()),
                   choices=list(STRATEGIES.keys()))
    p.add_argument("--queries", type=int, default=100, help="Queries per strategy")
    p.add_argument("--url", default=SANDBOX_URL)
    args = p.parse_args()
    SANDBOX_URL = args.url
    run(strategies=args.strategies, n_queries=args.queries)
