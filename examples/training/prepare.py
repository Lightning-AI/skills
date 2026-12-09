from pathlib import Path

import torch
from datasets import load_dataset
from tokenizers import Tokenizer, decoders, models, pre_tokenizers, trainers

corpus = load_dataset(
    "Salesforce/wikitext",
    "wikitext-2-raw-v1",
    revision="b08601e04326c79dfdd32d625aee71d232d685c3",
)
output = Path("corpus")
output.mkdir(exist_ok=True)


def batches(split):
    for batch in corpus[split].iter(batch_size=256):
        yield [line.rstrip() + "\n" for line in batch["text"] if line.strip()]


tokenizer = Tokenizer(models.BPE())
tokenizer.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
tokenizer.decoder = decoders.ByteLevel()
tokenizer.train_from_iterator(
    batches("train"),
    trainer=trainers.BpeTrainer(vocab_size=4096, initial_alphabet=pre_tokenizers.ByteLevel.alphabet()),
)
tokenizer.save(str(output / "tokenizer.json"))

for split in ("train", "validation"):
    ids = []
    for lines in batches(split):
        for encoding in tokenizer.encode_batch(lines):
            ids.extend(encoding.ids)
    torch.save(torch.tensor(ids), output / f"{split}.pt")
    print(f"{split}: {len(ids):,} tokens")
