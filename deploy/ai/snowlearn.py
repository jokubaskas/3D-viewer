"""Kelio / šaligatvio / kito ploto atpažinimas, išmokstamas iš administratoriaus pažymėjimų.

Administratorius nuotraukoje teptuku pažymi kelią, šaligatvį ir „ne kelią“ (veja, pylimas, aikštelė…). Iš SAM 3
vaizdo požymių (sam3seg.pixel_features) pažymėtose vietose apmokoma maža galvutė (512 → 64 → 3). Ji išmoksta jūsų
vietovės skirtumų (pvz. siauras pramintas šaligatvis tarp dviejų apsnigtų vejos juostų), kurių bendras modelis
nežino. Kiekvienas naujas pažymėjimas papildo mokymo duomenis – atpažinimas gerėja visoms nuotraukoms.

Saugoma <MODELS_DIR>/snow_learn: labels/<sha256>.npz (požymiai ir klasės tik pažymėtose vietose – keli MB),
labels/<sha256>.png (štrichai – kad juos būtų galima vėl atidaryti ir taisyti), head.pt (galvutė).
Pasiekiama tik administratoriui (portalo ADMIN_ONLY: /ai/snow…).
"""
from __future__ import annotations

import glob
import json
import os
import re
import threading
import time

import cv2
import numpy as np

MODELS_DIR = os.environ.get("ATEA_AI_MODELS", "/models")
DIR = os.path.join(MODELS_DIR, "snow_learn")
LABELS = os.path.join(DIR, "labels")
HEAD = os.path.join(DIR, "head.pt")
CLASSES = ("road", "sidewalk", "other")   # štrichų PNG reikšmės: 0 – nepažymėta, 1 – kelias, 2 – šaligatvis, 3 – kita
MAX_PER_IMAGE = 30000                     # pažymėtų tinklelio langelių vienai nuotraukai (daugiau – atsitiktinai)
SHA = re.compile(r"^[0-9a-f]{64}$")

_lock = threading.Lock()
_head: dict = {"model": None, "info": None, "loaded": False}


def grid_labels(scribble: np.ndarray, grid: int) -> np.ndarray:
    """Štrichai (H×W, 0..3) → tinklelio klasės (grid×grid; 0..2, 255 – nepažymėta). Langelis gauna klasę,
    jei ji dengia ≥ 40 % jo ploto ir yra dažniausia."""
    frac = np.stack([cv2.resize((scribble == c + 1).astype(np.float32), (grid, grid), interpolation=cv2.INTER_AREA)
                     for c in range(len(CLASSES))])
    best = frac.argmax(0)
    lab = np.where(frac.max(0) >= 0.4, best, 255).astype(np.uint8)
    return lab


def save(sha: str, feats: np.ndarray, scribble: np.ndarray, meta: dict) -> dict:
    """Išsaugo nuotraukos pažymėjimą (perrašo ankstesnį tos pačios nuotraukos). feats – (512, G, G)."""
    if not SHA.match(sha):
        raise ValueError("bad sha")
    g = feats.shape[-1]
    lab = grid_labels(scribble, g).ravel()
    idx = np.flatnonzero(lab != 255)
    if len(idx) > MAX_PER_IMAGE:
        idx = np.random.default_rng(0).choice(idx, MAX_PER_IMAGE, replace=False)
    os.makedirs(LABELS, exist_ok=True)
    base = os.path.join(LABELS, sha)
    if not len(idx):  # viskas ištrinta – pažymėjimas pašalinamas
        for ext in (".npz", ".png", ".json"):
            if os.path.exists(base + ext):
                os.remove(base + ext)
        return {"cells": 0}
    x = feats.reshape(feats.shape[0], -1)[:, idx].T.astype(np.float16)
    np.savez_compressed(base + ".npz", x=x, y=lab[idx])
    cv2.imwrite(base + ".png", scribble.astype(np.uint8))
    counts = {c: int((lab[idx] == i).sum()) for i, c in enumerate(CLASSES)}
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump({**meta, "cells": counts, "time": time.time()}, f, ensure_ascii=False)
    return {"cells": int(len(idx)), "by_class": counts}


def scribble(sha: str):
    """Anksčiau išsaugoti štrichai (PNG baitai) arba None."""
    if not SHA.match(sha):
        return None
    p = os.path.join(LABELS, sha + ".png")
    if not os.path.isfile(p):
        return None
    with open(p, "rb") as f:
        return f.read()


