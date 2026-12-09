import torch
from autoencoder import Autoencoder

model = Autoencoder.load_from_checkpoint("autoencoder.ckpt", map_location="cpu")
model.eval()
with torch.inference_mode():
    embeddings = model.encoder(torch.randn(3, 16))
print(embeddings.shape)
