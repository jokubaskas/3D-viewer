# python -m pytest deploy/ai/test_snow.py – kelių valymo patikra ir OSM rodyklė (be modelių, be interneto)
import math
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
cv2 = pytest.importorskip("cv2")
import snow  # noqa: E402

GSD = 0.05  # 5 cm/px
W, H = 600, 400  # 30 × 20 m
LAT, LON = 54.9035, 23.8771


def ways_ns(width=7.0, sw=3):
    """OSM kelias šiaurė–pietūs per nuotraukos centrą, su šaligatviais abiejose pusėse (žyma)."""
    d = 0.0003
    return {"seg": np.array([[LAT - d, LON, LAT + d, LON]]), "cls": np.array([0]), "width": np.array([width], np.float32),
            "sw": np.array([sw]), "polys": []}


def scene(offset_px=30, fog=False):
    """Kelias (7 m = 140 px) tikrovėje 1,5 m į rytus nuo OSM; kairysis šaligatvis apsnigtas, dešinysis nuvalytas;
    ant kelio – perėja ir baltas automobilis; aplink – sniegas."""
    snow_c, asph, pav = (245, 247, 250), (70, 72, 75), (150, 150, 146)
    if fog:  # rūkas: mažas kontrastas
        snow_c, asph, pav = (205, 206, 208), (118, 119, 121), (160, 160, 158)
    img = np.full((H, W, 3), snow_c, np.uint8)
    cx = W // 2 + offset_px
    img[:, cx - 70:cx + 70] = asph
    img[:, cx + 70:cx + 110] = pav                       # dešinysis šaligatvis – nuvalytas (2 m)
    for y in range(40, 200, 20):                         # perėja: 0,5 m juostos, 4 m ilgio skersai kelio
        img[y:y + 10, cx - 40:cx + 40] = 235 if not fog else 200
    img[260:350, cx - 50:cx - 14] = 250                  # baltas automobilis (4,5 × 1,8 m)
    return img, [[cx - 50, 260, cx - 14, 350]]


def test_projection_matches_browser():
    # 10 m į rytus, kryptis 90° (nuotraukos viršus – rytai): taškas turi būti 10 m „aukštyn“ nuo centro
    en = snow.to_local(LAT, LON + 10 / (111320 * math.cos(math.radians(LAT))), LAT, LON)
    px = snow.en_to_px(en, 90.0, GSD, W, H)
    assert px[0] == pytest.approx(W / 2, abs=0.01) and px[1] == pytest.approx(H / 2 - 200, abs=0.01)


def test_surface_masks_from_osm():
    road, walk = snow.surface_masks(W, H, GSD, LAT, LON, 0.0, ways_ns())
    assert road[:, 300].all() and road[:, 300 - 65].all() and not road[:, 300 - 80].any()
    assert walk[:, 300 + 90].all() and walk[:, 300 - 90].all() and not walk[:, 300].any()


def test_align_recovers_gps_offset():
    img, _ = scene(offset_px=30)
    shift, rot, gain = snow.align(img, GSD, LAT, LON, 0.0, ways_ns())
    assert shift[0] == pytest.approx(30, abs=6) and abs(shift[1]) <= 8 and rot == 0 and gain > 1.1


def test_analyze_road_clear_sidewalk_snowy_car_excluded():
    img, cars = scene(offset_px=30)
    r = snow.analyze(img, GSD, LAT, LON, 0.0, ways_ns(), cars)
    sm = r["summary"]
    assert sm["road"]["cleared_pct"] >= 97                          # baltas automobilis ir perėja – ne sniegas
    assert 30 <= sm["sidewalk"]["cleared_pct"] <= 70                 # viena pusė apsnigta
    assert sm["verdict"] == "bad"
    assert sm["markings"]["with_markings"] >= 1
    assert r["osm"]["shift_m"] == pytest.approx(1.5, abs=0.3)
    assert all(t["surface"] in ("road", "sidewalk") for t in r["tiles"])
    assert r["road_mask"] and r["walk_mask"] and r["snow_mask"] and r["marks_mask"]


def test_analyze_without_car_box_counts_white_car():
    img, _ = scene(offset_px=30)
    r = snow.analyze(img, GSD, LAT, LON, 0.0, ways_ns(sw=0), [])
    assert r["summary"]["road"]["cleared_pct"] < 99                 # be detektoriaus automobilis atrodo kaip sniegas


