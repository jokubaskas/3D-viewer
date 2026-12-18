// Teritorijos juodraštis: matoma žemėlapio sritis (savas ortofoto arba palydovinė nuotrauka) → vaizdas serveriui
// (šiaurė viršuje, žinomas m/px) → gatvių ir šaligatvių plotai, paverčiami atgal į lon/lat.
import { BASEMAPS } from '../geo/basemap.js';
import { t } from '../i18n.js';
import { zonesForImage } from './territory.js';

const D2R = Math.PI / 180;
const TILE = 256;
const EARTH = 40075016.686;
export const MAX_SIDE = 4096; // serveris priima iki 6000 px
const ORTHO_RES = 0.1; // savo ortofoto sumažinamas iki ~10 cm/px (SAM 3 plytelė – ~100 m)
const SAT_MAX_GSD = 0.4; // stambesnė palydovinė – šaligatviai nebeatskiriami

const lon2x = (lon) => (lon + 180) / 360;
const lat2y = (lat) => (1 - Math.log(Math.tan(lat * D2R) + 1 / Math.cos(lat * D2R)) / Math.PI) / 2;
const x2lon = (x) => x * 360 - 180;
const y2lat = (y) => Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) / D2R;

function loadImg(url) {
  return new Promise((res, rej) => {
    const img = new Image();
    img.crossOrigin = 'anonymous'; // kad drobę būtų galima nuskaityti (Esri leidžia CORS)
    img.onload = () => res(img);
    img.onerror = () => rej(new Error(url));
    img.src = url;
  });
}

/** Palydovinės nuotraukos plytelės matomai sričiai → {canvas, gsd, toLL, toPix}. */
export async function captureSatellite(map, { maxSide = MAX_SIDE, signal, onProgress } = {}) {
  const src = BASEMAPS.satellite;
  const [lonW, latN] = map.toLL(0, 0), [lonE, latS] = map.toLL(map.W, map.H);
  const lat = (latN + latS) / 2;
  let z = src.maxZoom || 19;
  const size = (zz) => [(lon2x(lonE) - lon2x(lonW)) * TILE * 2 ** zz, (lat2y(latS) - lat2y(latN)) * TILE * 2 ** zz];
  while (z > 1 && Math.max(...size(z)) > maxSide) z--;
  const gsd = (EARTH * Math.cos(lat * D2R)) / (TILE * 2 ** z);
  if (gsd > SAT_MAX_GSD) throw new Error(t('Per didelė sritis – priartinkite žemėlapį (iki ~{m} m pločio).', { m: Math.round(maxSide * 0.17 / 100) * 100 }));
  const S = TILE * 2 ** z;
  const X0 = lon2x(lonW) * S, Y0 = lat2y(latN) * S;
  const [w, h] = size(z).map((v) => Math.max(1, Math.round(v)));
  const cv = document.createElement('canvas');
  cv.width = w;
  cv.height = h;
  const g = cv.getContext('2d');
  g.fillStyle = '#000';
  g.fillRect(0, 0, w, h);
  const tx0 = Math.floor(X0 / TILE), ty0 = Math.floor(Y0 / TILE), tx1 = Math.floor((X0 + w - 1) / TILE), ty1 = Math.floor((Y0 + h - 1) / TILE);
  const jobs = [];
  for (let ty = ty0; ty <= ty1; ty++) for (let tx = tx0; tx <= tx1; tx++) jobs.push([tx, ty]);
  let done = 0, failed = 0;
  const worker = async () => {
    while (jobs.length) {
      if (signal?.aborted) throw new DOMException('Atšaukta', 'AbortError');
      const [tx, ty] = jobs.shift();
      try {
        const img = await loadImg(src.url.replace('{z}', z).replace('{x}', tx).replace('{y}', ty));
        g.drawImage(img, tx * TILE - X0, ty * TILE - Y0);
      } catch {
        failed++;
      }
      onProgress?.(++done / (done + jobs.length));
    }
  };
  await Promise.all(Array.from({ length: 6 }, worker));
  if (failed > done / 2) throw new Error(t('Nepavyko atsisiųsti palydovinės nuotraukos.'));
  return {
    canvas: cv,
    gsd,
    source: 'satellite',
    toLL: (x, y) => [x2lon((X0 + x) / S), y2lat((Y0 + y) / S)],
    toPix: (lon, lat) => [lon2x(lon) * S - X0, lat2y(lat) * S - Y0],
  };
}

