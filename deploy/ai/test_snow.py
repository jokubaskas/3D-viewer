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


def test_nothing_found_by_sam():
    img, _ = scene()
    r = snow.analyze(img, GSD, {p: [] for p in snow.PROMPTS}, [])
    assert r["summary"]["verdict"] == "none"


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


# ---------------------------------------------------------------- išmokstama galvutė (snowlearn)
def _fake_feats(g=48):
    """Sintetiniai „SAM 3“ požymiai: kelias (stulpeliai 16–31), šaligatvis (32–35), kita – skirtingi vektoriai + triukšmas."""
    rng = np.random.default_rng(1)
    proto = rng.normal(size=(3, 512)).astype(np.float32)
    cls = np.full((g, g), 2)
    cls[:, 16:32] = 0
    cls[:, 32:36] = 1
    f = proto[cls].transpose(2, 0, 1) + 0.3 * rng.normal(size=(512, g, g)).astype(np.float32)
    return f, cls


def test_learned_head_from_strokes(tmp_path, monkeypatch):
    pytest.importorskip("torch")
    import snowlearn
    monkeypatch.setattr(snowlearn, "DIR", str(tmp_path))
    monkeypatch.setattr(snowlearn, "LABELS", str(tmp_path / "labels"))
    monkeypatch.setattr(snowlearn, "HEAD", str(tmp_path / "head.pt"))
    snowlearn._head.update(model=None, info=None, loaded=False)
    assert snowlearn.info() is None and snowlearn.predict(_fake_feats()[0]) is None
    f, cls = _fake_feats()
    # štrichai tik viršutiniame ketvirtyje (nuotrauka 480 × 480 → tinklelis 48)
    sc = np.zeros((480, 480), np.uint8)
    sc[0:120, 200:300] = 1
    sc[0:120, 330:350] = 2
    sc[0:120, 20:120] = 3
    sha = "b" * 64
    r = snowlearn.save(sha, f, sc, {"name": "x"})
    assert r["cells"] > 0 and r["by_class"]["sidewalk"] > 0
    info = snowlearn.train(epochs=150)
    assert info["trained"] and info["images"] == 1
    assert snowlearn.scribble(sha)[:4] == b"\x89PNG" and snowlearn.scribble("../x") is None
    p = snowlearn.predict(f)
    acc = (p.argmax(0) == cls)[24:].mean()   # nepažymėta apatinė pusė
    assert acc > 0.95
    road, walk = snow.surfaces_learned(p, 0.05, (480, 480))
    assert road[300:, 170:310].mean() > 0.9 and walk[300:, 325:355].mean() > 0.6 and not road[:, :120].any()
    snowlearn._head.update(model=None, info=None, loaded=False)   # įkeliama iš disko
    assert snowlearn.info()["images"] == 1
    snowlearn.save(sha, f, np.zeros_like(sc), {})                  # viskas ištrinta → pažymėjimas pašalintas
    assert not snowlearn.train()["trained"] and snowlearn.predict(f) is None
    snowlearn.save(sha, f, sc, {})
    snowlearn.train(epochs=20)
    snowlearn.reset()
    assert snowlearn.info() is None and snowlearn.scribble(sha) is None


# ---------------------------------------------------------------- teritorijos žemėlapis
def _zones():
    return [
        {"id": 1, "cls": "road", "kind": "line", "pts": [[300, -50], [300, 450]], "w": 140},        # 7 m kelias (x 230–370)
        {"id": 2, "cls": "sidewalk", "kind": "line", "pts": [[390, -50], [390, 450]], "w": 40},     # 2 m šaligatvis
        {"id": 3, "cls": "sidewalk", "kind": "poly", "pts": [[190, 0], [230, 0], [230, 400], [190, 400]]},
    ]


def test_parse_zones_validation():
    z = snow.parse_zones(_zones())
    assert len(z) == 3 and z[0]["w"] == 140
    for bad in ([{"id": 0, "cls": "road", "kind": "line", "pts": [[0, 0], [1, 1]], "w": 5}],
                [{"id": 1, "cls": "grass", "kind": "line", "pts": [[0, 0], [1, 1]], "w": 5}],
                [{"id": 1, "cls": "road", "kind": "poly", "pts": [[0, 0], [1, 1]]}],
                [{"id": 1, "cls": "road", "kind": "line", "pts": [[0, 0], [1, 1]], "w": 0}],
                {"id": 1}):
        with pytest.raises((ValueError, KeyError, TypeError)):
            snow.parse_zones(bad)


