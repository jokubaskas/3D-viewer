"""Kelių ir šaligatvių valymo patikra drono nuotraukose (statmenai žemyn).

Kur kelias ir kur šaligatvis – ne spėjama iš vaizdo, o imama iš OpenStreetMap (streets.py, serveryje):
  1. OSM keliai (plotis pagal width / lanes / tipą), šaligatviai ir takai (atskiros linijos, sidewalk=* žymos, plotai)
     perkeliami į nuotrauką pagal jos GPS centrą, kryptį (kameros posūkį) ir GSD → kelio ir šaligatvio kaukės;
  2. GPS / OSM paklaida (keli metrai) ištaisoma: kaukė paslenkama (±4 m) ir pasukama (±2°) taip, kad kelio kraštai
     sutaptų su ryškiausiais nuotraukos kraštais (bordiūras, asfalto ir sniego riba);
  3. automobiliai (RF-DETR) išimami – baltas automobilis nėra sniegas;
  4. sniegas – šviesūs, mažai spalvoti plotai (ryškumas normalizuojamas pagal nuotrauką – rūke ir prieblandoje
     taip pat), platesni nei 0,6 m; plonos šviesios linijos kelyje (perėjos, juostos) – ženklinimas, ne sniegas.
Rezultatas – kelio ir šaligatvio nuvalytas plotas (%), ~5 m langeliai (kur nenuvalyta) ir nuotraukos išvada.
"""
from __future__ import annotations

import base64
import math
from typing import Optional

import cv2
import numpy as np

M_PER_DEG = 111_320.0
GROUPS = ("road", "sidewalk")
TILE_M = 5.0          # langelio kraštinė žemėje, m
CLEAR_MAX = 0.15      # langelio sniego dalis: iki – nuvalyta
SNOW_MIN = 0.40       # nuo – nenuvalyta
LINE_W_M = 0.6        # ženklinimo linijos plotis (iki), m – perėjos juostos ~0,5 m
SIDEWALK_W = 2.0      # sidewalk=* žyma be atskiros linijos – juosta už kelio krašto, m
ALIGN_M = 4.0         # GPS / OSM poslinkio paieška, ± m
ALIGN_DEG = 2         # krypties paieška, ± laipsniai
MIN_AREA_M2 = 8.0     # mažesnis paviršiaus plotas nuotraukoje – nevertinamas
# Išvada pagal sniego dalį plote (šaligatviams – šiek tiek laisviau: jų kraštuose dažnai sniego volai)
LIMITS = {"road": (0.06, 0.20), "sidewalk": (0.10, 0.30)}


def _odd(n: float) -> int:
    n = max(3, int(round(n)))
    return n if n % 2 else n + 1


# ---------------------------------------------------------------------------- geometrija
def to_local(lat, lon, lat0: float, lon0: float):
    """WGS84 → metrai (rytai, šiaurė) nuo nuotraukos centro (kaip naršyklėje, src/snow/geo.js)."""
    lat = np.asarray(lat, np.float64)
    lon = np.asarray(lon, np.float64)
    return np.stack([(lon - lon0) * M_PER_DEG * math.cos(math.radians(lat0)), (lat - lat0) * M_PER_DEG], -1)


def en_to_px(en: np.ndarray, heading: float, gsd: float, w: int, h: int) -> np.ndarray:
    """Metrai (rytai, šiaurė) → nuotraukos pikseliai. heading – nuotraukos viršaus kryptis nuo šiaurės (°)."""
    a = math.radians(heading)
    e, n = en[..., 0], en[..., 1]
    dx = e * math.cos(a) - n * math.sin(a)
    dy = e * math.sin(a) + n * math.cos(a)
    return np.stack([w / 2 + dx / gsd, h / 2 - dy / gsd], -1)


def _xform(px: np.ndarray, w: int, h: int, shift=(0.0, 0.0), rot: float = 0.0) -> np.ndarray:
    """Pataisa: pasukimas apie centrą (°) ir poslinkis (px)."""
    if not rot and not shift[0] and not shift[1]:
        return px
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    x, y = px[..., 0] - w / 2, px[..., 1] - h / 2
    return np.stack([x * c - y * s + w / 2 + shift[0], x * s + y * c + h / 2 + shift[1]], -1)


def surface_masks(w: int, h: int, gsd: float, lat0: float, lon0: float, heading: float, ways: dict,
                  shift=(0.0, 0.0), rot: float = 0.0):
    """OSM keliai / šaligatviai → kaukės (uint8 0/1) nuotraukai w × h."""
    road = np.zeros((h, w), np.uint8)
    walk = np.zeros((h, w), np.uint8)
    seg = np.asarray(ways.get("seg", np.zeros((0, 4))), np.float64).reshape(-1, 4)
    if len(seg):
        a = to_local(seg[:, 0], seg[:, 1], lat0, lon0)
        b = to_local(seg[:, 2], seg[:, 3], lat0, lon0)

        def px(en):
            return np.round(_xform(en_to_px(en, heading, gsd, w, h), w, h, shift, rot)).astype(np.int32)

        pa, pb = px(a), px(b)
        cls, width, sw = ways["cls"], ways["width"], ways["sw"]
        # Šaligatviai prie kelio (žyma) – lygiagreti juosta už važiuojamosios dalies krašto
        d = b - a
        ln = np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-6)
        left = np.stack([-d[:, 1], d[:, 0]], -1) / ln  # kairė pagal kelio kryptį (rytai, šiaurė)
        for i in range(len(seg)):
            if cls[i] != 0 or not sw[i]:
                continue
            off = float(width[i]) / 2 + SIDEWALK_W / 2
            for bit, sgn in ((1, 1.0), (2, -1.0)):
                if sw[i] & bit:
                    o = left[i] * off * sgn
                    q1, q2 = px(a[i] + o), px(b[i] + o)
                    cv2.line(walk, tuple(map(int, q1)), tuple(map(int, q2)), 1, max(1, int(round(SIDEWALK_W / gsd))))
        for i in range(len(seg)):
            t = max(1, int(round(float(width[i]) / gsd)))
            cv2.line(road if cls[i] == 0 else walk, tuple(map(int, pa[i])), tuple(map(int, pb[i])), 1, t)
    for c, ll in ways.get("polys", []):
        p = np.round(_xform(en_to_px(to_local(ll[:, 0], ll[:, 1], lat0, lon0), heading, gsd, w, h), w, h, shift, rot))
        cv2.fillPoly(road if c == 0 else walk, [p.astype(np.int32)], 1)
    walk &= 1 - road  # važiuojamoji dalis – pirmenybė (šaligatvio juostos ribos apytikslės)
    return road, walk


