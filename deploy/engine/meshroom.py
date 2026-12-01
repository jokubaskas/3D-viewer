# Atea variklis – Meshroom (AliceVision, MPL-2.0) režimas: visas fotogrametrijos grafas (požymiai, SfM, gylio
# žemėlapiai, tinklas, tekstūra) – nekeista AliceVision programa (/opt/meshroom, atsisiunčiama pirmą kartą), o
# rezultatas georeferencijuojamas pagal nuotraukų GPS ir įrašomas ODM katalogų struktūra kaip kiti Atea režimai.
#
# Čia – tik numpy / Pillow pagalbinės (testuojama test_meshroom.py); paleidimas – pipeline.py (stage_meshroom…).
import glob
import json
import os
import shutil
import subprocess
import time
import urllib.request

import numpy as np

MESHROOM_DIR = os.environ.get("MESHROOM_DIR", "/opt/meshroom")
MESHROOM_URL = os.environ.get("MESHROOM_URL",
                              "https://zenodo.org/records/16887472/files/Meshroom-2025.1.0-Linux.tar.gz")
# Parametrai (meshroom_batch --paramOverrides). Tekstūra – PNG (EXR Pillow neperskaito), kaip ODM – 8192 px lapai
# Detalumas didesnis nei numatytas: tinklas iki 15 mln. taškų (numatyta 5 mln.), tekstūra iš pilnos raiškos nuotraukų.
# Pakeitus parametrus perskaičiuojami tik paveikti mazgai (gylio žemėlapiai lieka talpykloje)
PARAM_OVERRIDES = [
    "Texturing:colorMapping.colorMappingFileType=png",
    "Texturing:textureSide=8192",
    "Texturing:downscale=1",
    "Meshing:maxPoints=15000000",
    "MeshFiltering:smoothingIterations=2",
]


# ---------------------------------------------------------------- įdiegimas
def find_batch(root=MESHROOM_DIR):
    """meshroom_batch kelias įdiegtame Meshroom (Meshroom-<versija>/meshroom_batch) arba None."""
    for p in sorted(glob.glob(os.path.join(root, "*", "meshroom_batch")) + [os.path.join(root, "meshroom_batch")]):
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def ensure_installed(root=MESHROOM_DIR, url=MESHROOM_URL, log=print, check_cancel=None, opener=None):
    """Meshroom atsisiunčiamas ir išskleidžiamas pirmą kartą (~14 GB, srautu – archyvas diske nelaikomas). Grąžina
    meshroom_batch kelią."""
    p = find_batch(root)
    if p:
        return p
    os.makedirs(root, exist_ok=True)
    tmp = os.path.join(root, ".download")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    log("Meshroom dar neįdiegtas – atsisiunčiamas (~14 GB, vieną kartą): %s" % url)
    req = urllib.request.Request(url, headers={"User-Agent": "atea-engine"})
    resp = (opener or urllib.request.urlopen)(req, timeout=120)
    total = int(resp.headers.get("Content-Length") or 0)
    tar = subprocess.Popen(["tar", "-xz", "-C", tmp], stdin=subprocess.PIPE)
    done, last, t0 = 0, -1, time.time()
    try:
        while True:
            chunk = resp.read(8 << 20)
            if not chunk:
                break
            tar.stdin.write(chunk)
            done += len(chunk)
            pct = int(100 * done / total) if total else -1
            if pct // 5 != last // 5:
                last = pct
                log("Meshroom atsisiunčiama: %s (%.1f GB, %.0f MB/s)" % ("%d %%" % pct if pct >= 0 else "?",
                    done / 1e9, done / 1e6 / max(1e-3, time.time() - t0)))
            if check_cancel:
                check_cancel()
        tar.stdin.close()
        if tar.wait() != 0:
            raise RuntimeError("Meshroom archyvo išskleisti nepavyko")
    except BaseException:
        tar.kill()
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    for d in os.listdir(tmp):
        dst = os.path.join(root, d)
        shutil.rmtree(dst, ignore_errors=True)
        os.replace(os.path.join(tmp, d), dst)
    shutil.rmtree(tmp, ignore_errors=True)
    p = find_batch(root)
    if not p:
        raise RuntimeError("Meshroom archyve nerasta meshroom_batch")
    log("Meshroom įdiegtas: %s" % os.path.dirname(p))
    return p


