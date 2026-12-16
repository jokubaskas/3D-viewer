"""Kelių ir šaligatvių valymo patikra drono nuotraukose (statmenai žemyn).

  1. Kur kelias ir kur šaligatvis – nustatoma iš pačios nuotraukos: SAM 3 (sam3seg.py) pagal tekstą „road“,
     „snow-covered road“, „sidewalk“, „snow-covered sidewalk“; „snow-covered grass“, „snowbank“, „parking lot“ –
     konkurentai: jei jie tą pačią vietą aprašo geriau, ji atmetama. Apsnigto kelio dalys prijungiamos, kai liečia kelią;
     šaligatviu laikomos tik siauros (≤ 5,5 m) juostos netoli kelio – plačios vejos ir aikštės atmetamos;
  2. automobiliai (RF-DETR, tik realaus dydžio dėžutės) išimami – baltas automobilis nėra sniegas;
  3. sniegas – šviesūs, mažai spalvoti plotai (ryškumas normalizuojamas pagal nuotrauką – rūke ir prieblandoje
     taip pat), platesni nei 0,6 m; plonos šviesios linijos kelyje (perėjos, juostos) – ženklinimas, ne sniegas.
Rezultatas – kelio ir šaligatvio nuvalytas plotas (%), ~5 m langeliai (kur nenuvalyta) ir nuotraukos išvada.
"""
from __future__ import annotations

import base64
from typing import Optional

import cv2
import numpy as np

GROUPS = ("road", "sidewalk")
NEGATIVE = ["snow-covered grass", "snowbank", "parking lot"]   # ne kelias ir ne šaligatvis – konkurentai
PROMPTS = ["road", "snow-covered road", "sidewalk", "snow-covered sidewalk"] + NEGATIVE
TILE_M = 5.0          # langelio kraštinė žemėje, m
CLEAR_MAX = 0.15      # langelio sniego dalis: iki – nuvalyta
SNOW_MIN = 0.40       # nuo – nenuvalyta
LINE_W_M = 0.6        # ženklinimo linijos plotis (iki), m – perėjos juostos ~0,5 m
WALK_MAX_W = 5.5      # šaligatvis – ne platesnis, m (platesnis – veja, aikštė)
WALK_NEAR_M = 10.0    # šaligatvis – ne toliau nuo kelio, m
MIN_AREA_M2 = 8.0     # mažesnis paviršiaus plotas nuotraukoje – nevertinamas
# Išvada pagal sniego dalį plote (šaligatviams – šiek tiek laisviau: jų kraštuose dažnai sniego volai)
LIMITS = {"road": (0.06, 0.20), "sidewalk": (0.10, 0.30)}


def _odd(n: float) -> int:
    n = max(3, int(round(n)))
    return n if n % 2 else n + 1


