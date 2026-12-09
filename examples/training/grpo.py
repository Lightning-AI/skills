import re
from decimal import Decimal

from datasets import load_dataset
from transformers import set_seed
from trl import GRPOConfig, GRPOTrainer

math_data = load_dataset("openai/gsm8k", "main", revision="740312add88f781978c0658806c59bc2815b9866")


def task(row):
    _, sep, answer = row["answer"].rpartition("####")
    if not sep:
        raise ValueError("Missing reference answer")
    return {
        "prompt": [
            {"role": "system", "content": "Return only the numeric answer to each word problem."},
            {"role": "user", "content": "Two boxes each hold six pens. How many pens are there?"},
            {"role": "assistant", "content": "12"},
            {"role": "user", "content": row["question"]},
        ],
        "target": answer.strip(),
    }


def final_number(line):
    line = line.strip()
    if re.fullmatch(r"-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", line):
        return Decimal(line.replace(",", ""))
    return None


def accuracy_reward(completions, target, **kwargs):
    scores = []
    for reply, reference in zip(completions, target, strict=True):
        text = reply[0]["content"].strip()
        expected = final_number(reference)
        if expected is None:
            raise ValueError(f"Invalid reference number: {reference}")
        predicted = final_number(text)
        scores.append(float(predicted == expected))
    return scores


assert final_number("1,200.0") == final_number("1200")
assert final_number("12,00") is None
assert final_number("12 or 1200") is None

data = math_data.map(task, remove_columns=["question", "answer"])
trainer = GRPOTrainer(
    model="Qwen/Qwen2.5-0.5B-Instruct",
    reward_funcs=accuracy_reward,
    train_dataset=data["train"].shuffle(seed=7),
    eval_dataset=data["test"].shuffle(seed=31).select(range(16)),
    args=GRPOConfig(
        output_dir="grpo-run",
        num_generations=4,
        per_device_train_batch_size=4,
        per_device_eval_batch_size=4,
        gradient_accumulation_steps=1,
        max_completion_length=32,
        max_steps=24,
        learning_rate=1e-6,
        bf16=False,
        logging_steps=1,
        report_to="none",
        save_strategy="no",
    ),
)
set_seed(31)
print("Base sampled reward:", trainer.evaluate()["eval_reward"])
set_seed(7)
trainer.train()
trainer.save_model("grpo-model")
set_seed(31)
print("Trained sampled reward:", trainer.evaluate()["eval_reward"])
