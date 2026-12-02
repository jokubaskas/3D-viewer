# python -m pytest deploy/engine/test_meshroom.py – Meshroom režimo pagalbinės (be GPU ir be Meshroom)
import io
import json
import os
import sys
import tarfile

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meshroom  # noqa: E402


def _rot(ax, deg):
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    i, j = [(1, 2), (0, 2), (0, 1)][ax]
    R = np.eye(3)
    R[i, i], R[i, j], R[j, i], R[j, j] = c, -s, s, c
    return R


def test_umeyama_exact():
    rng = np.random.default_rng(0)
    src = rng.normal(size=(20, 3))
    R = _rot(0, 170) @ _rot(2, 35)
    dst = 7.5 * src @ R.T + [100, -40, 12]
    s, R2, t = meshroom.umeyama(src, dst)
    assert s == pytest.approx(7.5) and np.allclose(R2, R) and np.allclose(t, [100, -40, 12])


def test_align_to_gps_rejects_outliers():
    rng = np.random.default_rng(1)
    src = rng.uniform(-5, 5, (60, 3))
    R = _rot(0, 180) @ _rot(2, -20)        # Meshroom: y žemyn → apverstas
    gps = 12.0 * src @ R.T + [300, 200, 60] + rng.normal(0, 0.3, (60, 3))
    gps[:4] += [40, -25, 15]                # klaidingos GPS padėtys
    M, err, n = meshroom.align_to_gps(src, gps)
    assert n == 56 and err < 0.6
    assert np.cbrt(np.linalg.det(M[:3, :3])) == pytest.approx(12.0, rel=0.01)
    assert np.allclose(meshroom.transform_points(M, src[10:]), gps[10:], atol=1.5)


def _sfm(tmp_path):
    d = {"views": [{"viewId": "1", "poseId": "1", "intrinsicId": "9", "path": "/x/images/DJI_0001.JPG"},
                   {"viewId": "2", "poseId": "2", "intrinsicId": "9", "path": "/x/images/DJI_0002.JPG"},
                   {"viewId": "3", "poseId": "3", "intrinsicId": "9", "path": "/x/images/DJI_0003.JPG"}],
         "intrinsics": [{"intrinsicId": "9", "width": "5280", "height": "3956", "sensorWidth": "17.3",
                         "focalLength": "12.29"}],
         "poses": [{"poseId": "1", "pose": {"transform": {"rotation": [str(v) for v in np.eye(3).ravel()],
                                                          "center": ["0", "0", "0"]}}},
                   {"poseId": "2", "pose": {"transform": {"rotation": [str(v) for v in np.eye(3).ravel()],
                                                          "center": ["1.5", "-2", "0.25"]}}}]}
    p = tmp_path / "cameras.sfm"
    p.write_text(json.dumps(d))
    return str(p)


def test_read_cameras_and_gsd(tmp_path):
    cams = meshroom.read_cameras(_sfm(tmp_path))
    assert sorted(cams) == ["DJI_0001.JPG", "DJI_0002.JPG"]   # 3-ia – be padėties
    c = cams["DJI_0002.JPG"]
    assert np.allclose(c["center"], [1.5, -2, 0.25]) and c["width"] == 5280 and c["focal_mm"] == pytest.approx(12.29)
    M = np.eye(4)
    M[:3, :3] *= 40.0                       # 1 Meshroom vienetas = 40 m
    M[2, 3] = 60.0
    # aukštis virš žemės 60 m (kamera 1) ir 70 m (kamera 2) → GSD 60·17,3/(12,29·5280) ≈ 0,016 ir 0,0187
    g = meshroom.estimate_gsd(cams, M, ground_z=0.0)
    assert g == pytest.approx(np.median([60, 70]) * 17.3 / (12.29 * 5280), rel=1e-6)
    assert meshroom.estimate_gsd({}, M, 0.0) == 0.03


