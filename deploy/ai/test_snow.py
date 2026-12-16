# python -m pytest deploy/ai/test_snow.py – kelių valymo patikra ir gatvių paieška (be modelio, be interneto)
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
cv2 = pytest.importorskip("cv2")
import snow  # noqa: E402

GSD = 0.05  # 5 cm/px


def scene():
    """400 × 200 px (20 × 10 m): kairė pusė – nuvalytas asfaltas su perėja, dešinė – apsnigtas kelias;
    apačia (paskutinės 3 m) – veja (kita)."""
    img = np.full((200, 400, 3), 70, np.uint8)                  # tamsus asfaltas
    for x in range(20, 180, 20):                                 # perėjos juostos: 0,5 m pločio, 4 m ilgio
        img[30:110, x:x + 10] = 235
    img[:, 200:] = (240, 242, 245)                               # sniegas dešinėje
    img[140:, :] = (60, 110, 50)                                 # veja
    return img


def classify_fake(crops):
    out = []
    for c in crops:
        g = "other" if c[..., 1].mean() > c[..., 0].mean() + 20 else "road"   # žalia – veja
        out.append((g, 0.9))
    return out


def test_snow_vs_markings_masks():
    s, m = snow.snow_and_markings(scene(), GSD)
    assert s[:, 210:390][:130].mean() > 0.95                      # sniegas
    assert s[30:110, 20:180].mean() < 0.02                         # perėjos juostos – ne sniegas
    assert m[30:110, 20:180].sum() > 0.5 * 8 * 10 * 80             # jos – ženklinimas
    assert m[:, 210:].sum() == 0


def test_analyze_tiles_and_verdict():
    r = snow.analyze(scene(), GSD, classify_fake)
    assert r["width"] == 400 and r["height"] == 200
    road = [t for t in r["tiles"] if t["surface"] == "road"]
    left = [t for t in road if t["x"] + t["w"] <= 200]
    right = [t for t in road if t["x"] >= 200]
    assert left and all(t["state"] == "clear" for t in left)
    assert right and all(t["state"] == "snow" for t in right)
    assert any(t["markings"] for t in left) and not any(t["markings"] for t in right)
    assert all(t["state"] is None for t in r["tiles"] if t["surface"] == "other")
    sm = r["summary"]
    assert sm["verdict"] == "bad" and sm["road"]["snow"] == len(right) and sm["road"]["cleared_pct"] == pytest.approx(
        100 * len(left) / len(road), abs=0.1)
    assert sm["markings"]["with_markings"] >= 1
    assert r["snow_mask"] and r["marks_mask"]


def test_summary_rules():
    def t(state, g="road"):
        return {"surface": g, "state": state, "markings": False}
    assert snow.summarize([t("clear")] * 20)["verdict"] == "ok"
    assert snow.summarize([t("clear")] * 19 + [t("snow")])["verdict"] == "ok"        # pavienis (pvz. baltas automobilis)
    assert snow.summarize([t("clear")] * 18 + [t("partial")] * 2)["verdict"] == "partial"
    assert snow.summarize([t("clear")] * 18 + [t("partial"), t("snow")])["verdict"] == "partial"
    assert snow.summarize([t("clear")] * 18 + [t("snow")] * 2)["verdict"] == "bad"
    assert snow.summarize([t(None, "other")] * 5)["verdict"] == "none"


def test_tile_grid_metric():
    g = snow.tile_grid(2000, 1500, 0.025)        # 5 m / 2,5 cm = 200 px
    assert len(g) == 10 * 8 and g[0][2] == 200
    assert snow.tile_grid(500, 400, None)[0][2] >= 60


OSM = """<?xml version='1.0' encoding='UTF-8'?>
<osm version="0.6">
  <node id="1" lat="54.6800" lon="25.2800" version="1"/>
  <node id="2" lat="54.6800" lon="25.2900" version="1"/>
  <node id="3" lat="54.6805" lon="25.2800" version="1"/>
  <node id="4" lat="54.6805" lon="25.2900" version="1"/>
  <node id="5" lat="54.6900" lon="25.2800" version="1"/>
  <node id="6" lat="54.6900" lon="25.2900" version="1"/>
  <way id="10" version="1"><nd ref="1"/><nd ref="2"/><tag k="highway" v="residential"/><tag k="name" v="Gedimino pr."/></way>
  <way id="11" version="1"><nd ref="3"/><nd ref="4"/><tag k="highway" v="footway"/><tag k="name" v="Pėsčiųjų takas"/></way>
  <way id="12" version="1"><nd ref="5"/><nd ref="6"/><tag k="highway" v="residential"/></way>
</osm>
"""


def test_streets_index(tmp_path):
    pytest.importorskip("osmium")
    pytest.importorskip("scipy")
    import streets
    src = tmp_path / "lt.osm"
    src.write_text(OSM, encoding="utf-8")
    out = tmp_path / "idx.npz"
    n, k = streets.build_index(str(src), str(out))
    assert n == 2 and k == 2                       # be pavadinimo – praleistas
    d = np.load(out, allow_pickle=True)
    idx = streets.Index(d["seg"], d["name_idx"], d["kind"], list(d["names"]))
    r = idx.nearest(54.68003, 25.285)              # ~3 m nuo kelio, ~52 m nuo tako
    assert r["street"] == "Gedimino pr." and r["distance_m"] < 5
    r = idx.nearest(54.68048, 25.285)              # prie tako, ~53 m nuo kelio – kelias vis tiek pirmenybinis
    assert r["street"] == "Gedimino pr."
    assert idx.nearest(54.70, 25.285)["street"] is None   # toli nuo visko
