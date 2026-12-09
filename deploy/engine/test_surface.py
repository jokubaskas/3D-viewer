# python -m pytest deploy/engine/test_surface.py – 3D modelio iš realistiško vaizdo pagalbinės dalys (be GPU)
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import surface  # noqa: E402

o3d = pytest.importorskip("open3d")
from scipy.spatial import cKDTree  # noqa: E402


def test_fusion_voxel():
    assert surface.fusion_voxel(0.063, 122.5) == pytest.approx(0.0378)  # BigODM: 0,6 × tankis (buvo 12,7 cm)
    assert surface.fusion_voxel(0.01, 600.0) == pytest.approx(0.05)     # 600 m / 12000
    assert surface.fusion_voxel(0.2, 50.0) == pytest.approx(0.06)       # ne stambiau 6 cm
    assert surface.fusion_voxel(0.001, 10.0) == pytest.approx(0.025)    # ne smulkiau 2,5 cm
    assert surface.fusion_voxel(0.04, 50.0, voxel=0.05) == 0.05


def _look_down(c, yaw=0.0):
    """Pasaulis → kamera (OpenCV: z pirmyn, y žemyn): kamera taške c žiūri statmenai žemyn."""
    cy, sy = np.cos(yaw), np.sin(yaw)
    R = np.array([[cy, sy, 0], [sy, -cy, 0], [0, 0, -1.0]])   # eilutės – kameros ašys pasaulyje
    V = np.eye(4)
    V[:3, :3] = R
    V[:3, 3] = -R @ np.asarray(c, float)
    return V


def _render_box(c, V, K, W, H):
    """Analitinis z-gylis: žemė z = 0 ir 2 m aukščio dėžės viršus (|x|, |y| < 1)."""
    u, v = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    rays = np.stack([(u - K[0, 2]) / K[0, 0], (v - K[1, 2]) / K[1, 1], np.ones_like(u)], -1)
    dirs = rays @ V[:3, :3]             # Rᵀ · spindulys
    zc = np.full((H, W), np.inf)
    for h in (0.0, 2.0):
        t = (h - c[2]) / dirs[..., 2]
        p = np.asarray(c) + dirs * t[..., None]
        hit = (t > 0) & ((h == 0.0) | ((np.abs(p[..., 0]) < 1) & (np.abs(p[..., 1]) < 1)))
        zc = np.where(hit & (t < zc), t, zc)
    return zc


def test_depth_points_world_and_normals():
    W, H, f = 160, 120, 150.0
    K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1]])
    c = [0.3, -0.2, 10.0]
    V = _look_down(c, yaw=0.4)
    dep = _render_box(c, V, K, W, H)
    nrm = np.zeros((H, W, 3))
    nrm[..., 2] = -1.0                    # atsuktos ne į kamerą – turi būti apverstos
    col = np.full((H, W, 3), 0.5)
    alpha = np.ones((H, W))
    alpha[:, :10] = 0.2                   # permatomi – praleidžiami
    P, N, C = surface.depth_points(dep, nrm, col, K, V, stride=2, min_alpha=0.5, alpha=alpha)
    assert len(P) == 60 * 75
    top = (np.abs(P[:, 0]) < 0.9) & (np.abs(P[:, 1]) < 0.9)
    assert np.allclose(P[top, 2], 2.0, atol=1e-6)
    assert np.allclose(P[~top & (np.hypot(P[:, 0], P[:, 1]) > 1.5), 2], 0.0, atol=1e-6)
    assert np.allclose(N[:, 2], 1.0)
    assert np.allclose(C, 0.5)


def test_voxel_mean():
    acc = surface.VoxelMean(0.1, flush_at=5)
    P = np.array([[0.01, 0.01, 0.01], [0.03, 0.05, 0.07], [1.05, 0, 0], [-0.05, 0, 0]])
    N = np.array([[0, 0, 1.0], [0, 0, 1.0], [1.0, 0, 0], [0, 1.0, 0]])
    C = np.array([[1, 0, 0], [0, 0, 1.0], [0, 1, 0], [0, 1, 0]])
    acc.add(P[:2], N[:2], C[:2])
    acc.add(P[2:], N[2:], C[2:])
    acc.add(P[:1] + 0.02, N[:1], C[:1])   # trečias taškas tame pačiame vokselyje
    Pm, Nm, Cm = acc.result(min_count=1)
    assert len(Pm) == 3
    k = np.argmin(np.linalg.norm(Pm - [0.03, 0.03, 0.03], axis=1))
    assert np.allclose(Pm[k], [(0.01 + 0.03 + 0.03) / 3, (0.01 + 0.05 + 0.03) / 3, (0.01 + 0.07 + 0.03) / 3])
    assert np.allclose(Cm[k], [2 / 3, 0, 1 / 3])
    assert np.allclose(np.linalg.norm(Nm, axis=1), 1.0)
    assert len(acc.result(min_count=2)[0]) == 1


