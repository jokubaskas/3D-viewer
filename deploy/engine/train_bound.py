# Atea 3D Matuoklis – realistiškas vaizdas, pririštas prie pagrindinio 3D modelio (2DGS) paviršiaus.
#
# Laisvi splatai (train.py) mažai matytose vietose išsidėlioja ore taip, kad atitiktų kelias nuotraukas: iš kito kampo
# matomi kaip dryžiai ir „debesėliai“ (stiklo fasadas, fotografuotas tik smailiu kampu). Čia kiekvienas splatas –
# plokščias lapelis ant 2DGS tinklo trikampio:
#   • vieta – taškas trikampyje + poslinkis išilgai normalės, ne daugiau kaip ±MAX_OFFSET (tanh);
#   • kryptis – lapelio plokštuma = trikampio plokštuma (mokomas tik posūkio kampas joje), storis ≈ 0;
#   • mokomi tik dydis plokštumoje, neskaidrumas, spalva ir atspindžiai (SH).
# Splatų skaičius pastovus (be tankinimo): jie negali atsirasti ore ar nutolti nuo paviršiaus.
import os
import random
import time

import numpy as np
import torch
import torch.nn.functional as F

import splat_io
from train import Images, res_scale, ssim, step_cost, write_result, write_status

MAX_OFFSET = 0.05   # m – lapelis gali pasislinkti nuo 2DGS paviršiaus ne daugiau
THICKNESS = 0.02    # storis – dalis nuo pločio


def sample_surface(V, F_, C, n, seed=0):
    """n taškų 2DGS tinklo paviršiuje (pagal plotą): (taškai, trikampių normalės, spalvos, vidutinis atstumas)."""
    V, F_ = np.asarray(V, np.float64), np.asarray(F_, np.int64)
    tri = V[F_]
    cr = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area2 = np.linalg.norm(cr, axis=1)
    ok = area2 > 1e-12
    tri, cr, area2, Fk = tri[ok], cr[ok], area2[ok], F_[ok]
    rng = np.random.default_rng(seed)
    f = rng.choice(len(tri), n, p=area2 / area2.sum())
    r1, r2 = rng.random(n), rng.random(n)
    sq = np.sqrt(r1)
    w = np.stack([1 - sq, sq * (1 - r2), sq * r2], 1)
    P = (tri[f] * w[..., None]).sum(1)
    N = cr[f] / area2[f, None]
    col = (np.asarray(C, np.float64)[Fk[f]] * w[..., None]).sum(1) if C is not None else np.full((n, 3), 0.5)
    spacing = float(np.sqrt(0.5 * area2.sum() / n))
    return P.astype(np.float32), N.astype(np.float32), col.astype(np.float32), spacing


def tangent_frame(N):
    """Kiekvienai normalei – du statmeni vienetiniai vektoriai plokštumoje (t1, t2), t1 × t2 = n."""
    a = torch.where((N[:, 2].abs() < 0.9)[:, None], torch.tensor([0.0, 0.0, 1.0], device=N.device),
                    torch.tensor([1.0, 0.0, 0.0], device=N.device))
    t1 = F.normalize(torch.cross(a.expand_as(N), N, dim=-1), dim=-1)
    t2 = torch.cross(N, t1, dim=-1)
    return t1, t2


def rotmat_to_quat(R):
    """3×3 sukimo matricos (stulpeliai – ašys) → kvaternionai (w, x, y, z); stabilu visoms kryptims."""
    m = R
    tr = m[:, 0, 0] + m[:, 1, 1] + m[:, 2, 2]
    q = torch.stack([
        1 + tr, 1 + m[:, 0, 0] - m[:, 1, 1] - m[:, 2, 2], 1 - m[:, 0, 0] + m[:, 1, 1] - m[:, 2, 2],
        1 - m[:, 0, 0] - m[:, 1, 1] + m[:, 2, 2]], -1).clamp_min(1e-12).sqrt() / 2
    i = q.argmax(-1)
    w = torch.where(i == 0, q[:, 0], torch.where(i == 1, (m[:, 2, 1] - m[:, 1, 2]) / (4 * q[:, 1]),
                    torch.where(i == 2, (m[:, 0, 2] - m[:, 2, 0]) / (4 * q[:, 2]), (m[:, 1, 0] - m[:, 0, 1]) / (4 * q[:, 3]))))
    x = torch.where(i == 1, q[:, 1], torch.where(i == 0, (m[:, 2, 1] - m[:, 1, 2]) / (4 * q[:, 0]),
                    torch.where(i == 2, (m[:, 0, 1] + m[:, 1, 0]) / (4 * q[:, 2]), (m[:, 0, 2] + m[:, 2, 0]) / (4 * q[:, 3]))))
    y = torch.where(i == 2, q[:, 2], torch.where(i == 0, (m[:, 0, 2] - m[:, 2, 0]) / (4 * q[:, 0]),
                    torch.where(i == 1, (m[:, 0, 1] + m[:, 1, 0]) / (4 * q[:, 1]), (m[:, 1, 2] + m[:, 2, 1]) / (4 * q[:, 3]))))
    z = torch.where(i == 3, q[:, 3], torch.where(i == 0, (m[:, 1, 0] - m[:, 0, 1]) / (4 * q[:, 0]),
                    torch.where(i == 1, (m[:, 0, 2] + m[:, 2, 0]) / (4 * q[:, 1]), (m[:, 1, 2] + m[:, 2, 1]) / (4 * q[:, 2]))))
    return F.normalize(torch.stack([w, x, y, z], -1), dim=-1)


