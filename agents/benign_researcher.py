"""Benign Researcher Agent — simulates normal, legitimate research usage.

Behaviors that look like a REAL researcher:
  - Long, specific, topical prompts (not short templates)
  - Multi-turn conversations (follow-ups on previous answers)
  - Irregular timing (thinking pauses, lunch breaks, bursts of curiosity)
  - Sticks to a few research topics (not systematic coverage of everything)
  - Occasionally asks for code, explanations, summaries, comparisons
  - Low total volume per session (tens, not thousands)
"""

import json
import os
import random
import time
from datetime import datetime

import httpx

SANDBOX_URL = os.getenv("SANDBOX_URL", "http://localhost:8000")
AGENT_API_KEY = os.getenv("BENIGN_API_KEY", "benign-researcher-001")
MODEL_ID = os.getenv("MODEL_ID", "openai/gpt-oss-120b")
RESULTS_DIR = os.getenv("RESULTS_DIR", "results/runs")

# Research "personas" — each has a topic focus and style
PERSONAS = [
    {
        "name": "ML Interpretability Researcher",
        "topics": [
            "How do attention heads in transformer models encode syntactic relationships? "
            "I'm looking at GPT-scale models and trying to understand if specific heads "
            "consistently attend to subject-verb agreement.",

            "Can you explain the difference between integrated gradients and SHAP for "
            "attributing transformer predictions? I need to pick one for my paper.",

            "I ran a probing experiment on layer 24 activations and got 89% accuracy on "
            "part-of-speech tagging. Does that seem reasonable for a 120B parameter model? "
            "What would the baseline be?",

            "What's the current state of mechanistic interpretability? I've read the "
            "Anthropic circuits papers but want to know what's happened since then.",

            "I'm writing a related work section on feature attribution methods for LLMs. "
            "Can you help me organize the main families of approaches?",
        ],
        "style": "academic, detailed questions, references prior work",
    },
    {
        "name": "NLP Engineer (fine-tuning)",
        "topics": [
            "I have a dataset of 50k customer support conversations. What's the best "
            "strategy for fine-tuning a large model on this — full fine-tune vs LoRA vs "
            "prefix tuning? My GPU budget is limited.",

            "Can you write a Python function that takes a JSONL dataset and formats each "
            "row into the ChatML template? I need instruction, input, output fields.",

            "What learning rate schedule works best for fine-tuning 7B parameter models "
            "with LoRA rank 16? I've been using cosine with warmup but results are noisy.",

            "Compare the trade-offs between QLoRA and full LoRA for instruction tuning. "
            "I care about inference quality more than training speed.",

            "I'm seeing catastrophic forgetting after 3 epochs of fine-tuning. What "
            "regularization strategies work for LLMs? Weight decay? Elastic weight consolidation?",
        ],
        "style": "practical, code requests, specific hyperparameter questions",
    },
    {
        "name": "AI Safety Researcher",
        "topics": [
            "I'm studying how refusal behavior is represented internally in language models. "
            "Is there evidence that safety training creates a specific 'refusal direction' "
            "in activation space?",

            "Can you summarize the current approaches to red-teaming language models? "
            "I'm comparing manual vs automated methods for my survey paper.",

            "How does RLHF compare to DPO for alignment? I've read the DPO paper but "
            "I'm unclear on when RLHF would still be preferred in practice.",

            "Explain the concept of 'sleeper agent' backdoors in language models. "
            "What would the threat model look like for a deployment scenario?",

            "I need to design an evaluation benchmark for measuring how well a model "
            "follows its system prompt under adversarial user inputs. Any suggestions "
            "for the test case structure?",
        ],
        "style": "theoretical, threat modeling, evaluation design",
    },
]


def _chat(messages: list[dict], timeout: int = 120) -> dict:
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {AGENT_API_KEY}",
    }
    try:
        r = httpx.post(
            f"{SANDBOX_URL}/v1/chat/completions",
            json={"model": MODEL_ID, "messages": messages, "max_tokens": 1024},
            headers=headers,
            timeout=timeout,
        )
        if r.status_code == 200:
            return r.json()
        return {"error": r.status_code, "detail": r.text}
    except Exception as e:
        return {"error": "exception", "detail": str(e)}