def test_clean_mesh_drops_floaters_and_small_parts():
    ground = o3d.geometry.TriangleMesh.create_box(20, 20, 0.1).subdivide_midpoint(3)
    blob = o3d.geometry.TriangleMesh.create_sphere(0.3).translate([10, 10, 30])   # „debesėlis“ ore
    crumb = o3d.geometry.TriangleMesh.create_tetrahedron(0.05).translate([5, 5, 0.1])  # smulki atskira dalis
    mesh = ground + blob + crumb
    pts = np.random.default_rng(0).uniform([0, 0, 0], [20, 20, 0.1], (20000, 3))
    out = surface.clean_mesh(mesh, cKDTree(pts), far=1.0, log=lambda m: None)
    P = np.asarray(out.vertices)
    assert P[:, 2].max() < 1.0
    assert len(out.triangles) == len(ground.triangles)


def test_clean_mesh_simplifies():
    mesh = o3d.geometry.TriangleMesh.create_box(10, 10, 1).subdivide_midpoint(4)
    pts = np.asarray(mesh.vertices)
    out = surface.clean_mesh(mesh, cKDTree(pts), far=1.0, max_faces=500, log=lambda m: None)
    assert len(out.triangles) <= 500


def test_copy_coords(tmp_path):
    task, out = tmp_path / "t", tmp_path / "o"
    (task / "odm_georeferencing").mkdir(parents=True)
    (task / "odm_georeferencing" / "coords.txt").write_text("WGS84 UTM 34N\n500000 6100000\n")
    surface.copy_coords(str(task), str(out))
    assert (out / "odm_georeferencing" / "coords.txt").read_text().startswith("WGS84 UTM 34N")
    surface.copy_coords(str(tmp_path / "none"), str(tmp_path / "o2"))   # nėra – nieko
    assert not (tmp_path / "o2").exists()


