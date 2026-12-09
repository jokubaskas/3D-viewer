# Atea 3D Matuoklis – 3D modelis iš realistiško vaizdo: 2D Gaussian Splatting (gsplat, Apache 2.0) → gyliai ir
# normalės iš kiekvienos kameros → orientuotas taškų debesis (vokselių vidurkiai) → Screened Poisson (PoissonRecon per
# pycolmap, MIT) → valymas → nuotraukų tekstūra (mvs-texturing – BSD, kaip ODM).
# (Open3D 0.20 TSDF suliejimas grąžina tuščią tinklą – todėl Poisson.)
#
# 2DGS splatai – plokšti diskai, priglundantys prie paviršiaus (normalių ir gylio suderinamumo baudos), todėl iš jų
# atvaizduoti gyliai – švarūs paviršiai, o ne „debesėliai“. Kameros ir pradiniai taškai – iš baigto ODM projekto (kaip
# train.py), rezultatas – tame pačiame vietiniame rėme kaip ODM modelis (coords.txt nukopijuojamas), ODM katalogų
# struktūra: <out>/odm_texturing/odm_textured_model_geo.glb – programa jį atidaro kaip įprastą 3D modelį.
#
# Paleidžia app.py:  python surface.py --task-dir /odm-data/<uuid> --out-dir /data/<uuid>/surface
import argparse
import json
import os
import random
import shutil
import subprocess
import time

import numpy as np

import splat_io

MVSTEX = os.environ.get("MVSTEX_BIN", "/opt/mvstex")


def write_status(out_dir, **kw):
    p = os.path.join(out_dir, "status.json")
    try:
        cur = json.load(open(p))
    except (OSError, ValueError):
        cur = {}
    cur.update(kw, updated=time.time())
    with open(p + ".tmp", "w") as f:
        json.dump(cur, f)
    os.replace(p + ".tmp", p)


# ---------------------------------------------------------------- be GPU (testuojama test_surface.py)
def fusion_voxel(spacing, extent, voxel=0.0):
    """Taškų vidurkinimo vokselis (m): ~0,6 ODM taškų debesies tankio, 2,5–6 cm (anksčiau 2 × tankis – 12,7 cm:
    fasadų detalės išnykdavo, paviršius banguotas) ir ne daugiau kaip 12 000 vokselių per didžiausią scenos kraštinę
    (RAM ir Poisson gylis ≤ 13)."""
    if voxel > 0:
        return float(voxel)
    return float(max(np.clip(0.6 * spacing, 0.025, 0.06), extent / 12000.0))