def test_node_output_latest(tmp_path):
    for uid, t in (("aaa", 100), ("bbb", 200)):
        d = tmp_path / "Texturing" / uid
        d.mkdir(parents=True)
        f = d / "texturedMesh.obj"
        f.write_text("x")
        os.utime(f, (t, t))
    assert meshroom.node_output(str(tmp_path), "Texturing", "texturedMesh.obj").endswith("bbb/texturedMesh.obj")
    assert meshroom.node_output(str(tmp_path), "Meshing", "mesh.obj") is None
    # pirmas aplankas be rezultatų – ieškoma kitame
    assert meshroom.node_output([str(tmp_path / "nera"), str(tmp_path)], "Texturing", "texturedMesh.obj").endswith("bbb/texturedMesh.obj")


def test_batch_command():
    cmd = meshroom.batch_command("/opt/meshroom/M/meshroom_batch", "/t/images", "/t/work/meshroom")
    assert cmd[:7] == ["/opt/meshroom/M/meshroom_batch", "-i", "/t/images", "-p", "photogrammetry", "--save", "/t/work/meshroom/project.mg"]
    assert "--cache" not in cmd
    assert meshroom.cache_dirs("/t/work/meshroom")[0] == "/t/work/meshroom/MeshroomCache"
    assert "Texturing:colorMapping.colorMappingFileType=png" in cmd


class _Resp:
    def __init__(self, data):
        self.buf, self.headers = io.BytesIO(data), {"Content-Length": str(len(data))}

    def read(self, n):
        return self.buf.read(n)


def test_ensure_installed_streams_archive(tmp_path):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tf:
        body = b"#!/bin/sh\necho ok\n"
        ti = tarfile.TarInfo("Meshroom-2025.1.0/meshroom_batch")
        ti.size, ti.mode = len(body), 0o755
        tf.addfile(ti, io.BytesIO(body))
    logs = []
    root = str(tmp_path / "mr")
    p = meshroom.ensure_installed(root, "https://example.invalid/m.tar.gz", log=logs.append,
                                  opener=lambda req, timeout: _Resp(raw.getvalue()))
    assert p == os.path.join(root, "Meshroom-2025.1.0", "meshroom_batch")
    assert not os.path.exists(os.path.join(root, ".download"))
    # antrą kartą – nieko nesiunčiama
    assert meshroom.ensure_installed(root, "x", log=logs.append, opener=lambda *a, **k: 1 / 0) == p


def test_sample_surface_and_colors(tmp_path):
    from PIL import Image
    V = np.array([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3]])
    uv = np.array([[[0, 0], [1, 0], [1, 1]], [[0, 0], [1, 1], [0, 1]]], np.float32) * 0.5   # kairė viršutinė lapo dalis
    page = np.array([0, 0])
    img = np.zeros((64, 64, 3), np.uint8)
    img[:32, :32] = [255, 0, 0]
    Image.fromarray(img).save(tmp_path / "p0.png")
    np.savez(tmp_path / "t.npz", V=V, F=F, uv=uv, page=page, pages=np.array([str(tmp_path / "p0.png")]))
    P, C = meshroom.colored_points(str(tmp_path / "t.npz"), spacing=0.5, log=lambda m: None)
    assert len(P) == 400 and (P[:, :2] >= 0).all() and (P[:, :2] <= 10).all() and np.allclose(P[:, 2], 0)
    inner = (P[:, 0] < 9) & (P[:, 1] < 9)
    assert np.allclose(C[inner], [1, 0, 0], atol=0.02)


