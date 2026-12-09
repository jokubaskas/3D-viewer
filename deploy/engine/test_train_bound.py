# python -m pytest deploy/engine/test_train_bound.py – paviršiui pririšti splatai (be GPU)
import json
import os
import sys
import types

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
torch = pytest.importorskip("torch")
o3d = pytest.importorskip("open3d")
import train_bound  # noqa: E402


def _quat_to_R(q):
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def test_rotmat_to_quat_roundtrip():
    from scipy.spatial.transform import Rotation
    R = Rotation.random(500, random_state=0).as_matrix()
    q = train_bound.rotmat_to_quat(torch.tensor(R, dtype=torch.float64)).numpy()
    for k in range(len(R)):
        assert np.allclose(_quat_to_R(q[k]), R[k], atol=1e-6)


def test_bound_splats_lie_on_surface():
    N = np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0], [0.6, 0, 0.8]], np.float32)
    P = np.zeros((4, 3), np.float32)
    m = train_bound.Bound(P, N, np.full((4, 3), 0.5, np.float32), 0.05, 1, torch.device("cpu"))
    with torch.no_grad():
        m.p["offset"].fill_(100.0)        # labai didelis – vis tiek ne daugiau MAX_OFFSET
        m.p["theta"].copy_(torch.tensor([0.0, 1.0, 2.0, 3.0]))
    means, quats, ls, _, _ = m.gaussians()
    d = means.detach().numpy()
    assert np.allclose(np.linalg.norm(d, axis=1), train_bound.MAX_OFFSET, atol=1e-6)
    for k in range(4):
        R = _quat_to_R(quats[k].detach().numpy())
        assert np.allclose(R[:, 2], N[k] / np.linalg.norm(N[k]), atol=1e-5)   # lapelio normalė = paviršiaus normalė
    sc = torch.exp(ls).detach().numpy()
    assert (sc[:, 2] < 0.05 * sc[:, :2].min(1)).all()                          # plokšti


def test_sample_surface_area_weighted():
    V = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 5], [1, 0, 5], [0, 1, 5]], float)
    F = np.array([[0, 1, 2], [3, 4, 5]])
    C = np.zeros((6, 3))
    C[:3] = [1, 0, 0]
    P, N, col, sp = train_bound.sample_surface(V, F, C, 10000)
    big = P[:, 2] < 1
    assert 0.98 < big.mean() < 1.0                       # plotų santykis 100 : 1
    assert np.allclose(np.abs(N[:, 2]), 1)
    assert np.allclose(col[big], [1, 0, 0])
    assert sp == pytest.approx(np.sqrt(50.5 / 10000), rel=1e-6)


def test_train_dispatches_to_bound(tmp_path, monkeypatch):
    """train.py --bound: jei 2DGS modelis yra – mokoma ant jo paviršiaus; splatai lieka ant plokštumos z = 1."""
    import test_splat_io

    def rasterization(means, quats, scales, opacities, colors, viewmats, Ks, width, height, render_mode="RGB", **kw):
        rgb = (colors[:, 0, :] * 0.28209479177387814 + 0.5).mean(0) * opacities.mean() + 0 * (scales.mean() + quats.mean() + means.mean())
        return rgb.view(1, 1, 1, 3).expand(1, height, width, 3), torch.ones(1, height, width, 1), {}

    g = types.ModuleType("gsplat")
    g.rasterization = rasterization
    gs = types.ModuleType("gsplat.strategy")
    gs.MCMCStrategy = object
    monkeypatch.setitem(sys.modules, "gsplat", g)
    monkeypatch.setitem(sys.modules, "gsplat.strategy", gs)
    task = test_splat_io._fake_task(tmp_path / "task")
    out = tmp_path / "out"
    (out / "surface").mkdir(parents=True)
    m = o3d.geometry.TriangleMesh.create_box(50, 20, 0.01).translate([0, -10, 1.0]).subdivide_midpoint(3)
    m.paint_uniform_color([0.2, 0.4, 0.6])
    o3d.io.write_triangle_mesh(str(out / "surface" / "surface_colors.ply"), m)
    import importlib
    import train
    importlib.reload(train)
    monkeypatch.setattr(sys, "argv", ["train.py", "--task-dir", str(task), "--out-dir", str(out), "--steps", "60",
                                      "--device", "cpu", "--max-size", "200", "--cap", "3000", "--bound"])
    train.main()
    st = json.load(open(out / "status.json"))
    assert st["state"] == "done", st
    meta = json.load(open(out / "meta.json"))
    assert 2900 <= meta["splats"] <= 3000
    import splat_io
    v = splat_io.read_ply_vertices(str(out / "scene.ply"))
    z = np.asarray(v["z"])
    assert ((z > 0.9) & (z < 1.07)).all()               # ant dėžės paviršių (±5 cm)
