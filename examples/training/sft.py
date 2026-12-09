import json
from pathlib import Path

import torch
from datasets import load_dataset
from transformers import AutoTokenizer
from trl import SFTConfig, SFTTrainer

model_id = "HuggingFaceTB/SmolLM2-135M-Instruct"
news = load_dataset("fancyzhx/ag_news", revision="eb185aade064a813bc0b7f42de02595523103ca4")
labels = ["World", "Sports", "Business", "Sci/Tech"]
tokenizer = AutoTokenizer.from_pretrained(model_id)


def as_chat(row):
    instruction = "Choose one label: World, Sports, Business, or Sci/Tech. Reply with the label only."
    return {
        "prompt": [{"role": "user", "content": f"{instruction}\n\n{row['text']}"}],
        "completion": [{"role": "assistant", "content": labels[row["label"]]}],
    }


development = news["train"].shuffle(seed=7).select(range(1152))
development = development.train_test_split(test_size=128, seed=7, stratify_by_column="label")
development = development.map(as_chat, remove_columns=["text", "label"])
trainer = SFTTrainer(
    model=model_id,
    processing_class=tokenizer,
    train_dataset=development["train"],
    eval_dataset=development["test"],
    args=SFTConfig(
        output_dir="sft-run",
        num_train_epochs=2,
        max_length=512,
        completion_only_loss=True,
        per_device_train_batch_size=4,
        per_device_eval_batch_size=4,
        gradient_accumulation_steps=1,
        learning_rate=5e-5,
        bf16=False,
        eval_strategy="epoch",
        save_strategy="epoch",
        save_total_limit=1,
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        greater_is_better=False,
        report_to="none",
    ),
)

test = news["test"].shuffle(seed=31)
test_ids = []
for label_id in range(len(labels)):
    matches = [i for i, label in enumerate(test["label"]) if label == label_id]
    test_ids.extend(matches[:64])
test = test.select(test_ids).map(as_chat, remove_columns=["text", "label"])


@torch.inference_mode()
def score(model):
    model.eval()
    matrix = {desk: dict.fromkeys([*labels, "invalid"], 0) for desk in labels}
    for row in test:
        inputs = tokenizer.apply_chat_template(
            row["prompt"], add_generation_prompt=True, return_tensors="pt", return_dict=True
        ).to(model.device)
        output = model.generate(**inputs, do_sample=False, max_new_tokens=8)
        reply = tokenizer.decode(output[0, inputs.input_ids.size(1) :], skip_special_tokens=True).strip()
        desk = row["completion"][0]["content"]
        matrix[desk][reply if reply in labels else "invalid"] += 1
    return matrix


base = score(trainer.model)
trainer.train()
trainer.save_model("sft-model")
trained = score(trainer.model)
report = {"best_checkpoint": trainer.state.best_model_checkpoint, "base": base, "trained": trained}
Path("sft-model/routing-report.json").write_text(json.dumps(report, indent=2))
for desk in labels:
    print(f"{desk}: {base[desk][desk]} -> {trained[desk][desk]} correct out of 64")