def test_import_obj_transform_and_udim(tmp_path):
    from PIL import Image
    import texturing
    src = tmp_path / "src"
    src.mkdir()
    for n in ("texture_1001.png", "texture_1002.png"):
        Image.new("RGB", (16, 16), (10, 20, 30)).save(src / n)
    (src / "texturedMesh.mtl").write_text("newmtl TextureAtlas_1001\nmap_Kd texture_1001.png\n"
                                          "newmtl TextureAtlas_1002\nmap_Kd texture_1002.png\n")
    (src / "texturedMesh.obj").write_text(
        "mtllib texturedMesh.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nv 1 1 0\n"
        "vt 0.1 0.1\nvt 0.9 0.1\nvt 0.1 0.9\nvt 1.1 0.1\nvt 1.9 0.1\nvt 1.9 0.9\n"
        "usemtl TextureAtlas_1001\nf 1/1 2/2 3/3\nusemtl TextureAtlas_1002\nf 2/4 4/5 3/6\n")
    out = tmp_path / "out"
    out.mkdir()
    M = np.eye(4)
    M[:3, :3] = 2 * np.diag([1, -1, -1])   # y, z apverčiami (Meshroom), mastelis 2
    M[:3, 3] = [5, 6, 7]
    texturing.import_obj(str(src / "texturedMesh.obj"), str(out / "m"), work=str(tmp_path), log=lambda m: None,
                         transform=M)
    d = np.load(tmp_path / "texture_uv.npz")
    assert np.allclose(d["V"][3], [7, 4, 7])
    assert d["uv"].min() >= 0 and d["uv"].max() <= 1          # UDIM 1002 → [0, 1]
    assert np.allclose(d["uv"][1, 0], [0.1, 0.9])
    assert list(d["page"]) == [0, 1]
    assert (out / "m.glb").is_file()


def test_pipeline_meshroom_import_and_export(tmp_path):
    """Pipeline „meshroom“: Meshroom rėmo (apverstas, kitas mastelis) kameros ir tinklas → vietinis UTM rėmas pagal
    GPS; tekstūruotas modelis, taškų debesis, LAZ, coords.txt ir GSD – ODM struktūra."""
    pytest.importorskip("pyproj")
    pytest.importorskip("laspy")
    o3d = pytest.importorskip("open3d")
    from PIL import Image

    import geo
    import pipeline
    task = tmp_path / "task"
    (task / "images").mkdir(parents=True)
    work = task / "work"
    work.mkdir()
    frame = geo.GeoFrame.from_gps([[54.69, 25.28, 100.0], [54.70, 25.29, 100.0]])
    json.dump(frame.to_json(), open(work / "frame.json", "w"))
    # Tikros (vietinės) kamerų padėtys 60 m virš žemės (z = 0) ir Meshroom rėmas: y, z apversti, 1 vnt. = 25 m
    L = np.array([[x, y, 60.0] for x in (0, 30, 60) for y in (0, 30)])
    T = np.diag([1.0, -1.0, -1.0]) / 25.0
    to_mr = lambda P: (np.asarray(P) - [10, 5, 0]) @ T.T     # noqa: E731
    lat, lon = frame.to_wgs84(L[:, 0] + 0.0, L[:, 1] + 0.0)
    photos = [{"name": "DJI_%04d.JPG" % i, "gps": [float(lat[i]), float(lon[i]), 60.0]} for i in range(len(L))]
    json.dump(photos, open(work / "photos.json", "w"))
    sfm = {"views": [], "intrinsics": [{"intrinsicId": "1", "width": "5000", "sensorWidth": "13.2", "focalLength": "8.8"}],
           "poses": []}
    for i, c in enumerate(to_mr(L)):
        sfm["views"].append({"viewId": str(i), "poseId": str(i), "intrinsicId": "1", "path": "/in/DJI_%04d.JPG" % i})
        sfm["poses"].append({"poseId": str(i), "pose": {"transform": {"rotation": ["1", "0", "0", "0", "1", "0", "0", "0", "1"],
                                                                         "center": [str(v) for v in c]}}})
    d = work / "meshroom" / "MeshroomCache" / "StructureFromMotion" / "u1"
    d.mkdir(parents=True)
    (d / "cameras.sfm").write_text(json.dumps(sfm))
    t = work / "meshroom" / "MeshroomCache" / "Texturing" / "u2"
    t.mkdir(parents=True)
    Image.new("RGB", (32, 32), (200, 100, 50)).save(t / "texture_1001.png")
    (t / "texturedMesh.mtl").write_text("newmtl TextureAtlas_1001\nmap_Kd texture_1001.png\n")
    G = to_mr([[0, 0, 0], [60, 0, 0], [60, 30, 0], [0, 30, 0]])
    (t / "texturedMesh.obj").write_text(
        "mtllib texturedMesh.mtl\n" + "".join("v %f %f %f\n" % tuple(v) for v in G) +
        "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\nusemtl TextureAtlas_1001\nf 1/1 2/2 3/3\nf 1/1 3/3 4/4\n")
    p = pipeline.Pipeline(str(task), "meshroom", log=lambda m: None)
    assert [s for s, _ in p.stages()] == ["dataset", "meshroom", "mr_import", "mr_export", "ortho"]
    p.q["point_spacing"] = 0.5
    p.stage_mr_import()
    uv = np.load(work / "texture_uv.npz")
    assert np.allclose(np.sort(uv["V"], axis=0), np.sort([[0, 0, 0], [60, 0, 0], [60, 30, 0], [0, 30, 0]], axis=0), atol=1e-3)
    assert (task / "odm_texturing" / "odm_textured_model_geo.glb").is_file()
    pc = o3d.io.read_point_cloud(str(task / "odm_filterpoints" / "point_cloud.ply"))
    P, C = np.asarray(pc.points), np.asarray(pc.colors)
    assert len(P) == 7200 and np.allclose(P[:, 2], 0, atol=1e-6)
    assert np.allclose(C.mean(0), np.array([200, 100, 50]) / 255, atol=0.01)
    gsd = json.load(open(work / "meshroom_gsd.json"))["gsd"]
    assert gsd == pytest.approx(60 * 13.2 / (8.8 * 5000), rel=1e-3)
    p.stage_mr_export()
    assert (task / "odm_georeferencing" / "coords.txt").is_file()
    assert (task / "odm_georeferencing" / "odm_georeferenced_model.laz").stat().st_size > 100