def test_fog_snow_detection():
    img, cars = scene(offset_px=0, fog=True)
    road, walk = snow.surface_masks(W, H, GSD, LAT, LON, 0.0, ways_ns())
    s, m = snow.snow_and_markings(img, GSD, road)
    assert s[:, :150].mean() > 0.95                                 # sniegas rūke
    assert s[:, 240:360][210:250].mean() < 0.02                     # asfaltas – ne sniegas
    assert m[40:200, 270:330].sum() > 0                             # perėja – ženklinimas


def test_no_osm_means_none():
    img, _ = scene()
    r = snow.analyze(img, GSD, LAT, LON, 0.0, {"seg": np.zeros((0, 4)), "cls": [], "width": [], "sw": [], "polys": []})
    assert r["summary"]["verdict"] == "none" and r["tiles"] == []


def test_summary_rules():
    m2 = 0.01  # 10 × 10 cm
    assert snow.summarize({"road": (10000, 0, m2)}, [])["verdict"] == "ok"
    assert snow.summarize({"road": (10000, 1000, m2)}, [])["verdict"] == "partial"
    assert snow.summarize({"road": (10000, 2500, m2)}, [])["verdict"] == "bad"
    assert snow.summarize({"road": (10000, 0, m2), "sidewalk": (10000, 3500, m2)}, [])["verdict"] == "bad"
    assert snow.summarize({"road": (100, 100, m2)}, [])["verdict"] == "none"   # 1 m² – per mažai


def test_tile_grid_metric():
    g = snow.tile_grid(2000, 1500, 0.025)        # 5 m / 2,5 cm = 200 px
    assert len(g) == 10 * 8 and g[0][2] == 200


OSM = """<?xml version='1.0' encoding='UTF-8'?>
<osm version="0.6">
  <node id="1" lat="54.6800" lon="25.2800" version="1"/>
  <node id="2" lat="54.6800" lon="25.2900" version="1"/>
  <node id="3" lat="54.6805" lon="25.2800" version="1"/>
  <node id="4" lat="54.6805" lon="25.2900" version="1"/>
  <node id="5" lat="54.6900" lon="25.2800" version="1"/>
  <node id="6" lat="54.6900" lon="25.2900" version="1"/>
  <node id="7" lat="54.6801" lon="25.2810" version="1"/>
  <node id="8" lat="54.6801" lon="25.2812" version="1"/>
  <node id="9" lat="54.6803" lon="25.2812" version="1"/>
  <way id="10" version="1"><nd ref="1"/><nd ref="2"/><tag k="highway" v="residential"/><tag k="name" v="Gedimino pr."/><tag k="lanes" v="4"/><tag k="sidewalk" v="both"/></way>
  <way id="11" version="1"><nd ref="3"/><nd ref="4"/><tag k="highway" v="footway"/><tag k="footway" v="sidewalk"/><tag k="name" v="Pėsčiųjų takas"/></way>
  <way id="12" version="1"><nd ref="5"/><nd ref="6"/><tag k="highway" v="service"/></way>
  <way id="13" version="1"><nd ref="7"/><nd ref="8"/><nd ref="9"/><nd ref="7"/><tag k="area:highway" v="footway"/></way>
  <way id="14" version="1"><nd ref="3"/><nd ref="1"/><tag k="highway" v="footway"/><tag k="footway" v="crossing"/></way>
</osm>
"""


def test_streets_index(tmp_path):
    pytest.importorskip("osmium")
    pytest.importorskip("scipy")
    import streets
    src = tmp_path / "lt.osm"
    src.write_text(OSM, encoding="utf-8")
    out = tmp_path / "idx.npz"
    n, k, a = streets.build_index(str(src), str(out))
    assert k == 2 and a == 1 and n == 3 * 17                  # ~640 m keliai → ≤ 40 m atkarpos; perėja praleista
    idx = streets.load(str(out))
    r = idx.nearest(54.68003, 25.285)                         # ~3 m nuo kelio, ~52 m nuo tako
    assert r["street"] == "Gedimino pr." and r["distance_m"] < 5
    assert idx.nearest(54.68048, 25.285)["street"] == "Gedimino pr."   # kelias pirmenybinis
    assert idx.nearest(54.6899, 25.285)["street"] is None     # be pavadinimo
    near = idx.near(54.6801, 25.2811, 40)
    road = near["cls"] == 0
    assert road.any() and (~road).any() and len(near["polys"]) == 1
    assert np.allclose(near["width"][road], 13.0) and (near["sw"][road] == 3).all()   # 4 juostos × 3,25 m