def batch_command(batch, images, project_dir, pipeline="photogrammetry", overrides=PARAM_OVERRIDES):
    """meshroom_batch komanda. Projektas išsaugomas <project_dir>/project.mg, o talpykla – šalia jo
    (<project_dir>/MeshroomCache). Be --save meshroom_batch 2025.1 grafą įrašo į laikiną failą ir talpyklą perkelia į
    /tmp/MeshroomCache (konteinerio viduje – dingsta perkrovus), net jei nurodytas --cache."""
    return [batch, "-i", images, "-p", pipeline, "--save", os.path.join(project_dir, "project.mg"),
            "--paramOverrides", *overrides]


def cache_dirs(project_dir):
    """Kur ieškoti AliceVision rezultatų: projekto talpykla, ankstesnis --cache išdėstymas, laikinas /tmp."""
    return [os.path.join(project_dir, "MeshroomCache"), project_dir, "/tmp/MeshroomCache"]


def node_output(caches, node, name):
    """Naujausias AliceVision mazgo rezultatas: <cache>/<node>/<uid>/<name> (pirmame aplanke, kuriame yra)."""
    for cache in ([caches] if isinstance(caches, str) else caches):
        m = sorted(glob.glob(os.path.join(cache, node, "*", name)), key=os.path.getmtime)
        if m:
            return m[-1]
    return None


# ---------------------------------------------------------------- kameros ir georeferencija
def read_cameras(sfm_path):
    """AliceVision cameras.sfm (JSON): nuotraukos vardas → {center, intrinsic}. Kameros be padėties praleidžiamos."""
    d = json.load(open(sfm_path))
    poses = {str(p["poseId"]): p["pose"]["transform"] for p in d.get("poses", [])}
    intr = {str(i["intrinsicId"]): i for i in d.get("intrinsics", [])}
    out = {}
    for v in d.get("views", []):
        t = poses.get(str(v.get("poseId")))
        if t is None:
            continue
        i = intr.get(str(v.get("intrinsicId")), {})
        out[os.path.basename(v["path"])] = {
            "center": np.array([float(x) for x in t["center"]]),
            "rotation": np.array([float(x) for x in t["rotation"]]).reshape(3, 3),
            "width": int(i.get("width", v.get("width", 0)) or 0),
            "focal_mm": float(i.get("focalLength", 0) or 0),
            "sensor_mm": float(i.get("sensorWidth", 0) or 0),
        }
    return out


def umeyama(src, dst):
    """Panašumo transformacija (s, R, t): dst ≈ s·R·src + t (mažiausių kvadratų, Umeyama 1991)."""
    src, dst = np.asarray(src, np.float64), np.asarray(dst, np.float64)
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    U, S, Vt = np.linalg.svd(b.T @ a / len(src))
    D = np.eye(3)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:
        D[2, 2] = -1
    R = U @ D @ Vt
    var = (a ** 2).sum() / len(src)
    s = float(np.trace(np.diag(S) @ D) / var) if var > 0 else 1.0
    return s, R, md - s * R @ ms


def align_to_gps(centers, gps_local, iters=5, min_keep=3):
    """Sim3 iš Meshroom kamerų centrų į vietinį GPS rėmą; GPS išskirtys (> 3 × medianos, bent 1 m) atmetamos.
    Grąžina (4×4 matricą, liekamųjų paklaidų medianą m, naudotų kamerų skaičių)."""
    src, dst = np.asarray(centers, np.float64), np.asarray(gps_local, np.float64)
    keep = np.ones(len(src), bool)
    for _ in range(iters):
        s, R, t = umeyama(src[keep], dst[keep])
        res = np.linalg.norm(s * src @ R.T + t - dst, axis=1)
        nk = res < max(1.0, 3.0 * np.median(res[keep]))
        if nk.sum() < min_keep or (nk == keep).all():
            break
        keep = nk
    M = np.eye(4)
    M[:3, :3] = s * R
    M[:3, 3] = t
    return M, float(np.median(res[keep])), int(keep.sum())


def transform_points(M, P):
    return np.asarray(P, np.float64) @ M[:3, :3].T + M[:3, 3]


def estimate_gsd(cams, M, ground_z, default=0.03):
    """Ortofoto GSD (m/px): kamerų aukštis virš žemės × jutiklio plotis / (židinys × nuotraukos plotis)."""
    g = []
    for c in cams.values():
        if c["focal_mm"] > 0 and c["sensor_mm"] > 0 and c["width"] > 0:
            z = transform_points(M, c["center"][None])[0, 2]
            g.append((z - ground_z) * c["sensor_mm"] / (c["focal_mm"] * c["width"]))
    g = [x for x in g if x > 0]
    return float(np.clip(np.median(g), 0.01, 0.2)) if g else default


