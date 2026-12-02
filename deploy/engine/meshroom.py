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
            "path": v["path"],
            "width": int(i.get("width", v.get("width", 0)) or 0),
            "height": int(i.get("height", v.get("height", 0)) or 0),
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


# Ašių ženklų variantai (Meshroom tinklo rėmas gali skirtis nuo cameras.sfm rėmo): 4 posūkiai ir 4 veidrodžiai
SIGNS = [np.diag(d) for d in ((1, 1, 1), (1, -1, -1), (-1, 1, -1), (-1, -1, 1),
                               (1, 1, -1), (1, -1, 1), (-1, 1, 1), (-1, -1, -1))]


def ground_at_bottom(z):
    """Aerofotografijoje daugiausia ploto – žemė: aukščių mediana arti apačios, pastatai kyšo į viršų (apverstame
    tinkle – atvirkščiai). Grąžina > 0, kai tinklas atsuktas teisingai."""
    lo, med, hi = np.percentile(z, [2, 50, 98])
    return float((hi - med) - (med - lo))


def sign_affine(S, center):
    """4×4: x → center + S (x − center)."""
    A = np.eye(4)
    A[:3, :3] = S
    A[:3, 3] = center - S @ center
    return A


def _gray(img):
    return img[..., 0] * 0.299 + img[..., 1] * 0.587 + img[..., 2] * 0.114


def photo_score(P, gray_pts, cam, img_gray, scale, rows):
    """Spalvų koreliacija tarp tinklo taškų (Meshroom rėme) ir nuotraukos, projektuojant per kamerą.
    rows – sukimo matrica pasaulis → kamera (kitaip – kamera → pasaulis). None – per mažai matomų taškų."""
    R = cam["rotation"] if rows else cam["rotation"].T
    X = (P - cam["center"]) @ R.T
    z = X[:, 2]
    f = cam["focal_mm"] / cam["sensor_mm"] * cam["width"] * scale
    H, W = img_gray.shape
    ok = z > 1e-6
    u = f * X[ok, 0] / z[ok] + W / 2.0
    v = f * X[ok, 1] / z[ok] + H / 2.0
    inside = (u >= 0) & (u < W - 1) & (v >= 0) & (v < H - 1)
    if inside.sum() < 200:
        return None
    a = img_gray[v[inside].astype(int), u[inside].astype(int)]
    b = gray_pts[ok][inside]
    if a.std() < 1e-6 or b.std() < 1e-6:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def choose_mesh_frame(P_mr, colors, cams, n_cams=12, max_w=1000, log=print, load=None):
    """Tinklo ašių ženklai Meshroom kamerų atžvilgiu: tekstūruoto tinklo taškai projektuojami į kelias nuotraukas,
    parenkamas variantas (8 ženklų deriniai × 2 sukimo konvencijos) su didžiausia spalvų koreliacija.
    Grąžina (4×4 tinklo pataisa Meshroom rėme, įvertis, kamerų sukimo konvencija rows)."""
    from PIL import Image
    load = load or (lambda p: Image.open(p).convert("RGB"))
    usable = [c for c in cams.values() if c["focal_mm"] > 0 and c["sensor_mm"] > 0 and c["width"] > 0
              and os.path.isfile(c["path"])]
    if not usable or len(P_mr) < 1000:
        return np.eye(4), None, True
    pick = [usable[i] for i in np.linspace(0, len(usable) - 1, min(n_cams, len(usable))).astype(int)]
    imgs = []
    for c in pick:
        im = load(c["path"])
        sc = min(1.0, max_w / im.size[0])
        if sc < 1.0:
            im = im.resize((round(im.size[0] * sc), round(im.size[1] * sc)))
        imgs.append((_gray(np.asarray(im, np.float32) / 255.0), im.size[0] / c["width"]))
    gray_pts = _gray(np.asarray(colors, np.float32))
    center = np.median(P_mr, 0)
    best = (-2.0, 0, True)
    scores = []
    for k, S in enumerate(SIGNS):
        A = sign_affine(S, center)
        Pk = transform_points(A, P_mr)
        for rows in (True, False):
            sc = [photo_score(Pk, gray_pts, c, g, s, rows) for c, (g, s) in zip(pick, imgs)]
            sc = [x for x in sc if x is not None]
            m = float(np.mean(sc)) if len(sc) >= max(2, len(pick) // 3) else -1.0
            scores.append((k, rows, m))
            if m > best[0] + 1e-3:
                best = (m, k, rows)
    log("Meshroom tinklo ašys: variantas %d (%s), koreliacija %.2f; tapatus – %.2f" % (
        best[1], "eilutės" if best[2] else "stulpeliai", best[0],
        max(m for k, r, m in scores if k == 0)))
    return sign_affine(SIGNS[best[1]], center), best[0], best[2]
