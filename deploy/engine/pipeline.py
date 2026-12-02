# Atea variklis – nuotraukos → 3D modelis, taškų debesis, ortofoto, DSM / DTM (ir realistiškas vaizdas).
# Etapai pagal ODM logiką, kiekvienam – geriausias laisvos licencijos įrankis:
#   dataset   – nuotraukų EXIF / DJI XMP, GPS, vietinis UTM rėmas (kaip ODM coords.txt)
#   features  – SIFT požymiai (COLMAP, GPU)
#   matching  – poros pagal GPS artumą (be GPS – visos / iš eilės) + geometrinis patikrinimas
#   sfm       – kamerų padėtys: „Greitas“ – globalus (GLOMAP), „Aukšta kokybė“ – nuoseklus su GPS ribojimais
#   georef    – Sim3 į UTM vietinį rėmą pagal GPS (RANSAC) arba kontrolinius taškus (gcp_list.txt)
#   undistort – ištiesintos nuotraukos tankinimui ir tekstūrai
#   dense     – gylio žemėlapiai ir tankus debesis: OpenMVS (CUDA), jo nesant – COLMAP PatchMatch
#   fusion    – gylių suliejimas į tankų taškų debesį (tik COLMAP; OpenMVS sulieja pats)
#   filter    – sritis, statistinis triukšmo filtras, retinimas
#   mesh      – Poisson (PoissonRecon), smulkių / nepagrįstų dalių šalinimas, supaprastinimas
#   texture   – nuotraukų tekstūra (mvs-texturing, kaip ODM)
#   export    – GLB / OBJ / LAZ / coords.txt ODM katalogų struktūra (programa juos atidaro kaip ODM rezultatus)
#   ortho     – ortofoto, DSM, DTM (GeoTIFF / COG) iš tekstūruoto modelio
# Režimas „Meshroom“ (MESHROOM_STAGES): po dataset visą fotogrametriją atlieka AliceVision (meshroom.py), tada
#   mr_import – georeferencija (Sim3 pagal GPS), tekstūruotas modelis ir taškų debesis ODM struktūra; mr_export, ortho.
# Licencijos: COLMAP / pycolmap – BSD, PoissonRecon – MIT, mvs-texturing – BSD, Open3D – MIT. ODM (AGPL) kodas
# nenaudojamas – tik jo etapų logika ir parametrai. OpenMVS (AGPL-3.0) – nekeista atskira programa (/opt/openmvs).
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import time
import traceback

import numpy as np

import geo

HERE = os.path.dirname(os.path.abspath(__file__))
IMG_EXT = (".jpg", ".jpeg", ".tif", ".tiff", ".png")
OPENMVS = os.environ.get("OPENMVS_BIN", "/opt/openmvs")
MVSTEX = os.environ.get("MVSTEX_BIN", "/opt/mvstex")
# OpenMVS gylio žemėlapiai – GPU (-1); -2 – procesorius. Naudotojo palyginimas (144 statmenos nuotr. stiklinio pastato):
# GPU, 2048 px, 12 nuotr. – sienų taškų 1,85 mln. (5,3 %), procesorius 1024 px – 0,14 mln. (1,0 %), 1600 px – 0,3 mln.
# (1,0 %, 2 × ilgiau). Su tiek fasado taškų 3D tinklas atkuria aukštų atbrailas (2,5D – tik plokščias sienas)
OPENMVS_DEVICE = os.environ.get("OPENMVS_CUDA_DEVICE", "-1")

# Režimų parametrai. ODM atitikmenys: feature-quality, pc-quality, mesh-octree-depth, mesh-size, orthophoto-resolution.
QUALITY = {
    "fast": {
        "label": "Greitas",
        "feature_size": 2048, "max_features": 8192,           # ODM feature-quality: medium–high
        "neighbors": 16, "sfm": "global", "camera_model": "SIMPLE_RADIAL",
        "texture_size": 2048,                                  # ištiesintų nuotraukų dydis (tekstūrai)
        "pm_size": 1024, "pm_iters": 3, "pm_samples": 8, "pm_window_step": 2, "pm_src": 8,   # ODM pc-quality: medium (¼)
        "mvs_size": 768, "mvs_views": 4,                      # OpenMVS: didžiausia kraštinė, gretimų nuotraukų sk.
        "fusion_min_pixels": 3,
        "mesh_res": 0.12, "mesh_faces": 300_000, "max_pages": 4,  # tinklas ~12 cm, detales perteikia tekstūra
        "point_spacing": 0.05, "ortho_gsd": 0.05, "page_size": 4096,
    },
    "high": {
        "label": "Aukšta kokybė",
        # ODM feature-quality high (~½ nuotraukos), min-num-features 10000. Daugiau požymių SfM tikslumo nepadidina
        # (išmatuota su RTK skrydžiu), bet požymių paiešką, poras ir derinimą sulėtina 2–4 kartus
        "feature_size": 2400, "max_features": 10000,
        # Globalus derinimas (GLOMAP) – visos nuotraukos iš karto, ~2–4 × greičiau už nuoseklų; nepavykus – nuoseklus
        "neighbors": 20, "sfm": "global", "camera_model": "OPENCV",
        "texture_size": 4096,
        # Gylio žemėlapiai – ilgiausias etapas (su 144 nuotr. ir 2000 px, 5 iter., 15 pavyzdžių, langas kas 1 px – 87 min.).
        # 1600 px (~3 cm/px iš 56 m), 4 iteracijos, 10 pavyzdžių, langas kas 2 px, 12 gretimų nuotraukų – ~5–6 × greičiau;
        # tinklas vis tiek ~5 cm, smulkias detales perteikia tekstūra iš pilnos raiškos nuotraukų
        "pm_size": 1600, "pm_iters": 4, "pm_samples": 10, "pm_window_step": 2, "pm_src": 12,
        # OpenMVS: 2048 px ir 12 gretimų nuotraukų (GPU ~10 min. 144 nuotraukoms). Anksčiau su 2048 px ir 5 nuotraukomis
        # Poisson tinklas stikliniame stoge „išsipūsdavo“ – tinklas dabar pagal matomumą (ReconstructMesh)
        "mvs_size": 2048, "mvs_views": 12,  # su GPU – fasadų taškų 13 × daugiau nei 1024 px (žr. OPENMVS_DEVICE)
        "fusion_min_pixels": 5,
        # Kaip ODM: lygus, ne per smulkus tinklas (~5 cm), detales perteikia nuotraukų tekstūra. Smulkesnis tinklas iš
        # triukšmingo taškų debesies – „suglamžytas“, ir priartinus matomi trikampiai
        "mesh_res": 0.05, "mesh_faces": 2_000_000, "max_pages": 12,
        # Taškų debesis kas 4 cm: OpenMVS (2048 px) duoda ~65 mln. taškų, kas 2 cm iš jų likdavo 60 mln. – valymas
        # 4 min., tinklas dar ilgiau, o ~5 cm tinklui ir matavimams tiek nereikia
        "point_spacing": 0.04, "ortho_gsd": 0.0, "page_size": 8192,  # ortofoto 0 – pagal nuotraukų GSD
    },
    # Meshroom (AliceVision 2025.1, MPL-2.0): visas grafas su numatytais parametrais (photogrammetry.mg)
    "meshroom": {
        "label": "Meshroom (AliceVision)",
        "point_spacing": 0.04, "ortho_gsd": 0.0,
    },
}

STAGES = [("dataset", 2), ("features", 7), ("matching", 7), ("sfm", 12), ("georef", 1), ("undistort", 3), ("dense", 30),
          ("fusion", 5), ("filter", 2), ("mesh", 7), ("texture", 11), ("export", 5), ("ortho", 8)]
MESHROOM_STAGES = [("dataset", 1), ("meshroom", 82), ("mr_import", 8), ("mr_export", 3), ("ortho", 6)]
STAGE_LABELS = {"meshroom": "Meshroom (AliceVision): kameros, gyliai, tinklas, tekstūra",
                "mr_import": "georeferencija ir rezultatų įrašymas", "mr_export": "taškų debesis (LAZ)","dataset": "nuotraukų nuskaitymas", "features": "požymių paieška", "matching": "nuotraukų porų derinimas",
                "sfm": "kamerų padėtys (SfM)", "georef": "georeferencija", "undistort": "nuotraukų ištiesinimas",
                "dense": "gylio žemėlapiai ir tankus debesis", "fusion": "tankus taškų debesis", "filter": "taškų debesies valymas",
                "mesh": "3D tinklas", "texture": "tekstūra", "export": "rezultatų įrašymas", "ortho": "ortofoto ir DSM / DTM"}


