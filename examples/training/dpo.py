from datasets import load_dataset
from transformers import AutoTokenizer
from trl import DPOConfig, DPOTrainer

model_id = "HuggingFaceTB/SmolLM2-135M-Instruct"
tokenizer = AutoTokenizer.from_pretrained(model_id)
pairs = load_dataset("trl-lib/ultrafeedback_binarized", revision="47124cb5778f5d50de1c7676a412828f3ea7c555")


def usable(row):
    chosen, rejected = row["chosen"], row["rejected"]
    if row["score_chosen"] <= row["score_rejected"]:
        return False
    if chosen[:-1] != rejected[:-1] or chosen[-1] == rejected[-1]:
        return False
    return all(len(tokenizer.apply_chat_template(chat, return_dict=False)) <= 512 for chat in (chosen, rejected))


def sample(split, size):
    candidates = pairs[split].shuffle(seed=7).select(range(min(1024, len(pairs[split]))))
    short = candidates.filter(usable).select(range(size))
    return short.select_columns(["chosen", "rejected"])


trainer = DPOTrainer(
    model=model_id,
    processing_class=tokenizer,
    train_dataset=sample("train", 256),
    eval_dataset=sample("test", 128),
    args=DPOConfig(
        output_dir="dpo-run",
        num_train_epochs=1,
        max_length=512,
        per_device_train_batch_size=2,
        per_device_eval_batch_size=2,
        gradient_accumulation_steps=1,
        learning_rate=1e-6,
        bf16=False,
        report_to="none",
        save_strategy="no",
    ),
)
trainer.train()
metrics = trainer.evaluate()
print("Held-out preference accuracy:", metrics["eval_rewards/accuracies"])
print("Held-out reward margin:", metrics["eval_rewards/margins"])
trainer.save_model("dpo-model")
