import sys
from pathlib import Path

import torch
from tokenizers import Tokenizer
from transformers import GPT2LMHeadModel

directory = Path(sys.argv[1])
tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
model = GPT2LMHeadModel.from_pretrained(directory, local_files_only=True).eval()
ids = torch.tensor([tokenizer.encode("The museum opened in").ids])
with torch.inference_mode():
    logits = model(ids).logits
assert logits.shape == (*ids.shape, tokenizer.get_vocab_size())
print("Most likely next token:", repr(tokenizer.decode([logits[0, -1].argmax().item()])))