def _edge_strength(img: np.ndarray) -> np.ndarray:
    g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 1.2)
    m = cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))
    return m / (float(np.percentile(m, 99)) + 1e-6)


def align(img: np.ndarray, gsd: float, lat0: float, lon0: float, heading: float, ways: dict):
    """GPS / OSM paklaidos taisymas: poslinkis (px, pilna raiška) ir pasukimas (°), kuriems kelio kraštai
    labiausiai sutampa su nuotraukos kraštais. Grąžina (shift, rot, pagerėjimas)."""
    h, w = img.shape[:2]
    f = max(1.0, 0.2 / gsd)  # darbas ~20 cm/px – greita ir atspari smulkmenoms
    ws, hs = max(16, int(w / f)), max(16, int(h / f))
    small = cv2.resize(img, (ws, hs), interpolation=cv2.INTER_AREA)
    sg = gsd * w / ws
    edge = _edge_strength(small)
    road, walk = surface_masks(ws, hs, sg, lat0, lon0, heading, ways)
    surf = road | walk
    k = np.ones((3, 3), np.uint8)
    border = (cv2.dilate(road, k) - cv2.erode(road, k)) | (cv2.dilate(surf, k) - cv2.erode(surf, k))
    ys, xs = np.nonzero(border)
    if len(xs) < 80:
        return (0.0, 0.0), 0.0, 1.0
    R = max(1, int(round(ALIGN_M / sg)))
    scores = []
    base = None
    cx, cy = ws / 2, hs / 2
    for rot in range(-ALIGN_DEG, ALIGN_DEG + 1):
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        rx = (xs - cx) * c - (ys - cy) * s + cx
        ry = (xs - cx) * s + (ys - cy) * c + cy
        for dy in range(-R, R + 1):
            for dx in range(-R, R + 1):
                x = np.round(rx + dx).astype(np.int32)
                y = np.round(ry + dy).astype(np.int32)
                ok = (x >= 0) & (x < ws) & (y >= 0) & (y < hs)
                if ok.sum() < 0.5 * len(xs):
                    continue
                sc = float(edge[y[ok], x[ok]].mean())
                if rot == 0 and dx == 0 and dy == 0:
                    base = sc
                scores.append((sc, dx, dy, rot))
    if not scores:
        return (0.0, 0.0), 0.0, 1.0
    top = max(x[0] for x in scores)
    # Išilgai tiesaus kelio padėtis vaizdu nenusakoma – iš beveik vienodai gerų renkamės artimiausią GPS
    best = min((x for x in scores if x[0] >= 0.97 * top), key=lambda x: (x[1] ** 2 + x[2] ** 2) * sg * sg + (2.0 * x[3]) ** 2)
    if base is None or best[0] <= 0:
        return (0.0, 0.0), 0.0, 1.0
    gain = best[0] / max(base, 1e-6)
    if gain < 1.1:  # nėra aiškiai geresnės padėties – paliekame GPS
        return (0.0, 0.0), 0.0, gain
    return (best[1] * w / ws, best[2] * h / hs), float(best[3]), gain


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


def analyze(img: np.ndarray, gsd: float, lat: float, lon: float, heading: float, ways: dict,
            vehicles: Optional[list] = None, do_align: bool = True) -> dict:
    """img – RGB; gsd – m/px šio vaizdo; lat, lon – nuotraukos centras; heading – viršaus kryptis (°);
    ways – streets.Index.near(); vehicles – automobilių dėžutės [x1, y1, x2, y2] (px)."""
    h, w = img.shape[:2]
    shift, rot, gain = align(img, gsd, lat, lon, heading, ways) if do_align else ((0.0, 0.0), 0.0, 1.0)
    road, walk = surface_masks(w, h, gsd, lat, lon, heading, ways, shift, rot)
    veh = np.zeros((h, w), np.uint8)
    pad = 0.3 / gsd
    for x1, y1, x2, y2 in vehicles or []:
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
        "osm": {"segments": int(len(ways.get("seg", []))), "areas": len(ways.get("polys", [])),
                "shift_m": round(math.hypot(*shift) * gsd, 2), "rot_deg": rot, "align_gain": round(gain, 2),
                "vehicles": len(vehicles or [])},
        "road_mask": _png_b64(road), "walk_mask": _png_b64(walk),
        "snow_mask": _png_b64(snow), "marks_mask": _png_b64(marks),
    }
