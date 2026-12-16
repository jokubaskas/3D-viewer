"""Gatvės iš OpenStreetMap – tik serveryje (koordinatės niekur nesiunčiamos).

Lietuvos OSM duomenys (Geofabrik, ODbL) vieną kartą atsisiunčiami (~250 MB), iš jų atrenkami keliai, šaligatviai ir
takai su geometrija, pločiu ir pavadinimu, ir įrašomi į kompaktišką rodyklę <MODELS_DIR>/osm/lt_ways_v2.npz:
  * atkarpos (≤ 40 m): klasė (kelias / šaligatvis-takas), plotis (width, lanes arba numatytasis pagal tipą),
    šaligatviai prie kelio (sidewalk=both/left/right – kai jie nebraižyti atskirai), pavadinimas;
  * plotai: area:highway=* ir highway=pedestrian (area=yes) – uždari kontūrai.
Naudojama: gatvės pavadinimas pagal tašką (nearest) ir kelių / šaligatvių kaukė nuotraukai (near → snow.py).
Atnaujinti duomenis: ištrinkite lt_ways_v2.npz – kitą kartą bus sukurta iš naujo.
"""
from __future__ import annotations

import os
import re
import threading
import time
import urllib.request

import numpy as np

MODELS_DIR = os.environ.get("ATEA_AI_MODELS", "/models")
OSM_DIR = os.path.join(MODELS_DIR, "osm")
INDEX = os.path.join(OSM_DIR, "lt_ways_v2.npz")
OLD_INDEX = os.path.join(OSM_DIR, "lt_streets.npz")  # ankstesnė versija (tik pavadinimai) – ištrinama
PBF_URL = os.environ.get("ATEA_OSM_PBF", "https://download.geofabrik.de/europe/lithuania-latest.osm.pbf")
M_PER_DEG = 111_320.0
LAT0 = 55.2  # Lietuvos vidurys – rodyklės metrų mastelis (paieškai; tikslios koordinatės skaičiuojamos snow.py)
SEG_MAX_M = 40.0

ROAD, WALK = 0, 1
# Važiuojamosios dalies plotis (m), kai nėra width / lanes. Dvipusiai keliai (atskiros juostos) – po vieną kryptį.
ROAD_W = {"motorway": 8.0, "trunk": 8.0, "primary": 8.0, "secondary": 7.0, "tertiary": 6.5, "unclassified": 5.5,
          "residential": 5.5, "living_street": 5.0, "service": 3.5, "road": 5.0, "motorway_link": 4.5,
          "trunk_link": 4.5, "primary_link": 4.5, "secondary_link": 4.5, "tertiary_link": 4.5, "busway": 3.5}
WALK_W = {"footway": 2.0, "pedestrian": 5.0, "path": 1.5, "cycleway": 2.0}
SIDEWALK_W = 2.0  # sidewalk=* žyma prie kelio – juosta už važiuojamosios dalies krašto

_lock = threading.Lock()
_state: dict = {"status": "none", "message": "", "index": None}


def _num(v):
    if not v:
        return None
    m = re.match(r"\s*([0-9]+(?:[.,][0-9]+)?)\s*(m|meters?)?\s*$", v)
    return float(m.group(1).replace(",", ".")) if m else None


def way_class(tags: dict):
    """(klasė, plotis m, šaligatviai: 1 – kairėje, 2 – dešinėje) arba None, jei kelias / takas netinka."""
    hw = tags.get("highway")
    if tags.get("area") == "yes":
        return None  # plotas – area_class
    if tags.get("access") in ("private", "no") and hw in ("service", "path"):
        return None
    w = _num(tags.get("width")) or _num(tags.get("est_width"))
    if hw in ROAD_W:
        base = 5.0 if hw == "service" and tags.get("service") == "parking_aisle" else ROAD_W[hw]
        lanes = _num(tags.get("lanes"))
        if not w and lanes:
            w = max(base * 0.6, lanes * 3.25)
        sw = {"both": 3, "left": 1, "right": 2, "yes": 3}.get(tags.get("sidewalk") or tags.get("sidewalk:both") or "", 0)
        if tags.get("sidewalk:left") in ("yes", "both"):
            sw |= 1
        if tags.get("sidewalk:right") in ("yes", "both"):
            sw |= 2
        return ROAD, float(min(w or base, 30.0)), sw
    if hw in WALK_W:
        if hw == "footway" and tags.get("footway") == "crossing":
            return None  # perėja – ant važiuojamosios dalies
        if hw == "path" and tags.get("surface") in ("ground", "dirt", "grass", "sand", "mud", "unpaved"):
            return None
        return WALK, float(min(w or WALK_W[hw], 20.0)), 0
    return None


