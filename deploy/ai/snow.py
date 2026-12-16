"""Kelių ir šaligatvių valymo patikra drono nuotraukose (statmenai žemyn).

Nuotrauka dalijama į langelius (~5 × 5 m žemėje). Kiekvienam langeliui:
  * paviršiaus tipas – SigLIP 2 (Apache 2.0) palyginimas su tekstiniais aprašymais: kelias / aikštelė,
    šaligatvis / takas ar kita (stogas, veja, medžiai, automobilis…). Aprašymai apima ir apsnigtus variantus,
    todėl nenukastas kelias vis tiek atpažįstamas kaip kelias;
  * sniegas – pikseliai šviesūs ir beveik bespalviai (HSV); plonos šviesios linijos (kelio ženklinimas,
    perėjos) atskiriamos morfologiniu atvėrimu ir sniegu nelaikomos;
  * ženklinimas – tos plonos linijos (pailgos dalys), matomos nuvalytame kelyje.
Langelis: nuvalyta (< 15 % sniego), iš dalies (15–40 %), nenuvalyta (≥ 40 %). Nuotraukos išvada – pagal kelio ir
šaligatvio langelius.

classify (paviršiaus tipas) perduodamas kaip funkcija – testuose be modelio.
"""
from __future__ import annotations

import base64
from typing import Callable, Optional

import cv2
import numpy as np

SURFACE_PROMPTS = {
    "road": [
        "an aerial top-down photo of an asphalt road",
        "an aerial top-down photo of a street with lane markings",
        "an aerial top-down photo of a snow-covered road",
        "an aerial top-down photo of a parking lot",
        "an aerial top-down photo of a road intersection with a pedestrian crossing",
    ],
    "sidewalk": [
        "an aerial top-down photo of a sidewalk",
        "an aerial top-down photo of a paved pedestrian path",
        "an aerial top-down photo of a snow-covered sidewalk",
        "an aerial top-down photo of paving stones",
    ],
    "other": [
        "an aerial top-down photo of a roof",
        "an aerial top-down photo of grass",
        "an aerial top-down photo of a snow-covered lawn",
        "an aerial top-down photo of trees",
        "an aerial top-down photo of a parked car",
        "an aerial top-down photo of a building",
        "an aerial top-down photo of a snow-covered field",
    ],
}
GROUPS = ("road", "sidewalk")
TILE_M = 5.0          # langelio kraštinė žemėje, m
CLEAR_MAX = 0.15      # sniego dalis: iki – nuvalyta
SNOW_MIN = 0.40       # nuo – nenuvalyta
LINE_W_M = 0.6        # ženklinimo linijos plotis (iki), m – perėjos juostos ~0,5 m


def _odd(n: int) -> int:
    n = max(3, int(round(n)))
    return n if n % 2 else n + 1


def snow_and_markings(img: np.ndarray, gsd: Optional[float]):
    """Sniego ir ženklinimo kaukės (uint8 0/1) visai nuotraukai."""
    hsv = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)
    s, v = hsv[..., 1], hsv[..., 2]
    white = ((v >= 175) & (s <= 45)).astype(np.uint8)
    k = _odd(LINE_W_M / gsd) if gsd else 9
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    snow = cv2.morphologyEx(white, cv2.MORPH_OPEN, ker)
    thin = (white & (1 - snow)).astype(np.uint8)
    # Ženklinimas – tik pailgos plonos dalys (ne sniego krūvų kraštai): ilgis ≥ 4 × plotis, ≥ ~1 m
    marks = np.zeros_like(thin)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(thin, connectivity=8)
    min_len = (1.0 / gsd) if gsd else 25
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        long_side = float(np.hypot(w, h)) if min(w, h) > 0.3 * max(w, h) else float(max(w, h))  # įstriža linija
        width = area / max(long_side, 1.0)
        if long_side >= min_len and long_side >= 4 * max(1.0, width):
            marks[lab == i] = 1
    return snow, marks