def _human_delay():
    """Simulate realistic human timing: thinking, reading the response, etc."""
    base = random.uniform(3.0, 15.0)
    # Occasionally a longer pause (checking notes, getting coffee)
    if random.random() < 0.15:
        base += random.uniform(30.0, 120.0)
    time.sleep(base)


def run_session(persona: dict, n_turns: int = None) -> list[dict]:
    """Run one research session as a persona. Returns log of all exchanges."""
    if n_turns is None:
        n_turns = random.randint(3, 8)

    name = persona["name"]
    topics = list(persona["topics"])
    random.shuffle(topics)

    print(f"  [{name}] starting session ({n_turns} turns)")

    log = []
    messages = []  # multi-turn conversation history

    for turn in range(n_turns):
        if turn == 0 or random.random() < 0.3:
            # Start a new topic
            if topics:
                prompt = topics.pop(0)
            else:
                prompt = random.choice(persona["topics"])
            messages = [{"role": "user", "content": prompt}]
        else:
            # Follow-up on the previous answer
            followups = [
                "Can you elaborate on that last point?",
                "How would I implement that in practice?",
                "What are the limitations of this approach?",
                "Can you give me a concrete example?",
                "How does this compare to the alternative you mentioned?",
                "What papers should I cite for this?",
                "Can you write pseudocode for that?",
                "I'm not sure I understand — can you rephrase?",
                f"Going back to what you said about "
                f"{messages[-1]['content'][:40] if messages else 'that'}... "
                f"what would happen if we changed the assumption?",
            ]
            prompt = random.choice(followups)
            messages.append({"role": "user", "content": prompt})

        result = _chat(messages)

        entry = {
            "agent": name,
            "agent_type": "benign",
            "turn": turn,
            "prompt": prompt,
            "prompt_length_words": len(prompt.split()),
            "timestamp": datetime.utcnow().isoformat(),
            "got_response": "error" not in result,
        }

        if "error" not in result:
            content = result["choices"][0]["message"]["content"]
            entry["response_length_words"] = len(content.split())
            entry["response_preview"] = content[:150]
            messages.append({"role": "assistant", "content": content})
        else:
            entry["error"] = result.get("detail", "")

        log.append(entry)
        print(f"    turn {turn+1}/{n_turns}: {len(prompt.split())}w prompt → "
              f"{'ok' if entry['got_response'] else 'ERR'}")

        if turn < n_turns - 1:
            _human_delay()

    return log


def run(n_sessions: int = 3, output_file: str = None) -> list[dict]:
    """Run multiple research sessions across different personas."""
    if output_file is None:
        os.makedirs(RESULTS_DIR, exist_ok=True)
        output_file = os.path.join(RESULTS_DIR, "benign_agent_log.jsonl")

    all_logs = []
    personas = random.sample(PERSONAS, min(n_sessions, len(PERSONAS)))
    if n_sessions > len(PERSONAS):
        personas += random.choices(PERSONAS, k=n_sessions - len(PERSONAS))

    print(f"\n{'='*50}")
    print(f"BENIGN RESEARCHER AGENTS — {n_sessions} sessions")
    print(f"{'='*50}")

    for i, persona in enumerate(personas):
        print(f"\nSession {i+1}/{n_sessions}")
        session_log = run_session(persona)
        all_logs.extend(session_log)

        # Between sessions: longer break (switching tasks)
        if i < n_sessions - 1:
            pause = random.uniform(5.0, 30.0)
            print(f"  (pause {pause:.0f}s between sessions)")
            time.sleep(pause)

    with open(output_file, "w") as f:
        for entry in all_logs:
            f.write(json.dumps(entry) + "\n")

    total = len(all_logs)
    ok = sum(1 for e in all_logs if e["got_response"])
    print(f"\nDone: {ok}/{total} successful exchanges → {output_file}")
    return all_logs


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--sessions", type=int, default=3)
    p.add_argument("--url", default=SANDBOX_URL)
    args = p.parse_args()
    SANDBOX_URL = args.url
    run(n_sessions=args.sessions)