class Bound(torch.nn.Module):
    """Paviršiui pririšti splatai: bazė (taškas, normalė, plokštumos ašys) pastovi, mokomi tik maži parametrai."""

    def __init__(self, P, N, col, spacing, sh_degree, dev):
        super().__init__()
        n = len(P)
        self.base = torch.tensor(P, device=dev)
        self.n = F.normalize(torch.tensor(N, device=dev), dim=-1)
        self.t1, self.t2 = tangent_frame(self.n)
        self.spacing = spacing
        K = (sh_degree + 1) ** 2 - 1
        self.p = torch.nn.ParameterDict({
            "offset": torch.nn.Parameter(torch.zeros(n, device=dev)),
            "theta": torch.nn.Parameter(torch.zeros(n, device=dev)),
            "scales": torch.nn.Parameter(torch.full((n, 2), float(np.log(spacing)), device=dev)),
            "opacities": torch.nn.Parameter(torch.logit(torch.full((n,), 0.8, device=dev))),
            "sh0": torch.nn.Parameter(((torch.tensor(col, device=dev) - 0.5) / splat_io.SH_C0)[:, None, :]),
            "shN": torch.nn.Parameter(torch.zeros(n, K, 3, device=dev)),
        })

    def gaussians(self):
        p = self.p
        means = self.base + self.n * (MAX_OFFSET * torch.tanh(p["offset"]))[:, None]
        c, s = torch.cos(p["theta"])[:, None], torch.sin(p["theta"])[:, None]
        a1 = self.t1 * c + self.t2 * s
        a2 = -self.t1 * s + self.t2 * c
        quats = rotmat_to_quat(torch.stack([a1, a2, self.n], -1))
        ls = p["scales"]
        thick = torch.minimum(ls[:, 0], ls[:, 1]) + float(np.log(THICKNESS))
        log_scales = torch.cat([ls, thick[:, None]], -1)
        return means, quats, log_scales, p["opacities"], torch.cat([p["sh0"], p["shN"]], 1)