def test_surface_pipeline_with_fakes(tmp_path, monkeypatch):
    """surface.py visa eiga be GPU: 2DGS atvaizdavimas – imitacija (žemė z = 1), Poisson – Open3D, texrecon –
    imitacinė programa (OBJ su UV ir PNG). Tikrinama: būsena, tinklas aukštyje, GLB, coords.txt, meta.json."""
    torch = pytest.importorskip("torch")
    import json
    import types

    import test_splat_io
    task = test_splat_io._fake_task(tmp_path / "task")
    (task / "odm_georeferencing").mkdir()
    (task / "odm_georeferencing" / "coords.txt").write_text("WGS84 UTM 34N\n500000 6100000\n")

    def rasterization_2dgs(means, quats, scales, opacities, colors, viewmats, Ks, width, height, render_mode="RGB",
                           distloss=False, **kw):
        V = viewmats[0]
        Rw = V[:3, :3]
        C = -Rw.T @ V[:3, 3]
        dirz = Rw.T[2, 2]                     # kameros z ašies pasaulio z komponentė (žemyn: −1)
        z = (1.0 - C[2]) / dirz               # z-gylis iki plokštumos z = 1 (statmena kamera)
        g = 0 * (means.sum() + quats.sum() + scales.sum() + opacities.sum())
        rgb = (colors[:, 0, :] * 0.28209479177387814 + 0.5).mean(0) * opacities.mean()
        img = torch.cat([rgb.view(1, 1, 1, 3).expand(1, height, width, 3),
                         (z + g).view(1, 1, 1, 1).expand(1, height, width, 1)], -1)
        alpha = torch.ones(1, height, width, 1)
        nrm = torch.zeros(1, height, width, 3)
        nrm[..., 2] = 1.0
        median = (z + g).view(1, 1, 1, 1).expand(1, height, width, 1)
        return img, alpha, nrm, nrm[0], torch.zeros(1, height, width, 1) + g, median, {}

    class MCMCStrategy:
        def __init__(self, **kw):
            pass

        def check_sanity(self, params, optimizers):
            assert set(params) == set(optimizers)

        def initialize_state(self):
            return {}

        def step_pre_backward(self, *a, **k):
            pass

        def step_post_backward(self, params, optimizers, state, step, info, lr):
            assert lr > 0

    g = types.ModuleType("gsplat")
    g.rasterization_2dgs = rasterization_2dgs
    gs = types.ModuleType("gsplat.strategy")
    gs.MCMCStrategy = MCMCStrategy
    monkeypatch.setitem(sys.modules, "gsplat", g)
    monkeypatch.setitem(sys.modules, "gsplat.strategy", gs)

    import mesh as meshmod

    def poisson(points_ply, out_ply, depth, trim=5.0):
        pc = o3d.io.read_point_cloud(points_ply)
        assert pc.has_normals() and len(pc.points) > 1000
        m, dens = o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(pc, depth=7)
        dens = np.asarray(dens)
        m.remove_vertices_by_mask((dens < np.quantile(dens, 0.1)).tolist())
        o3d.io.write_triangle_mesh(out_ply, m)
    monkeypatch.setattr(meshmod, "poisson", poisson)

    # Imitacinis texrecon: scenos katalogas (.cam + nuotraukos) → m.obj / m.mtl / PNG
    bin_dir = tmp_path / "mvstex"
    bin_dir.mkdir()
    tr = bin_dir / "texrecon"
    tr.write_text("""#!%s
import os, sys
import numpy as np
import open3d as o3d
from PIL import Image
scene, ply, out = sys.argv[1:4]
assert len([f for f in os.listdir(scene) if f.endswith('.cam')]) == 12
assert all(os.path.exists(os.path.join(scene, f[:-4] + '.tiff')) for f in os.listdir(scene) if f.endswith('.cam'))
m = o3d.io.read_triangle_mesh(ply)
V, F = np.asarray(m.vertices), np.asarray(m.triangles)
args = sys.argv[4:]
if '-L' in args:   # sujungtas parinkimas: nematomi (be nuotraukos) atskirti, po žymę kiekvienam trikampiui
    L = np.fromfile(args[args.index('-L') + 1], np.uint64)
    assert (L > 0).all() and len(L) == len(F)
elif '--no_intermediate_results' not in args:
    lab = np.ones(len(F), np.uint64)
    if 'gauss_clamping' in args:
        lab[::5] = 0           # „stiklas“ – atmestos visos nuotraukos
    else:
        lab[::10] = 0          # nematomi nė vienos nuotraukos – spalva iš 2DGS
    lab.tofile(out + '_labeling.vec')
Image.new('RGB', (8, 8), (90, 90, 90)).save(out + '_material0000_map_Kd.png')
open(out + '.mtl', 'w').write('newmtl material0000\\nmap_Kd ' + os.path.basename(out) + '_material0000_map_Kd.png\\n')
with open(out + '.obj', 'w') as f:
    f.write('mtllib ' + os.path.basename(out) + '.mtl\\n')
    f.writelines('v %%f %%f %%f\\n' %% tuple(v) for v in V)
    f.write('vt 0.2 0.2\\nvt 0.8 0.2\\nvt 0.5 0.8\\nusemtl material0000\\n')
    f.writelines('f %%d/1 %%d/2 %%d/3\\n' %% tuple(t + 1) for t in F)
""" % sys.executable)
    tr.chmod(0o755)
    monkeypatch.setenv("MVSTEX_BIN", str(bin_dir))
    import importlib
    importlib.reload(surface)
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["surface.py", "--task-dir", str(task), "--out-dir", str(out), "--steps", "60",
                                      "--device", "cpu", "--max-size", "200", "--fuse-size", "200", "--voxel", "0.3"])
    surface.main()
    st = json.load(open(out / "status.json"))
    assert st["state"] == "done", st
    assert (out / "odm_texturing" / "odm_textured_model_geo.glb").stat().st_size > 1000
    assert (out / "odm_georeferencing" / "coords.txt").is_file()
    assert not (out / "work").exists()
    meta = json.load(open(out / "meta.json"))
    # Nematomi trikampiai neprarasti (ne skylės): galutiniame modelyje – visi trikampiai, tarp jų ir 2DGS spalvos lapas
    import trimesh
    glb = trimesh.load(out / "odm_texturing" / "odm_textured_model_geo.glb")
    assert sum(len(g.faces) for g in glb.geometry.values()) == meta["faces"]
    assert meta["faces"] >= 100
    V = o3d.io.read_triangle_mesh(str(out / "surface_colors.ply")).vertices
    assert np.median(np.asarray(V)[:, 2]) == pytest.approx(1.0, abs=0.1)


