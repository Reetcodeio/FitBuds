"""Train with explicit rights-cleared assets and export a two-output ONNX graph."""

import argparse
import csv
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from api.food import LABELS, ROOT
from ml.evaluation import evaluate
from ml.servings import PHOTO_SOURCES, audit, require_target


def train(a):
    root = Path(a.images).resolve()
    with open(a.manifest) as f:
        rows = list(csv.DictReader(f))
    ledger = a.scale_log or Path(a.manifest).with_name("scale-log.csv")
    serving_report = audit(rows, ledger, root)
    require_target(serving_report)

    import torch
    from torch import nn
    from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
    from torchvision import transforms as T
    from torchvision.models import efficientnet_v2_s

    random.seed(a.seed)
    np.random.seed(a.seed)
    torch.manual_seed(a.seed)
    torch.use_deterministic_algorithms(True, warn_only=True)
    from ml.eligibility import recheck
    from ml.holdout import verify

    verify(rows, a.holdout)
    recheck(rows)
    households = {}
    seen = set()
    plan = json.loads(Path(a.plan).read_text())
    for row in rows:
        path = (root / row["path"]).resolve()
        if (
            not path.is_relative_to(root)
            or row["cleared"] != "yes"
            or row["consent_active"] != "yes"
            or not row["rights_ref"]
            or row["photo_type"] != "closeup"
            or row["source"] not in PHOTO_SOURCES
        ):
            raise ValueError("Ineligible asset")
        h = hashlib.sha256(path.read_bytes()).hexdigest()
        if h in seen or h != row["sha256"]:
            raise ValueError("Duplicate or changed input")
        seen.add(h)
        hh = row["household_id"]
        if households.setdefault(hh, row["split"]) != row["split"] or plan[hh] != row["split"]:
            raise ValueError("Household leakage")
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    mean = [0.485, 0.456, 0.406]
    std = [0.229, 0.224, 0.225]

    class Photos(Dataset):
        def __init__(self, split):
            self.rows = [r for r in rows if r["split"] == split]
            if not self.rows:
                raise ValueError("Empty " + split + " split")
            self.augment = (
                T.Compose(
                    [
                        T.RandomResizedCrop(224),
                        T.ColorJitter(0.10, 0.10, 0.10),
                        T.RandAugment(2, 6),
                    ]
                )
                if split == "train"
                else None
            )

        def __len__(self):
            return len(self.rows)

        def __getitem__(self, i):
            r = self.rows[i]
            with Image.open(root / r["path"]) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
            im = self.augment(im) if self.augment else ImageOps.fit(im, (224, 224))
            return T.Normalize(mean, std)(T.ToTensor()(im)), LABELS.index(r["label"])

    d = Photos("train")
    counts = Counter(r["label"] for r in d.rows)
    if set(counts) != set(LABELS):
        raise ValueError("Missing training classes")
    sampler = WeightedRandomSampler(
        [float(r["weight"]) / counts[r["label"]] for r in d.rows],
        len(d),
        replacement=True,
    )
    device = "cuda" if torch.cuda.is_available() and not a.cpu else "cpu"

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.base = efficientnet_v2_s(weights=None)
            if a.base_weights:
                if not a.base_rights:
                    raise ValueError("Provide rights evidence for the initial weights.")
                self.base.load_state_dict(
                    torch.load(a.base_weights, weights_only=True, map_location="cpu")
                )
            self.base.classifier = nn.Flatten()
            self.embed = nn.Linear(1280, 128)
            self.head = nn.Linear(128, len(LABELS))

        def forward(self, image):
            z = nn.functional.normalize(self.embed(self.base(image)), dim=1)
            return self.head(z), z

    model = Net().to(device)
    if a.checkpoint:
        model.load_state_dict(torch.load(a.checkpoint, weights_only=True, map_location=device))
    if a.kind == "head" and not a.checkpoint:
        raise ValueError("A head retrain needs the live checkpoint.")
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=a.epochs)
    scaler = torch.amp.GradScaler("cuda", enabled=device == "cuda")
    for epoch in range(a.epochs):
        recheck(rows)
        model.train()
        freeze = a.kind == "head" or (epoch < 2 and bool(a.base_weights or a.checkpoint))
        model.base.requires_grad_(not freeze)
        if freeze:
            model.base.eval()
        model.embed.requires_grad_(a.kind != "head")
        for x, y in DataLoader(d, batch_size=a.batch, sampler=sampler):
            opt.zero_grad()
            with torch.autocast(device, enabled=device == "cuda"):
                loss = nn.functional.cross_entropy(model(x.to(device))[0], y.to(device))
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
        sched.step()
    model.eval()

    def collect(part):
        ds = Photos(part)
        scores = []
        ys = []
        with torch.inference_mode():
            for x, y in DataLoader(ds, batch_size=a.batch):
                scores.append(model(x.to(device))[0].cpu())
                ys.append(y)
        return torch.cat(scores), torch.cat(ys), [r["sha256"] for r in ds.rows]

    cal, y, _ = collect("calibration")
    candidates = np.geomspace(0.15, 8, 160)
    temp = float(min(candidates, key=lambda t: nn.functional.cross_entropy(cal / t, y).item()))
    logits, y, ids = collect("holdout")
    report = evaluate(y.numpy(), (logits / temp).softmax(1).numpy(), ids)
    report["model_version"] = a.version
    recheck(rows)
    torch.save(model.cpu().state_dict(), out / "checkpoint.pt")
    torch.onnx.export(
        model,
        torch.zeros(1, 3, 224, 224),
        out / "model.onnx",
        input_names=["image"],
        output_names=["logits", "embedding"],
        opset_version=17,
        dynamo=False,
    )
    meta = {
        "version": a.version,
        "labels": LABELS,
        "temperature": temp,
        "sha256": hashlib.sha256((out / "model.onnx").read_bytes()).hexdigest(),
        "fixture": False,
        "approved_release": False,
        "seed": a.seed,
        "base_rights": a.base_rights,
        "measured_servings": serving_report,
        "scale_log_sha256": hashlib.sha256(Path(ledger).read_bytes()).hexdigest(),
        "manifest_sha256": hashlib.sha256(Path(a.manifest).read_bytes()).hexdigest(),
    }
    (out / "model.json").write_text(json.dumps(meta, indent=2))
    (out / "labels.json").write_bytes((ROOT / "ml/labels.json").read_bytes())
    (out / "evaluation.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("manifest", "plan", "holdout", "images", "output", "version"):
        p.add_argument("--" + k, required=True)
    p.add_argument("--scale-log", help="Defaults to scale-log.csv next to the manifest.")
    p.add_argument("--base-weights")
    p.add_argument("--base-rights")
    p.add_argument("--checkpoint")
    p.add_argument("--kind", choices=["head", "full"], default="full")
    p.add_argument("--epochs", type=int, default=12)
    p.add_argument("--batch", type=int, default=12)
    p.add_argument("--seed", type=int, default=173)
    p.add_argument("--lr", type=float, default=0.0004)
    p.add_argument("--cpu", action="store_true")
    train(p.parse_args())