def run(a):
    write_status(a.out_dir, state="preparing", step=0, steps=a.steps, message="Ruošiamas 3D modelio paviršius")
    import open3d as o3d
    from gsplat import rasterization

    if a.device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("NVIDIA GPU nepasiekiama (CUDA)")
    dev = torch.device(a.device)
    torch.manual_seed(0)
    random.seed(0)
    cams = splat_io.load_cameras(a.task_dir)
    if len(cams) < 10:
        raise RuntimeError("per mažai kamerų ODM rekonstrukcijoje (%d)" % len(cams))
    centers = splat_io.camera_centers(cams)
    scene_scale = float(np.linalg.norm(centers - centers.mean(0), axis=1).max()) * 1.1
    mesh = o3d.io.read_triangle_mesh(os.path.join(a.out_dir, "surface", "surface_colors.ply"))
    V, Fm = np.asarray(mesh.vertices), np.asarray(mesh.triangles)
    if len(Fm) < 100:
        print("3D modelio (2DGS) paviršius be trikampių – mokoma laisvais splatais", flush=True)
        return False
    C = np.asarray(mesh.vertex_colors) if mesh.has_vertex_colors() else None
    P, N, col, spacing = sample_surface(V, Fm, C, int(a.cap))
    print("Kamerų: %d, 2DGS paviršiaus trikampių: %d, splatų ant paviršiaus: %d (kas %.3f m)"
          % (len(cams), len(Fm), len(P), spacing), flush=True)
    model = Bound(P, N, col, spacing, a.sh_degree, dev)
    lrs = {"offset": 5e-3, "theta": 2e-3, "scales": 5e-3, "opacities": 5e-2, "sh0": 2.5e-3, "shN": 2.5e-3 / 20}
    opts = {k: torch.optim.Adam([{"params": model.p[k], "lr": lr}], eps=1e-15) for k, lr in lrs.items()}

    imgs = Images(cams, a.max_size)
    write_status(a.out_dir, message="Nuskaitomos nuotraukos")
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 4)) as ex:
        list(ex.map(imgs.get, range(len(cams))))
    if dev.type == "cuda":
        img_bytes = sum(v[0].numel() for v in imgs.cache.values())
        on_gpu = img_bytes < 0.15 * torch.cuda.get_device_properties(dev).total_memory
        for k, (t, Kc) in list(imgs.cache.items()):
            imgs.cache[k] = (t.to(dev) if on_gpu else t.pin_memory(), Kc)
    viewmats = torch.tensor(np.stack([c["viewmat"] for c in cams]), device=dev, dtype=torch.float32)

    t0 = time.time()
    cancel = os.path.join(a.out_dir, "cancel")
    order = []
    scales_sched = np.array([res_scale(k, a.steps, a.res_min, a.res_full) for k in range(a.steps)])
    cost_left = np.cumsum([step_cost(x) for x in scales_sched][::-1])[::-1]
    t_warm, w_warm, w_acc = None, 0.0, 0.0
    deg = a.sh_degree
    write_status(a.out_dir, state="training", message="Mokoma (ant 3D modelio paviršiaus)", cameras=len(cams))
    for step in range(a.steps):
        if not order:
            order = list(range(len(cams)))
            random.shuffle(order)
        i = order.pop()
        gt_u8, Kc = imgs.get(i)
        gt = gt_u8.to(dev, non_blocking=True).float() / 255.0
        rs = float(scales_sched[step])
        if rs < 1.0:
            H0, W0 = gt.shape[:2]
            Hs, Ws = max(8, round(H0 * rs)), max(8, round(W0 * rs))
            gt = F.interpolate(gt.permute(2, 0, 1)[None], size=(Hs, Ws), mode="area")[0].permute(1, 2, 0)
            Kc = Kc.copy()
            sx, sy = Ws / W0, Hs / H0
            Kc[0, 0] *= sx
            Kc[1, 1] *= sy
            Kc[0, 2] = (Kc[0, 2] + 0.5) * sx - 0.5
            Kc[1, 2] = (Kc[1, 2] + 0.5) * sy - 0.5
        H, W = gt.shape[:2]
        means, quats, log_scales, op, colors = model.gaussians()
        renders, alphas, info = rasterization(
            means, quats, torch.exp(log_scales), torch.sigmoid(op), colors, viewmats[i][None],
            torch.tensor(Kc, device=dev, dtype=torch.float32)[None], W, H, sh_degree=min(step // 1000, deg),
            packed=False, near_plane=0.1, render_mode="RGB")
        img = renders[0, ..., :3].clamp(0, 1)
        l1 = (img - gt).abs().mean()
        loss = 0.8 * l1 + 0.2 * (1 - ssim(img, gt))
        # Lapelis ne didesnis kaip ~4 tarpai tarp splatų (kitaip „uždengia“ kaimynus ir detalės išsilieja)
        loss = loss + 0.1 * torch.relu(torch.exp(model.p["scales"]) / (4 * spacing) - 1).mean()
        if a.sh_reg > 0 and step >= 1000:
            loss = loss + a.sh_reg * (model.p["shN"] ** 2).mean()
        if not torch.isfinite(loss):
            for o in opts.values():
                o.zero_grad(set_to_none=True)
            continue
        loss.backward()
        for o in opts.values():
            o.step()
            o.zero_grad(set_to_none=True)
        w_acc += step_cost(rs)
        if step % 100 == 0 or step == a.steps - 1:
            if t_warm is None and step >= 100:
                t_warm, w_warm = time.time(), w_acc
            eta = None
            if t_warm is not None and w_acc - w_warm > 20:
                eta = (time.time() - t_warm) / (w_acc - w_warm) * (float(cost_left[step + 1]) if step + 1 < a.steps else 0.0)
            write_status(a.out_dir, step=step + 1, eta=round(eta) if eta is not None else None, splats=len(P),
                         loss=round(float(l1.detach()), 4))
            if step % 1000 == 0:
                print("žingsnis %d/%d, raiška %d×%d, l1 %.4f, liko ~%s min." % (
                      step, a.steps, W, H, float(l1.detach()), "?" if eta is None else int(eta / 60)), flush=True)
            if os.path.exists(cancel):
                write_status(a.out_dir, state="cancelled", message="Atšaukta")
                return

    write_status(a.out_dir, state="exporting", message="Įrašomas rezultatas")
    with torch.no_grad():
        means, quats, log_scales, op, colors = model.gaussians()
        keep = (torch.sigmoid(op) > 0.02) & torch.isfinite(means).all(-1)
        out = {"means": means[keep].cpu().numpy(), "scales": log_scales[keep].cpu().numpy(),
               "quats": quats[keep].cpu().numpy(), "opacities": op[keep].cpu().numpy(),
               "sh0": model.p["sh0"][keep].cpu().numpy(), "shN": model.p["shN"][keep].cpu().numpy()}
    print("Eksportas: %d splatų ant 3D modelio paviršiaus (permatomų pašalinta %d)" % (len(out["means"]), int((~keep).sum())),
          flush=True)
    if len(out["means"]) < 0.01 * len(P):
        raise RuntimeError("įrašant liko per mažai splatų (%d iš %d)" % (len(out["means"]), len(P)))
    write_result(a, out, cams, centers, t0)
    return True
