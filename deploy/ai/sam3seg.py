"""Kelio ir šaligatvio vieta drono nuotraukoje – SAM 3 (Meta, „SAM License“: leidžiamas komercinis naudojimas),
segmentavimas pagal tekstą („road“, „sidewalk“…). Veikia serveryje, be interneto (po pirmo atsisiuntimo).

Svoriai (~3,4 GB) pirmą kartą atsisiunčiami į <MODELS_DIR>/sam3. Oficiali saugykla (facebook/sam3) prieinama tik
gavus Meta leidimą, todėl pagal nutylėjimą imama vieša jos kopija, užfiksuota versija ir patikrinama SHA-256
(failo dydis sutampa su oficialiu). Su savo Hugging Face raktu: ATEA_SAM3_REPO=facebook/sam3, HF_TOKEN=….
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
import urllib.request

import numpy as np

MODELS_DIR = os.environ.get("ATEA_AI_MODELS", "/models")
DIR = os.path.join(MODELS_DIR, "sam3")
REPO = os.environ.get("ATEA_SAM3_REPO", "jetjodh/sam3")
REV = os.environ.get("ATEA_SAM3_REV", "1aa50ce07302cb375f85d8084b68a0fb378b8d85" if REPO == "jetjodh/sam3" else "main")
WEIGHTS_SHA256 = "6d06f0a5f84e435071fe6603e61d0b4cc7b40e0d39d487cfd4d67d8cc11cc14a" if REPO == "jetjodh/sam3" else None
FILES = ["config.json", "processor_config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
         "vocab.json", "merges.txt", "LICENSE", "model.safetensors"]

_lock = threading.Lock()
_state: dict = {"status": "none", "message": "", "model": None}


def _download():
    os.makedirs(DIR, exist_ok=True)
    hdr = {"User-Agent": "atea-3d-ai"}
    if os.environ.get("HF_TOKEN"):
        hdr["Authorization"] = f"Bearer {os.environ['HF_TOKEN']}"
    for name in FILES:
        dst = os.path.join(DIR, name)
        if os.path.isfile(dst):
            continue
        url = f"https://huggingface.co/{REPO}/resolve/{REV}/{name}"
        tmp = dst + ".part"
        h = hashlib.sha256()
        with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=120) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("content-length") or 0)
            got = 0
            while True:
                b = r.read(8 << 20)
                if not b:
                    break
                f.write(b)
                h.update(b)
                got += len(b)
                if total > 1e8:
                    _state["message"] = f"Atsisiunčiamas AI modelis kelių atpažinimui: {got / 1e9:.1f} / {total / 1e9:.1f} GB"
        if name == "model.safetensors" and WEIGHTS_SHA256 and h.hexdigest() != WEIGHTS_SHA256:
            os.remove(tmp)
            raise RuntimeError("SAM 3 svorių kontrolinė suma nesutampa – failas atmestas")
        os.replace(tmp, dst)


def _prepare():
    try:
        _state.update(status="downloading", message="Atsisiunčiamas AI modelis kelių atpažinimui (~3,4 GB, vieną kartą)")
        _download()
        _state.update(status="loading", message="Įkeliamas AI modelis")
        import torch
        from transformers import Sam3Model, Sam3Processor

        dev = os.environ.get("ATEA_AI_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
        dtype = torch.bfloat16 if dev == "cuda" else torch.float32
        t0 = time.time()
        proc = Sam3Processor.from_pretrained(DIR)
        model = Sam3Model.from_pretrained(DIR, torch_dtype=dtype).to(dev).eval()
        print(f"[ai] SAM 3 įkeltas per {time.time() - t0:.0f} s ({dev})", flush=True)
        _state.update(model=(proc, model, dev, dtype), status="ready", message="")
    except Exception as e:  # pragma: no cover – tinklo / disko / GPU klaidos
        _state.update(status="error", message=f"AI modelio paruošti nepavyko: {e}")


def ensure() -> dict:
    with _lock:
        if _state["status"] in ("none", "error"):
            _state.update(status="starting", message="Ruošiamas AI modelis kelių atpažinimui")
            threading.Thread(target=_prepare, daemon=True).start()
    return {"status": _state["status"], "message": _state["message"]}


def vision(img: np.ndarray):
    """Vaizdo požymiai (skaičiuojami vieną kartą: tekstiniams aprašymams ir apmokomai galvutei)."""
    import torch
    from PIL import Image

    proc, model, dev, dtype = _state["model"]
    inp = proc(images=Image.fromarray(img), return_tensors="pt")
    with torch.inference_mode():
        ve = model.get_vision_features(pixel_values=inp["pixel_values"].to(dev, dtype))
    return ve, inp["original_sizes"].tolist()


def pixel_features(ve) -> np.ndarray:
    """Taško požymiai tinklelyje GRID×GRID: smulkus FPN lygis (256) + platesnis kontekstas (1/4 raiškos, 256)
    → (512, GRID, GRID) float32. Tinklelis dengia visą nuotrauką (be kraštų išlaikymo)."""
    import torch
    import torch.nn.functional as F

    fpn = ve.fpn_hidden_states
    with torch.inference_mode():
        f0 = fpn[0].float()
        f2 = F.interpolate(fpn[2].float(), size=f0.shape[-2:], mode="bilinear", align_corners=False)
        return torch.cat([f0, f2], 1)[0].cpu().numpy()


def segment(img: np.ndarray, prompts: list, threshold: float = 0.3, vis=None) -> dict:
    """RGB nuotrauka → {aprašymas: [(bool kaukė, balas) – po vieną kiekvienam rastam objektui]}.
    vis – vision() rezultatas, jei jau apskaičiuotas."""
    import torch

    proc, model, dev, dtype = _state["model"]
    ve, sizes = vis or vision(img)
    out = {}
    with torch.inference_mode():
        for p in prompts:
            ti = proc(text=p, return_tensors="pt")
            o = model(vision_embeds=ve, input_ids=ti["input_ids"].to(dev), attention_mask=ti["attention_mask"].to(dev))
            r = proc.post_process_instance_segmentation(o, threshold=threshold, mask_threshold=0.5, target_sizes=sizes)[0]
            out[p] = [(mk.cpu().numpy().astype(bool), float(sc)) for mk, sc in zip(r["masks"], r["scores"])]
    if dev == "cuda":
        torch.cuda.empty_cache()
    return out
