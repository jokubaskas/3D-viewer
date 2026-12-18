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


# ---------------------------------------------------------------------------- teritorijos žemėlapis
MAX_ZONES = 3000
MAX_PTS = 5000


def parse_zones(data) -> list:
    """Teritorijos ruožai nuotraukos pikseliais (naršyklė juos perskaičiuoja iš WGS84 pagal nuotraukos GPS):
    [{"id": int ≥ 1, "cls": "road"|"sidewalk", "kind": "line"|"poly", "pts": [[x, y], …], "w": plotis px (linijai)}]."""
    if not isinstance(data, list) or len(data) > MAX_ZONES:
        raise ValueError("zones")
    out = []
    for z in data:
        zid, cls, kind, pts = int(z["id"]), z["cls"], z["kind"], z["pts"]
        if not (1 <= zid < 1_000_000) or cls not in GROUPS or kind not in ("line", "poly") or not isinstance(pts, list):
            raise ValueError("zone")
        if not (2 <= len(pts) <= MAX_PTS) or (kind == "poly" and len(pts) < 3):
            raise ValueError("zone pts")
        p = np.clip(np.asarray(pts, dtype=np.float64).reshape(-1, 2), -1e6, 1e6)
        w = float(z.get("w") or 0) if kind == "line" else 0.0
        if kind == "line" and not (0 < w < 1e5):
            raise ValueError("zone w")
        out.append({"id": zid, "cls": cls, "kind": kind, "pts": p, "w": w})
    return out


def rasterize_zones(zones: list, shape) -> np.ndarray:
    """Ruožai → ruožų numerių žemėlapis (int32, 0 – ne ruožas). Šaligatviai piešiami pirmi – kelias juos uždengia."""
    h, w = shape[:2]
    zmap = np.zeros((h, w), np.int32)
    for cls in ("sidewalk", "road"):
        for z in zones:
            if z["cls"] != cls:
                continue
            p = np.round(z["pts"]).astype(np.int32)
            if z["kind"] == "poly":
                cv2.fillPoly(zmap, [p], int(z["id"]))
            else:
                t = max(1, int(round(z["w"])))
                cv2.polylines(zmap, [p], False, int(z["id"]), thickness=t, lineType=cv2.LINE_8)
                for q in p:  # apvalūs galai ir sandūros
                    cv2.circle(zmap, (int(q[0]), int(q[1])), t // 2, int(z["id"]), -1)
    return zmap


def align_zones(zmap: np.ndarray, road_ids, seen_road: np.ndarray, gsd: float, max_m: float = 4.0,
                angles=(-2.0, -1.0, 0.0, 1.0, 2.0)):
    """GPS / krypties paklaidos ištaisymas: ruožų kelias pastumiamas (±max_m) ir pasukamas (±2°) taip, kad geriausiai
    sutaptų su nuotraukoje matomu keliu (seen_road – SAM 3 ar išmoktos galvutės kelio kaukė). Jei sutapimas
    nepagerėja aiškiai (pvz. kelias apsnigtas ir nematomas) – paliekama pagal GPS."""
    h, w = zmap.shape
    R = np.isin(zmap, list(road_ids)).astype(np.float32)
    S = (seen_road > 0).astype(np.float32)
    info = {"status": "gps", "dx_m": 0.0, "dy_m": 0.0, "rot_deg": 0.0, "iou_gps": None, "iou": None}
    if R.sum() * gsd * gsd < 30 or S.sum() * gsd * gsd < 30:
        info["status"] = "skipped"
        return zmap, info
    k = min(1.0, 400.0 / max(h, w))
    sw, sh = max(1, int(round(w * k))), max(1, int(round(h * k)))
    Rs = cv2.resize(R, (sw, sh), interpolation=cv2.INTER_AREA)
    Ss = cv2.resize(S, (sw, sh), interpolation=cv2.INTER_AREA)
    m = max(1, int(round(max_m / (gsd / k))))
    P, Q = sh + m + 1, sw + m + 1
    G = np.fft.rfft2(Ss, s=(P, Q))
    ss = Ss.sum()
    dys, dxs = np.arange(-m, m + 1), np.arange(-m, m + 1)
    best = None
    iou0 = None
    c = ((sw - 1) / 2, (sh - 1) / 2)
    for ang in angles:
        M = cv2.getRotationMatrix2D(c, ang, 1.0)
        Rr = cv2.warpAffine(Rs, M, (sw, sh), flags=cv2.INTER_LINEAR) if ang else Rs
        C = np.fft.irfft2(np.conj(np.fft.rfft2(Rr, s=(P, Q))) * G, s=(P, Q))   # C[d] = Σ R(x)·S(x + d)
        inter = C[np.ix_(dys % P, dxs % Q)]
        iou = inter / np.maximum(Rr.sum() + ss - inter, 1e-6)
        if ang == 0:
            iou0 = float(iou[m, m])
        j = np.unravel_index(int(np.argmax(iou)), iou.shape)
        if best is None or iou[j] > best[0]:
            best = (float(iou[j]), ang, int(dys[j[0]]), int(dxs[j[1]]))
    info["iou_gps"] = round(iou0, 3)
    iou, ang, dy, dx = best
    if iou < 0.25 or iou - iou0 < 0.02:
        info["iou"] = round(iou0, 3)
        return zmap, info
    M = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), ang, 1.0)
    M[0, 2] += dx / k
    M[1, 2] += dy / k
    out = cv2.warpAffine(zmap.astype(np.float32), M, (w, h), flags=cv2.INTER_NEAREST, borderValue=0).astype(np.int32)
    info.update(status="aligned", dx_m=round(dx / k * gsd, 2), dy_m=round(dy / k * gsd, 2), rot_deg=ang, iou=round(iou, 3))
    return out, info