# ---------------------------------------------------------------- taškų debesis iš tekstūruoto tinklo
def sample_surface(V, F, uv, page, spacing, max_points=20_000_000, seed=0):
    """Tolygūs taškai tinklo paviršiuje (~1 taškas / spacing²): (taškai N×3, trikampio nr., UV N×2)."""
    V, F = np.asarray(V, np.float64), np.asarray(F, np.int64)
    tri = V[F]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    n = int(min(max_points, max(1, area.sum() / max(spacing, 1e-4) ** 2)))
    rng = np.random.default_rng(seed)
    f = rng.choice(len(F), n, p=area / area.sum()) if area.sum() > 0 else rng.integers(0, len(F), n)
    r1, r2 = rng.random(n), rng.random(n)
    sq = np.sqrt(r1)
    w = np.stack([1 - sq, sq * (1 - r2), sq * r2], 1)
    P = (tri[f] * w[..., None]).sum(1)
    UV = (np.asarray(uv)[f] * w[..., None]).sum(1)
    return P, f, UV


def colored_points(npz_path, spacing, max_points=20_000_000, log=print):
    """Spalvotas taškų debesis iš texture_uv.npz (import_obj): spalvos – iš tekstūros lapų (po vieną lapą atmintyje)."""
    from PIL import Image

    import ortho
    Image.MAX_IMAGE_PIXELS = None
    d = np.load(npz_path)
    P, f, UV = sample_surface(d["V"], d["F"], d["uv"], d["page"], spacing, max_points)
    pg = d["page"][f]
    C = np.zeros((len(P), 3), np.float32)
    for k, path in enumerate(d["pages"]):
        sel = pg == k
        if sel.any():
            img = np.asarray(Image.open(str(path)).convert("RGB"), np.float32)
            C[sel] = ortho._sample({0: img}, np.zeros(int(sel.sum()), np.int64), UV[sel])
    log("Taškų debesis iš tekstūruoto tinklo: %d taškų (kas %.2f m)" % (len(P), spacing))
    return P, np.clip(C / 255.0, 0, 1)


# 180° posūkiai: tinklo ašys gali būti apverstos kamerų atžvilgiu (AliceVision Alembic / OBJ – y ir z)
FLIPS = [np.eye(4), np.diag([1.0, -1.0, -1.0, 1.0]), np.diag([-1.0, 1.0, -1.0, 1.0]), np.diag([-1.0, -1.0, 1.0, 1.0])]


def read_obj_vertices(obj_path, max_points=200_000):
    V = []
    with open(obj_path) as f:
        for line in f:
            if line.startswith("v "):
                V.append(line.split()[1:4])
    V = np.array(V, np.float64)
    return V[:: max(1, len(V) // max_points)]


def mesh_transform(M, centers_mr, verts_mr):
    """Tinklo transformacija: M arba M·F (F – 180° posūkis), kuriai tinklas po kameromis ir sutampa su jų plotu:
    įvertis = tinklo viršūnių po kameromis jų plote dalis + kamerų, po kuriomis yra tinklas, dalis.
    Grąžina (4×4, F indeksas)."""
    from scipy.spatial import cKDTree
    C = transform_points(M, centers_mr)
    lo, hi = C[:, :2].min(0), C[:, :2].max(0)
    ext = float(max(hi - lo))
    pad = 0.05 * ext + 5.0
    zc = np.median(C[:, 2])
    best, best_i = -1.0, 0
    Rn = M[:3, :3] / np.cbrt(abs(np.linalg.det(M[:3, :3])))
    for i, F in enumerate(FLIPS):
        if i and abs(Rn[2, i - 1]) > 0.7:   # F_i – 180° apie Meshroom ašį i − 1; jos kryptis vietiniame rėme
            continue   # posūkis apie vertikalią ašį aukštyn / žemyn nekeičia – neatskiriamas ir netikėtinas
        V = transform_points(M @ F, verts_mr)
        below = V[:, 2] < zc - 1.0
        inside = ((V[:, :2] >= lo - pad) & (V[:, :2] <= hi + pad)).all(1)
        cover = 0.0
        if below.any():
            d, _ = cKDTree(V[below, :2]).query(C[:, :2], k=1)
            cover = float(np.mean(d < 0.05 * ext + 2.0))
        score = float(np.mean(inside & below)) + cover
        if score > best + 0.05:
            best, best_i = score, i
    return M @ FLIPS[best_i], best_i