def area_class(tags: dict):
    ah = tags.get("area:highway")
    if ah in ROAD_W:
        return ROAD
    if ah in WALK_W or (tags.get("highway") == "pedestrian" and tags.get("area") == "yes"):
        return WALK
    return None


def _xy(lat, lon):
    lat = np.asarray(lat, np.float64)
    lon = np.asarray(lon, np.float64)
    return np.stack([lon * M_PER_DEG * np.cos(np.radians(LAT0)), lat * M_PER_DEG], -1)


class Index:
    def __init__(self, seg, cls, width, sw, name_idx, names, poly_ll=None, poly_off=None, poly_cls=None):
        from scipy.spatial import cKDTree
        self.seg = np.asarray(seg, np.float64).reshape(-1, 4)
        self.cls, self.width, self.sw = np.asarray(cls), np.asarray(width, np.float32), np.asarray(sw)
        self.name_idx, self.names = np.asarray(name_idx), list(names)
        self.a = _xy(self.seg[:, 0], self.seg[:, 1])
        self.b = _xy(self.seg[:, 2], self.seg[:, 3])
        self.kd = cKDTree((self.a + self.b) / 2) if len(self.seg) else None
        self.half = float(np.max(np.linalg.norm(self.b - self.a, axis=1)) / 2) if len(self.seg) else 0.0
        self.poly_ll = np.zeros((0, 2)) if poly_ll is None else np.asarray(poly_ll, np.float64).reshape(-1, 2)
        self.poly_off = np.zeros(1, np.int64) if poly_off is None else np.asarray(poly_off, np.int64)
        self.poly_cls = np.zeros(0, np.int8) if poly_cls is None else np.asarray(poly_cls)
        self.pkd, self.prad = None, 0.0
        if len(self.poly_off) > 1:
            cs, rs = [], []
            for i in range(len(self.poly_off) - 1):
                xy = _xy(*self.poly_ll[self.poly_off[i]:self.poly_off[i + 1]].T)
                c = xy.mean(0)
                cs.append(c)
                rs.append(float(np.linalg.norm(xy - c, axis=1).max()))
            self.pkd, self.prad = cKDTree(np.array(cs)), max(rs)

    def nearest(self, lat: float, lon: float, max_m: float = 60.0) -> dict:
        """Artimiausios pavadintos gatvės pavadinimas (pirmiausia – kelio, kitaip – tako)."""
        if self.kd is None:
            return {"street": None, "distance_m": None}
        p = _xy(lat, lon)
        best = {ROAD: None, WALK: None}
        for i in self.kd.query_ball_point(p, max_m + self.half):
            if self.name_idx[i] < 0:
                continue
            a, b = self.a[i], self.b[i]
            d = b - a
            t = float(np.clip(np.dot(p - a, d) / max(float(np.dot(d, d)), 1e-9), 0, 1))
            dist = float(np.linalg.norm(a + t * d - p))
            k = int(self.cls[i])
            if dist <= max_m and (best[k] is None or dist < best[k][1]):
                best[k] = (self.names[self.name_idx[i]], dist)
        r = best[ROAD] or best[WALK]
        return {"street": r[0] if r else None, "distance_m": round(r[1], 1) if r else None}

    def near(self, lat: float, lon: float, radius_m: float) -> dict:
        """Atkarpos ir plotai iki radius_m nuo taško (koordinatės – lat, lon)."""
        p = _xy(lat, lon)
        ids = sorted(self.kd.query_ball_point(p, radius_m + self.half)) if self.kd is not None else []
        polys = []
        if self.pkd is not None:
            for i in self.pkd.query_ball_point(p, radius_m + self.prad):
                polys.append((int(self.poly_cls[i]), self.poly_ll[self.poly_off[i]:self.poly_off[i + 1]]))
        return {"seg": self.seg[ids], "cls": self.cls[ids], "width": self.width[ids], "sw": self.sw[ids], "polys": polys}


def _split(prev, cur):
    """Ilga atkarpa → dalys ≤ SEG_MAX_M (kad paieška pagal vidurio tašką būtų tiksli)."""
    dy = (cur[0] - prev[0]) * M_PER_DEG
    dx = (cur[1] - prev[1]) * M_PER_DEG * np.cos(np.radians(prev[0]))
    n = max(1, int(np.ceil(np.hypot(dx, dy) / SEG_MAX_M)))
    for k in range(n):
        a, b = k / n, (k + 1) / n
        yield (prev[0] + (cur[0] - prev[0]) * a, prev[1] + (cur[1] - prev[1]) * a,
               prev[0] + (cur[0] - prev[0]) * b, prev[1] + (cur[1] - prev[1]) * b)