def zone_surfaces(zmap: np.ndarray, zones: list):
    """Ruožų žemėlapis → (kelio, šaligatvio) kaukės (uint8)."""
    road_ids = [z["id"] for z in zones if z["cls"] == "road"]
    walk_ids = [z["id"] for z in zones if z["cls"] == "sidewalk"]
    return np.isin(zmap, road_ids).astype(np.uint8), np.isin(zmap, walk_ids).astype(np.uint8)


# ---------------------------------------------------------------------------- teritorijos juodraštis
DRAFT_TILE = 1008        # SAM 3 įvesties dydis, px
DRAFT_OVERLAP = 160      # plytelių persidengimas, px (kraštuose atpažįstama prasčiau – imamas vidurys)
DRAFT_MIN_M2 = {"road": 25.0, "sidewalk": 4.0}
DRAFT_EPS_M = 0.3        # kontūro supaprastinimas, m
DRAFT_HOLE_M2 = 6.0      # mažesnės skylės (automobilis, šulinys) užpildomos


def _starts(n: int, tile: int, step: int) -> list:
    if n <= tile:
        return [0]
    return list(range(0, n - tile, step)) + [n - tile]


def draft_windows(w: int, h: int, tile: int = DRAFT_TILE, overlap: int = DRAFT_OVERLAP) -> list:
    """Didelio vaizdo plytelės (x, y, plotis, aukštis) ir kiekvienos „sava“ sritis (x0, y0, x1, y1) – be kraštų
    persidengimo, kad susiūtose kaukėse neliktų plytelių kraštų klaidų."""
    out = []
    xs, ys = _starts(w, tile, tile - overlap), _starts(h, tile, tile - overlap)
    for y in ys:
        for x in xs:
            tw, th = min(tile, w), min(tile, h)
            own = (x if x == 0 else x + overlap // 2, y if y == 0 else y + overlap // 2,
                   x + tw if x + tw >= w else x + tw - overlap // 2, y + th if y + th >= h else y + th - overlap // 2)
            out.append(((x, y, tw, th), own))
    return out


def _bridge(outer, holes) -> list:
    """Skylės (pvz. žiedo sala) sujungiamos su išoriniu kontūru nulinio pločio „pjūviu“ – lieka vienas žiedas
    (redaktorius, GeoJSON ir ruožų rastras dirba su paprastais plotais)."""
    ring = [tuple(map(float, p)) for p in outer]
    for h in holes:
        hp = [tuple(map(float, p)) for p in h]
        R, H = np.array(ring), np.array(hp)
        d = ((R[:, None, :] - H[None, :, :]) ** 2).sum(-1)
        i, j = np.unravel_index(int(d.argmin()), d.shape)
        ring = ring[:i + 1] + hp[j:] + hp[:j + 1] + ring[i:]
    return ring


def mask_polygons(mask: np.ndarray, gsd: float, min_m2: float, eps_m: float = DRAFT_EPS_M,
                  hole_m2: float = DRAFT_HOLE_M2) -> list:
    """Kaukė → plotai [[x, y], …] pikseliais (supaprastinti; skylės prijungtos pjūviu)."""
    cs, hier = cv2.findContours(mask.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is None:
        return []
    hier = hier[0]
    eps = max(1.0, eps_m / gsd)
    out = []
    for i, c in enumerate(cs):
        if hier[i][3] != -1 or cv2.contourArea(c) * gsd * gsd < min_m2:
            continue
        outer = cv2.approxPolyDP(c, eps, True)[:, 0]
        if len(outer) < 3:
            continue
        holes, k = [], hier[i][2]
        while k != -1:
            if cv2.contourArea(cs[k]) * gsd * gsd >= hole_m2:
                hh = cv2.approxPolyDP(cs[k], eps, True)[:, 0]
                if len(hh) >= 3:
                    holes.append(hh)
            k = hier[k][0]
        ring = _bridge(outer, holes)
        if len(ring) > MAX_PTS:
            ring = ring[:: -(-len(ring) // MAX_PTS)]
        out.append([[round(x, 1), round(y, 1)] for x, y in ring])
    return out


def draft_polygons(road: np.ndarray, walk: np.ndarray, gsd: float, exclude: Optional[np.ndarray] = None) -> list:
    """Teritorijos juodraštis: kelio ir šaligatvio kaukės → plotai pikseliais [{cls, pts}].
    exclude – jau nubraižyti ruožai (su 0,5 m atsarga): ten nauji nesiūlomi."""
    road = cv2.morphologyEx(road.astype(np.uint8), cv2.MORPH_CLOSE, _disk(0.8 / gsd))
    walk = cv2.morphologyEx(walk.astype(np.uint8), cv2.MORPH_CLOSE, _disk(0.4 / gsd)) & (1 - road)
    if exclude is not None and exclude.any():
        ex = 1 - cv2.dilate((exclude > 0).astype(np.uint8), _disk(0.5 / gsd))
        road, walk = road & ex, walk & ex
    feats = []
    for cls, m in (("road", road), ("sidewalk", walk)):
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, _disk(0.3 / gsd))
        feats += [{"cls": cls, "pts": p} for p in mask_polygons(m, gsd, DRAFT_MIN_M2[cls])]
    return feats


def vehicle_size_ok(box, gsd: float) -> bool:
    """Ar dėžutė realaus transporto priemonės dydžio (iki autobuso / vilkiko ~20 m). Klaidingos didelės dėžutės
    (pvz. žiedo sala) kitaip „išpjautų“ kelią."""
    w, h = (box[2] - box[0]) * gsd, (box[3] - box[1]) * gsd
    return max(w, h) <= 20 and w * h <= 120 and min(w, h) >= 0.8


def analyze(img: np.ndarray, gsd: float, masks: Optional[dict], vehicles: Optional[list] = None,
            surf: Optional[tuple] = None, source: str = "sam3", zmap: Optional[np.ndarray] = None) -> dict:
    """img – RGB; gsd – m/px šio vaizdo; masks – SAM 3 kaukės (PROMPTS); vehicles – automobilių dėžutės [x1, y1, x2, y2];
    surf – jau nustatytos (kelio, šaligatvio) kaukės (išmokta galvutė, teritorija) vietoj masks;
    zmap – teritorijos ruožų žemėlapis: tada grąžinamas ir kiekvieno ruožo plotas bei sniego plotas."""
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
        **({"zones": zone_stats(zmap, snow, veh, gsd)} if zmap is not None else {}),
    }


def zone_stats(zmap: np.ndarray, snow: np.ndarray, veh: np.ndarray, gsd: float) -> list:
    """Kiekvieno ruožo matomas plotas ir sniego plotas (m²) šioje nuotraukoje (be automobilių)."""
    z = np.where(veh > 0, 0, zmap).ravel()
    n = int(z.max()) + 1 if z.size else 1
    area = np.bincount(z, minlength=n)
    sn = np.bincount(z[snow.ravel() > 0], minlength=n)
    m2 = gsd * gsd
    return [{"id": int(i), "area_m2": round(float(area[i]) * m2, 2), "snow_m2": round(float(sn[i]) * m2, 2)}
            for i in np.flatnonzero(area) if i > 0]