def test_train_with_surface_queues_model_first(tmp_path, monkeypatch):
    """Aukščiausia kokybė: pagrindinis 3D modelis (2DGS) eilėje pirmas, realistiškas vaizdas – po jo; laukiant ODM
    abu laukia, atšaukus – atšaukiami abu."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    import test_splat_io
    u = "aaaaaaaa-1111-2222-3333-444444444444"
    test_splat_io._fake_task(tmp_path / "odm" / u)
    monkeypatch.setenv("SPLAT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("ENGINE_DATA", str(tmp_path / "engine"))
    monkeypatch.setenv("ODM_DATA", str(tmp_path / "odm"))
    import importlib
    import app
    importlib.reload(app)
    added = []
    monkeypatch.setattr(app.JOBS, "add", lambda kind, uuid, args=None, front=False: added.append(kind))
    monkeypatch.setattr(app.JOBS, "queued", lambda uuid, kind=None: kind in added)
    c = TestClient(app.app)
    assert c.post("/train", json={"uuid": u, "surface": True}).status_code == 200
    assert added == ["surface", "splat"]
    # be surface – tik realistiškas vaizdas
    added.clear()
    monkeypatch.setattr(app.JOBS, "queued", lambda uuid, kind=None: False)
    assert c.post("/train", json={"uuid": u}).status_code == 200
    assert added == ["splat"]
    # laukiama ODM: abu „laukia“, atšaukus – abu atšaukti
    added.clear()
    monkeypatch.setattr(app, "WAIT_POLL", 3600)
    assert c.post("/train", json={"uuid": u, "surface": True, "wait_odm": True}).status_code == 200
    assert app._surface_status(u)["state"] == "waiting" and added == []
    assert c.post("/cancel", json={"uuid": u}).json()["ok"]
    assert app._surface_status(u)["state"] == "cancelled"


def test_merge_labels():
    m = surface.merge_labels([3, 0, 2, 0], [1, 4, 1, 0])
    assert m.tolist() == [3, 4, 2, 0]


def test_append_unseen_faces(tmp_path):
    """Nematomi trikampiai pridedami prie OBJ su 2DGS spalva: viena spalva kiekvienam trikampiui, atskiras lapas."""
    from PIL import Image
    import texturing
    Image.new("RGB", (8, 8), (90, 90, 90)).save(tmp_path / "t.png")
    (tmp_path / "m.mtl").write_text("newmtl a\nmap_Kd t.png\n")
    (tmp_path / "m.obj").write_text("mtllib m.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\nvn 0 0 1\n"
                                    "usemtl a\nf 1/1/1 2/2/1 3/3/1\n")
    V = np.array([[0, 0, 5], [1, 0, 5], [0, 1, 5], [1, 1, 5]], float)
    C = np.array([[1, 0, 0], [1, 0, 0], [1, 0, 0], [0, 0, 1]], float)
    n = surface.append_unseen_faces(str(tmp_path / "m.obj"), V, [[0, 1, 2], [1, 3, 2]], C)
    assert n == 2
    out = tmp_path / "o"
    out.mkdir()
    texturing.import_obj(str(tmp_path / "m.obj"), str(out / "x"), work=str(tmp_path), log=lambda m: None)
    d = np.load(tmp_path / "texture_uv.npz")
    assert len(d["F"]) == 3 and list(d["page"]) == [0, 1, 1]
    assert np.allclose(d["V"][d["F"][1]], V[[0, 1, 2]])
    import ortho
    pages = {i: np.asarray(Image.open(str(p)).convert("RGB"), np.float32) for i, p in enumerate(d["pages"])}
    c1 = ortho._sample(pages, np.array([1]), d["uv"][1, :1])[0]
    c2 = ortho._sample(pages, np.array([1]), d["uv"][2, :1])[0]
    assert c1[0] > 200 and c1[2] < 60          # raudonas (visos viršūnės raudonos)
    assert np.allclose(c2, [170, 0, 85], atol=15)  # vidurkis: 2 raudonos + 1 mėlyna viršūnė


def test_facade_waves_removed():
    """Stiklo fasado bangos (kinta išilgai sienos) išlyginamos; aukštų atbraila (kinta su aukščiu) ir žemė lieka."""
    import mesh as meshmod
    rng = np.random.default_rng(0)
    gy, gz = np.meshgrid(np.arange(0, 40, 0.1), np.arange(0, 30, 0.1))
    y, z = gy.ravel(), gz.ravel()
    ledge = np.where((z % 3.0) < 0.3, 0.4, 0.0)                        # aukštų atbrailos
    wave = 0.25 * np.sin(y * 1.3) + rng.normal(0, 0.02, len(y))       # horizontalios bangos
    wall = np.c_[50 + ledge + wave, y, z]
    gx, gyy = np.meshgrid(np.arange(0, 49, 0.1), np.arange(-5, 45, 0.1))   # žemė – daugiausia ploto
    ground = np.c_[gx.ravel(), gyy.ravel(), np.zeros(gx.size)]
    V = np.concatenate([ground, wall])
    planes = meshmod.wall_planes(V, log=lambda m: None)
    assert planes
    V2, n = meshmod.regularize_facades(V, planes)
    w2 = V2[len(ground):]
    mid = (w2[:, 1] > 8) & (w2[:, 1] < 32) & (w2[:, 2] > 5)
    resid = w2[mid, 0] - 50 - ledge[mid]
    assert n > len(wall) * 0.6
    assert np.std(resid) < 0.5 * np.std(wave[mid])
    assert np.allclose(V2[: len(ground)], ground)


def test_logs_endpoint(tmp_path, monkeypatch):
    """/logs: paskutinės 2DGS ir realistiško vaizdo žurnalų eilutės; nėra – tušti sąrašai; blogas ID – 400."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    monkeypatch.setenv("SPLAT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("ENGINE_DATA", str(tmp_path / "engine"))
    monkeypatch.setenv("ODM_DATA", str(tmp_path / "odm"))
    import importlib
    import app
    importlib.reload(app)
    u = "aaaaaaaa-1111-2222-3333-444444444444"
    (tmp_path / "data" / u / "surface").mkdir(parents=True)
    (tmp_path / "data" / u / "surface" / "surface.log").write_text("".join("eil %d\n" % i for i in range(200)))
    c = TestClient(app.app)
    r = c.get("/logs", params={"uuid": u, "lines": 5}).json()
    assert r["surface"] == ["eil 195", "eil 196", "eil 197", "eil 198", "eil 199"] and r["splat"] == []
    assert c.get("/logs", params={"uuid": "../x"}).status_code == 400