def build_index(pbf: str, out: str):
    """OSM PBF → rodyklė (pyosmium)."""
    import osmium

    seg, cls, width, sw, nidx, names, name_id = [], [], [], [], [], [], {}
    poly_ll, poly_off, poly_cls = [], [0], []

    class H(osmium.SimpleHandler):
        def way(self, w):
            if "highway" not in w.tags and "area:highway" not in w.tags:
                return
            tags = {t.k: t.v for t in w.tags}
            pts = [(n.location.lat, n.location.lon) for n in w.nodes if n.location.valid()]
            if len(pts) < 2:
                return
            ac = area_class(tags)
            if ac is not None:
                if len(pts) >= 4 and pts[0] == pts[-1]:
                    poly_ll.extend(pts[:-1])
                    poly_off.append(len(poly_ll))
                    poly_cls.append(ac)
                return
            c = way_class(tags)
            if c is None:
                return
            nm = tags.get("name")
            if nm and nm not in name_id:
                name_id[nm] = len(names)
                names.append(nm)
            ni = name_id[nm] if nm else -1
            for prev, cur in zip(pts, pts[1:]):
                for s in _split(prev, cur):
                    seg.append(s)
                    cls.append(c[0])
                    width.append(c[1])
                    sw.append(c[2])
                    nidx.append(ni)

    H().apply_file(pbf, locations=True)
    tmp = out + ".tmp.npz"
    np.savez_compressed(tmp, seg=np.array(seg, np.float64).reshape(-1, 4), cls=np.array(cls, np.int8),
                        width=np.array(width, np.float32), sw=np.array(sw, np.int8), name_idx=np.array(nidx, np.int32),
                        names=np.array(names, dtype=object), poly_ll=np.array(poly_ll, np.float64).reshape(-1, 2),
                        poly_off=np.array(poly_off, np.int64), poly_cls=np.array(poly_cls, np.int8))
    os.replace(tmp, out)
    return len(seg), len(names), len(poly_cls)


def load(path: str) -> Index:
    d = np.load(path, allow_pickle=True)
    return Index(d["seg"], d["cls"], d["width"], d["sw"], d["name_idx"], list(d["names"]),
                 d["poly_ll"], d["poly_off"], d["poly_cls"])


def _prepare():
    try:
        os.makedirs(OSM_DIR, exist_ok=True)
        pbf = os.path.join(OSM_DIR, "lithuania-latest.osm.pbf")
        if not os.path.isfile(INDEX):
            if not os.path.isfile(pbf):
                _state.update(status="downloading", message="Atsisiunčiami Lietuvos gatvių duomenys (OpenStreetMap)")
                tmp = pbf + ".part"
                req = urllib.request.Request(PBF_URL, headers={"User-Agent": "atea-3d-ai"})
                with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                    while True:
                        b = r.read(8 << 20)
                        if not b:
                            break
                        f.write(b)
                os.replace(tmp, pbf)
            _state.update(status="building", message="Kuriama gatvių ir šaligatvių rodyklė")
            t0 = time.time()
            n, k, a = build_index(pbf, INDEX)
            print(f"[ai] gatvių rodyklė: {n} atkarpų, {k} pavadinimų, {a} plotų per {time.time() - t0:.0f} s", flush=True)
            os.remove(pbf)
            if os.path.isfile(OLD_INDEX):
                os.remove(OLD_INDEX)
        _state.update(index=load(INDEX), status="ready", message="")
    except Exception as e:  # pragma: no cover – tinklo / disko klaidos
        _state.update(status="error", message=f"Gatvių duomenų paruošti nepavyko: {e}")


def ensure() -> dict:
    """Paleidžia paruošimą (jei dar ne) ir grąžina būseną."""
    with _lock:
        if _state["status"] in ("none", "error"):
            _state.update(status="starting", message="")
            threading.Thread(target=_prepare, daemon=True).start()
    return {"status": _state["status"], "message": _state["message"]}


def index():
    return _state.get("index")


def lookup(points: list) -> list:
    idx = _state.get("index")
    if idx is None:
        return []
    return [idx.nearest(float(lat), float(lon)) for lat, lon in points]
