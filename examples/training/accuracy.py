import torch
from torchmetrics.classification import MulticlassAccuracy

accuracy = MulticlassAccuracy(num_classes=3, average="micro")
accuracy.update(torch.tensor([0, 2, 1]), torch.tensor([0, 2, 1]))
accuracy.update(torch.tensor([1]), torch.tensor([2]))

print(f"Validation accuracy: {accuracy.compute().item():.0%}")
accuracy.reset()