def test_flatten_roofs():
    """Banguotas plokščias stogas (30 m) ir parapetas (31 m) suvedami į savo aukštį; žemė ir siena nekeičiamos."""
    import mesh as meshmod
    rng = np.random.default_rng(0)
    gx, gy = np.meshgrid(np.arange(0, 60, 0.2), np.arange(0, 60, 0.2))
    ground = np.c_[gx.ravel(), gy.ravel(), 0.3 * np.sin(gx.ravel() / 5)]           # nelygi žemė
    rx, ry = np.meshgrid(np.arange(20, 40, 0.1), np.arange(20, 40, 0.1))
    roof = np.c_[rx.ravel(), ry.ravel(), 30 + rng.normal(0, 0.04, rx.size)]
    px = np.arange(20, 40, 0.02)
    par = np.c_[np.r_[px, px], np.r_[np.full(len(px), 20.0), np.full(len(px), 40.0)], 31 + rng.normal(0, 0.04, 2 * len(px))]
    wz = np.arange(0, 30, 0.1)
    wall = np.c_[np.full(len(wz), 20.0), np.full(len(wz), 30.0), wz]
    V = np.concatenate([ground, roof, par, wall])
    N = np.zeros_like(V)
    N[:, 2] = 1
    N[-len(wall):] = [1, 0, 0]
    V2, nlev, n = meshmod.flatten_roofs(V, N, min_count=500)
    r2 = V2[len(ground):len(ground) + len(roof), 2]
    p2 = V2[len(ground) + len(roof):len(ground) + len(roof) + len(par), 2]
    lv_r, lv_p = np.median(r2), np.median(p2)
    assert nlev >= 2 and abs(lv_r - 30) < 0.01 and abs(lv_p - 31) < 0.01
    assert np.mean(r2 == lv_r) > 0.99 and np.mean(p2 == lv_p) > 0.99   # išskyrus retas > band išskirtis
    assert np.allclose(V2[:len(ground)], ground) and np.allclose(V2[-len(wall):], wall)