/** Savo ortofoto (OrthoRaster) matoma dalis, sumažinta iki ~10 cm/px → {canvas, gsd, toLL, toPix}. */
export async function captureOrtho(ortho, map, { maxSide = MAX_SIDE } = {}) {
  const win0 = orthoWindow(ortho, map);
  if (!win0) throw new Error(t('Ortofoto nepatenka į matomą žemėlapio sritį.'));
  const [x0, y0, x1, y1] = win0;
  const k = Math.max(1, ORTHO_RES / ortho.res, (x1 - x0) / maxSide, (y1 - y0) / maxSide);
  const w = Math.max(1, Math.round((x1 - x0) / k)), h = Math.max(1, Math.round((y1 - y0) / k));
  let im = ortho.images[0];
  for (const cand of ortho.images) if (ortho.width / cand.getWidth() <= k * 1.001) im = cand;
  const sx = im.getWidth() / ortho.width, sy = im.getHeight() / ortho.height;
  const win = [Math.floor(x0 * sx), Math.floor(y0 * sy), Math.min(im.getWidth(), Math.ceil(x1 * sx)), Math.min(im.getHeight(), Math.ceil(y1 * sy))];
  const data = await im.readRasters({ window: win, width: w, height: h, interleave: true, resampleMethod: 'bilinear' });
  const rgba = new Uint8ClampedArray(w * h * 4);
  const s = ortho.samples, nd = ortho.nodata;
  for (let i = 0, j = 0; i < w * h; i++, j += s) {
    const o = i * 4;
    const r = data[j], gg = s >= 3 ? data[j + 1] : r, b = s >= 3 ? data[j + 2] : r;
    const empty = (s === 4 && data[j + 3] === 0) || (s === 2 && data[j + 1] === 0) || (nd != null && r === nd && gg === nd && b === nd);
    rgba[o] = empty ? 0 : r;
    rgba[o + 1] = empty ? 0 : gg;
    rgba[o + 2] = empty ? 0 : b;
    rgba[o + 3] = 255;
  }
  const cv = document.createElement('canvas');
  cv.width = w;
  cv.height = h;
  cv.getContext('2d').putImageData(new ImageData(rgba, w, h), 0, 0);
  const fx = (x1 - x0) / w, fy = (y1 - y0) / h;
  return {
    canvas: cv,
    gsd: ortho.res * Math.sqrt(fx * fy),
    source: 'ortho',
    toLL: (x, y) => ortho.pixToLL(x0 + x * fx, y0 + y * fy),
    toPix: (lon, lat) => {
      const [px, py] = ortho.llToPix(lon, lat);
      return [(px - x0) / fx, (py - y0) / fy];
    },
  };
}

/** Matomos srities ir ortofoto sankirta rastro pikseliais [x0, y0, x1, y1] arba null. */
function orthoWindow(ortho, map) {
  const corners = [[0, 0], [map.W, 0], [map.W, map.H], [0, map.H]].map(([x, y]) => ortho.llToPix(...map.toLL(x, y)));
  const xs = corners.map((c) => c[0]), ys = corners.map((c) => c[1]);
  const x0 = Math.max(0, Math.floor(Math.min(...xs))), x1 = Math.min(ortho.width, Math.ceil(Math.max(...xs)));
  const y0 = Math.max(0, Math.floor(Math.min(...ys))), y1 = Math.min(ortho.height, Math.ceil(Math.max(...ys)));
  return x1 - x0 >= 16 && y1 - y0 >= 16 ? [x0, y0, x1, y1] : null;
}

/** Ar įkeltas ortofoto patenka į matomą sritį (tada juodraštis – iš jo, tik toje dalyje). */
export function orthoCoversView(ortho, map) {
  return !!ortho && !!orthoWindow(ortho, map);
}

const sleep = (ms, signal) =>
  new Promise((res, rej) => {
    const id = setTimeout(res, ms);
    signal?.addEventListener('abort', () => (clearTimeout(id), rej(new DOMException('Atšaukta', 'AbortError'))), { once: true });
  });

/**
 * Visas juodraščio darbas: vaizdas → serveris (fone) → ruožai lon/lat.
 * @returns {Promise<{features:{cls:string, ring:[number,number][]}[], source:string, gsd:number}>}
 */
export async function runDraft({ ai, map, ortho, terr, signal, onStage }) {
  const useOrtho = orthoCoversView(ortho, map);
  onStage?.(t('Ruošiamas vaizdas…'), 0);
  const cap = useOrtho ? await captureOrtho(ortho, map) : await captureSatellite(map, { signal, onProgress: (p) => onStage?.(t('Atsisiunčiama palydovinė nuotrauka…'), p * 0.2) });
  const blob = await new Promise((res) => cap.canvas.toBlob(res, 'image/jpeg', 0.92));
  const zones = zonesForImage(terr, cap.toPix, cap.gsd, cap.canvas.width, cap.canvas.height);
  const job = await ai.snowDraft(blob, cap.gsd, { zones, learned: useOrtho, signal });
  try {
    for (;;) {
      await sleep(1500, signal);
      const j = await ai.snowDraftGet(job.id, signal);
      onStage?.(t('Atpažįstami keliai ir šaligatviai… {d}/{n}', { d: j.done, n: j.total }), 0.2 + (0.8 * j.done) / Math.max(1, j.total));
      if (j.status === 'done') {
        const features = j.result.features.map((f) => ({ cls: f.cls, ring: f.pts.map(([x, y]) => cap.toLL(x, y)) }));
        return { features, source: cap.source, gsd: cap.gsd };
      }
      if (j.status === 'error') throw new Error(j.error || 'error');
      if (j.status === 'cancelled') throw new DOMException('Atšaukta', 'AbortError');
    }
  } catch (e) {
    if (e?.name === 'AbortError') ai.snowDraftCancel(job.id).catch(() => {});
    throw e;
  }
}
