// Vietinės AI paslaugos (deploy/ai) klientas
import { t } from '../i18n.js';

export const AI_CLASSES = {
  car: { lt: 'Automobilis', many: 'Automobiliai', color: '#ffd23f' },
  truck: { lt: 'Sunkvežimis', many: 'Sunkvežimiai', color: '#ff8a3d' },
  bus: { lt: 'Autobusas', many: 'Autobusai', color: '#4fc3f7' },
  motorcycle: { lt: 'Motociklas', many: 'Motociklai', color: '#e57cff' },
  bicycle: { lt: 'Dviratis', many: 'Dviračiai', color: '#c9f27b' },
  person: { lt: 'Žmogus', many: 'Žmonės', color: '#ff5fd2' },
  boat: { lt: 'Valtis', many: 'Valtys', color: '#3fe0d0' },
  train: { lt: 'Traukinys', many: 'Traukiniai', color: '#b0bec5' },
  airplane: { lt: 'Lėktuvas', many: 'Lėktuvai', color: '#ffffff' },
};

export class AiClient {
  constructor(base) {
    this.base = base.endsWith('/') ? base : base + '/';
  }

  url(path) {
    return new URL(this.base + path, location.href).toString();
  }

  async _req(path, init) {
    let res;
    try {
      res = await fetch(this.url(path), init);
    } catch (e) {
      if (e?.name === 'AbortError') throw e; // atšaukė naudotojas
      throw new Error(t('AI paslauga nepasiekiama ({u}). Ar paleistas serveris su AI (docker compose)?', { u: this.base }));
    }
    const text = await res.text();
    let data;
    try {
      data = JSON.parse(text);
    } catch {
      if ([502, 503, 504].includes(res.status)) throw new Error(t('AI paslauga dar paleidžiama arba neveikia. Palaukite minutę ir bandykite dar kartą.'));
      throw new Error(t('AI paslauga nepasiekiama ({u}). Ar paleistas serveris su AI (docker compose)?', { u: this.base }));
    }
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    return data;
  }

  health() {
    return this._req('health');
  }

  /** @returns {Promise<{width:number,height:number,detections:{class:string,score:number,box:number[]}[]}>} */
  detect(blob, { classes, threshold = 0.35, tile = 640, overlap = 128, gsd = 0, refine, outline = false, model = '', signal } = {}) {
    const fd = new FormData();
    fd.append('image', blob, 'ortho.jpg');
    fd.append('classes', classes.join(','));
    fd.append('threshold', String(threshold));
    fd.append('tile', String(tile));
    fd.append('overlap', String(overlap));
    if (gsd > 0) fd.append('gsd', String(gsd));
    if (refine === false) fd.append('refine', 'false'); // be tikslaus kontūro – greičiau (transliacijai)
    if (outline) fd.append('outline', 'true'); // objekto forma (MobileSAM) ir be refine
    if (model) fd.append('model', model); // savas (apmokytas) modelis
    return this._req('detect', { method: 'POST', body: fd, signal });
  }

  /**
   * Valstybinių numerių atpažinimas transporto priemonių iškarpose (fast-alpr).
   * @returns {Promise<{results:{box:number[],text:string,score:number,det:number}[][]}>}
   */
  plates(blobs, { signal } = {}) {
    const fd = new FormData();
    blobs.forEach((b, i) => fd.append('images', b, `tp_${i}.jpg`));
    return this._req('plates', { method: 'POST', body: fd, signal });
  }

  /**
   * To paties numerio kelių kadrų sujungimas į ryškesnį vaizdą (+ atpažinimas).
   * @param {Blob[]} blobs – numerio iškarpos; inner – numerio vieta kiekvienoje (dalimis 0–1)
   * @returns {Promise<{text:string, score:number, frames:number, of:number, image:string}>}
   */
  plateFuse(blobs, inner, { signal } = {}) {
    const fd = new FormData();
    blobs.forEach((b, i) => fd.append('images', b, `nr_${i}.png`));
    fd.append('inner', JSON.stringify(inner));
    return this._req('plates/fuse', { method: 'POST', body: fd, signal });
  }

  /**
   * Automobilio požymiai (spalva, kėbulas, markė, modelis) iš kelių to paties automobilio iškarpų.
   * Neatpažinti požymiai – value: null.
   */
  vehicle(blobs, { kind = 'car', signal } = {}) {
    const fd = new FormData();
    fd.append('kind', kind);
    blobs.forEach((b, i) => fd.append('images', b, `auto_${i}.jpg`));
    return this._req('vehicle', { method: 'POST', body: fd, signal });
  }

  // --- Automobilių pavyzdžių galerija (tik administratoriui; serveryje – /ai/gallery ADMIN_ONLY)
  galleryList() {
    return this._req('gallery');
  }

  galleryOptions() {
    return this._req('gallery/options');
  }

  /** @param {Blob[]} blobs – to paties automobilio iškarpos; meta – {make, model, color, body, kind, plate} */
  galleryAdd(blobs, meta) {
    const fd = new FormData();
    blobs.forEach((b, i) => fd.append('images', b, `auto_${i}.jpg`));
    for (const [k, v] of Object.entries(meta)) if (v) fd.append(k, v);
    return this._req('gallery', { method: 'POST', body: fd });
  }

  galleryDelete(ids) {
    const fd = new FormData();
    fd.append('ids', ids.join(','));
    return this._req('gallery/delete', { method: 'POST', body: fd });
  }

  galleryImg(id) {
    return this.url(`gallery/img/${id}.jpg`);
  }

