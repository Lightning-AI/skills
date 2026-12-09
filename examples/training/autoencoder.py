import lightning as L
import torch
from torch import nn
from torch.utils.data import DataLoader


class Autoencoder(L.LightningModule):
    def __init__(self):
        super().__init__()
        self.encoder = nn.Linear(16, 4)
        self.decoder = nn.Linear(4, 16)

    def training_step(self, batch, batch_idx):
        reconstruction = self.decoder(self.encoder(batch))
        return nn.functional.mse_loss(reconstruction, batch)

    def configure_optimizers(self):
        return torch.optim.Adam(self.parameters(), lr=0.001)


if __name__ == "__main__":
    L.seed_everything(7)
    samples = torch.randn(128, 16)
    trainer = L.Trainer(max_epochs=1, devices="auto")
    trainer.fit(Autoencoder(), train_dataloaders=DataLoader(samples, batch_size=16))
    trainer.save_checkpoint("autoencoder.ckpt")
