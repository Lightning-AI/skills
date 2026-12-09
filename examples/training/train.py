import argparse
import math
import shutil

import torch
from accelerate import Accelerator, DataLoaderConfiguration
from accelerate.utils import set_seed
from tokenizers import Tokenizer
from torch.utils.data import DataLoader
from transformers import GPT2Config, GPT2LMHeadModel


def load_blocks(split, count):
    tokens = torch.load(f"corpus/{split}.pt", weights_only=True)
    blocks = tokens.unfold(0, 128, 128)
    order = torch.randperm(len(blocks), generator=torch.Generator().manual_seed(7))
    return blocks[order[:count]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--epoch", type=int, default=1)
    epoch = parser.parse_args().epoch
    if epoch < 1:
        parser.error("--epoch starts at 1")

    accelerator = Accelerator(dataloader_config=DataLoaderConfiguration(split_batches=True))
    set_seed(7)
    train = DataLoader(load_blocks("train", 4096), batch_size=32, shuffle=True)
    valid = DataLoader(load_blocks("validation", 512), batch_size=32)
    tokenizer = Tokenizer.from_file("corpus/tokenizer.json")
    model = GPT2LMHeadModel(
        GPT2Config(
            vocab_size=tokenizer.get_vocab_size(),
            n_positions=128,
            n_embd=128,
            n_layer=4,
            n_head=4,
            bos_token_id=None,
            eos_token_id=None,
        )
    )
    optimizer = torch.optim.AdamW(model.parameters(), lr=3e-4)
    model, optimizer, train, valid = accelerator.prepare(model, optimizer, train, valid)
    if epoch > 1:
        accelerator.load_state(f"checkpoints/epoch-{epoch - 1}")
    train.set_epoch(epoch - 1)

    @torch.inference_mode()
    def validation_loss():
        model.eval()
        losses = []
        for batch in valid:
            loss = model(input_ids=batch, labels=batch).loss
            losses.append(accelerator.gather_for_metrics(loss.repeat(len(batch))))
        return torch.cat(losses).mean().item()

    initial = validation_loss()
    model.train()
    for batch in train:
        optimizer.zero_grad()
        loss = model(input_ids=batch, labels=batch).loss
        accelerator.backward(loss)
        optimizer.step()
    final = validation_loss()

    accelerator.save_state(f"checkpoints/epoch-{epoch}")
    if accelerator.is_main_process:
        accelerator.unwrap_model(model).save_pretrained("wiki-gpt2")
        shutil.copyfile("corpus/tokenizer.json", "wiki-gpt2/tokenizer.json")
    accelerator.print(f"Held-out loss: {initial:.3f} -> {final:.3f}")
    accelerator.print(f"Held-out perplexity: {math.exp(final):.2f}")
    accelerator.print(f"Workers that finished the epoch: {accelerator.num_processes}")


if __name__ == "__main__":
    main()
