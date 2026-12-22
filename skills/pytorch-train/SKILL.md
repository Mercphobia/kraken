---
name: pytorch-train
description: PyTorch: datasets, loop, GPU, checkpoints, eval
---

# PyTorch training

## Skeleton

```python
import torch
from torch.utils.data import DataLoader

device = "cuda" if torch.cuda.is_available() else "cpu"
model = Net().to(device)
opt = torch.optim.AdamW(model.parameters(), lr=3e-4)
loss_fn = torch.nn.CrossEntropyLoss()

for epoch in range(epochs):
    model.train()
    for x, y in DataLoader(train_ds, batch_size=64, shuffle=True,
                           num_workers=4):
        x, y = x.to(device), y.to(device)
        loss = loss_fn(model(x), y)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
    model.eval()
    with torch.no_grad():
        ...  # eval on val_ds, metric, print
```

## Good habits

- Set seeds (`torch.manual_seed`), log loss/lr/metric per epoch.
- AMP on GPU: `torch.autocast("cuda")` + `GradScaler`.
- Save/reload: `torch.save({"model": model.state_dict(), "opt":
  opt.state_dict(), "epoch": e}, "ckpt.pt")`; resume from it.
- Data: a `Dataset` returning tensors; normalize inputs; `pin_memory`
  + `non_blocking` for the transfer.
- Overfit one batch first -> loss must go near zero; then scale.

## Output

The training curve (loss down), the checkpoint path, and the eval
metric on the held-out set.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
