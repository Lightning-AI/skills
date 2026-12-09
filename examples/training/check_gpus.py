import os

import torch
import torch.distributed as dist

local_rank = int(os.environ["LOCAL_RANK"])
torch.cuda.set_device(local_rank)
dist.init_process_group("nccl")
workers = torch.ones(1, device=f"cuda:{local_rank}")
dist.all_reduce(workers)
if dist.get_rank() == 0:
    print(f"{int(workers.item())} GPU workers contributed")
dist.destroy_process_group()