def test_meshroom_done_requires_results(tmp_path):
    """Meshroom pažymėtas baigtu, bet rezultatų nėra – etapas kartojamas; kiti etapai – pagal žymę."""
    pytest.importorskip("pyproj")
    import pipeline
    task = tmp_path / "task"
    (task / "images").mkdir(parents=True)
    p = pipeline.Pipeline(str(task), "meshroom", log=lambda m: None)
    for st in ("meshroom", "dataset"):
        json.dump({"quality": "meshroom"}, open(p._done_path(st), "w"))
    assert p.done("dataset") and not p.done("meshroom")
    for node, f in (("StructureFromMotion", "cameras.sfm"), ("Texturing", "texturedMesh.obj")):
        d = task / "work" / "meshroom" / "MeshroomCache" / node / "u"
        d.mkdir(parents=True)
        (d / f).write_text("x")
    assert p.done("meshroom")


@pytest.mark.parametrize("flip", [0, 1, 2, 3])
def test_mesh_transform_detects_flipped_axes(flip):
    """Tinklas Meshroom rėme apverstas kamerų atžvilgiu (pvz. y, z) – parenkamas posūkis, kad būtų po kameromis."""
    rng = np.random.default_rng(2)
    L = np.c_[rng.uniform(0, 80, (40, 2)), np.full(40, 60.0)]                          # kameros 60 m aukštyje
    ground = np.c_[rng.uniform(-5, 85, (3000, 2)), rng.uniform(0, 8, 3000)]           # žemė ir pastatai
    ground[:, 0] += 15                                                                 # ne simetriška
    R = _rot(0, 180) @ _rot(2, 30) / 20.0
    to_mr = lambda P: (np.asarray(P) - [40, 40, 0]) @ R.T  # noqa: E731
    F = meshroom.FLIPS[flip]
    verts = to_mr(ground) @ F[:3, :3].T            # F = F⁻¹ (180° posūkis)
    M, _, _ = meshroom.align_to_gps(to_mr(L), L)
    Mm, i = meshroom.mesh_transform(M, to_mr(L), verts)
    Rn = M[:3, :3] / np.cbrt(np.linalg.det(M[:3, :3]))
    if flip and abs(Rn[2, flip - 1]) > 0.7:   # posūkis apie vertikalią ašį – netikrinamas
        assert i != flip
        return
    assert i == flip
    assert np.allclose(meshroom.transform_points(Mm, verts), ground, atol=1e-6)