def test_zones_raster_and_stats():
    zl = snow.parse_zones(_zones())
    zmap = snow.rasterize_zones(zl, (H, W))
    assert (zmap[:, 240:360] == 1).all() and (zmap[:, 375:405] == 2).all() and (zmap[:, 195:228] == 3).all()
    assert not zmap[:, :180].any()
    img, cars = scene()
    road, walk = snow.zone_surfaces(zmap, zl)
    r = snow.analyze(img, GSD, None, cars, surf=(road, walk), source="territory", zmap=zmap)
    z = {x["id"]: x for x in r["zones"]}
    assert z[1]["area_m2"] > 120 and z[1]["snow_m2"] < 0.03 * z[1]["area_m2"]   # kelias nuvalytas (automobilis išimtas)
    assert z[3]["snow_m2"] > 0.8 * z[3]["area_m2"]                              # kairysis šaligatvis apsnigtas
    assert z[2]["snow_m2"] < 0.1 * z[2]["area_m2"]                              # dešinysis nuvalytas
    assert r["summary"]["verdict"] == "bad"


def test_align_zones_fixes_gps_shift():
    zl = snow.parse_zones(_zones())
    truth = snow.rasterize_zones(zl, (H, W))
    seen = np.isin(truth, [1]).astype(np.uint8)                   # nuotraukoje matomas kelias
    shifted = snow.parse_zones([{**z, "pts": [[x + 50, y - 20] for x, y in z["pts"]]} for z in _zones()])  # GPS: 2,5 m / 1 m
    zmap = snow.rasterize_zones(shifted, (H, W))
    out, info = snow.align_zones(zmap, [1], seen, GSD)
    assert info["status"] == "aligned" and abs(info["dx_m"] + 2.5) < 0.3 and info["iou"] > 0.9 > info["iou_gps"]
    assert (out[:, 245:355] == 1).mean() > 0.95
    # kelias nematomas (apsnigtas) – paliekama pagal GPS
    out2, info2 = snow.align_zones(zmap, [1], np.zeros_like(seen), GSD)
    assert info2["status"] == "skipped" and (out2 == zmap).all()


def test_draft_windows_cover_image():
    for w, h in [(500, 400), (1008, 1008), (2500, 1300), (3001, 1009)]:
        cov = np.zeros((h, w), np.uint8)
        for (x, y, tw, th), (x0, y0, x1, y1) in snow.draft_windows(w, h):
            assert 0 <= x and x + tw <= w and 0 <= y and y + th <= h
            assert x <= x0 < x1 <= x + tw and y <= y0 < y1 <= y + th
            cov[y0:y1, x0:x1] = 1
        assert cov.all()


def test_draft_polygons_roundabout_and_exclude():
    gsd = 0.2
    road = np.zeros((600, 600), np.uint8)
    cv2.circle(road, (300, 300), 150, 1, -1)
    cv2.circle(road, (300, 300), 80, 0, -1)       # žiedo sala – skylė
    road[290:310, 0:600] = 0
    road[280:320, 450:600] = 1                    # įvažiavimas
    walk = np.zeros_like(road)
    walk[100:110, 0:200] = 1                      # 2 m pločio šaligatvis
    walk[500:503, 500:503] = 1                    # per mažas
    feats = snow.draft_polygons(road, walk, gsd)
    roads = [f for f in feats if f["cls"] == "road"]
    walks = [f for f in feats if f["cls"] == "sidewalk"]
    assert len(roads) >= 1 and len(walks) == 1
    # Rastrizuotas juodraštis atkuria kelią su sala (skylė prijungta pjūviu)
    zl = [{"id": i + 1, "cls": f["cls"], "kind": "poly", "pts": f["pts"]} for i, f in enumerate(feats)]
    zmap = snow.rasterize_zones(zl, road.shape)
    got = np.isin(zmap, [z["id"] for z in zl if z["cls"] == "road"])
    ref = cv2.morphologyEx(road, cv2.MORPH_CLOSE, snow._disk(0.8 / gsd)) > 0
    iou = (got & ref).sum() / (got | ref).sum()
    assert iou > 0.9
    assert not got[300, 300]                      # sala liko tuščia
    # Jau nubraižyta – nesiūloma dar kartą
    again = snow.draft_polygons(road, walk, gsd, exclude=zmap)
    assert not again