class Cancelled(Exception):
    pass


def depth_bounds(depths, lo=0.001, hi=0.999, margin=0.25):
    """Bendros gylio ribos visoms nuotraukoms pagal retus taškus (kiekvienos nuotraukos gyliai – atskiras masyvas).
    COLMAP pagal nutylėjimą kiekvienai nuotraukai ima 1–99 % taškų gylių: aukšto pastato stogas, kuris nuotraukoje
    užima < 1 % taškų, atsiduria už ribos ir PatchMatch jį „nuleidžia“ žemyn (sugriuvęs pastatas, plūduriuojantis stogas)."""
    los = [np.quantile(d, lo) for d in depths if len(d) >= 20]
    his = [np.quantile(d, hi) for d in depths if len(d) >= 20]
    if not los:
        return None
    dmin, dmax = max(min(los) * (1 - margin), 1e-3), max(his) * (1 + margin)
    return (dmin, dmax) if dmax > dmin else None


def openmvs_available():
    return all(os.access(os.path.join(OPENMVS, b), os.X_OK) for b in ("DensifyPointCloud", "InterfaceCOLMAP"))


def pycolmap_device():
    """GPU, jei pycolmap su CUDA ir vaizdo plokštė tikrai yra; kitaip – procesorius."""
    import pycolmap
    try:
        if pycolmap.has_cuda and pycolmap.get_num_cuda_devices() > 0:
            return pycolmap.Device.cuda
    except Exception:
        pass
    return pycolmap.Device.cpu