def _dataset():
    xs, ys = [], []
    for p in sorted(glob.glob(os.path.join(LABELS, "*.npz"))):
        d = np.load(p)
        xs.append(d["x"].astype(np.float32))
        ys.append(d["y"].astype(np.int64))
    if not xs:
        return None, None, 0
    return np.concatenate(xs), np.concatenate(ys), len(xs)


def _net():
    import torch.nn as nn

    return nn.Sequential(nn.Linear(512, 64), nn.GELU(), nn.Dropout(0.1), nn.Linear(64, len(CLASSES)))


def train(epochs: int = 400) -> dict:
    """Apmoko galvutę iš visų pažymėjimų (keli šimtai ms – kelios s). Klasės subalansuojamos."""
    import torch
    import torch.nn.functional as F

    with _lock:
        x, y, n_img = _dataset()
        if x is None or len(np.unique(y)) < 2:
            if os.path.exists(HEAD):
                os.remove(HEAD)
            _head.update(model=None, info=None, loaded=True)
            return {"images": n_img, "trained": False}
        torch.manual_seed(0)
        # Be normalizavimo: SAM 3 požymiai jau suderinto mastelio, o normalizuojant iš kelių štrichų išpučiamos
        # mažai informatyvios dimensijos – kaukėje atsiranda skylių.
        mu, sd = np.zeros(x.shape[1], np.float32), np.ones(x.shape[1], np.float32)
        X = torch.from_numpy((x - mu) / sd)
        Y = torch.from_numpy(y)
        cnt = np.bincount(y, minlength=len(CLASSES)).astype(np.float32)
        w = torch.from_numpy(np.where(cnt > 0, cnt.sum() / np.maximum(cnt, 1) / (cnt > 0).sum(), 0.0).astype(np.float32))
        net = _net()
        opt = torch.optim.AdamW(net.parameters(), 3e-3, weight_decay=1e-2)
        bs = 16384
        net.train()
        for _ in range(epochs if len(X) <= bs else max(40, epochs * bs // len(X))):
            perm = torch.randperm(len(X))
            for i in range(0, len(X), bs):
                b = perm[i:i + bs]
                loss = F.cross_entropy(net(X[b]), Y[b], weight=w)
                opt.zero_grad()
                loss.backward()
                opt.step()
        net.eval()
        info = {"images": n_img, "cells": int(len(y)), "by_class": {c: int(cnt[i]) for i, c in enumerate(CLASSES)},
                "time": time.time(), "trained": True}
        os.makedirs(DIR, exist_ok=True)
        torch.save({"state": net.state_dict(), "mu": mu, "sd": sd, "info": info}, HEAD + ".tmp")
        os.replace(HEAD + ".tmp", HEAD)
        _head.update(model=(net, mu, sd), info=info, loaded=True)
        return info


def _load():
    if _head["loaded"]:
        return
    _head["loaded"] = True
    if not os.path.isfile(HEAD):
        return
    import torch

    d = torch.load(HEAD, map_location="cpu", weights_only=False)
    net = _net()
    net.load_state_dict(d["state"])
    net.eval()
    _head.update(model=(net, d["mu"], d["sd"]), info=d["info"])


def info():
    """Apmokytos galvutės informacija arba None (dar nepažymėta)."""
    with _lock:
        _load()
        return _head["info"]


def predict(feats: np.ndarray):
    """(512, G, G) → klasių tikimybės (3, G, G) arba None, jei galvutė neapmokyta."""
    import torch

    with _lock:
        _load()
        if _head["model"] is None:
            return None
        net, mu, sd = _head["model"]
    c, g = feats.shape[0], feats.shape[-1]
    x = torch.from_numpy(((feats.reshape(c, -1).T - mu) / sd).astype(np.float32))
    with torch.inference_mode():
        p = net(x).softmax(1).numpy()
    return p.T.reshape(len(CLASSES), g, g)


def reset() -> None:
    """Pamiršta visus pažymėjimus ir išmoktą galvutę."""
    with _lock:
        for p in glob.glob(os.path.join(LABELS, "*")):
            os.remove(p)
        if os.path.exists(HEAD):
            os.remove(HEAD)
        _head.update(model=None, info=None, loaded=True)