def _disk(r: float):
    r = max(1, int(round(r)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


# ---------------------------------------------------------------------------- kelias ir šaligatvis
def _instances(v) -> list:
    """Aprašymo rezultatas → [(bool kaukė, patikimumas)]. Priima SAM 3 objektų sąrašą [(kaukė, balas)],
    kaukių sąrašą arba vieną bendrą kaukę (balas 1)."""
    if not isinstance(v, (list, tuple)):
        v = [v]
    return [(np.asarray(x[0], bool), float(x[1])) if isinstance(x, tuple) else (np.asarray(x, bool), 1.0) for x in v]


def _wide_frac(m: np.ndarray, r: float):
    """Kiek objekto užima vietos, į kurias telpa r spindulio skritulys (plačios dalys), ir tos dalys."""
    wide = cv2.morphologyEx(m, cv2.MORPH_OPEN, _disk(r))
    return float(wide.sum()) / max(1, int(m.sum())), wide


def _beaten(m: np.ndarray, score: float, rivals: list, cover: float) -> bool:
    """Ar objektą geriau paaiškina kitas aprašymas: konkurentas uždengia ≥ cover jo ploto ir turi didesnį balą."""
    a = max(1, int(m.sum()))
    return any(s > score and float((m & r).sum()) / a >= cover for r, s in rivals)


def surfaces(masks: dict, gsd: float, shape=None):
    """SAM 3 objektai {aprašymas: [(kaukė, balas)]} → kelio ir šaligatvio kaukės (uint8 0/1).

    Aprašymai konkuruoja: apsnigta veja, sniego pylimas ar automobilių aikštelė su didesniu balu tą pačią vietą
    atmeta (iš viršaus apsnigtas šaligatvis ir veja atrodo vienodai – sprendžia, kuris aprašymas tinka geriau);
    „kelio“ objektas, kurį geriau paaiškina „šaligatvis“, laikomas šaligatviu."""
    inst = {k: _instances(v) for k, v in masks.items()}
    shape = shape or next((i[0][0].shape for i in inst.values() if i), (1, 1))
    neg = [x for k in NEGATIVE for x in inst.get(k, [])]
    walk_in = [x for k in ("sidewalk", "snow-covered sidewalk") for x in inst.get(k, [])]
    road = np.zeros(shape, np.uint8)
    walk_from_road = []
    for m, sc in inst.get("road", []):
        if _beaten(m, sc, neg, 0.6):
            continue
        if _beaten(m, sc, walk_in, 0.6):
            walk_from_road.append((m, sc))
            continue
        road |= m.astype(np.uint8)
    r_wide = WALK_MAX_W / 2 / gsd
    if road.any():
        near_road = cv2.dilate(road, _disk(1.0 / gsd)) > 0
        # apsnigtas kelias – tik platus objektas (siauras – greičiau šaligatvis), liečiantis kelią (ne veja toliau)
        for m, sc in inst.get("snow-covered road", []):
            if _beaten(m, sc, neg, 0.6):
                continue
            m = m.astype(np.uint8) & (1 - road)
            if m.sum() and (near_road & (m > 0)).any() and _wide_frac(m, r_wide)[0] >= 0.5:
                road |= m
    road = cv2.morphologyEx(road, cv2.MORPH_CLOSE, _disk(0.5 / gsd))
    walk = np.zeros(shape, np.uint8)
    for m, sc in walk_in + walk_from_road:
        if _beaten(m, sc, neg, 0.5):
            continue  # apsnigta veja / pylimas / aikštelė
        m = m.astype(np.uint8) & (1 - road)
        if not m.sum():
            continue
        frac, wide = _wide_frac(m, r_wide)
        if frac > 0.5:
            continue  # daugiausia platus – veja, aikštė, aikštelė
        walk |= m & (1 - cv2.dilate(wide, _disk(0.5 / gsd)))
    walk = cv2.morphologyEx(walk, cv2.MORPH_OPEN, _disk(0.4 / gsd))
    if not road.any():
        return road, np.zeros_like(walk)
    dist = cv2.distanceTransform(1 - road, cv2.DIST_L2, 5) * gsd
    n, lab, st, _ = cv2.connectedComponentsWithStats(walk)
    if n <= 1:
        return road, walk
    near = np.full(n, np.inf)
    np.minimum.at(near, lab.ravel(), dist.ravel())
    keep = np.zeros(n, bool)
    for i in range(1, n):
        x, y, w, h, a = st[i]
        keep[i] = a * gsd * gsd >= 3 and np.hypot(w, h) * gsd >= 4 and near[i] <= WALK_NEAR_M
    return road, keep[lab].astype(np.uint8)


def _drop_small(m: np.ndarray, min_px: float) -> np.ndarray:
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    keep = np.zeros(n, bool)
    keep[1:] = st[1:, cv2.CC_STAT_AREA] >= min_px
    return keep[lab].astype(np.uint8)


def surfaces_learned(probs: np.ndarray, gsd: float, shape) -> tuple:
    """Išmoktos galvutės (snowlearn) tikimybės (3, G, G: kelias, šaligatvis, kita) → kelio ir šaligatvio kaukės."""
    h, w = shape[:2]
    up = np.stack([cv2.resize(c.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR) for c in probs])
    cls = up.argmax(0)
    road = cv2.morphologyEx((cls == 0).astype(np.uint8), cv2.MORPH_OPEN, _disk(0.3 / gsd))
    walk = cv2.morphologyEx((cls == 1).astype(np.uint8), cv2.MORPH_OPEN, _disk(0.2 / gsd))
    return _drop_small(road, 5 / gsd ** 2), _drop_small(walk, 2 / gsd ** 2)


# ---------------------------------------------------------------------------- sniegas ir ženklinimas
def snow_and_markings(img: np.ndarray, gsd: float, road: Optional[np.ndarray] = None):
    """Sniego ir ženklinimo kaukės (uint8 0/1). Ryškumas normalizuojamas (rūkas, prieblanda)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)
    s, v = hsv[..., 1].astype(np.float32), hsv[..., 2].astype(np.float32)
    lo, hi = np.percentile(v, 2), np.percentile(v, 99.5)
    thr = max(140.0, lo + 0.6 * max(hi - lo, 30.0))
    white = ((v >= thr) & (s <= 60)).astype(np.uint8)
    k = _odd(LINE_W_M / gsd)
    snow = cv2.morphologyEx(white, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    thin = (white & (1 - snow)).astype(np.uint8)
    if road is not None:
        # Tik važiuojamojoje dalyje, toliau nuo jos krašto (bordiūras, sniego volas)
        e = _odd(0.5 / gsd)
        thin &= cv2.erode(road, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (e, e)))
    marks = np.zeros_like(thin)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(thin, connectivity=8)
    if n > 1:
        near_snow = cv2.dilate(snow, np.ones((5, 5), np.uint8))
        touch = np.bincount(lab[near_snow > 0], minlength=n)
        min_len = 1.0 / gsd
        keep = np.zeros(n, bool)
        for i in range(1, n):
            x, y, bw, bh, area = stats[i]
            long_side = float(np.hypot(bw, bh)) if min(bw, bh) > 0.3 * max(bw, bh) else float(max(bw, bh))
            width = area / max(long_side, 1.0)
            # pailga, ≥ 1 m ir ne sniego krūvos pakraštys
            keep[i] = long_side >= min_len and long_side >= 4 * max(1.0, width) and touch[i] < 0.25 * area
        marks = keep[lab].astype(np.uint8)
    return snow, marks


# ---------------------------------------------------------------------------- langeliai ir išvada
def tile_grid(w: int, h: int, gsd: Optional[float]):
    t = int(np.clip(round(TILE_M / gsd), 64, 320)) if gsd else max(64, min(w, h) // 8)
    nx, ny = max(1, int(round(w / t))), max(1, int(round(h / t)))
    xs = np.linspace(0, w, nx + 1).astype(int)
    ys = np.linspace(0, h, ny + 1).astype(int)
    return [(xs[i], ys[j], xs[i + 1] - xs[i], ys[j + 1] - ys[j]) for j in range(ny) for i in range(nx)]


def tile_state(snow_frac: float) -> str:
    return "clear" if snow_frac < CLEAR_MAX else "partial" if snow_frac < SNOW_MIN else "snow"


def summarize(areas: dict, tiles: list) -> dict:
    """areas: {grupė: (paviršiaus px, sniego px, m² vienam px)}."""
    out = {}
    worst = None
    rank = {"ok": 0, "partial": 1, "bad": 2}
    for g in GROUPS:
        px, sn, m2 = areas.get(g, (0, 0, 0.0))
        ts = [t for t in tiles if t["surface"] == g]
        c = {s: sum(1 for t in ts if t["state"] == s) for s in ("clear", "partial", "snow")}
        area = px * m2
        frac = sn / px if px else 0.0
        counted = area >= MIN_AREA_M2
        out[g] = {"tiles": len(ts), **c, "area_m2": round(area, 1), "snow_m2": round(sn * m2, 1),
                  "cleared_pct": round(100.0 * (1 - frac), 1) if counted else None}
        if counted:
            lo, hi = LIMITS[g]
            v = "bad" if frac >= hi else "partial" if frac >= lo else "ok"
            worst = v if worst is None or rank[v] > rank[worst] else worst
    road_clear = [t for t in tiles if t["surface"] == "road" and t["state"] == "clear"]
    out["markings"] = {"road_clear_tiles": len(road_clear), "with_markings": sum(1 for t in road_clear if t["markings"])}
    out["verdict"] = worst or "none"
    return out


def _png_b64(mask: np.ndarray, max_side: int = 800) -> str:
    h, w = mask.shape
    s = min(1.0, max_side / max(h, w))
    m = (mask > 0).astype(np.uint8) * 255
    if s < 1:
        m = cv2.resize(m, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", m)
    return base64.b64encode(buf.tobytes()).decode()


def vehicle_size_ok(box, gsd: float) -> bool:
    """Ar dėžutė realaus transporto priemonės dydžio (iki autobuso / vilkiko ~20 m). Klaidingos didelės dėžutės
    (pvz. žiedo sala) kitaip „išpjautų“ kelią."""
    w, h = (box[2] - box[0]) * gsd, (box[3] - box[1]) * gsd
    return max(w, h) <= 20 and w * h <= 120 and min(w, h) >= 0.8


def analyze(img: np.ndarray, gsd: float, masks: Optional[dict], vehicles: Optional[list] = None,
            surf: Optional[tuple] = None, source: str = "sam3") -> dict:
    """img – RGB; gsd – m/px šio vaizdo; masks – SAM 3 kaukės (PROMPTS); vehicles – automobilių dėžutės [x1, y1, x2, y2];
    surf – jau nustatytos (kelio, šaligatvio) kaukės (išmokta galvutė) vietoj masks."""
    h, w = img.shape[:2]
    road, walk = surf if surf is not None else surfaces(masks, gsd, (h, w))
    veh = np.zeros((h, w), np.uint8)
    pad = 0.3 / gsd
    vehicles = [b for b in vehicles or [] if vehicle_size_ok(b, gsd)]
    for x1, y1, x2, y2 in vehicles:
        cv2.rectangle(veh, (int(x1 - pad), int(y1 - pad)), (int(x2 + pad), int(y2 + pad)), 1, -1)
    road &= 1 - veh
    walk &= 1 - veh
    snow, marks = snow_and_markings(img, gsd, road)
    snow &= road | walk
    marks &= road
    m2 = gsd * gsd
    areas = {"road": (int(road.sum()), int((snow & road).sum()), m2), "sidewalk": (int(walk.sum()), int((snow & walk).sum()), m2)}
    tiles = []
    for x, y, tw, th in tile_grid(w, h, gsd):
        r = int(road[y:y + th, x:x + tw].sum())
        k = int(walk[y:y + th, x:x + tw].sum())
        surf = r + k
        if surf < 0.15 * tw * th:
            continue  # langelyje beveik nėra kelio ar šaligatvio
        g = "road" if r >= k else "sidewalk"
        gm = (road if g == "road" else walk)[y:y + th, x:x + tw]
        gp = max(1, int(gm.sum()))
        sf = float((snow[y:y + th, x:x + tw] & gm).sum()) / gp
        mf = float(marks[y:y + th, x:x + tw].sum()) / max(1, r)
        tiles.append({"x": int(x), "y": int(y), "w": int(tw), "h": int(th), "surface": g, "cover": round(surf / (tw * th), 2),
                      "snow": round(sf, 3), "markings": bool(mf >= 0.003), "state": tile_state(sf)})
    return {
        "width": w, "height": h, "gsd": gsd, "tiles": tiles, "summary": summarize(areas, tiles),
        "source": source, "vehicles": len(vehicles or []),
        "road_mask": _png_b64(road), "walk_mask": _png_b64(walk),
        "snow_mask": _png_b64(snow), "marks_mask": _png_b64(marks),
    }