def depth_points(depth, normals, colors, K, viewmat, stride=2, min_alpha=None, alpha=None):
    """Kameros gylio žemėlapis (z-gylis, H×W), pasaulio normalės (H×W×3) ir spalvos → pasaulio taškai su normalėmis,
    atsuktomis į kamerą. Imamas kas `stride` pikselis; gylis 0 / ne baigtinis – praleidžiamas."""
    H, W = depth.shape
    v, u = np.mgrid[stride // 2:H:stride, stride // 2:W:stride]
    z = depth[v, u]
    ok = np.isfinite(z) & (z > 0)
    if alpha is not None and min_alpha is not None:
        ok &= alpha[v, u] >= min_alpha
    u, v, z = u[ok], v[ok], z[ok]
    xc = np.stack([(u + 0.5 - K[0, 2]) / K[0, 0] * z, (v + 0.5 - K[1, 2]) / K[1, 1] * z, z], 1)
    R, t = viewmat[:3, :3], viewmat[:3, 3]
    P = (xc - t) @ R          # Rᵀ (x − t)
    N = normals[v, u].astype(np.float64)
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
    C = -R.T @ t
    flip = ((C - P) * N).sum(1) < 0
    N[flip] *= -1
    return P, N, colors[v, u]


class VoxelMean:
    """Taškų, normalių ir spalvų vidurkiai vokseliuose (atmintis – tik užimti vokseliai). Nauji taškai kaupiami
    buferyje ir sujungiami su vokseliais, kai jų susidaro `flush_at`."""

    def __init__(self, voxel, flush_at=8_000_000):
        self.voxel, self.flush_at = voxel, flush_at
        self.keys = np.zeros(0, np.int64)
        self.sums = np.zeros((0, 10))          # x y z nx ny nz r g b n
        self.buf, self.nbuf = [], 0

    @staticmethod
    def _key(ijk):
        ijk = ijk + (1 << 20)
        return (ijk[:, 0] << 42) | (ijk[:, 1] << 21) | ijk[:, 2]

    def add(self, P, N, C):
        if len(P):
            self.buf.append(np.concatenate([P, N, np.asarray(C, np.float64), np.ones((len(P), 1))], 1))
            self.nbuf += len(P)
            if self.nbuf >= self.flush_at:
                self._flush()

    def _flush(self):
        if not self.buf:
            return
        rows = np.concatenate(self.buf)
        self.buf, self.nbuf = [], 0
        keys = np.concatenate([self.keys, self._key(np.floor(rows[:, :3] / self.voxel).astype(np.int64))])
        sums = np.concatenate([self.sums, rows])
        self.keys, inv = np.unique(keys, return_inverse=True)
        self.sums = np.zeros((len(self.keys), 10))
        np.add.at(self.sums, inv.ravel(), sums)

    def result(self, min_count=1):
        self._flush()
        s = self.sums[self.sums[:, 9] >= min_count]
        P = s[:, :3] / s[:, 9:10]
        N = s[:, 3:6]
        N = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
        return P, N, s[:, 6:9] / s[:, 9:10]


def keep_near(vertices, kdtree, far):
    """True – tinklo viršūnė ne toliau kaip `far` m nuo ODM taškų / tinklo (kitos – dangus, atspindžiai)."""
    return splat_io.near_points_mask(vertices, kdtree, far)


def clean_mesh(mesh, kdtree, far, min_share=0.002, max_faces=3_000_000, log=print):
    """Open3D tinklas: pašalinamos viršūnės toli nuo ODM duomenų ir smulkios atskiros dalys, supaprastinama."""
    V = np.asarray(mesh.vertices)
    if not len(V):
        return mesh
    bad = ~keep_near(V, kdtree, far)
    if bad.any():
        mesh.remove_vertices_by_mask(bad.tolist())
    tri_c, n_c, _ = mesh.cluster_connected_triangles()
    tri_c, n_c = np.asarray(tri_c), np.asarray(n_c)
    if len(n_c):
        small = n_c[tri_c] < max(100, min_share * len(tri_c))
        mesh.remove_triangles_by_mask(small.tolist())
    mesh.remove_unreferenced_vertices()
    mesh.remove_degenerate_triangles()
    nf = len(mesh.triangles)
    if nf > max_faces:
        mesh = mesh.simplify_quadric_decimation(max_faces)
        mesh.remove_unreferenced_vertices()
    log("Tinklas: %d → %d trikampių (pašalinta %d viršūnių ore)" % (nf, len(mesh.triangles), int(bad.sum())))
    return mesh


def merge_labels(clamped, plain):
    """Trikampių nuotraukų parinkimas: su išskirčių atmetimu (judantys automobiliai, žmonės, vėliavos – ne iš tų
    nuotraukų, kur jie „pravažiuoja“), o kur atmetimas atmetė visas nuotraukas (stiklas: atspindžiai kiekvienoje
    skirtingi) – geriausia nuotrauka be atmetimo. 0 – trikampis nematomas."""
    clamped, plain = np.asarray(clamped, np.uint64), np.asarray(plain, np.uint64)
    return np.where(clamped > 0, clamped, plain)


def append_unseen_faces(obj_path, V, F, C, cell=4, max_side=8192):
    """Trikampiai, kurių nemato nė viena nuotrauka (ODM / texrecon juos dažo pilkai – „taškuoti“ ruožai ant stiklo, pastato
    apačia), pridedami prie tekstūruoto OBJ su spalva iš 2DGS modelio: kiekvienam – vienspalvis langelis atskirame
    tekstūros lape. V, C – viršūnės ir jų spalvos (0..1), F – tik šie trikampiai (viršūnių indeksai V)."""
    from PIL import Image
    F = np.asarray(F, np.int64)
    if not len(F):
        return 0
    side = int(np.ceil(np.sqrt(len(F))))
    cell = max(1, min(cell, max_side // max(1, side)))
    if side * cell > max_side:   # labai daug – lieka tik tiek, kiek telpa
        side = max_side // cell
        F = F[: side * side]
    col = (np.clip(np.asarray(C, np.float64)[F].mean(1), 0, 1) * 255).astype(np.uint8)
    grid = np.zeros((side * side, 3), np.uint8)
    grid[: len(F)] = col
    img = np.repeat(np.repeat(grid.reshape(side, side, 3), cell, 0), cell, 1)
    d = os.path.dirname(obj_path)
    tex = os.path.splitext(os.path.basename(obj_path))[0] + "_unseen.png"
    Image.fromarray(img).save(os.path.join(d, tex))
    lines = open(obj_path).read().splitlines()
    nv = sum(1 for l in lines if l.startswith("v "))
    nt = sum(1 for l in lines if l.startswith("vt "))
    mtl = next((l.split(None, 1)[1].strip() for l in lines if l.startswith("mtllib ")), None)
    if mtl is None:
        raise RuntimeError("OBJ be mtllib")
    with open(os.path.join(d, mtl), "a") as f:
        f.write("\nnewmtl atea_unseen\nKa 1 1 1\nKd 1 1 1\nmap_Kd %s\n" % tex)
    k = np.arange(len(F))
    u = ((k % side) + 0.5) / side
    v = 1.0 - ((k // side) + 0.5) / side
    used, inv = np.unique(F, return_inverse=True)
    with open(obj_path, "a") as f:
        f.write("\n")
        f.writelines("v %.6f %.6f %.6f\n" % tuple(p) for p in np.asarray(V, np.float64)[used])
        f.writelines("vt %.6f %.6f\n" % (a, b) for a, b in zip(u, v))
        f.write("usemtl atea_unseen\n")
        fi = inv.reshape(-1, 3) + nv + 1
        f.writelines("f %d/%d %d/%d %d/%d\n" % (a, t, b, t, c, t) for (a, b, c), t in zip(fi, k + nt + 1))
    return len(F)


def texture_two_pass(tr, scene, ply, work, log=print, run=None, colors=None):
    """mvs-texturing dviem būdais: su gauss_clamping (išskirčių atmetimu) ir be jo; trikampiai, kuriems atmetimas
    nepaliko nė vienos nuotraukos, imami iš antrojo. Trikampiai, kurių nemato nė viena nuotrauka, tekstūruojami ne
    pilkai, o 2DGS spalva (colors – tinklo viršūnių spalvos 0..1). Grąžina tekstūruoto OBJ kelią."""
    run = run or (lambda cmd: subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL))
    base = [tr, scene, ply]
    common = ["-d", "gmi", "-t", "none", "--keep_unseen_faces"]
    os.makedirs(work, exist_ok=True)
    gc = os.path.join(work, "gc")
    run(base + [gc] + common + ["-o", "gauss_clamping"])          # tarpiniai rezultatai – ir <prefix>_labeling.vec
    lab_gc = np.fromfile(gc + "_labeling.vec", np.uint64)
    unseen = float(np.mean(lab_gc == 0)) if len(lab_gc) else 0.0
    if unseen < 0.002:
        log("Tekstūra: be nuotraukos liko %.2f %% trikampių – papildomas etapas nereikalingas" % (100 * unseen))
        return gc + ".obj"
    pl = os.path.join(work, "plain")
    run(base + [pl] + common + ["-o", "none"])
    lab = merge_labels(lab_gc, np.fromfile(pl + "_labeling.vec", np.uint64))
    log("Tekstūra: %.1f %% trikampių (stiklas) – iš geriausios nuotraukos, kiti – be judančių objektų"
        % (100 * float(np.mean((lab_gc == 0) & (lab > 0)))))
    drop = lab == 0
    hidden = None
    if drop.any() and colors is not None:
        # Nematomi trikampiai – atskirai (texrecon juos dažytų pilkai), vėliau pridedami su 2DGS spalva
        import open3d as o3d
        m = o3d.io.read_triangle_mesh(ply)
        V, F = np.asarray(m.vertices).copy(), np.asarray(m.triangles).copy()
        hidden = F[drop]
        m.remove_triangles_by_mask(drop.tolist())
        m.remove_unreferenced_vertices()
        ply = os.path.join(work, "visible.ply")
        o3d.io.write_triangle_mesh(ply, m, write_ascii=False)
        lab = lab[~drop]
    lab_file = os.path.join(work, "merged_labeling.vec")
    lab.tofile(lab_file)
    fin = os.path.join(work, "m")
    run([tr, scene, ply, fin, "-L", lab_file, "-t", "none", "--keep_unseen_faces", "--no_intermediate_results"])
    if hidden is not None:
        n = append_unseen_faces(fin + ".obj", V, hidden, colors)
        log("Nuotraukose nematomi trikampiai: %d (%.1f %%) – spalva iš 2DGS modelio, ne pilka"
            % (n, 100 * float(drop.mean())))
    return fin + ".obj"


def copy_coords(task_dir, out_dir):
    src = os.path.join(task_dir, "odm_georeferencing", "coords.txt")
    if os.path.isfile(src):
        dst = os.path.join(out_dir, "odm_georeferencing")
        os.makedirs(dst, exist_ok=True)
        shutil.copy(src, os.path.join(dst, "coords.txt"))


# ---------------------------------------------------------------- mokymas ir tinklas (GPU)
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--steps", type=int, default=30000)
    ap.add_argument("--max-size", type=int, default=1600, help="nuotraukų ilgesnė kraštinė mokant (px)")
    ap.add_argument("--fuse-size", type=int, default=2000, help="gylių atvaizdavimo kraštinė (px)")
    ap.add_argument("--cap", type=int, default=2_500_000, help="didžiausias splatų skaičius")
    ap.add_argument("--max-points", type=int, default=1_500_000)
    ap.add_argument("--depth-weight", type=float, default=0.3, help="gylio priežiūros iš ODM taškų svoris")
    ap.add_argument("--normal-weight", type=float, default=0.05)
    ap.add_argument("--dist-weight", type=float, default=0.01, help="2DGS gylio sklaidos bauda (paviršiai ploni)")
    ap.add_argument("--voxel", type=float, default=0.0, help="taškų vidurkinimo vokselis (m); 0 – pagal taškų tankį")
    ap.add_argument("--max-faces", type=int, default=3_000_000)
    ap.add_argument("--device", default="cuda", help=argparse.SUPPRESS)
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    write_status(a.out_dir, state="preparing", step=0, steps=a.steps, message="Ruošiamos nuotraukos ir taškai")

    import torch
    import torch.nn.functional as F
    from gsplat import rasterization_2dgs
    from gsplat.strategy import MCMCStrategy
    from scipy.spatial import cKDTree

    from train import Images, ssim

    if a.device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("NVIDIA GPU nepasiekiama (CUDA)")
    dev = torch.device(a.device)
    torch.manual_seed(0)
    random.seed(0)
    t0 = time.time()

    cams = splat_io.load_cameras(a.task_dir)
    if len(cams) < 10:
        raise RuntimeError("per mažai kamerų ODM rekonstrukcijoje (%d)" % len(cams))
    pc = os.path.join(a.task_dir, "odm_filterpoints", "point_cloud.ply")
    if not os.path.isfile(pc):
        raise RuntimeError("nerastas ODM taškų debesis (odm_filterpoints/point_cloud.ply)")
    tr = os.path.join(MVSTEX, "texrecon")
    if not os.access(tr, os.X_OK):
        raise RuntimeError("nerasta mvs-texturing programa (%s)" % tr)
    xyz, rgb = splat_io.load_points(pc, a.max_points)
    centers = splat_io.camera_centers(cams)
    scene_scale = float(np.linalg.norm(centers - centers.mean(0), axis=1).max()) * 1.1
    kd = cKDTree(xyz)
    d, _ = kd.query(xyz, k=4)
    spacing = float(np.median(np.sqrt((d[:, 1:] ** 2).mean(1))))
    # Stiklas / tamsios sienos – ODM tinklo viršūnės ten, kur taškų nėra (kaip train.py)
    keep_kd = kd
    mesh_xyz = splat_io.load_mesh_vertices(a.task_dir)
    if mesh_xyz is not None:
        gap = splat_io.mesh_gap_points(kd, mesh_xyz, max(0.3, 3 * spacing), max(1, a.max_points // 3))
        if len(gap):
            xyz = np.concatenate([xyz, gap])
            rgb = np.concatenate([rgb, np.full((len(gap), 3), 0.5, np.float32)])
            d, _ = cKDTree(xyz).query(xyz, k=4)
        keep_kd = cKDTree(np.concatenate([xyz, mesh_xyz]))
    print("Kamerų: %d, taškų: %d, tankis %.3f m, scenos dydis %.1f m" % (len(cams), len(xyz), spacing, scene_scale),
          flush=True)

    dist = np.sqrt((d[:, 1:] ** 2).mean(1)).clip(1e-3, scene_scale * 0.01)
    n = len(xyz)
    deg = 2
    K = (deg + 1) ** 2 - 1
    # 2DGS diskas: naudojami tik pirmi du masteliai, trečias (storis) – labai mažas, kad MCMC triukšmas nestumtų
    # splatų statmenai paviršiui
    sc0 = np.log(np.stack([dist, dist, dist * 1e-3], 1)).astype(np.float32)
    params = torch.nn.ParameterDict({
        "means": torch.nn.Parameter(torch.tensor(xyz, device=dev)),
        "scales": torch.nn.Parameter(torch.tensor(sc0, device=dev)),
        "quats": torch.nn.Parameter(F.normalize(torch.randn(n, 4, device=dev), dim=-1)),
        "opacities": torch.nn.Parameter(torch.logit(torch.full((n,), 0.5, device=dev))),
        "sh0": torch.nn.Parameter(((torch.tensor(rgb, device=dev) - 0.5) / splat_io.SH_C0)[:, None, :]),
        "shN": torch.nn.Parameter(torch.zeros(n, K, 3, device=dev)),
    })
    lrs = {"means": 1.6e-4 * scene_scale, "scales": 5e-3, "quats": 1e-3, "opacities": 5e-2, "sh0": 2.5e-3, "shN": 2.5e-3 / 20}
    optimizers = {k: torch.optim.Adam([{"params": params[k], "lr": lr, "name": k}], eps=1e-15) for k, lr in lrs.items()}
    sched = torch.optim.lr_scheduler.ExponentialLR(optimizers["means"], gamma=0.01 ** (1.0 / a.steps))
    strategy = MCMCStrategy(cap_max=a.cap, refine_stop_iter=int(a.steps * 0.8))
    strategy.check_sanity(params, optimizers)
    state = strategy.initialize_state()

    write_status(a.out_dir, message="Nuskaitomos nuotraukos")
    imgs = Images(cams, a.max_size)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 4)) as ex:
        list(ex.map(imgs.get, range(len(cams))))
    if dev.type == "cuda":
        img_bytes = sum(v[0].numel() for v in imgs.cache.values())
        on_gpu = img_bytes < 0.15 * torch.cuda.get_device_properties(dev).total_memory
        for k, (t, Kc) in list(imgs.cache.items()):
            imgs.cache[k] = (t.to(dev) if on_gpu else t.pin_memory(), Kc)
    viewmats = torch.tensor(np.stack([c["viewmat"] for c in cams]), device=dev, dtype=torch.float32)

    DEPTH_CELL = 4
    pts_t = torch.tensor(xyz, device=dev)
    depth_cache = {}

    def depth_target(i, H, W, Kc):
        if (i, H) in depth_cache:
            return depth_cache[(i, H)]
        V = viewmats[i]
        pcam = pts_t @ V[:3, :3].T + V[:3, 3]
        z = pcam[:, 2]
        ok = z > 0.1
        u = Kc[0, 0] * pcam[:, 0] / z.clamp_min(1e-6) + Kc[0, 2]
        v = Kc[1, 1] * pcam[:, 1] / z.clamp_min(1e-6) + Kc[1, 2]
        hs, ws = H // DEPTH_CELL, W // DEPTH_CELL
        ui, vi = (u / DEPTH_CELL).floor().long(), (v / DEPTH_CELL).floor().long()
        ok &= (ui >= 0) & (ui < ws) & (vi >= 0) & (vi < hs)
        dmin = torch.full((hs * ws,), float("inf"), device=dev)
        dmin.scatter_reduce_(0, (vi * ws + ui)[ok], z[ok], reduce="amin")
        depth_cache[(i, H)] = dmin.view(hs, ws)
        return depth_cache[(i, H)]

    def render(i, Kc, W, H, sh, distloss=False):
        return rasterization_2dgs(
            params["means"], params["quats"], torch.exp(params["scales"]), torch.sigmoid(params["opacities"]),
            torch.cat([params["sh0"], params["shN"]], 1), viewmats[i][None],
            torch.tensor(Kc, device=dev, dtype=torch.float32)[None], W, H, sh_degree=sh, near_plane=0.1,
            render_mode="RGB+ED", distloss=distloss)

    cancel = os.path.join(a.out_dir, "cancel")
    normal_from, dist_from = int(0.3 * a.steps), int(0.1 * a.steps)
    order = []
    t_train = time.time()
    write_status(a.out_dir, state="training", message="Mokoma (2DGS)", cameras=len(cams))
    for step in range(a.steps):
        if not order:
            order = list(range(len(cams)))
            random.shuffle(order)
        i = order.pop()
        gt_u8, Kc = imgs.get(i)
        gt = gt_u8.to(dev, non_blocking=True).float() / 255.0
        H, W = gt.shape[:2]
        colors, alphas, normals, normals_d, distort, _median, info = render(i, Kc, W, H, min(step // 1000, deg),
                                                                              distloss=step >= dist_from)
        strategy.step_pre_backward(params, optimizers, state, step, info)
        img = colors[0, ..., :3].clamp(0, 1)
        l1 = (img - gt).abs().mean()
        loss = 0.8 * l1 + 0.2 * (1 - ssim(img, gt))
        loss = loss + 0.01 * torch.sigmoid(params["opacities"]).mean() + 0.01 * torch.exp(params["scales"][:, :2]).mean()
        if step >= normal_from:
            # Disko normalė turi sutapti su paviršiaus normale iš gylio – splatai „guli“ ant paviršiaus
            nerr = 1 - (normals[0] * normals_d * alphas[0].detach()).sum(-1)
            loss = loss + a.normal_weight * nerr.mean()
        if step >= dist_from:
            loss = loss + a.dist_weight * distort.mean()
        if a.depth_weight > 0:
            dt = depth_target(i, H, W, Kc)
            c0 = DEPTH_CELL // 2
            ed = colors[0, c0::DEPTH_CELL, c0::DEPTH_CELL, 3][: dt.shape[0], : dt.shape[1]]
            m = torch.isfinite(dt) & (alphas[0, c0::DEPTH_CELL, c0::DEPTH_CELL, 0][: dt.shape[0], : dt.shape[1]] > 0.5)
            if m.any():
                wd = a.depth_weight * (0.1 + 0.9 * (1 - step / a.steps))
                loss = loss + wd * ((ed[m] - dt[m]).abs() / dt[m]).mean()
        loss.backward()
        for opt in optimizers.values():
            opt.step()
            opt.zero_grad(set_to_none=True)
        sched.step()
        strategy.step_post_backward(params, optimizers, state, step, info, lr=sched.get_last_lr()[0])
        if step % 100 == 0 or step == a.steps - 1:
            eta = None
            if step >= 500:
                eta = (time.time() - t_train) / step * (a.steps - step)
            write_status(a.out_dir, step=step + 1, eta=round(eta) if eta else None, splats=int(params["means"].shape[0]),
                         loss=round(float(l1.detach()), 4))
            if step % 1000 == 0:
                print("žingsnis %d/%d, l1 %.4f, splatų %d, liko ~%s min." % (
                      step, a.steps, float(l1.detach()), params["means"].shape[0], "?" if eta is None else int(eta / 60)),
                      flush=True)
            if os.path.exists(cancel):
                write_status(a.out_dir, state="cancelled", message="Atšaukta")
                return

    # ---------------------------------------------------------------- gyliai → orientuoti taškai → Poisson
    import open3d as o3d

    import mesh as meshmod
    write_status(a.out_dir, state="meshing", message="Gyliai iš kamerų → 3D tinklas")
    extent = float(np.ptp(xyz, axis=0).max())
    voxel = fusion_voxel(spacing, extent, a.voxel)
    acc = VoxelMean(voxel)
    with torch.no_grad():
        for i, c in enumerate(cams):
            s = min(1.0, a.fuse_size / max(c["width"], c["height"]))
            W, H = max(8, round(c["width"] * s)), max(8, round(c["height"] * s))
            Kc = c["K"].copy()
            Kc[0] *= W / c["width"]
            Kc[1] *= H / c["height"]
            colors, alphas, normals, _nd, _d, median, _ = render(i, Kc, W, H, deg)
            # Mediana – gylis, kur permatomumas pasiekia 50 % (ryškus paviršius, ne „vidurkis“ tarp sluoksnių)
            P, N, C = depth_points(median[0, ..., 0].cpu().numpy(), normals[0].cpu().numpy(),
                                   colors[0, ..., :3].clamp(0, 1).cpu().numpy(), Kc, c["viewmat"], stride=2,
                                   min_alpha=0.5, alpha=alphas[0, ..., 0].cpu().numpy())
            acc.add(P, N, C)
            if i % 20 == 0:
                write_status(a.out_dir, message="Gyliai iš kamerų: %d / %d" % (i + 1, len(cams)))
                if os.path.exists(cancel):
                    write_status(a.out_dir, state="cancelled", message="Atšaukta")
                    return
    del params, optimizers, imgs, depth_cache
    if dev.type == "cuda":
        torch.cuda.empty_cache()
    P, N, C = acc.result(min_count=2)
    del acc
    # Taškai toli nuo ODM duomenų (dangus, atspindžiai) – pašalinami dar prieš Poisson
    near = keep_near(P, keep_kd, max(1.0, 8 * spacing))
    P, N, C = P[near], N[near], C[near]
    print("Taškai iš realistiško vaizdo: %d (vokselis %.3f m, pašalinta ore %d)" % (len(P), voxel, int((~near).sum())),
          flush=True)
    if len(P) < 1000:
        raise RuntimeError("iš realistiško vaizdo per mažai paviršiaus taškų (%d)" % len(P))
    work = os.path.join(a.out_dir, "work")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    pcd = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(P))
    pcd.normals = o3d.utility.Vector3dVector(N)
    pcd.colors = o3d.utility.Vector3dVector(C)
    pts_ply = os.path.join(work, "points.ply")
    o3d.io.write_point_cloud(pts_ply, pcd, write_ascii=False)
    del pcd
    depth = meshmod.poisson_depth(extent, voxel)
    write_status(a.out_dir, message="Poisson tinklas (gylis %d)" % depth)
    raw = os.path.join(work, "poisson.ply")
    # Apkirpimas švelnesnis (5 vietoj 6), o „ore“ laikomi tik > 1 m nuo 2DGS taškų nutolę paviršiai: po pastato
    # atsikišusia dalimi ir prie kolonų nuotraukų mažai, taškai reti – smulkiu tinklu ten likdavo skylės
    meshmod.poisson(pts_ply, raw, depth, trim=5.0)
    mesh = o3d.io.read_triangle_mesh(raw)
    mesh = clean_mesh(mesh, cKDTree(P), max(1.0, 10 * voxel), max_faces=a.max_faces,
                      log=lambda m: print(m, flush=True))
    if len(mesh.triangles) < 100:
        raise RuntimeError("iš realistiško vaizdo nepavyko gauti 3D tinklo")
    # Stiklo fasadų bangos išlyginamos išilgai aukštų (aukštų juostos, atbrailos lieka) – prieš tekstūrą, kad ji būtų
    # uždėta jau ant tiesios sienos
    try:
        Vm = np.asarray(mesh.vertices)
        planes = meshmod.wall_planes(Vm[:: max(1, len(Vm) // 3_000_000)], log=lambda m: print(m, flush=True))
        if planes:
            V2, nreg = meshmod.regularize_facades(Vm, planes)
            mesh.vertices = o3d.utility.Vector3dVector(V2)
            print("Fasadai išlyginti: %d viršūnių %d sienose" % (nreg, len(planes)), flush=True)
    except Exception as e:  # pragma: no cover
        print("Fasadų lyginimas nepavyko (%s) – paliekama kaip yra" % e, flush=True)
    # Plokšti stogai ir parapetų viršus – suvedami į savo aukštį (nelygus, „margas“ parapeto kraštas)
    try:
        mesh.compute_vertex_normals()
        V3, nlev, nflat = meshmod.flatten_roofs(np.asarray(mesh.vertices), np.asarray(mesh.vertex_normals))
        if nflat:
            mesh.vertices = o3d.utility.Vector3dVector(V3)
            print("Stogai išlyginti: %d viršūnių %d lygiuose" % (nflat, nlev), flush=True)
    except Exception as e:  # pragma: no cover
        print("Stogų lyginimas nepavyko (%s) – paliekama kaip yra" % e, flush=True)
    plain = o3d.geometry.TriangleMesh(mesh.vertices, mesh.triangles)  # be spalvų / normalių – texrecon PLY skaitytuvui
    ply = os.path.join(work, "mesh.ply")
    o3d.io.write_triangle_mesh(ply, plain, write_ascii=False)
    o3d.io.write_triangle_mesh(os.path.join(a.out_dir, "surface_colors.ply"), mesh, write_ascii=False)

    # ---------------------------------------------------------------- tekstūra iš originalių nuotraukų (kaip ODM)
    import texturing
    write_status(a.out_dir, state="texturing", message="Tekstūra iš nuotraukų")
    scene = os.path.join(work, "scene")
    texturing.write_texrecon_scene(cams, scene)
    # Viršūnių spalvos – artimiausio 2DGS taško (nematomiems trikampiams vietoj pilkos)
    vcol = C[cKDTree(P).query(np.asarray(mesh.vertices), k=1)[1]] if len(P) else None
    obj = texture_two_pass(tr, scene, ply, os.path.join(work, "tex"), log=lambda m: print(m, flush=True), colors=vcol)
    tex_dir = os.path.join(a.out_dir, "odm_texturing")
    os.makedirs(tex_dir, exist_ok=True)
    texturing.import_obj(obj, os.path.join(tex_dir, "odm_textured_model_geo"), log=lambda m: print(m, flush=True))
    copy_coords(a.task_dir, a.out_dir)
    shutil.rmtree(work, ignore_errors=True)
    meta = {"faces": int(len(mesh.triangles)), "voxel": voxel, "poisson_depth": depth, "steps": a.steps, "cameras": len(cams),
            "created": time.time(), "minutes": round((time.time() - t0) / 60, 1)}
    json.dump(meta, open(os.path.join(a.out_dir, "meta.json"), "w"))
    write_status(a.out_dir, state="done", step=a.steps, message="Baigta", faces=meta["faces"])
    print("Baigta per %.1f min.: %d trikampių" % (meta["minutes"], meta["faces"]), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        traceback.print_exc()
        args = list(os.sys.argv)
        out = args[args.index("--out-dir") + 1] if "--out-dir" in args else "."
        write_status(out, state="error", message=str(e)[:500])
        raise SystemExit(1)
