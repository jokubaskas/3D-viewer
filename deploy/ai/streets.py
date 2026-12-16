"""Gatvių pavadinimai pagal koordinates – tik serveryje (koordinatės niekur nesiunčiamos).

Lietuvos OpenStreetMap duomenys (Geofabrik, ODbL) vieną kartą atsisiunčiami (~250 MB), iš jų atrenkami pavadinti
keliai ir takai (highway=* su name) ir įrašomi į kompaktišką rodyklę <MODELS_DIR>/osm/lt_streets.npz (atkarpos,
pavadinimai). Paieška – artimiausia atkarpa (KD medis atkarpų viduriams + tikslus atstumas iki atkarpos).
Atnaujinti duomenis: ištrinkite lt_streets.npz – kitą kartą bus sukurta iš naujo.
"""
from __future__ import annotations

import os
import threading
import time
import urllib.request

import numpy as np

MODELS_DIR = os.environ.get("ATEA_AI_MODELS", "/models")
OSM_DIR = os.path.join(MODELS_DIR, "osm")
INDEX = os.path.join(OSM_DIR, "lt_streets.npz")
PBF_URL = os.environ.get("ATEA_OSM_PBF", "https://download.geofabrik.de/europe/lithuania-latest.osm.pbf")
M_PER_DEG = 111_320.0
LAT0 = 55.2  # Lietuvos vidurys – metrų mastelis išilgai (pakanka atstumams iki ~100 m)
ROADS = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street",
         "service", "road", "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"}
WALKS = {"footway", "pedestrian", "path", "cycleway", "steps", "track"}

_lock = threading.Lock()
_state: dict = {"status": "none", "message": "", "index": None}


def _xy(lat, lon):
    lat = np.asarray(lat, np.float64)
    lon = np.asarray(lon, np.float64)
    return np.stack([lon * M_PER_DEG * np.cos(np.radians(LAT0)), lat * M_PER_DEG], -1)


class Index:
    def __init__(self, seg: np.ndarray, name_idx: np.ndarray, kind: np.ndarray, names: list):
        from scipy.spatial import cKDTree
        self.a = _xy(seg[:, 0], seg[:, 1])
        self.b = _xy(seg[:, 2], seg[:, 3])
        self.name_idx, self.kind, self.names = name_idx, kind, names
        self.kd = cKDTree((self.a + self.b) / 2)
        self.half = float(np.max(np.linalg.norm(self.b - self.a, axis=1)) / 2) if len(seg) else 0.0

    def nearest(self, lat: float, lon: float, max_m: float = 60.0) -> dict:
        p = _xy(lat, lon)
        cand = self.kd.query_ball_point(p, max_m + self.half)
        best = {"road": None, "walk": None}
        for i in cand:
            a, b = self.a[i], self.b[i]
            d = b - a
            t = float(np.clip(np.dot(p - a, d) / max(float(np.dot(d, d)), 1e-9), 0, 1))
            dist = float(np.linalg.norm(a + t * d - p))
            if dist > max_m:
                continue
            k = "road" if self.kind[i] == 0 else "walk"
            if best[k] is None or dist < best[k][1]:
                best[k] = (self.names[self.name_idx[i]], dist)
        road = best["road"] or best["walk"]
        return {"street": road[0] if road else None, "distance_m": round(road[1], 1) if road else None}


def build_index(pbf: str, out: str):
    """OSM PBF → atkarpų rodyklė (pyosmium)."""
    import osmium

    seg, nidx, kind, names, name_id = [], [], [], [], {}

    class H(osmium.SimpleHandler):
        def way(self, w):
            hw = w.tags.get("highway")
            nm = w.tags.get("name")
            if not nm or (hw not in ROADS and hw not in WALKS):
                return
            k = 0 if hw in ROADS else 1
            if nm not in name_id:
                name_id[nm] = len(names)
                names.append(nm)
            prev = None
            for n in w.nodes:
                if not n.location.valid():
                    prev = None
                    continue
                cur = (n.location.lat, n.location.lon)
                if prev is not None:
                    seg.append((prev[0], prev[1], cur[0], cur[1]))
                    nidx.append(name_id[nm])
                    kind.append(k)
                prev = cur

    H().apply_file(pbf, locations=True)
    tmp = out + ".tmp.npz"
    np.savez_compressed(tmp, seg=np.array(seg, np.float64).reshape(-1, 4), name_idx=np.array(nidx, np.int32),
                        kind=np.array(kind, np.int8), names=np.array(names, dtype=object))
    os.replace(tmp, out)
    return len(seg), len(names)


def _prepare():
    try:
        os.makedirs(OSM_DIR, exist_ok=True)
        pbf = os.path.join(OSM_DIR, "lithuania-latest.osm.pbf")
        if not os.path.isfile(INDEX):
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
            _state.update(status="building", message="Kuriama gatvių rodyklė")
            t0 = time.time()
            n, k = build_index(pbf, INDEX)
            print(f"[ai] gatvių rodyklė: {n} atkarpų, {k} pavadinimų per {time.time() - t0:.0f} s", flush=True)
            os.remove(pbf)
        d = np.load(INDEX, allow_pickle=True)
        _state.update(index=Index(d["seg"], d["name_idx"], d["kind"], list(d["names"])), status="ready", message="")
    except Exception as e:  # pragma: no cover – tinklo / disko klaidos
        _state.update(status="error", message=f"Gatvių duomenų paruošti nepavyko: {e}")


def ensure() -> dict:
    """Paleidžia paruošimą (jei dar ne) ir grąžina būseną."""
    with _lock:
        if _state["status"] in ("none", "error"):
            _state.update(status="starting", message="")
            threading.Thread(target=_prepare, daemon=True).start()
    return {"status": _state["status"], "message": _state["message"]}


def lookup(points: list) -> list:
    idx = _state.get("index")
    if idx is None:
        return []
    return [idx.nearest(float(lat), float(lon)) for lat, lon in points]
