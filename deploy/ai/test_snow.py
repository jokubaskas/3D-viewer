# python -m pytest deploy/ai/test_snow.py – kelių valymo patikra ir OSM rodyklė (be modelių, be interneto)
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
cv2 = pytest.importorskip("cv2")
import snow  # noqa: E402

GSD = 0.05  # 5 cm/px
W, H = 600, 400  # 30 × 20 m


def scene(fog=False):
    """Kelias (7 m = 140 px, x 230–370); kairysis šaligatvis (2 m) apsnigtas, dešinysis nuvalytas; ant kelio – perėja
    ir baltas automobilis; aplink – sniegas (veja)."""
    snow_c, asph, pav = (245, 247, 250), (70, 72, 75), (150, 150, 146)
    if fog:  # rūkas: mažas kontrastas
        snow_c, asph, pav = (205, 206, 208), (118, 119, 121), (160, 160, 158)
    img = np.full((H, W, 3), snow_c, np.uint8)
    img[:, 230:370] = asph
    img[:, 370:410] = pav
    for y in range(40, 200, 20):                         # perėja: 0,5 m juostos, 4 m ilgio skersai kelio
        img[y:y + 10, 260:340] = 235 if not fog else 200
    img[260:350, 250:286] = 250                          # baltas automobilis (4,5 × 1,8 m)
    return img, [[250, 260, 286, 350]]


def box_(x0, x1):
    b = np.zeros((H, W), bool)
    b[:, x0:x1] = True
    return b


def sam_masks():
    """Kaip SAM 3: kelias; šaligatviai abipus; „apsnigtas šaligatvis“ – ir plati veja kairėje (turi būti atmesta)."""
    return {"road": [box_(230, 370)], "sidewalk": [box_(370, 410)],
            "snow-covered sidewalk": [box_(190, 230), box_(0, 190)],   # veja 9,5 m – per plati šaligatviui
            "snow-covered road": [box_(0, 120)]}                     # apsnigtas plotas toli nuo kelio – ne kelias


def test_surfaces_rules():
    road, walk = snow.surfaces(sam_masks(), GSD)
    assert road[:, 240:360].all() and not road[:, :200].any()
    assert walk[:, 375:405].all() and walk[:, 195:225].mean() > 0.9
    assert not walk[:, :150].any()                        # plati veja atmesta
    m = sam_masks()
    m["snow-covered road"].append(box_(60, 230))             # platus apsnigtas plotas prie kelio – kelio tęsinys
    road2, _ = snow.surfaces(m, GSD)
    assert road2[:, 70:220].mean() > 0.9


def test_analyze_road_clear_sidewalk_snowy_car_excluded():
    img, cars = scene()
    r = snow.analyze(img, GSD, sam_masks(), cars)
    sm = r["summary"]
    assert sm["road"]["cleared_pct"] >= 97                          # baltas automobilis ir perėja – ne sniegas
    assert 30 <= sm["sidewalk"]["cleared_pct"] <= 70                 # viena pusė apsnigta
    assert sm["verdict"] == "bad"
    assert sm["markings"]["with_markings"] >= 1
    assert all(t["surface"] in ("road", "sidewalk") for t in r["tiles"])
    assert r["road_mask"] and r["walk_mask"] and r["snow_mask"] and r["marks_mask"]


def test_analyze_without_car_box_counts_white_car():
    img, _ = scene()
    r = snow.analyze(img, GSD, sam_masks(), [])
    assert r["summary"]["road"]["cleared_pct"] < 99                 # be detektoriaus automobilis atrodo kaip sniegas


def test_fog_snow_detection():
    img, _ = scene(fog=True)
    road, _ = snow.surfaces(sam_masks(), GSD)
    s, m = snow.snow_and_markings(img, GSD, road)
    assert s[:, :150].mean() > 0.95                                 # sniegas rūke
    assert s[210:250, 300:360].mean() < 0.02                        # asfaltas – ne sniegas
    assert m[40:200, 260:340].sum() > 0                             # perėja – ženklinimas


def test_competing_prompts_reject_grass_and_parking():
    m = sam_masks()
    m["snow-covered sidewalk"] = [(box_(190, 230), 0.4)]
    m["snow-covered grass"] = [(box_(185, 232), 0.7)]             # tą pačią juostą „apsnigta veja“ aprašo geriau
    m["road"] = [(box_(230, 370), 0.8), (box_(420, 520), 0.3)]
    m["parking lot"] = [(box_(410, 600), 0.6)]                     # pravažiavimas aikštelėje – ne kelias
    road, walk = snow.surfaces(m, GSD)
    assert not walk[:, 195:225].any() and walk[:, 375:405].all()
    assert road[:, 240:360].all() and not road[:, 430:510].any()
    m["road"].append((box_(370, 410), 0.3))                        # „kelias“, kurį geriau paaiškina „šaligatvis“
    m["sidewalk"] = [(box_(370, 410), 0.6)]
    road, walk = snow.surfaces(m, GSD)
    assert not road[:, 375:405].any() and walk[:, 375:405].all()


def test_vehicle_size_filter():
    assert snow.vehicle_size_ok([0, 0, 90, 36], GSD)                # 4,5 × 1,8 m
    assert not snow.vehicle_size_ok([0, 0, 600, 500], GSD)          # 30 × 25 m – klaidinga dėžutė
    img, cars = scene()
    r = snow.analyze(img, GSD, sam_masks(), cars + [[0, 0, 600, 400]])
    assert r["vehicles"] == 1 and r["summary"]["road"]["area_m2"] > 100


def test_no_road_means_none():
    img, _ = scene()
    r = snow.analyze(img, GSD, {p: np.zeros((H, W), bool) for p in snow.PROMPTS})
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