class Pipeline:
    def __init__(self, task_dir, quality="high", log=None, progress=None):
        if quality not in QUALITY:
            raise ValueError("Nežinomas režimas: %s" % quality)
        self.dir = task_dir
        self.q = dict(QUALITY[quality], name=quality)
        self.images = os.path.join(task_dir, "images")
        self.work = os.path.join(task_dir, "work")
        self.db = os.path.join(self.work, "database.db")
        self.sparse = os.path.join(self.work, "sparse")
        self.dense_dir = os.path.join(self.work, "dense")
        self._log = log or (lambda m: print(m, flush=True))
        self._progress = progress or (lambda p: None)
        self.frame = None
        os.makedirs(self.work, exist_ok=True)

    # ---------------------------------------------------------------- pagalbinės
    def log(self, msg):
        self._log(msg)

    def out(self, *p):
        path = os.path.join(self.dir, *p)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return path

    def check_cancel(self):
        if os.path.exists(os.path.join(self.dir, "cancel")):
            raise Cancelled()

    def _done_path(self, stage):
        return os.path.join(self.work, ".done_" + stage)

    def done(self, stage):
        try:
            ok = json.load(open(self._done_path(stage))).get("quality") == self.q["name"]
        except (OSError, ValueError):
            return False
        if ok and stage == "meshroom" and not self._meshroom_results():
            # Pažymėta baigta, bet rezultatų nėra (pvz. senesnė versija juos rašė į /tmp, o konteineris perkrautas) –
            # Meshroom paleidžiamas iš naujo (jau atlikti mazgai talpykloje praleidžiami)
            self.log("Meshroom rezultatų nerasta – Meshroom etapas kartojamas")
            return False
        return ok

    def _meshroom_results(self):
        import meshroom
        cache = meshroom.cache_dirs(os.path.join(self.work, "meshroom"))
        sfm = meshroom.node_output(cache, "StructureFromMotion", "cameras.sfm")
        obj = meshroom.node_output(cache, "Texturing", "texturedMesh.obj")
        return (sfm, obj) if sfm and obj else None

    def stages(self):
        return MESHROOM_STAGES if self.q["name"] == "meshroom" else STAGES

    def run(self, until=None):
        stages = self.stages()
        total = sum(w for _, w in stages)
        acc = 0
        t_all = time.time()
        for stage, w in stages:
            self.check_cancel()
            if self.done(stage):
                self.log("Etapas „%s“ jau atliktas – praleidžiamas" % STAGE_LABELS[stage])
            else:
                self.log("Running %s stage – %s" % (stage, STAGE_LABELS[stage]))
                t0 = time.time()
                getattr(self, "stage_" + stage)()
                json.dump({"quality": self.q["name"], "time": time.time() - t0}, open(self._done_path(stage), "w"))
                self.log("Etapas „%s“ baigtas per %.0f s" % (STAGE_LABELS[stage], time.time() - t0))
            acc += w
            self._progress(100.0 * acc / total)
            if stage == until:
                break
        self.log("Viskas baigta per %.1f min." % ((time.time() - t_all) / 60))

    def _load_frame(self):
        if self.frame is None:
            p = os.path.join(self.work, "frame.json")
            if os.path.isfile(p):
                self.frame = geo.GeoFrame.from_json(json.load(open(p)))
        return self.frame

    def _photos(self):
        return json.load(open(os.path.join(self.work, "photos.json")))

    def _extra_file(self, pattern):
        for d in (self.dir, self.images):
            m = sorted(glob.glob(os.path.join(d, pattern)))
            if m:
                return m[0]
        return None

    # ---------------------------------------------------------------- 1. nuotraukos
    def stage_dataset(self):
        names = sorted(f for f in os.listdir(self.images) if f.lower().endswith(IMG_EXT))
        if len(names) < 3:
            raise RuntimeError("Per mažai nuotraukų (%d) – reikia bent 3" % len(names))
        photos = []
        for n in names:
            try:
                photos.append(geo.read_photo(os.path.join(self.images, n)))
            except Exception as e:  # sugadintas failas – praleidžiamas, kaip ODM
                self.log("Nuotrauka %s praleista: %s" % (n, e))
        geo_txt = self._extra_file("geo.txt")
        if geo_txt:
            g = geo.parse_geo_txt(open(geo_txt, encoding="utf-8", errors="replace").read())
            n = 0
            for p in photos:
                e = g.get(p["name"])
                if e:
                    alt = e["alt"] if np.isfinite(e["alt"]) else (p.get("gps") or [0, 0, 0])[2]
                    p["gps"] = [e["lat"], e["lon"], alt]
                    if np.isfinite(e["hacc"]):
                        p["acc"] = [e["hacc"], e["vacc"]]
                    n += 1
            self.log("geo.txt: padėtys ir aukščiai %d nuotraukoms (aukščių sistema – kaip parinkta programoje)" % n)
        gps = [p["gps"] for p in photos if p.get("gps")]
        self.log("Nuotraukų: %d, su GPS: %d" % (len(photos), len(gps)))
        if len(gps) >= 3:
            frame = geo.GeoFrame.from_gps(gps)
            json.dump(frame.to_json(), open(os.path.join(self.work, "frame.json"), "w"))
            self.log("Koordinačių sistema: WGS84 / UTM %d%s, poslinkis %d %d" % (frame.zone, "S" if frame.south else "N", frame.off_e, frame.off_n))
        json.dump(photos, open(os.path.join(self.work, "photos.json"), "w"))

    # ---------------------------------------------------------------- 2. požymiai
    def _device(self):
        return pycolmap_device()

    def stage_features(self):
        import pycolmap
        if os.path.exists(self.db):
            os.remove(self.db)
        names = [p["name"] for p in self._photos()]
        eo = pycolmap.FeatureExtractionOptions()
        eo.max_image_size = self.q["feature_size"]
        eo.sift.max_num_features = self.q["max_features"]
        ro = pycolmap.ImageReaderOptions()
        ro.camera_model = self.q["camera_model"]
        # Visos nuotraukos su DJI gamykline kalibracija – OPENCV modelis (k1, k2, p1, p2 kaip DewarpData) abiem režimais
        if all((geo.camera_prior(p) or {}).get("calibrated") for p in self._photos()):
            ro.camera_model = "OPENCV"
        pycolmap.extract_features(self.db, self.images, image_names=names, camera_mode=pycolmap.CameraMode.AUTO,
                                  reader_options=ro, extraction_options=eo, device=self._device())
        self._set_camera_priors()

    def _set_camera_priors(self):
        """Kamerų pradiniai parametrai iš nuotraukų metaduomenų (žr. geo.camera_prior)."""
        import pycolmap
        photos = {p["name"]: p for p in self._photos()}
        db = pycolmap.Database.open(self.db)
        fixed, calibrated, out = True, True, []
        try:
            first = {}
            for im in db.read_all_images():
                first.setdefault(im.camera_id, im.name)
            for cam in db.read_all_cameras():
                info = photos.get(first.get(cam.camera_id))
                pr = geo.camera_prior(info) if info else None
                if not pr or info["width"] != cam.width or info["height"] != cam.height:
                    fixed = calibrated = False
                    self.log("Kamera %d: židinys nežinomas – bus įvertintas derinant" % cam.camera_id)
                    continue
                prm = list(cam.params)
                if cam.model_name == "OPENCV":
                    prm[:4] = [pr["f"], pr["f"], pr["cx"], pr["cy"]]
                    if pr["k"]:
                        prm[4:8] = pr["k"]
                elif cam.model_name in ("SIMPLE_RADIAL", "RADIAL"):
                    prm[:3] = [pr["f"], pr["cx"], pr["cy"]]
                    if pr["k"] and cam.model_name == "SIMPLE_RADIAL":
                        prm[3] = pr["k"][0]
                if not pr.get("calibrated") or cam.model_name != "OPENCV":
                    calibrated = False
                cam.params = prm
                cam.has_prior_focal_length = True
                db.update_camera(cam)
                self.log("Kamera %d (%dx%d): židinys %.1f px (%s)" % (cam.camera_id, cam.width, cam.height, pr["f"], pr["source"]))
                out.append({"camera_id": cam.camera_id, **pr})
        finally:
            db.close()
        self.log("Objektyvo iškraipymas: %s" % ("DJI gamyklinė kalibracija – nekeičiamas (dewarping)" if calibrated else
                 "nežinomas – vertinamas derinant (plokščioje vietovėje be įstrižų nuotraukų modelis gali išlinkti)"))
        json.dump({"fixed_focal": fixed, "calibrated": calibrated, "cameras": out}, open(os.path.join(self.work, "cameras.json"), "w"))

    # ---------------------------------------------------------------- 3. porų derinimas
    def stage_matching(self):
        import pycolmap
        photos = self._photos()
        mo = pycolmap.FeatureMatchingOptions()
        n_gps = sum(1 for p in photos if p.get("gps"))
        if n_gps >= 0.8 * len(photos):
            po = pycolmap.SpatialPairingOptions()
            po.max_num_neighbors = self.q["neighbors"]
            # Nuotraukos persidengia iki ~2 × skrydžio aukščio atstumu (įstrižos – dar toliau)
            rel = [p["xmp"].get("RelativeAltitude") for p in photos if isinstance(p.get("xmp", {}).get("RelativeAltitude"), float)]
            h = float(np.median(rel)) if rel else 80.0
            po.max_distance = float(max(60.0, 3.0 * abs(h)))
            po.ignore_z = False
            self.log("Poros pagal GPS: iki %d kaimynų, iki %.0f m" % (po.max_num_neighbors, po.max_distance))
            pycolmap.match_spatial(self.db, matching_options=mo, pairing_options=po, device=self._device())
        elif len(photos) <= 250:
            self.log("GPS nėra – derinamos visos poros")
            pycolmap.match_exhaustive(self.db, matching_options=mo, device=self._device())
        else:
            self.log("GPS nėra – derinama iš eilės (nuotraukų tvarka)")
            po = pycolmap.SequentialPairingOptions()
            po.overlap = 30
            po.quadratic_overlap = True
            pycolmap.match_sequential(self.db, matching_options=mo, pairing_options=po, device=self._device())

    # ---------------------------------------------------------------- 4. kamerų padėtys
    def stage_sfm(self):
        import pycolmap
        shutil.rmtree(self.sparse, ignore_errors=True)
        os.makedirs(self.sparse)
        # Židinys – iš kameros duomenų ir nekeičiamas (statmenose plokščios vietovės nuotraukose jis nenustatomas: laisvai
        # derinant „nuplaukia“ ~10–15 %, modelis skyla į dalis, suspaudžiami aukščiai ir išlinksta paviršius)
        fixed = self._fixed_focal()
        if self.q["sfm"] == "global":
            opts = pycolmap.GlobalPipelineOptions()
            opts.mapper.bundle_adjustment.refine_focal_length = not fixed
            opts.mapper.bundle_adjustment.refine_extra_params = not self._calibrated()
            recs = pycolmap.global_mapping(self.db, self.images, self.sparse, opts)
            if not recs or max(r.num_reg_images() for r in recs.values()) < 0.8 * len(self._photos()):
                self.log("Globalus derinimas nepavyko visoms nuotraukoms – naudojamas nuoseklus")
                shutil.rmtree(self.sparse, ignore_errors=True)
                os.makedirs(self.sparse)
                recs = pycolmap.incremental_mapping(self.db, self.images, self.sparse, self._incremental_options(fixed))
        else:
            recs = pycolmap.incremental_mapping(self.db, self.images, self.sparse, self._incremental_options(fixed))
        if not recs:
            raise RuntimeError("Nepavyko sujungti nuotraukų (per mažai bendrų taškų). Patikrinkite persidengimą (≥ 70 %).")
        best = max(recs.values(), key=lambda r: r.num_reg_images())
        n = len(self._photos())
        self.log("Sujungta nuotraukų: %d iš %d, taškų: %d, paklaida %.2f px (dalių: %d)"
                 % (best.num_reg_images(), n, best.num_points3D(), best.compute_mean_reprojection_error(), len(recs)))
        if best.num_reg_images() < max(3, 0.5 * n):
            raise RuntimeError("Sujungta tik %d iš %d nuotraukų – per mažas persidengimas arba nuotraukos per skirtingos"
                               % (best.num_reg_images(), n))
        out = os.path.join(self.work, "sfm")
        shutil.rmtree(out, ignore_errors=True)
        os.makedirs(out)
        best.write(out)

    def _calibrated(self):
        try:
            return bool(json.load(open(os.path.join(self.work, "cameras.json"))).get("calibrated"))
        except (OSError, ValueError):
            return False

    def _fixed_focal(self):
        try:
            return bool(json.load(open(os.path.join(self.work, "cameras.json")))["fixed_focal"])
        except (OSError, ValueError, KeyError):
            return False

    def _incremental_options(self, fixed):
        import pycolmap
        o = pycolmap.IncrementalPipelineOptions()
        o.multiple_models = True
        o.ba_refine_focal_length = not fixed
        o.mapper.abs_pose_refine_focal_length = not fixed
        # Gamyklinė kalibracija – iškraipymas nekeičiamas (kitaip plokščioje vietovėje jis „nuplaukia“ ir modelis išlinksta)
        o.ba_refine_extra_params = not self._calibrated()
        o.mapper.abs_pose_refine_extra_params = not self._calibrated()
        # Kol iškraipymas dar neįvertintas (pirmos nuotraukos) – leidžiama didesnė reprojekcijos paklaida
        o.mapper.abs_pose_max_error = 24.0
        o.mapper.filter_max_reproj_error = 8.0
        return o

    # ---------------------------------------------------------------- 5. georeferencija
    def _triangulate(self, rec, obs):
        """Kontrolinio taško padėtis SfM rėme iš jo matymų nuotraukose (spindulių artimiausias taškas)."""
        by_name = {im.name: im for im in rec.images.values() if im.has_pose}
        A = np.zeros((3, 3))
        b = np.zeros(3)
        k = 0
        for name, u, v in obs:
            im = by_name.get(name)
            if im is None:
                continue
            ray_c = np.append(im.camera.cam_from_img(np.array([u, v], float)), 1.0)
            Rw = im.cam_from_world().rotation.matrix().T
            d = Rw @ ray_c
            d /= np.linalg.norm(d)
            c = im.projection_center()
            P = np.eye(3) - np.outer(d, d)
            A += P
            b += P @ c
            k += 1
        if k < 2:
            return None
        return np.linalg.solve(A, b)

    def _align(self, rec, quiet=False):
        """Sim3 į vietinį UTM rėmą: pagal kontrolinius taškus (gcp_list.txt) arba GPS (RANSAC pagal tikslumą)."""
        import pycolmap
        log = (lambda m: None) if quiet else self.log
        frame = self._load_frame()
        if frame is None:
            return None
        gcp_file = self._extra_file("gcp*.txt")
        if gcp_file:
            gcps = geo.parse_gcp(open(gcp_file, encoding="utf-8", errors="replace").read(), frame)
            src, dst = [], []
            for g in gcps.values():
                p = self._triangulate(rec, g["obs"])
                if p is not None:
                    src.append(p)
                    dst.append(g["xyz"])
            if len(src) >= 3:
                sim = pycolmap.estimate_sim3d(np.array(src), np.array(dst))
                if sim is not None:
                    res = np.linalg.norm(np.array([sim * p for p in src]) - np.array(dst), axis=1)
                    log("Kontroliniai taškai: %d, liekamoji paklaida vid. %.3f m, didž. %.3f m" % (len(src), res.mean(), res.max()))
                    return sim
            else:
                log("Kontrolinių taškų per mažai (%d, reikia ≥ 3 su ≥ 2 matymais) – naudojamas GPS" % len(src))
        photos = {p["name"]: p for p in self._photos()}
        names, locs, acc = [], [], []
        for im in rec.images.values():
            p = photos.get(im.name)
            if im.has_pose and p and p.get("gps"):
                names.append(im.name)
                loc = frame.to_local(*p["gps"])
                if getattr(self, "time_offset", 0.0) and im.name in getattr(self, "_vel", {}):
                    loc = loc + self._vel[im.name] * self.time_offset
                locs.append(loc)
                if p.get("acc"):
                    acc.append(max(p["acc"]))
                elif p.get("xmp", {}).get("RtkFlag") == 50.0:
                    acc.append(0.05)
                else:
                    acc.append(3.0)
        if len(names) < 3:
            return None
        ro = pycolmap.RANSACOptions()
        # RANSAC riba pagal GPS tikslumą (RTK FIX – ~5 cm, be RTK – ~3 m)
        ro.max_error = float(np.clip(2.0 * np.median(acc), 0.1, 6.0)) if acc else 3.0
        sim = pycolmap.align_reconstruction_to_locations(rec, names, np.array(locs), 3, ro)
        if sim is not None:
            by = {im.name: im for im in rec.images.values()}
            err = [np.linalg.norm(sim * by[n].projection_center() - l) for n, l in zip(names, locs)]
            log("Georeferencija pagal GPS (%s): %d nuotraukų, paklaida mediana %.2f m"
                % ("RTK" if ro.max_error < 0.5 else "be RTK", len(names), float(np.median(err))))
        return sim

    def _observability(self, rec):
        """Ar židinį galima nustatyti iš pačių nuotraukų: įstrižų nuotraukų dalis (> 15° nuo statmens) ir reljefas –
        kiek skiriasi taškų atstumai nuo kameros vienoje nuotraukoje (pastatai, šlaitai). Plokščia + statmenos – ne."""
        imgs = [im for im in rec.images.values() if im.has_pose]
        if not imgs:
            return 0.0, 0.0
        obl = float(np.mean([abs(im.viewing_direction()[2]) < np.cos(np.radians(15)) for im in imgs]))
        rel = []
        P = {pid: p.xyz for pid, p in rec.points3D.items()}
        for im in imgs[:: max(1, len(imgs) // 60)]:
            ids = [q.point3D_id for q in im.points2D if q.has_point3D()]
            if len(ids) < 30:
                continue
            X = np.array([P[i] for i in ids])
            T = im.cam_from_world()
            z = (X @ T.rotation.matrix().T + T.translation)[:, 2]
            z = z[z > 0]
            if len(z) > 30:
                rel.append((np.percentile(z, 95) - np.percentile(z, 5)) / np.median(z))
        return obl, float(np.median(rel)) if rel else 0.0

    def _refine_focal(self, rec):
        """Su įstrižomis nuotraukomis ar reljefu židinys patikslinamas bendru derinimu ir modelis georeferencuojamas
        iš naujo; neįtikėtinas pokytis (> 8 %) atmetamas. Vien statmenos plokščios vietovės – lieka kameros židinys."""
        import pycolmap
        import tempfile
        obl, rel = self._observability(rec)
        if obl < 0.1 and rel < 0.12:
            self.log("Židinys – iš kameros duomenų (statmenos nuotraukos, reljefas %.0f %%)" % (100 * rel))
            return
        f0 = {c: rec.cameras[c].mean_focal_length() for c in rec.cameras}
        backup = tempfile.mkdtemp(dir=self.work)
        rec.write(backup)
        o = pycolmap.BundleAdjustmentOptions()
        o.refine_focal_length = True
        o.refine_extra_params = not self._calibrated()
        pycolmap.bundle_adjustment(rec, o)
        f1 = {c: rec.cameras[c].mean_focal_length() for c in rec.cameras}
        change = max(abs(f1[c] / f0[c] - 1) for c in f0)
        desc = ", ".join("%.1f → %.1f px" % (f0[c], f1[c]) for c in f0)
        if change > 0.08:
            self.log("Židinio patikslinimas atmestas (%s – per didelis pokytis)" % desc)
            rec.read(backup)
        else:
            self.log("Židinys patikslintas (įstrižų %.0f %%, reljefas %.0f %%): %s" % (100 * obl, 100 * rel, desc))
            sim = self._align(rec)
            if sim is not None:
                rec.transform(sim)
        shutil.rmtree(backup, ignore_errors=True)

    def _gps_velocities(self):
        """Drono greitis (m/s, vietinis rėmas) kiekvienai nuotraukai iš gretimų padėčių ir fotografavimo laikų."""
        frame = self._load_frame()
        ph = [p for p in self._photos() if p.get("gps") and p.get("timestamp")]
        if frame is None or len(ph) < 5:
            return {}
        ph.sort(key=lambda p: p["timestamp"])
        T = np.array([p["timestamp"] for p in ph])
        G = np.array([frame.to_local(*p["gps"]) for p in ph])
        out = {}
        for i, p in enumerate(ph):
            a, b = max(0, i - 1), min(len(ph) - 1, i + 1)
            dt = T[b] - T[a]
            if 0.2 < dt < 6.0:
                out[p["name"]] = (G[b] - G[a]) / dt
        return out

    def _time_offset(self, rec):
        """Laiko poslinkis tarp kadro ir GPS / RTK padėties (s): kamerų centrai po Sim3 sistemingai pasislinkę išilgai
        skrydžio krypties (fotografuojant skrendant). Įvertinamas iš duomenų; 0 – neaptiktas."""
        import pycolmap
        frame, vel = self._load_frame(), self._gps_velocities()
        photos = {p["name"]: p for p in self._photos()}
        rows = []
        for im in rec.images.values():
            v = vel.get(im.name)
            if im.has_pose and v is not None and np.linalg.norm(v[:2]) > 2.0:
                rows.append((im.projection_center(), frame.to_local(*photos[im.name]["gps"]), v))
        if len(rows) < 10:
            return 0.0
        C, G, V = (np.array(x) for x in zip(*rows))
        if self.time_offset:
            G = G + V * self.time_offset  # likęs poslinkis – prie jau taikomo pridedamas
        d = C - G
        sp = np.linalg.norm(V[:, :2], axis=1)
        along = (d[:, :2] * V[:, :2]).sum(1) / sp
        # Mažiausi kvadratai: išilginis poslinkis = Δt · greitis; priimamas, jei aiškiai didesnis už triukšmą
        dt = float((along * sp).sum() / (sp * sp).sum())
        se = float(np.sqrt(((along - dt * sp) ** 2).sum() / max(1, len(sp) - 1) / (sp * sp).sum()))
        if abs(dt) < max(0.01, 4 * se):
            return 0.0
        return float(np.clip(self.time_offset + dt, -1.0, 1.0))

    def _rtk_adjust(self, rec):
        """Derinimas su griežtais GPS / RTK padėčių ribojimais: plokščioje vietovėje iš pačių nuotraukų išlinkimo
        („dubens“) neatskirsi nuo objektyvo iškraipymo – abu variantai nuotraukas atitinka vienodai, tik padėtys
        pasako, kuris teisingas (kaip Pix4D / Metashape / ODM su RTK)."""
        import pycolmap
        frame = self._load_frame()
        photos = {p["name"]: p for p in self._photos()}
        vel = self._gps_velocities()
        dt = self.time_offset
        pri, acc = [], []
        for im in rec.images.values():
            p = photos.get(im.name)
            if not (im.has_pose and p and p.get("gps")):
                continue
            pos = np.asarray(frame.to_local(*p["gps"]), float)
            if dt and im.name in vel:
                pos = pos + vel[im.name] * dt
            if p.get("acc"):
                a = max(p["acc"])
            elif (p.get("xmp") or {}).get("RtkFlag") == 50.0:
                x = p["xmp"]
                a = max(x.get("RtkStdLon", 0.02), x.get("RtkStdLat", 0.02), x.get("RtkStdHgt", 0.03), 0.01)
            else:
                a = 3.0
            acc.append(a)
            # Tūkstančiai nuotraukų taškų „nusveria“ kelias dešimtis padėčių – ribojimas sugriežtinamas (išmatuota:
            # σ = 3 mm RTK atveju išgaubimą pašalina, nuotraukų reprojekcijos paklaida nepakinta)
            s = float(np.clip(0.15 * a, 0.003, 0.5))
            pri.append(pycolmap.PosePrior(position=pos, position_covariance=np.eye(3) * s * s,
                                          coordinate_system=pycolmap.PosePriorCoordinateSystem.CARTESIAN, corr_data_id=im.data_id))
        if len(pri) < max(5, 0.8 * rec.num_reg_images()):
            return False
        before = rec.compute_mean_reprojection_error()
        for _ in range(2):
            bo = pycolmap.BundleAdjustmentOptions()
            bo.refine_focal_length = False
            bo.refine_extra_params = not self._calibrated()
            cfg = pycolmap.BundleAdjustmentConfig()
            for iid in rec.reg_image_ids():
                cfg.add_image(iid)
            pycolmap.create_pose_prior_bundle_adjuster(bo, pycolmap.PosePriorBundleAdjustmentOptions(), cfg, pri, rec).solve()
        rec.update_point_3d_errors()  # kitaip rodoma ankstesnė (iki derinimo) paklaida
        self.log("Derinimas su %s padėtimis (%d nuotr.): reprojekcijos paklaida %.2f → %.2f px"
                 % ("RTK" if np.median(acc) < 0.2 else "GPS", len(pri), before, rec.compute_mean_reprojection_error()))
        return True

    def _report_georef(self, rec):
        frame = self._load_frame()
        photos = {p["name"]: p for p in self._photos()}
        vel = getattr(self, "_vel", {})
        d = []
        for im in rec.images.values():
            p = photos.get(im.name)
            if im.has_pose and p and p.get("gps"):
                g = frame.to_local(*p["gps"]) + (vel.get(im.name, 0) * self.time_offset if self.time_offset else 0)
                d.append(im.projection_center() - g)
        if d:
            d = np.array(d)
            self.log("Kamerų padėtys prieš GPS / RTK: XY mediana %.3f m, Z mediana %.3f m"
                     % (np.median(np.linalg.norm(d[:, :2], axis=1)), np.median(np.abs(d[:, 2]))))

    def stage_georef(self):
        import pycolmap
        rec = pycolmap.Reconstruction(os.path.join(self.work, "sfm"))
        self.time_offset = 0.0
        sim = self._align(rec)
        if sim is not None:
            rec.transform(sim)
            # Fotografuojant skrendant – laiko poslinkis tarp kadro ir GPS / RTK padėties (pvz. 0,14 s × 8 m/s = 1,1 m):
            # įvertinamas iš duomenų, padėtys pataisomos; tada derinimas su RTK / GPS padėtimis (pašalina išlinkimą) ir
            # poslinkis patikslinamas iš jau lygaus modelio
            adjusted = False
            for k in range(3):
                dt = self._time_offset(rec)
                if dt and abs(dt - self.time_offset) > 0.005:
                    self.time_offset = dt
                    self._vel = self._gps_velocities()
                    self.log("Laiko poslinkis tarp kadro ir GPS padėties: %.3f s – padėtys pataisytos pagal skrydžio greitį" % dt)
                    sim = self._align(rec, quiet=True)
                    if sim is not None:
                        rec.transform(sim)
                elif adjusted:
                    break
                if not self._rtk_adjust(rec):
                    break
                adjusted = True
                sim = self._align(rec, quiet=True)
                if sim is not None:
                    rec.transform(sim)
            if adjusted:
                self._report_georef(rec)
            self._refine_focal(rec)
        else:
            self.log("Dėmesio: nėra GPS – modelis be georeferencijos ir be mastelio")
        out = os.path.join(self.work, "sfm_geo")
        shutil.rmtree(out, ignore_errors=True)
        os.makedirs(out)
        rec.write(out)

    # ---------------------------------------------------------------- 6. ištiesinimas
    def stage_undistort(self):
        import pycolmap
        shutil.rmtree(self.dense_dir, ignore_errors=True)
        uo = pycolmap.UndistortCameraOptions()
        uo.max_image_size = self.q["texture_size"]
        pycolmap.undistort_images(self.dense_dir, os.path.join(self.work, "sfm_geo"), self.images,
                                  output_type="COLMAP", num_patch_match_src_images=self.q["pm_src"], undistort_options=uo)

    # ---------------------------------------------------------------- 7–8. tankus debesis
    def stage_dense(self):
        marker = os.path.join(self.dense_dir, ".openmvs")
        if os.path.exists(marker):
            os.remove(marker)
        if openmvs_available():
            # Nepavykus (dažniausiai – per maža GPU atmintis didelei raiškai) bandoma mažesne raiška: COLMAP
            # PatchMatch su Poisson tinklu stikliniams pastatams gerokai prastesnis (be OpenMVS tinklo ir patikslinimo)
            size = int(os.environ.get("ATEA_MVS_SIZE", self.q["mvs_size"]))
            for s in dict.fromkeys([size, min(size, 2048), min(size, 1536), min(size, 1024)]):
                try:
                    self._dense_openmvs(s)
                    open(marker, "w").close()
                    return
                except Cancelled:
                    raise
                except Exception as e:  # pragma: no cover – GPU / atminties klaidos realiame darbe
                    self.log("OpenMVS gylio žemėlapiai (%d px) nepavyko (%s)" % (s, e))
            self.log("DĖMESIO: OpenMVS nepavyko jokia raiška – naudojamas COLMAP PatchMatch (modelis bus prastesnis)")
        self._dense_colmap()

    def _run_tool(self, args, quiet=()):
        """Paleidžia išorinę programą ir jos išvestį rašo į žurnalą. Progreso eilutės (quiet) – ne dažniau kaip kas
        minutę. Atšaukimas tikrinamas kas sekundę, net kai programa nieko nerašo."""
        import re
        import select
        self.log("$ " + " ".join(os.path.basename(a) if i == 0 else a for i, a in enumerate(args)))
        # Atskira procesų grupė: atšaukiant sustabdomi ir programos vaikiniai procesai (Meshroom → aliceVision_*)
        pr = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        fd, buf, last = pr.stdout.fileno(), b"", 0.0

        def emit(raw):
            nonlocal last
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                return
            if any(q in line for q in quiet):
                if time.time() - last < 60:
                    return
                last = time.time()
            self.log(line)
        try:
            while True:
                if select.select([fd], [], [], 1.0)[0]:
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        break
                    *lines, buf = re.split(rb"[\r\n]", buf + chunk)
                    for ln in lines:
                        emit(ln)
                if os.path.exists(os.path.join(self.dir, "cancel")):
                    raise Cancelled()
            emit(buf)
        finally:
            if pr.poll() is None:
                try:
                    os.killpg(pr.pid, 9)
                except OSError:
                    pr.kill()
            pr.wait()
            pr.stdout.close()
        if pr.returncode != 0:
            raise RuntimeError("%s baigėsi klaida (%d)" % (os.path.basename(args[0]), pr.returncode))

    def _dense_openmvs(self, size=None):
        import pycolmap
        ws = os.path.join(self.work, "openmvs")
        shutil.rmtree(ws, ignore_errors=True)
        os.makedirs(os.path.join(ws, "sparse"))
        # InterfaceCOLMAP skaito tekstinį modelį (naujesnio COLMAP dvejetainis formatas jam nepažįstamas)
        pycolmap.Reconstruction(os.path.join(self.dense_dir, "sparse")).write_text(os.path.join(ws, "sparse"))
        scene = os.path.join(ws, "scene.mvs")
        self._run_tool([os.path.join(OPENMVS, "InterfaceCOLMAP"), "-i", ws, "-o", scene,
                        "--image-folder", os.path.join(self.dense_dir, "images") + os.sep, "-w", ws])
        # Gylio žemėlapių optimizavimas (dėmių šalinimas, tarpų užpildymas). Suliejant taškas paliekamas, kai jį
        # patvirtina ≥ 3 nuotraukos (ODM – 2): stiklo atspindžiai keičiasi su kampu, todėl jų patvirtinimų mažiau, o
        # likę atspindžių taškai „už“ stiklinės sienos tinklui (pagal matomumą) išpjauna sienoje skyles
        with open(os.path.join(ws, "Densify.ini"), "w") as f:
            f.write("Optimize = 7\n")
        fuse = os.environ.get("ATEA_MVS_FUSE", "3")
        threads = str(max(1, (os.cpu_count() or 4)))
        self._run_tool([os.path.join(OPENMVS, "DensifyPointCloud"), scene, "-o", os.path.join(ws, "dense.mvs"),
                        "-w", ws, "--dense-config-file", os.path.join(ws, "Densify.ini"),
                        "--resolution-level", "0", "--max-resolution", str(size or self.q["mvs_size"]),
                        "--min-resolution", "640", "--number-views", os.environ.get("ATEA_MVS_VIEWS", str(self.q["mvs_views"])),
                        "--number-views-fuse", fuse, "--sub-resolution-levels", "1", "--max-threads", threads,
                        "--cuda-device", OPENMVS_DEVICE, "-v", "1"],  # numatytas archyvas: debesis su matomumu (tinklui)
                       quiet=("ETA", "%)"))
        ply = os.path.join(ws, "dense.ply")
        if not os.path.isfile(ply):
            raise RuntimeError("OpenMVS nesukūrė taškų debesies")
        shutil.copyfile(ply, os.path.join(self.dense_dir, "fused.ply"))
        # Gylio žemėlapiai užima kelis GB – trinami; scena ir debesis su matomumu lieka tinklui (ReconstructMesh)
        for f in glob.glob(os.path.join(ws, "*.dmap")):
            os.remove(f)

    def _dense_colmap(self):
        import pycolmap
        if pycolmap_device() != pycolmap.Device.cuda:
            raise RuntimeError("Gylio žemėlapiams reikia NVIDIA vaizdo plokštės (CUDA) – ji nerasta")
        o = pycolmap.PatchMatchOptions()
        o.max_image_size = self.q["pm_size"]
        o.num_iterations = self.q["pm_iters"]
        o.num_samples = self.q["pm_samples"]
        o.window_step = self.q["pm_window_step"]
        o.geom_consistency = True
        o.filter = True
        o.cache_size = 16.0
        o.gpu_index = "0"
        rng = self._depth_range()
        if rng:
            o.depth_min, o.depth_max = rng
            self.log("Gylio ribos: %.1f–%.1f m (visoms nuotraukoms – aukšti pastatai neapkerpami)" % rng)
        pycolmap.patch_match_stereo(self.dense_dir, options=o)

    def _depth_range(self):
        import pycolmap
        rec = pycolmap.Reconstruction(os.path.join(self.dense_dir, "sparse"))
        depths = []
        for im in rec.images.values():
            ids = [p.point3D_id for p in im.points2D if p.has_point3D()]
            ids = [i for i in ids if rec.points3D[i].track.length() >= 3]
            if not ids:
                continue
            X = np.array([rec.points3D[i].xyz for i in ids])
            T = im.cam_from_world()
            z = X @ np.asarray(T.rotation.matrix()).T[:, 2] + T.translation[2]
            depths.append(z[z > 0])
        return depth_bounds(depths)

    def stage_fusion(self):
        import pycolmap
        if os.path.exists(os.path.join(self.dense_dir, ".openmvs")):
            self.log("Tankus debesis jau sulietas (OpenMVS)")
            return
        o = pycolmap.StereoFusionOptions()
        o.max_image_size = self.q["pm_size"]
        o.min_num_pixels = self.q["fusion_min_pixels"]
        o.cache_size = 16.0
        pycolmap.stereo_fusion(os.path.join(self.dense_dir, "fused.ply"), self.dense_dir, input_type="geometric",
                               output_type="PLY", options=o)

    # ---------------------------------------------------------------- 9. valymas
    def stage_filter(self):
        import open3d as o3d
        pc = o3d.io.read_point_cloud(os.path.join(self.dense_dir, "fused.ply"))
        n0 = len(pc.points)
        if n0 == 0:
            raise RuntimeError("Tankus taškų debesis tuščias – gylio žemėlapiai nepavyko")
        frame = self._load_frame()
        bfile = self._extra_file("*.geojson")
        if bfile and frame is not None:
            poly = geo.boundary_polygon(open(bfile, encoding="utf-8").read(), frame)
            if poly is not None:
                keep = geo.inside_polygon(np.asarray(pc.points)[:, :2], poly)
                pc = pc.select_by_index(np.flatnonzero(keep))
                self.log("Pagal pasirinktą sritį palikta %d iš %d taškų" % (len(pc.points), n0))
                if not len(pc.points):
                    raise RuntimeError("Pasirinktoje srityje neliko taškų – patikrinkite sritį")
        sp = self.q["point_spacing"]
        pc = pc.voxel_down_sample(sp)
        pc, _ = pc.remove_statistical_outlier(nb_neighbors=16, std_ratio=2.5)  # ODM pc-filter 2.5
        if not pc.has_normals():
            pc.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=6 * sp, max_nn=30))
        self.log("Taškų debesis: %d → %d taškų (retinimas %.1f cm, triukšmo filtras)" % (n0, len(pc.points), sp * 100))
        # Fasadų padengimas: taškai su horizontalia normale (sienos) – statmenose nuotraukose jų mažai, nuo to
        # priklauso fasadų kokybė (palyginimui tarp nustatymų)
        nz = np.abs(np.asarray(pc.normals)[:, 2])
        wall = float((nz < 0.3).mean()) if len(nz) else 0.0
        self.log("Sienų taškų (normalė horizontali): %d (%.1f %%)" % (int((nz < 0.3).sum()), 100 * wall))
        json.dump({"wall_share": wall}, open(os.path.join(self.work, "cloud_stats.json"), "w"))
        o3d.io.write_point_cloud(self.out("odm_filterpoints", "point_cloud.ply"), pc)

    # ---------------------------------------------------------------- 10. tinklas
    def _nadir_share(self):
        """Statmenų nuotraukų dalis (kameros kryptis nuo vertikalės < 20°)."""
        import pycolmap
        try:
            rec = pycolmap.Reconstruction(os.path.join(self.work, "sfm_geo"))
        except Exception:
            return 0.0
        d = [np.asarray(im.cam_from_world().rotation.matrix())[2] for im in rec.images.values()]
        return float(np.mean([v[2] < -np.cos(np.radians(20)) for v in d])) if d else 0.0

    def stage_mesh(self):
        import mesh as meshmod
        ws = os.path.join(self.work, "openmvs")
        mode = os.environ.get("ATEA_MESH", "auto")
        for f in (".mesh_dsm", "planes.npz"):
            if os.path.exists(os.path.join(self.work, f)):
                os.remove(os.path.join(self.work, f))
        if mode == "auto":
            # 2,5D – tik kai fasadų beveik nėra debesyje (statmenos nuotraukos, maža raiška): tada 3D tinklas sienose
            # spėlioja. Kai sienų taškų ≥ 3 % – 3D (atbrailos, įdubos, kolonos)
            share = self._nadir_share()
            try:
                wall = json.load(open(os.path.join(self.work, "cloud_stats.json")))["wall_share"]
            except (OSError, ValueError, KeyError):
                wall = 0.0
            mode = "dsm" if share >= 0.8 and wall < 0.03 else "openmvs"
            self.log("Statmenų nuotraukų: %.0f %%, sienų taškų %.1f %% – tinklas %s" % (
                100 * share, 100 * wall, "2,5D (aukščių žemėlapis)" if mode == "dsm" else "3D (pagal matomumą)"))
        if mode == "dsm":
            # Vien statmenos nuotraukos: sienas jos mato tik smailiu kampu, stiklas – atspindžiai. 3D tinklas tokiose
            # vietose spėlioja (skylės, „kristalai“, banguotos sienos); 2,5D – tiesios sienos ir lygūs stogai
            import open3d as o3d
            P = np.asarray(o3d.io.read_point_cloud(self.out("odm_filterpoints", "point_cloud.ply")).points)
            # 2 × trikampių: sienos padalijamos iki ~1,5 m (kitaip tekstūra – vertikaliomis juostomis)
            open(os.path.join(self.work, ".mesh_dsm"), "w").close()   # tekstūrai: normalės patikimai į lauką
            meshmod.dsm_mesh(P, self.out("odm_meshing", "odm_mesh.ply"), max_faces=2 * self.q["mesh_faces"],
                             cell=float(np.clip(self.q["mesh_res"], 0.1, 0.15)), log=self.log,
                             planes_out=os.path.join(self.work, "planes.npz"))
            return
        if (os.path.exists(os.path.join(self.dense_dir, ".openmvs")) and os.path.isfile(os.path.join(ws, "dense.mvs"))
                and os.access(os.path.join(OPENMVS, "ReconstructMesh"), os.X_OK)
                and os.environ.get("ATEA_MESH", "openmvs") != "poisson"):
            try:
                self._mesh_openmvs(ws)
                return                                     # scena lieka tekstūrai (TextureMesh)
            except Cancelled:
                raise
            except Exception as e:  # pragma: no cover – realaus darbo klaidos
                self.log("OpenMVS tinklas nepavyko (%s) – naudojamas Poisson" % e)
        shutil.rmtree(ws, ignore_errors=True)
        meshmod.build(self.out("odm_filterpoints", "point_cloud.ply"), self.out("odm_meshing", "odm_mesh.ply"),
                      res=self.q["mesh_res"], max_faces=self.q["mesh_faces"], spacing=self.q["point_spacing"],
                      work=self.work, log=self.log, planes_out=os.path.join(self.work, "planes.npz"))

    def _mesh_openmvs(self, ws):
        """Tinklas pagal matomumą (Delaunay + grafo pjūvis, kaip RealityCapture / Metashape): erdvė tarp kameros ir
        jos matomo taško – tuščia. Stiklinėms sienoms ir stogams, kur taškų mažai, tai duoda tiesias sienas ir
        aštrius kampus, o Poisson tokias vietas „išpučia“ ar „įdubina“."""
        import mesh as meshmod
        raw = os.path.join(ws, "mesh.ply")
        self._run_tool([os.path.join(OPENMVS, "ReconstructMesh"), os.path.join(ws, "dense.mvs"),
                        "-p", os.path.join(ws, "dense.ply"), "-o", raw, "-w", ws,
                        "--free-space-support", "1", "--max-threads", str(max(1, os.cpu_count() or 4)), "-v", "1",
                        # Skylės iki 2000 kraštinių (stiklo vietos be taškų) užtaisomos (žemėje – pašalinamos, mesh.flat_fill_mask); trikampių sumažinama pačiame
                        # OpenMVS (16 mln. → 2 × riba), kitaip Python supaprastinimas (ir patikslinimas) užtrunka per ilgai
                        "--close-holes", os.environ.get("ATEA_MESH_CLOSE_HOLES", "2000"),
                        "--target-face-num", str(2 * self.q["mesh_faces"])],
                       quiet=("ETA", "%)"))
        if not os.path.isfile(raw):
            raise RuntimeError("ReconstructMesh nesukūrė tinklo")
        if os.environ.get("ATEA_REFINE", "1") == "1" and os.access(os.path.join(OPENMVS, "RefineMesh"), os.X_OK):
            # Patikslinimas pagal nuotraukas (fotometrinis, kaip RealityCapture / Metashape): paviršius pastumiamas
            # ten, kur nuotraukos geriausiai sutampa – ryškėja automobiliai, bordiūrai, stogo įranga, kraštai.
            # Prieš pastatų blokus: stiklinėse sienose jis vėl atveria skyles, bet pastatus vis tiek pakeičia blokai.
            # Išjungti – ATEA_REFINE=0
            try:
                self._run_tool([os.path.join(OPENMVS, "RefineMesh"), os.path.join(ws, "dense.mvs"), "-m", raw,
                                "-o", os.path.join(ws, "refined.mvs"), "-w", ws, "--resolution-level", "1",
                                "--max-face-area", "16", "--scales", "2", "--close-holes", "0",
                                "--max-threads", str(max(1, os.cpu_count() or 4)), "--cuda-device", OPENMVS_DEVICE,
                                "-v", "1"], quiet=("ETA", "%)"))
                ref = os.path.join(ws, "refined.ply")
                if not os.path.isfile(ref):
                    raise RuntimeError("RefineMesh nesukūrė tinklo")
                raw = ref
            except Cancelled:
                raise
            except Exception as e:  # pragma: no cover
                self.log("Tinklo patikslinimas nepavyko (%s) – naudojamas nepatikslintas" % e)
        dst = self.out("odm_meshing", "odm_mesh.ply")
        meshmod.finish(raw, dst, self.out("odm_filterpoints", "point_cloud.ply"),
                       max_faces=self.q["mesh_faces"], spacing=self.q["point_spacing"], log=self.log,
                       planes_out=os.path.join(self.work, "planes.npz"))

    # ---------------------------------------------------------------- 11. tekstūra
    def stage_texture(self):
        import mesh as meshmod
        import texturing
        pf = os.path.join(self.work, "planes.npz")   # sienų plokštumos – kiekvienai sienai po vieną–kelias nuotraukas
        ws = os.path.join(self.work, "openmvs")
        if (os.path.isfile(os.path.join(ws, "dense.mvs")) and os.access(os.path.join(OPENMVS, "TextureMesh"), os.X_OK)
                and os.environ.get("ATEA_TEXTURE", "own") == "openmvs"):
            try:
                # Pasirinktinai (ATEA_TEXTURE=openmvs): lopai parenkami visam paviršiui kartu – mažiau lopų, bet
                # palyginus su sava tekstūra (tas pats tinklas, 144 nuotr.) – neryškesnė, užtaisytos skylės be spalvos.
                # scene.mvs – pilnos raiškos nuotraukos (dense.mvs – sumažintos iki gylio raiškos). Globalus siūlių
                # išlyginimas OpenMVS 2.3 lūžta (std::out_of_range), todėl išjungtas
                self._run_tool([os.path.join(OPENMVS, "TextureMesh"), os.path.join(ws, "scene.mvs"),
                                "-m", self.out("odm_meshing", "odm_mesh.ply"), "-o", os.path.join(ws, "textured.mvs"),
                                "-w", ws, "--export-type", "obj", "--max-texture-size", str(self.q["page_size"]),
                                "--empty-color", "8421504", "--close-holes", "0", "--global-seam-leveling", "0",
                                "--max-threads", str(max(1, os.cpu_count() or 4)), "--cuda-device", OPENMVS_DEVICE,
                                "-v", "1"], quiet=("ETA", "%)"))
                texturing.import_obj(os.path.join(ws, "textured.obj"),
                                     self.out("odm_texturing", "odm_textured_model_geo"), work=self.work, log=self.log)
                shutil.rmtree(ws, ignore_errors=True)
                return
            except Cancelled:
                raise
            except Exception as e:  # pragma: no cover
                self.log("OpenMVS tekstūra nepavyko (%s) – naudojama sava" % e)
        shutil.rmtree(ws, ignore_errors=True)
        texturing.texture(self.dense_dir, self.out("odm_meshing", "odm_mesh.ply"),
                          self.out("odm_texturing", "odm_textured_model_geo"), work=self.work,
                          page_size=self.q["page_size"], max_pages=self.q["max_pages"], log=self.log,
                          oriented=os.path.exists(os.path.join(self.work, ".mesh_dsm")),
                          planes=meshmod.load_planes(pf) if os.path.isfile(pf) else None)
        tr = os.path.join(MVSTEX, "texrecon")
        if os.access(tr, os.X_OK) and os.environ.get("ATEA_SEAMS", "1") != "0":
            # Siūlės tarp nuotraukų išlyginamos kaip ODM (mvs-texturing); nepavykus – lieka sava tekstūra
            try:
                texturing.seam_level(self.dense_dir, self.out("odm_meshing", "odm_mesh.ply"),
                                     self.out("odm_texturing", "odm_textured_model_geo"), self.work, tr, log=self.log,
                                     run=lambda cmd: self._run_tool(cmd, quiet=("%", "Took")))
            except Cancelled:
                raise
            except Exception as e:  # pragma: no cover
                self.log("Siūlių išlyginimas nepavyko (%s) – paliekama sava tekstūra" % e)

    # ---------------------------------------------------------------- 12. rezultatai
    def stage_export(self):
        import export
        frame = self._load_frame()
        if frame is not None:
            frame.save(self.out("odm_georeferencing", "coords.txt"))
        export.laz(self.out("odm_filterpoints", "point_cloud.ply"),
                   self.out("odm_georeferencing", "odm_georeferenced_model.laz"), frame, log=self.log)
        export.opensfm_compat(self.dense_dir, self.dir, log=self.log)

    # ---------------------------------------------------------------- 13. ortofoto, DSM, DTM
    def stage_ortho(self):
        import ortho
        frame = self._load_frame()
        if frame is None:
            self.log("Be georeferencijos ortofoto nekuriamas")
            return
        gsd_file = os.path.join(self.work, "meshroom_gsd.json")
        if self.q["ortho_gsd"]:
            gsd = self.q["ortho_gsd"]
        elif self.q["name"] == "meshroom" and os.path.isfile(gsd_file):
            gsd = json.load(open(gsd_file))["gsd"]
        else:
            gsd = ortho.estimate_gsd(self.dense_dir)
        ortho.make(self.out("odm_texturing", "odm_textured_model_geo.obj"), self.dir, frame, gsd,
                   boundary=self._extra_file("*.geojson"), log=self.log)


    # ---------------------------------------------------------------- Meshroom (AliceVision)
    def stage_meshroom(self):
        import meshroom
        batch = meshroom.ensure_installed(log=self.log, check_cancel=self.check_cancel)
        # AliceVision talpykla išlieka: nutraukus ar perdarant tęsiama nuo paskutinio baigto mazgo
        proj = os.path.join(self.work, "meshroom")
        os.makedirs(proj, exist_ok=True)
        self._run_tool(meshroom.batch_command(batch, self.images, proj),
                       quiet=("%", "ETA", "Progress"))

    def stage_mr_import(self):
        import meshroom
        import texturing
        res = self._meshroom_results()
        if not res:
            raise RuntimeError("Meshroom rezultatų nerasta (cameras.sfm / texturedMesh.obj)")
        sfm, obj = res
        cams = meshroom.read_cameras(sfm)
        self.log("Meshroom: kamerų su padėtimi %d iš %d nuotraukų" % (len(cams), len(self._photos())))
        frame = self._load_frame()
        M = np.eye(4)
        if frame is not None:
            photos = {p["name"]: p for p in self._photos()}
            pairs = [(c["center"], frame.to_local(*photos[n]["gps"])) for n, c in cams.items()
                     if n in photos and photos[n].get("gps")]
            if len(pairs) >= 3:
                M, err, n = meshroom.align_to_gps([a for a, _ in pairs], [b for _, b in pairs])
                self.log("Georeferencija pagal GPS: %d kamerų, paklaida mediana %.2f m, mastelis %.4f"
                         % (n, err, float(np.cbrt(np.linalg.det(M[:3, :3])))))
            else:
                self.log("Dėmesio: per mažai kamerų su GPS (%d) – modelis be georeferencijos" % len(pairs))
        prefix = self.out("odm_texturing", "odm_textured_model_geo")
        texturing.import_obj(obj, prefix, work=self.work, log=self.log, transform=M)
        # Tinklo ašys gali skirtis nuo kamerų rėmo (modelis būdavo aukštyn kojom): tekstūruoto tinklo taškai
        # projektuojami į nuotraukas ir parenkamas ašių variantas, kurio vaizdas sutampa su nuotraukomis
        try:
            Pl, Cl = meshroom.colored_points(os.path.join(self.work, "texture_uv.npz"), 1.0, max_points=200_000,
                                             log=lambda m: None)
            A, score, _rows = meshroom.choose_mesh_frame(meshroom.transform_points(np.linalg.inv(M), Pl), Cl, cams,
                                                         log=self.log)
        except Exception as e:  # pragma: no cover
            self.log("Tinklo ašių patikra nepavyko (%s) – paliekama kaip yra" % e)
            A = np.eye(4)
        # Stiklo fasadų „bangos“ (atspindžių triukšmas gylio žemėlapiuose) išlyginamos išilgai aukštų – kaip Atea
        # tinklui: aukštų juostos ir atbrailos lieka, horizontalios bangos dingsta. Keičiamos tik viršūnės – tekstūra lieka
        def straighten(V):
            import mesh as meshmod
            try:
                sample = V[:: max(1, len(V) // 3_000_000)]
                planes = meshmod.wall_planes(sample, log=self.log)
                if not planes:
                    return V
                V2, n = meshmod.regularize_facades(V, planes)
                self.log("Fasadai išlyginti: %d viršūnių %d sienose" % (n, len(planes)))
                return V2
            except Exception as e:  # pragma: no cover
                self.log("Fasadų lyginimas nepavyko (%s) – paliekama kaip yra" % e)
                return V
        texturing.import_obj(obj, prefix, work=self.work, log=self.log, transform=M @ A, vertex_fn=straighten)
        json.dump({"cameras": M.tolist(), "mesh": (M @ A).tolist()}, open(os.path.join(self.work, "meshroom_sim3.json"), "w"))
        z = np.load(os.path.join(self.work, "texture_uv.npz"))["V"][:, 2]
        if meshroom.ground_at_bottom(z) < 0:
            self.log("Dėmesio: modelis gali būti apverstas (daugiausia paviršiaus viršuje)")
        d = np.load(os.path.join(self.work, "texture_uv.npz"))
        ground = float(np.percentile(d["V"][:, 2], 10))
        gsd = meshroom.estimate_gsd(cams, M, ground)
        json.dump({"gsd": gsd}, open(os.path.join(self.work, "meshroom_gsd.json"), "w"))
        P, C = meshroom.colored_points(os.path.join(self.work, "texture_uv.npz"), self.q["point_spacing"], log=self.log)
        import open3d as o3d
        pc = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(P))
        pc.colors = o3d.utility.Vector3dVector(C.astype(np.float64))
        o3d.io.write_point_cloud(self.out("odm_filterpoints", "point_cloud.ply"), pc, write_ascii=False)

    def stage_mr_export(self):
        import export
        frame = self._load_frame()
        if frame is not None:
            frame.save(self.out("odm_georeferencing", "coords.txt"))
        export.laz(self.out("odm_filterpoints", "point_cloud.ply"),
                   self.out("odm_georeferencing", "odm_georeferenced_model.laz"), frame, log=self.log)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task-dir", required=True)
    ap.add_argument("--quality", default="high", choices=sorted(QUALITY))
    ap.add_argument("--until", default=None)
    a = ap.parse_args()
    st = os.path.join(a.task_dir, "progress.json")

    def progress(p):
        json.dump({"progress": round(p, 1), "updated": time.time()}, open(st + ".tmp", "w"))
        os.replace(st + ".tmp", st)

    try:
        Pipeline(a.task_dir, a.quality, progress=progress).run(until=a.until)
    except Cancelled:
        print("Atšaukta", flush=True)
        sys.exit(2)
    except Exception as e:
        traceback.print_exc()
        print("KLAIDA: %s" % e, flush=True)
        sys.exit(1)


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    main()