  /**
   * GeoTIFF perskaičiavimas į LKS-94 (EPSG:3346) AI paslaugoje (GDAL).
   * @returns {Promise<Blob>}
   */
  async toLks94(file, name, { signal } = {}) {
    const fd = new FormData();
    fd.append('file', file, 'rastras.tif');
    fd.append('name', name);
    let res;
    try {
      res = await fetch(this.url('raster/lks94'), { method: 'POST', body: fd, signal });
    } catch (e) {
      if (e?.name === 'AbortError') throw e;
      throw new Error(t('AI paslauga nepasiekiama ({u}). Ar paleistas serveris su AI (docker compose)?', { u: this.base }));
    }
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        msg = (await res.json()).detail || msg;
      } catch { /* ne JSON */ }
      if (res.status === 404) msg = t('AI paslauga per sena – perkurkite AI konteinerį (start-windows.bat).');
      throw new Error(msg);
    }
    return res.blob();
  }

  // ---------------------------------------------------------------- kelių valymo patikra
  /** Drono nuotrauka (statmenai žemyn) → kelias / šaligatvis (iš teritorijos žemėlapio – zones, arba atpažinti iš
   *  nuotraukos), sniegas, ženklinimas, išvada. gsd – m/px šio vaizdo; lat, lon – nuotraukos centras (tik gatvės
   *  pavadinimui serveryje). */
  snow(blob, gsd, { lat, lon, zones = null, align = true, signal } = {}) {
    const fd = new FormData();
    fd.append('image', blob, 'photo.jpg');
    fd.append('gsd', String(gsd));
    // Teritorijos žemėlapio ruožai šios nuotraukos pikseliais – tada sniegas vertinamas tik juose
    if (zones) {
      fd.append('zones', JSON.stringify(zones));
      fd.append('align', align ? 'true' : 'false');
    }
    if (Number.isFinite(lat) && Number.isFinite(lon)) {
      fd.append('lat', String(lat));
      fd.append('lon', String(lon));
    }
    return this._req('snow', { method: 'POST', body: fd, signal });
  }

  /** Ar paruoštas kelių atpažinimo modelis; pirmą kartą serveris jį atsisiunčia. → {ready, status, message} */
  snowStatus() {
    return this._req('snow/status');
  }

  /** Teritorijos juodraštis iš ortofoto / palydovinės nuotraukos (šiaurė viršuje, gsd m/px): darbas serveryje fone.
   *  zones – jau nubraižyti ruožai šio vaizdo pikseliais. → {id, total} */
  snowDraft(blob, gsd, { zones = null, learned = true, signal } = {}) {
    const fd = new FormData();
    fd.append('image', blob, 'area.jpg');
    fd.append('gsd', String(gsd));
    if (zones?.length) fd.append('zones', JSON.stringify(zones));
    fd.append('learned', String(learned));
    return this._req('snow/draft', { method: 'POST', body: fd, signal });
  }

  /** → {status: running|done|error|cancelled, done, total, result?: {features:[{cls, pts}]}, error?} */
  snowDraftGet(id, signal) {
    return this._req(`snow/draft/${encodeURIComponent(id)}`, { signal });
  }

  snowDraftCancel(id) {
    return this._req(`snow/draft/${encodeURIComponent(id)}`, { method: 'DELETE' });
  }

  /** Administratoriaus pažymėjimas (PNG: 0 – nepažymėta, 1 – kelias, 2 – šaligatvis, 3 – kita) tai pačiai nuotraukai,
   *  kuri siųsta į snow(); serveris išsaugo ir perapmoko atpažinimą. → {sha, cells, learned} */
  snowLabels(blob, png, name = '') {
    const fd = new FormData();
    fd.append('image', blob, 'photo.jpg');
    fd.append('labels', png, 'labels.png');
    fd.append('name', name);
    return this._req('snow/labels', { method: 'POST', body: fd });
  }

  /** Anksčiau išsaugoti nuotraukos štrichai (PNG Blob) arba null. sha – nuotraukos baitų SHA-256 (hex). */
  async snowLabelsGet(sha) {
    try {
      const res = await fetch(this.url(`snow/labels/${sha}`));
      return res.ok ? await res.blob() : null;
    } catch {
      return null;
    }
  }

  /** Pamiršti visus pažymėjimus (vėl tik bendras modelis). */
  snowLabelsReset() {
    return this._req('snow/labels', { method: 'DELETE' });
  }

  /** Gatvių pavadinimai taškams [[lat, lon], …] (serverio OSM duomenys). */
  streets(points) {
    return this._req('streets', { method: 'POST', body: JSON.stringify({ points }), headers: { 'Content-Type': 'application/json' } });
  }

  // ---------------------------------------------------------------- savi modeliai
  models() {
    return this._req('models');
  }

  setActiveModel(id) {
    const fd = new FormData();
    fd.append('id', id || '');
    return this._req('models/active', { method: 'POST', body: fd });
  }

  deleteModel(id) {
    const fd = new FormData();
    fd.append('id', id);
    return this._req('models/delete', { method: 'POST', body: fd });
  }

  /** Mokymo pradžia: YOLO rinkinys (ZIP) → savas modelis. */
  train(file, { name, size, epochs }) {
    const fd = new FormData();
    fd.append('dataset', file, file.name || 'rinkinys.zip');
    fd.append('name', name);
    fd.append('size', size);
    fd.append('epochs', String(epochs));
    return this._req('train', { method: 'POST', body: fd });
  }

  trainStatus() {
    return this._req('train/status');
  }

  trainCancel() {
    return this._req('train/cancel', { method: 'POST' });
  }

  /** @returns {Promise<{polygon:number[][], touches_border:boolean, score:number, area_px:number}>} */
  segment(blob, x, y, { signal } = {}) {
    const fd = new FormData();
    fd.append('image', blob, 'ortho.jpg');
    fd.append('x', String(x));
    fd.append('y', String(y));
    return this._req('segment', { method: 'POST', body: fd, signal });
  }
}