def tile_grid(w: int, h: int, gsd: Optional[float]):
    t = int(np.clip(round(TILE_M / gsd), 64, 320)) if gsd else max(64, min(w, h) // 8)
    nx, ny = max(1, int(round(w / t))), max(1, int(round(h / t)))
    xs = np.linspace(0, w, nx + 1).astype(int)
    ys = np.linspace(0, h, ny + 1).astype(int)
    return [(xs[i], ys[j], xs[i + 1] - xs[i], ys[j + 1] - ys[j]) for j in range(ny) for i in range(nx)]


def tile_state(snow_frac: float) -> str:
    return "clear" if snow_frac < CLEAR_MAX else "partial" if snow_frac < SNOW_MIN else "snow"


def summarize(tiles: list) -> dict:
    out = {}
    for g in GROUPS:
        ts = [t for t in tiles if t["surface"] == g]
        c = {s: sum(1 for t in ts if t["state"] == s) for s in ("clear", "partial", "snow")}
        out[g] = {"tiles": len(ts), **c, "cleared_pct": round(100.0 * c["clear"] / len(ts), 1) if ts else None}
    rel = [t for t in tiles if t["surface"] in GROUPS]
    road_clear = [t for t in tiles if t["surface"] == "road" and t["state"] == "clear"]
    marks = sum(1 for t in road_clear if t["markings"])
    out["markings"] = {"road_clear_tiles": len(road_clear), "with_markings": marks}
    if not rel:
        verdict = "none"
    else:
        snow = sum(1 for t in rel if t["state"] == "snow")
        part = sum(1 for t in rel if t["state"] == "partial")
        # Pavienis langelis gali būti baltas automobilis ar šešėlis – išvada tik kai tokių ≥ 10 %
        lim = max(1, 0.1 * len(rel))
        verdict = "bad" if snow >= lim else "partial" if snow + part >= lim else "ok"
    out["verdict"] = verdict
    return out


def _png_b64(mask: np.ndarray, max_side: int = 640) -> str:
    h, w = mask.shape
    s = min(1.0, max_side / max(h, w))
    m = cv2.resize(mask * 255, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA) if s < 1 else mask * 255
    ok, buf = cv2.imencode(".png", m.astype(np.uint8))
    return base64.b64encode(buf.tobytes()).decode()


def analyze(img: np.ndarray, gsd: Optional[float], classify: Callable[[list], list]) -> dict:
    """img – RGB; gsd – m/px (šio vaizdo) arba None; classify(tiles RGB) → [(grupė, tikimybė)]."""
    h, w = img.shape[:2]
    snow, marks = snow_and_markings(img, gsd)
    grid = tile_grid(w, h, gsd)
    crops = [img[y:y + th, x:x + tw] for x, y, tw, th in grid]
    cls = classify(crops)
    tiles = []
    rel_mask = np.zeros((h, w), np.uint8)
    for (x, y, tw, th), (g, p) in zip(grid, cls):
        area = max(1, tw * th)
        sf = float(snow[y:y + th, x:x + tw].sum()) / area
        mf = float(marks[y:y + th, x:x + tw].sum()) / area
        t = {"x": int(x), "y": int(y), "w": int(tw), "h": int(th), "surface": g, "p": round(float(p), 3),
             "snow": round(sf, 3), "markings": bool(mf >= 0.003), "state": tile_state(sf) if g in GROUPS else None}
        if g in GROUPS:
            rel_mask[y:y + th, x:x + tw] = 1
        tiles.append(t)
    return {"width": w, "height": h, "gsd": gsd, "tiles": tiles, "summary": summarize(tiles),
            "snow_mask": _png_b64(snow & rel_mask), "marks_mask": _png_b64(marks & rel_mask)}


def siglip_classifier():
    """Paviršiaus tipas SigLIP 2 modeliu (tas pats kaip automobilio požymiams – įkeliamas vieną kartą)."""
    import vehicle

    labels, prompts = [], []
    for g, ps in SURFACE_PROMPTS.items():
        for p in ps:
            labels.append(g)
            prompts.append(p)

    def classify(crops: list) -> list:
        if not crops:
            return []
        st = vehicle._load()
        torch = st["torch"]
        t = vehicle._text(prompts)
        m = st["model"]
        out = []
        for k in range(0, len(crops), 64):
            f = vehicle.embed(crops[k:k + 64])
            with torch.no_grad():
                lg = f @ t.T * m.logit_scale.exp()
                if getattr(m, "logit_bias", None) is not None:
                    lg = lg + m.logit_bias
                p = torch.softmax(lg, dim=-1).numpy()
            for row in p:
                agg = {g: float(sum(row[i] for i, l in enumerate(labels) if l == g)) for g in SURFACE_PROMPTS}
                best = max(agg, key=agg.get)
                out.append((best, agg[best]))
        return out

    return classify
