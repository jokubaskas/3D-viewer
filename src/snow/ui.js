// „Kelių valymo patikra“: drono nuotraukos (statmenai žemyn) → AI nustato, ar kelias ir šaligatviai nuvalyti,
// ar matomas ženklinimas. Nuotraukos rodomos žaliai / oranžiškai / raudonai sąraše ir žemėlapyje su koordinatėmis
// ir gatvės pavadinimu (iš serverio OSM duomenų – koordinatės niekur nesiunčiamos). Administratorius analizuoja
// ir įkelia patikrą klientui (portalo įrašas „inspection“); klientas ją tik peržiūri.
import { icon } from '../icons.js';
import { t, locale } from '../i18n.js';
import { PlanMap } from '../plan/map.js';
import { LKS94 } from '../geo/tm.js';
import { readAllMeta } from '../odm/exif.js';
import { fileUrl } from '../portal/api.js';
import { openOrtho } from '../ortho/raster.js';
import { photoProblem, gsdOf, headingOf, yawRelative, pixelToLatLon, footprint, VERDICT, TILE_COLOR, toCsv, toGeoJson } from './geo.js';
import { CLASSES, STATE_COLOR, normalizeTerritory, zonesForPhoto, aggregate, drawTerritory, hitTest, featureSize, territoryCsv, territoryGeoJson } from './territory.js';
import { runDraft } from './draft.js';
import { createTerritoryEditor } from './territory-ui.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const nf = (v, d = 0) => new Intl.NumberFormat(locale(), { minimumFractionDigits: d, maximumFractionDigits: d }).format(v);
const MAX_SIDE = 2048; // AI analizei ir portalui pakanka (≈ 2–4 cm/px iš 40–60 m)
const FILTERS = [
  { id: 'all', label: 'Visos' },
  { id: 'bad', label: 'Nenuvalyta' },
  { id: 'partial', label: 'Iš dalies' },
  { id: 'ok', label: 'Nuvalyta' },
];
// Pažymėjimo įrankiai (reikšmės – kaip serveryje: 1 kelias, 2 šaligatvis, 3 kita, 0 – trintukas)
const PAINT = [
  { v: 1, label: 'Kelias', color: '#22c55e' },
  { v: 2, label: 'Šaligatvis', color: '#d946ef' },
  { v: 3, label: 'Ne kelias', color: '#f97316' },
  { v: 0, label: 'Trintukas', color: '' },
];
const hexRgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const verdictOf = (p) => (p.error ? 'error' : p.result?.summary?.verdict || 'wait');
const colorOf = (p) => VERDICT[verdictOf(p)]?.color || '#8a9399';
const coordText = (p) => {
  if (p.lat == null) return '—';
  const [E, N] = LKS94.forward(p.lon, p.lat);
  return `${p.lat.toFixed(6)}, ${p.lon.toFixed(6)} · LKS-94 X ${nf(N, 1)} Y ${nf(E, 1)}`;
};

/** Mažesnė JPEG kopija (≤ MAX_SIDE). */
async function shrink(file) {
  const bmp = await createImageBitmap(file);
  const s = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height));
  const W = Math.round(bmp.width * s), H = Math.round(bmp.height * s);
  const cv = document.createElement('canvas');
  cv.width = W;
  cv.height = H;
  cv.getContext('2d').drawImage(bmp, 0, 0, W, H);
  bmp.close?.();
  const blob = await new Promise((r) => cv.toBlob(r, 'image/jpeg', 0.86));
  return { blob, W, H };
}

/** Juoda-balta kaukė (PNG base64) → permatomas spalvotas sluoksnis. */
function tintMask(b64, rgb) {
  return new Promise((resolve) => {
    if (!b64) return resolve(null);
    const img = new Image();
    img.onload = () => {
      const cv = document.createElement('canvas');
      cv.width = img.width;
      cv.height = img.height;
      const g = cv.getContext('2d');
      g.drawImage(img, 0, 0);
      const d = g.getImageData(0, 0, cv.width, cv.height);
      for (let i = 0; i < d.data.length; i += 4) {
        const on = d.data[i] > 127;
        d.data[i] = rgb[0];
        d.data[i + 1] = rgb[1];
        d.data[i + 2] = rgb[2];
        d.data[i + 3] = on ? 255 : 0;
      }
      g.putImageData(d, 0, 0);
      resolve(cv);
    };
    img.onerror = () => resolve(null);
    img.src = `data:image/png;base64,${b64}`;
  });
}

/**
 * @param {{toast:Function, loading:(on:boolean,text?:string,p?:number|null)=>void, ai:()=>Promise<import('../ai/client.js').AiClient>,
 *   publish?:(o:{title:string, files:{blob:Blob,name:string}[]})=>Promise<void>}} app
 */
export function createSnowUI(app) {
  let photos = []; // {id, name, file?, blob?, url, W, H, lat, lon, heading, gsd, foot, result, street, error}
  let filter = 'all';
  let selected = null;
  let viewer = false; // klientas / atidaryta iš portalo – tik peržiūra
  let title = '';
  let run = null; // {total, done, stop}
  let streetMsg = '';
  let streetTimer = 0;
  // Teritorijos žemėlapis: kur gatvės ir šaligatviai (nubraižyta vieną kartą) – tada sniegas vertinamas tik juose
  let terr = null; // aktyvi teritorija (GeoJSON, territory.js)
  let terrItem = null; // jos portalo įrašas
  let terrList = null; // portalo teritorijos (administratoriui)
  let zoneStates = null; // aggregate() – ruožų rezultatai
  let listMode = 'photos'; // 'photos' | 'zones'
  let selZone = null;
  let ortho = null; // fono ortofoto (OrthoRaster)
  let showImgs = false; // drono nuotraukos žemėlapyje

  const page = document.createElement('section');
  page.className = 'odm-page snow-page';
  page.hidden = true;
  page.innerHTML = `
    <header class="odm-head">
      <div><h2 id="sn-title">Kelių valymo patikra</h2><p class="muted small" id="sn-sub">Drono nuotraukos statmenai žemyn: AI nustato, ar kelias ir šaligatviai nuvalyti, ir ar matomas ženklinimas.</p></div>
      <button class="btn btn-ghost icon-only" data-act="close" title="Uždaryti">${icon('close')}</button>
    </header>
    <div class="or-body">
      <aside class="or-side" id="sn-side"></aside>
      <div class="or-map-wrap">
        <canvas id="sn-map"></canvas>
        <div class="or-map-btns">
          <button class="btn btn-sm icon-only" type="button" data-sm="fit" title="Rodyti visas nuotraukas">${icon('fit')}</button>
          <button class="btn btn-sm icon-only" type="button" data-sm="basemap" title="Palydovinė / žemėlapis">${icon('map')}</button>
        </div>
        <div class="sn-legend small">${['ok', 'partial', 'bad'].map((k) => `<span><i style="background:${VERDICT[k].color}"></i>${esc(VERDICT[k].label)}</span>`).join('')}</div>
      </div>
    </div>
    <input type="file" id="sn-file" accept="image/jpeg,.jpg,.jpeg" multiple hidden />`;
  document.getElementById('app').append(page);
  const $ = (s) => page.querySelector(s);
  const side = $('#sn-side');

  // ---------------------------------------------------------------- žemėlapis
  const visible = () => photos.filter((p) => filter === 'all' || verdictOf(p) === filter);
  const map = new PlanMap($('#sn-map'), {
    onChange: () => editor?.onMapChange(),
    onClick: (ll, [x, y]) => {
      if (editor?.active) return editor.onMapClick(ll, [x, y]);
      let best = null, bd = 16 * 16;
      for (const p of visible()) {
        if (p.lat == null) continue;
        const [sx, sy] = map.toScreen([p.lon, p.lat]);
        const d = (sx - x) ** 2 + (sy - y) ** 2;
        if (d < bd) (bd = d), (best = p);
      }
      const z = !best && zoneStates && hitTest(terr, map, x, y);
      if (z) {
        listMode = 'zones';
        selZone = z.id;
        render();
        side.querySelector(`[data-zone="${z.id}"]`)?.scrollIntoView({ block: 'nearest' });
        return;
      }
      if (!best) best = visible().find((p) => p.foot && inside(p.foot.map((q) => map.toScreen(q)), x, y));
      if (best) showDetail(best);
    },
    overlay: (g) => {
      if (ortho) ortho.draw(g, map, 1);
      if (showImgs && map.zoom >= 15) drawPhotos(g);
      if (editor?.active) drawTerritory(g, map, editor.terr, { selected: editor.selected });
      else if (terr) drawTerritory(g, map, terr, { states: zoneStates, selected: selZone });
      if (editor?.active) return;
      const zoomed = map.zoom >= 16;
      for (const p of visible()) {
        if (p.lat == null) continue;
        const c = colorOf(p);
        if (zoomed && p.foot) {
          const P = p.foot.map((q) => map.toScreen(q));
          g.beginPath();
          P.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
          g.closePath();
          g.fillStyle = c + '33';
          g.fill();
          g.lineWidth = p === selected ? 3 : 1.5;
          g.strokeStyle = c;
          g.stroke();
        }
        const [x, y] = map.toScreen([p.lon, p.lat]);
        g.beginPath();
        g.arc(x, y, p === selected ? 9 : 7, 0, Math.PI * 2);
        g.fillStyle = c;
        g.fill();
        g.lineWidth = 2;
        g.strokeStyle = '#fff';
        g.stroke();
      }
    },
  });
  map.editable = false;

  /** Drono nuotraukos žemėlapyje (pagal GPS, aukštį ir kryptį) – teritorijai brėžti ir padėčiai patikrinti. */
  function drawPhotos(g) {
    for (const p of photos) {
      if (!p.foot || !p.url) continue;
      if (!p._img) {
        p._img = new Image();
        p._img.crossOrigin = 'use-credentials';
        p._img.onload = () => map.redraw();
        p._img.src = p.url;
      }
      const im = p._img;
      if (!im.complete || !im.naturalWidth) continue;
      const [P0, P1, , P3] = p.foot.map((q) => map.toScreen(q));
      if (Math.max(P0[0], P1[0], P3[0]) < -2000 || Math.min(P0[0], P1[0], P3[0]) > map.W + 2000) continue;
      const W = im.naturalWidth, H = im.naturalHeight;
      g.save();
      g.globalAlpha = 0.85;
      g.transform((P1[0] - P0[0]) / W, (P1[1] - P0[1]) / W, (P3[0] - P0[0]) / H, (P3[1] - P0[1]) / H, P0[0], P0[1]);
      g.drawImage(im, 0, 0);
      g.restore();
    }
  }

  // ---------------------------------------------------------------- teritorija
  const editor = createTerritoryEditor({
    map,
    side,
    app,
    redraw: () => map.redraw(),
    photosOnMap: () => showImgs,
    setPhotosOnMap: (on) => ((showImgs = on), map.redraw()),
    listOrthos: () => (app.orthos ? app.orthos.list() : Promise.resolve([])),
    openOrthoFile: (f) => setOrtho(f, f.name),
    openOrthoItem: (it) => app.orthos.open(it).then((src) => setOrtho(src, it.title)),
    draft: async ({ terr: tt, signal, onStage }) => runDraft({ ai: await app.ai(), map, ortho, terr: tt, signal, onStage }),
    onExit: (r) => {
      if (r?.deleted && terrItem?.id === r.deleted) setTerritory(null, null);
      else if (r?.terr) setTerritory(r.terr, r.item);
      terrList = null;
      render();
      loadTerritories();
    },
  });
  async function setOrtho(src, name) {
    app.loading(true, t('Skaitomas ortofoto…'), null);
    try {
      ortho?.dispose?.();
      ortho = await openOrtho(src, name);
      ortho.onTile = () => map.redraw();
      map.fit(ortho.outline);
    } catch (e) {
      app.toast(t('Nepavyko atidaryti ortofoto: {e}', { e: e.message }), 'error', 9000);
    } finally {
      app.loading(false);
    }
  }
  function setTerritory(tr, item) {
    terr = tr;
    terrItem = item;
    selZone = null;
    updateZones();
  }
  function updateZones() {
    zoneStates = terr && photos.some((p) => p.result?.zones) ? aggregate(terr, photos) : null;
    if (!zoneStates) listMode = 'photos';
  }
  async function loadTerritories() {
    if (!app.territories || viewer) return;
    try {
      terrList = await app.territories.list();
    } catch {
      terrList = [];
    }
    if (!page.hidden && !editor.active) render();
  }
  async function chooseTerritory(id) {
    if (!id) {
      setTerritory(null, null);
      return render();
    }
    const it = terrList?.find((x) => x.id === +id);
    if (!it) return;
    app.loading(true, t('Įkeliama teritorija…'), null);
    try {
      setTerritory(normalizeTerritory(await app.territories.load(it), it.title), it);
      const pts = terr.features.flatMap((f) => (f.geometry.type === 'Polygon' ? f.geometry.coordinates[0] : f.geometry.coordinates));
      if (pts.length && !photos.length) map.fit(pts);
    } catch (e) {
      app.toast(t('Teritorijos įkelti nepavyko: {e}', { e: e.message }), 'error', 9000);
    } finally {
      app.loading(false);
    }
    render();
    if (photos.some((p) => p.result) && !run) app.toast(t('Teritorija pasirinkta. Pritaikykite nuotraukoms mygtuku „Perskaičiuoti visas“.'), 'info', 7000);
  }
  function inside(P, x, y) {
    let r = false;
    for (let i = 0, j = P.length - 1; i < P.length; j = i++) {
      const [xi, yi] = P[i], [xj, yj] = P[j];
      if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) r = !r;
    }
    return r;
  }
  const fitAll = () => {
    const pts = photos.filter((p) => p.lat != null).flatMap((p) => p.foot || [[p.lon, p.lat]]);
    if (pts.length) map.fit(pts);
  };

  // ---------------------------------------------------------------- šoninis skydelis
  function counts() {
    const c = { all: photos.length, ok: 0, partial: 0, bad: 0, none: 0, error: 0, wait: 0 };
    for (const p of photos) c[verdictOf(p)]++;
    return c;
  }
  function terrHtml() {
    if (viewer) return terr ? `<p class="small muted">${esc(t('Teritorija: {n}', { n: terr.name || '—' }))}</p>` : '';
    const opts = (terrList || []).map((x) => `<option value="${x.id}" ${terrItem?.id === x.id ? 'selected' : ''}>${esc(x.title)}</option>`).join('');
    const local = terr && !terrItem ? `<option value="local" selected>${esc(terr.name || t('Ši teritorija'))}</option>` : '';
    return `<div class="sn-terr">
        <label class="small">${esc(t('Teritorijos žemėlapis'))}
          <select data-terr ${run ? 'disabled' : ''}><option value="">${esc(t('— nėra: AI atpažįsta iš nuotraukos —'))}</option>${local}${opts}</select></label>
        <div class="pane-actions">
          <button class="btn btn-outline btn-sm" data-sa="terr-edit" ${run ? 'disabled' : ''}>${icon('edit')}${esc(t(terr ? 'Redaguoti' : 'Nubraižyti naują'))}</button>
          ${terr ? `<button class="btn btn-ghost btn-sm" data-sa="terr-new" ${run ? 'disabled' : ''}>${esc(t('Nauja'))}</button>` : ''}
        </div>
      </div>`;
  }
  function zonesHtml() {
    const rank = { bad: 0, partial: 1, ok: 2 };
    const list = terr.features
      .filter((f) => zoneStates.has(f.id))
      .sort((a, b) => rank[zoneStates.get(a.id).state] - rank[zoneStates.get(b.id).state] || a.id - b.id);
    const missing = terr.features.length - list.length;
    return `${list
      .map((f) => {
        const st = zoneStates.get(f.id);
        const size = featureSize(f);
        const name = f.properties.name || `${t(CLASSES[f.properties.cls].label)} #${f.id}`;
        return `<button class="or-card sn-card sn-zone${f.id === selZone ? ' sel' : ''}" data-zone="${f.id}" style="--c:${STATE_COLOR[st.state]}">
          <span class="sn-card-body">
            <span class="or-card-top"><b class="sn-badge">${esc(t(VERDICT[st.state]?.label || 'Per mažai matyta'))}</b><span class="muted small">${esc(t(CLASSES[f.properties.cls].label))}</span></span>
            <span class="or-card-title">${esc(name)}</span>
            <span class="small">${esc(t('Nuvalyta'))}: <b>${st.state === 'none' ? '—' : `${nf(st.cleared, 1)} %`}</b> · ${esc(f.geometry.type === 'LineString' ? `${nf(size)} m` : `${nf(size)} m²`)} · ${esc(t('nuotraukų: {n}', { n: st.photos }))}</span>
          </span></button>`;
      })
      .join('')}${missing ? `<p class="small muted">${esc(t('Nenufotografuota ruožų: {n} (pilki žemėlapyje).', { n: missing }))}</p>` : ''}`;
  }
  function render() {
    if (editor.active) return map.redraw();
    const c = counts();
    const done = photos.length && !run;
    const list = visible();
    $('#sn-title').textContent = viewer ? title || t('Kelių valymo patikra') : t('Kelių valymo patikra');
    side.innerHTML = `
      <div class="or-side-head">
        ${viewer ? '' : `<button class="btn btn-primary or-new" data-sa="pick" ${run ? 'disabled' : ''}>${icon('upload')}${esc(t(photos.length ? 'Pasirinkti kitas nuotraukas' : 'Pasirinkti nuotraukas'))}</button>`}
        ${run ? `<div class="sn-run"><div class="small">${esc(t('Analizuojama {d} / {n}…', { d: run.done, n: run.total }))}</div><progress max="${run.total}" value="${run.done}"></progress><button class="btn btn-outline btn-sm" data-sa="stop">${icon('stop')}${esc(t('Stabdyti'))}</button></div>` : ''}
        ${photos.length ? `<div class="sn-sum">${['bad', 'partial', 'ok', 'none'].map((k) => `<span style="--c:${VERDICT[k].color}"><b>${c[k]}</b>${esc(t(VERDICT[k].label))}</span>`).join('')}${c.error ? `<span style="--c:#8a9399"><b>${c.error}</b>${esc(t('Netinka'))}</span>` : ''}</div>` : ''}
        ${streetMsg ? `<p class="small muted">${esc(streetMsg)}</p>` : ''}
        ${app.territories || terr ? terrHtml() : ''}
        ${zoneStates ? `<div class="seg sn-mode">${['photos', 'zones'].map((m) => `<button data-mode="${m}" class="${listMode === m ? 'active' : ''}">${esc(t(m === 'photos' ? 'Nuotraukos' : 'Ruožai'))}</button>`).join('')}</div>` : ''}
        ${photos.length && listMode === 'photos' ? `<div class="or-filter seg">${FILTERS.map((f) => `<button data-filter="${f.id}" class="${f.id === filter ? 'active' : ''}">${esc(t(f.label))}<span class="or-n">${c[f.id]}</span></button>`).join('')}</div>` : ''}
        ${done ? `<div class="pane-actions">
            <button class="btn btn-outline btn-sm" data-sa="csv">${icon('table')}CSV</button>
            <button class="btn btn-outline btn-sm" data-sa="geojson">${icon('map')}GeoJSON</button>
            ${zoneStates ? `<button class="btn btn-outline btn-sm" data-sa="zcsv">${icon('table')}${esc(t('Ruožai CSV'))}</button><button class="btn btn-outline btn-sm" data-sa="zgeojson">${icon('map')}${esc(t('Ruožai GeoJSON'))}</button>` : ''}
            ${!viewer && app.publish ? `<button class="btn btn-outline btn-sm" data-sa="publish">${icon('send')}${esc(t('Įkelti klientui'))}</button>` : ''}
            ${!viewer ? `<button class="btn btn-outline btn-sm" data-sa="reanalyze">${icon('refresh')}${esc(t('Perskaičiuoti visas'))}</button>` : ''}
            ${!viewer && photos.some((p) => p.retry) ? `<button class="btn btn-outline btn-sm" data-sa="retry">${icon('refresh')}${esc(t('Pakartoti nepavykusias'))}</button>` : ''}
          </div>` : ''}
      </div>
      ${photos.length ? '' : `<div class="sn-help small muted">
          <p>${esc(t('Kaip fotografuoti: kamera statmenai žemyn (−90°), 30–60 m aukštis, nuotraukos su GPS (DJI JPG). Kiekviena nuotrauka vertinama atskirai.'))}</p>
          <p>${esc(t('Kelias ir šaligatviai atpažįstami pačioje nuotraukoje (AI modelis SAM 3 – nereikia, kad jie būtų žemėlapiuose). Juose skaičiuojamas sniego plotas (automobiliai neįskaičiuojami) ir tikrinama, ar matomas ženklinimas.'))}</p>
          <p>${esc(t('Spalvos: žalia – nuvalyta, oranžinė – iš dalies, raudona – nenuvalyta.'))}</p></div>`}
      <div class="or-list">${listMode === 'zones' && zoneStates ? zonesHtml() : list.map(card).join('')}</div>`;
    map.redraw();
  }
  function card(p) {
    const v = verdictOf(p);
    const s = p.result?.summary;
    const lab = v === 'error' ? t('Netinka') : v === 'wait' ? t('Laukia analizės') : t(VERDICT[v].label);
    const pct = (g) => (s?.[g]?.cleared_pct != null ? `${nf(s[g].cleared_pct)} %` : '—');
    const mk = s?.markings?.road_clear_tiles ? t('{a} iš {b} nuvalytų kelio langelių', { a: s.markings.with_markings, b: s.markings.road_clear_tiles }) : '—';
    return `<button class="or-card sn-card${p === selected ? ' sel' : ''}" data-photo="${p.id}" style="--c:${colorOf(p)}">
      ${p.url ? `<img src="${esc(p.url)}" alt="" loading="lazy" />` : '<span class="sn-noimg"></span>'}
      <span class="sn-card-body">
        <span class="or-card-top"><b class="sn-badge">${esc(lab)}</b><span class="muted small">${esc(p.name)}</span></span>
        <span class="or-card-title">${esc(p.street || (p.lat != null ? t('Gatvė nenustatyta') : ''))}</span>
        <span class="small muted">${esc(coordText(p))}</span>
        ${p.error ? `<span class="small sn-err">${esc(t(p.error))}</span>` : s ? `<span class="small">${esc(t('Kelias'))}: <b>${pct('road')}</b> · ${esc(t('Šaligatvis'))}: <b>${pct('sidewalk')}</b> ${esc(t('nuvalyta'))}<br>${esc(t('Ženklinimas matomas'))}: ${esc(mk)}</span>` : ''}
      </span></button>`;
  }

  side.addEventListener('click', async (e) => {
    const f = e.target.closest('[data-filter]');
    if (f) return (filter = f.dataset.filter), render();
    const md = e.target.closest('[data-mode]');
    if (md) return (listMode = md.dataset.mode), render();
    const zb = e.target.closest('[data-zone]');
    if (zb) {
      selZone = +zb.dataset.zone;
      const zf = terr.features.find((x) => x.id === selZone);
      if (zf) map.fit(zf.geometry.type === 'Polygon' ? zf.geometry.coordinates[0] : zf.geometry.coordinates);
      return render();
    }
    const c = e.target.closest('[data-photo]');
    if (c) {
      const p = photos.find((x) => x.id === +c.dataset.photo);
      if (!p) return;
      selected = p;
      if (p.lat != null) map.setView(p.lon, p.lat, Math.max(map.zoom, 18));
      render();
      return showDetail(p);
    }
    const a = e.target.closest('[data-sa]')?.dataset.sa;
    if (a === 'pick') $('#sn-file').click();
    else if (a === 'stop' && run) run.stop = true;
    else if (a === 'csv') download(new Blob(['﻿' + toCsv(photos)], { type: 'text/csv' }), `${fname()}.csv`);
    else if (a === 'geojson') download(new Blob([JSON.stringify(toGeoJson(photos), null, 1)], { type: 'application/geo+json' }), `${fname()}.geojson`);
    else if (a === 'publish') publish();
    else if (a === 'retry') analyzeAll(photos.filter((p) => p.retry));
    else if (a === 'reanalyze') analyzeAll(photos.filter((p) => (p.blob || p.file) && !photoProblem(p.meta)));
    else if (a === 'zcsv') download(new Blob(['\ufeff' + territoryCsv(terr, zoneStates)], { type: 'text/csv' }), `${fname()}_ruozai.csv`);
    else if (a === 'zgeojson') download(new Blob([JSON.stringify(territoryGeoJson(terr, zoneStates), null, 1)], { type: 'application/geo+json' }), `${fname()}_ruozai.geojson`);
    else if (a === 'terr-edit') editor.start(terr, terrItem);
    else if (a === 'terr-new') editor.start(null, null);
  });
  side.addEventListener('change', (e) => {
    if (e.target.matches('[data-terr]') && e.target.value !== 'local') chooseTerritory(e.target.value);
  });
  $('#sn-file').addEventListener('change', (e) => {
    const files = [...e.target.files].filter((f) => /\.jpe?g$/i.test(f.name) || f.type === 'image/jpeg');
    e.target.value = '';
    if (files.length) start(files);
    else app.toast(t('Pasirinkite JPG nuotraukas iš drono.'), 'error');
  });
  page.addEventListener('click', (e) => {
    const a = e.target.closest('[data-act], [data-sm]');
    if (!a) return;
    if (a.dataset.act === 'close') close();
    else if (a.dataset.sm === 'fit') fitAll();
    else if (a.dataset.sm === 'basemap') {
      map.basemap = map.basemap === 'satellite' ? 'osm' : 'satellite';
      map.redraw();
    }
  });
  const fname = () => (title || `kelių_patikra_${new Date().toISOString().slice(0, 10)}`).replace(/[^\p{L}\p{N}_-]+/gu, '_');
  function download(blob, name) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }

  // ---------------------------------------------------------------- analizė
  function reset() {
    if (run) run.stop = true;
    run = null;
    clearTimeout(streetTimer);
    for (const p of photos) if (p.url?.startsWith('blob:')) URL.revokeObjectURL(p.url);
    photos = [];
    selected = null;
    filter = 'all';
    streetMsg = '';
  }
  async function start(files) {
    reset();
    viewer = false;
    title = '';
    app.loading(true, t('Skaitomi nuotraukų duomenys…'), 0);
    let metas;
    try {
      metas = await readAllMeta(files, (p) => app.loading(true, t('Skaitomi nuotraukų duomenys…'), p));
    } finally {
      app.loading(false);
    }
    const rel = yawRelative(metas);
    for (const m of metas) if (m) m.yawRel = rel;
    photos = files
      .map((file, i) => {
        const m = metas[i] || {};
        return { id: i + 1, name: file.name, file, meta: m, lat: m.lat ?? null, lon: m.lon ?? null, error: photoProblem(m) };
      })
      .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
    if (photos.every((p) => p.error)) app.toast(t('Nė viena nuotrauka netinka: {e}', { e: photos[0]?.error }), 'error', 9000);
    render();
    fitAll();
    await analyzeAll(photos.filter((p) => !p.error));
  }
  /** Nuotraukos padėtis žemėlapyje pagal kryptį (ir rankinį pasukimą). */
  function placePhoto(p) {
    p.heading = headingOf(p.meta);
    p.foot = footprint(p.meta, p.W, p.H);
    [p.lat, p.lon] = pixelToLatLon(p.meta, p.W, p.H, p.W / 2, p.H / 2);
  }
  /** Rankinis pasukimas (jei nuotrauka padėta ne ta kryptimi); su teritorija – perskaičiuojama. */
  function rotatePhoto(p, deg) {
    p.meta.rotFix = (((p.meta.rotFix || 0) + deg) % 360 + 360) % 360;
    placePhoto(p);
    map.redraw();
    render();
    if (terr && p.result) analyzeAll([p]);
  }
  async function analyzeAll(list) {
    if (!list.length) return;
    clearTimeout(streetTimer);
    let ai;
    try {
      ai = await app.ai();
      // Kelias ir šaligatviai atpažįstami iš nuotraukos (SAM 3) – pirmą kartą serveris atsisiunčia modelį
      // (su teritorijos žemėlapiu modelis nebūtinas – tik padėties patikslinimui)
      const st = terr ? { ready: true } : await ai.snowStatus();
      if (!st.ready) {
        streetMsg = st.status === 'error' ? t('Kelių atpažinimo modelio paruošti nepavyko: {e}', { e: st.message || '' }) : t('Serveris ruošia kelių atpažinimo AI modelį (pirmą kartą atsisiunčiama ~3,4 GB): {m}. Analizė prasidės automatiškai.', { m: st.message || '' });
        render();
        if (st.status !== 'error') streetTimer = setTimeout(() => !page.hidden && !run && analyzeAll(list), 20000);
        return;
      }
      streetMsg = '';
    } catch (e) {
      return app.toast(e.message, 'error', 9000);
    }
    run = { total: list.length, done: 0, stop: false };
    const me = run;
    render();
    let i = 0;
    let lastRender = 0;
    const worker = async () => {
      while (i < list.length && !me.stop) {
        const p = list[i++];
        p.retry = false;
        try {
          if (!p.blob) {
            const s = await shrink(p.file);
            Object.assign(p, s, { url: URL.createObjectURL(s.blob) });
            p.gsd = gsdOf(p.meta, p.W, p.H);
            placePhoto(p);
          }
          p.result = await ai.snow(p.blob, p.gsd, { lat: p.lat, lon: p.lon, zones: terr ? zonesForPhoto(terr, p.meta, p.W, p.H) : null });
          p.street = p.result.street || '';
          p.error = null;
        } catch (e) {
          p.error = t('Analizė nepavyko: {e}', { e: e.message });
          p.retry = true;
        }
        me.done++;
        if (performance.now() - lastRender > 400) (lastRender = performance.now()), updateZones(), render();
      }
    };
    await Promise.all([worker(), worker()]); // 2 lygiagrečiai: kol viena analizuojama, kita mažinama / siunčiama
    if (run === me) run = null;
    updateZones();
    if (terr && zoneStates) listMode = 'zones'; // su teritorija rezultatas – ruožų sąrašas
    render();
    const failed = list.filter((p) => p.retry).length;
    if (failed) app.toast(t('Nepavyko išanalizuoti {n} nuotraukų – galite pakartoti.', { n: failed }), 'error', 9000);
  }

  function alignText(r) {
    const a = r.align || {};
    const base = t('Gatvės ir šaligatviai – iš teritorijos žemėlapio. Automobilių neįskaičiuota: {v}.', { v: r.vehicles ?? 0 });
    if (a.status === 'aligned') return `${base} ${t('Padėtis patikslinta pagal kelią nuotraukoje: {m} m, {r}° (sutapimas {a} → {b} %).', { m: nf(Math.hypot(a.dx_m, a.dy_m), 1), r: a.rot_deg, a: Math.round(a.iou_gps * 100), b: Math.round(a.iou * 100) })}`;
    if (a.status === 'gps') return `${base} ${t('Padėtis – pagal GPS (patikslinti nereikėjo arba kelias nuotraukoje nepakankamai matomas).')}`;
    if (a.status === 'no_model') return `${base} ${t('Padėtis – pagal GPS (AI modelis dar ruošiamas).')}`;
    return `${base} ${t('Padėtis – pagal GPS.')}`;
  }

  // ---------------------------------------------------------------- detalus vaizdas
  async function showDetail(p) {
    selected = p;
    map.redraw();
    const s = p.result?.summary;
    const teach = !viewer && !!p.blob && !!p.result && !run && p.result.source !== 'territory';
    const d = document.createElement('dialog');
    d.className = 'dialog sn-dialog';
    const v = verdictOf(p);
    d.innerHTML = `
      <div class="sn-dlg-head" style="--c:${colorOf(p)}">
        <div><h2>${esc(p.street || p.name)}</h2><p class="small muted">${esc(p.name)} · ${esc(coordText(p))}</p></div>
        <b class="sn-badge">${esc(v === 'error' ? t('Netinka') : v === 'wait' ? t('Laukia analizės') : t(VERDICT[v].label))}</b>
        ${!viewer && p.meta && p.foot && !run ? `<button class="btn btn-ghost btn-sm" data-d="rot" title="${esc(t('Jei nuotrauka žemėlapyje padėta ne ta kryptimi'))}">${icon('refresh')}${esc(t('Pasukti 180°'))}</button>` : ''}
        <button class="btn btn-ghost icon-only" data-d="close" title="${esc(t('Uždaryti'))}">${icon('close')}</button>
      </div>
      <div class="sn-dlg-body">
        <div class="sn-canvas-wrap">${p.url ? '<canvas></canvas>' : `<p class="muted">${esc(t('Nuotraukos nėra'))}</p>`}</div>
        <div class="sn-dlg-side small">
          ${p.error ? `<p class="sn-err">${esc(t(p.error))}</p>` : ''}
          ${s ? `<table class="sn-table">
            <tr><th></th><th>${esc(t('Plotas'))}</th><th>${esc(t('Sniegas'))}</th><th>${esc(t('Nuvalyta'))}</th></tr>
            ${['road', 'sidewalk'].map((g) => `<tr><td>${esc(t(g === 'road' ? 'Kelias' : 'Šaligatvis'))}</td>${s[g]?.cleared_pct != null ? `<td>${s[g].area_m2 != null ? `${nf(s[g].area_m2)} m²` : '—'}</td><td>${s[g].snow_m2 != null ? `${nf(s[g].snow_m2)} m²` : '—'}</td><td><b>${nf(s[g].cleared_pct)} %</b></td>` : `<td colspan="3" class="muted">${esc(t('nerasta'))}</td>`}</tr>`).join('')}
          </table>
          <p>${esc(t('Ženklinimas matomas'))}: <b>${s.markings?.road_clear_tiles ? esc(t('{a} iš {b} nuvalytų kelio langelių', { a: s.markings.with_markings, b: s.markings.road_clear_tiles })) : '—'}</b></p>` : ''}
          ${p.result?.source === 'territory' ? `<p class="muted">${esc(alignText(p.result))}</p>` : p.result ? `<p class="muted">${esc(p.result.source === 'learned' ? t('Kelias ir šaligatviai atpažinti pagal jūsų pažymėjimus (išmokta iš {n} nuotraukų). Automobilių neįskaičiuota: {v}.', { n: p.result.learned_images ?? '?', v: p.result.vehicles ?? 0 }) : t('Kelias ir šaligatviai atpažinti iš nuotraukos (SAM 3). Automobilių neįskaičiuota: {v}.', { v: p.result.vehicles ?? 0 }))}</p>` : ''}
          <div class="sn-layers">
            ${p.result?.road_mask ? `<label class="check"><input type="checkbox" data-l="road" checked /> <i style="background:#ffc800"></i>${esc(t('Kelias'))}</label>
            <label class="check"><input type="checkbox" data-l="walk" checked /> <i style="background:#00c8ff"></i>${esc(t('Šaligatvis'))}</label>` : ''}
            <label class="check"><input type="checkbox" data-l="tiles" ${p.result?.road_mask ? '' : 'checked'} /> ${esc(t('Langeliai (~5 m)'))}</label>
            <label class="check"><input type="checkbox" data-l="snow" checked /> <i style="background:#ff2d55"></i>${esc(t('Sniegas'))}</label>
            <label class="check"><input type="checkbox" data-l="marks" checked /> <i style="background:#2f9bff"></i>${esc(t('Ženklinimas'))}</label>
          </div>
          <p class="muted">${esc(t('Langelio spalva: žalia – nuvalyta, oranžinė – iš dalies, raudona – sniegas.'))}</p>
          ${p.result?.gsd ? `<p class="muted">${esc(t('Raiška: {g} cm/px', { g: nf(p.result.gsd * 100, 1) }))}</p>` : ''}
          ${teach ? `<div class="sn-teach">
            <p><b>${esc(t('Taisyti atpažinimą'))}</b></p>
            <p class="muted">${esc(t('Teptuku pažymėkite kelią, šaligatvį ir tai, kas nėra nei kelias, nei šaligatvis (veja, pylimas, aikštelė). Užtenka kelių štrichų – AI išmoks ir pritaikys visai nuotraukai bei kitoms nuotraukoms.'))}</p>
            <div class="seg sn-tools">
              ${PAINT.map((x) => `<button type="button" data-tool="${x.v}">${x.color ? `<i style="background:${x.color}"></i>` : ''}${esc(t(x.label))}</button>`).join('')}
            </div>
            <label class="sn-brush">${esc(t('Teptukas'))} <input type="range" data-brush min="0.5" max="6" step="0.5" value="1.5" /> <span data-brush-v></span></label>
            <div class="pane-actions">
              <button class="btn btn-primary btn-sm" type="button" data-teach="save" disabled>${icon('check')}${esc(t('Išsaugoti ir perskaičiuoti'))}</button>
              <button class="btn btn-outline btn-sm" type="button" data-teach="clear">${esc(t('Išvalyti štrichus'))}</button>
            </div>
            <p class="muted" data-teach-msg></p>
            <button class="btn btn-ghost btn-sm" type="button" data-teach="reset">${esc(t('Pamiršti viską, kas išmokta'))}</button>
          </div>` : ''}
        </div>
      </div>`;
    document.body.append(d);
    d.addEventListener('close', () => d.remove());
    d.querySelector('[data-d=close]').addEventListener('click', () => d.close());
    d.querySelector('[data-d=rot]')?.addEventListener('click', () => {
      d.close();
      rotatePhoto(p, 180);
      app.toast(t('Nuotrauka pasukta 180°.'), 'success');
    });
    d.showModal();
    const cv = d.querySelector('canvas');
    if (!cv) return;
    const img = new Image();
    img.crossOrigin = 'use-credentials';
    img.src = p.url;
    try {
      await img.decode();
    } catch {
      return;
    }
    const [snowL, marksL, roadL, walkL] = await Promise.all([
      tintMask(p.result?.snow_mask, [255, 45, 85]),
      tintMask(p.result?.marks_mask, [47, 155, 255]),
      tintMask(p.result?.road_mask, [255, 200, 0]),
      tintMask(p.result?.walk_mask, [0, 200, 255]),
    ]);
    cv.width = img.naturalWidth;
    cv.height = img.naturalHeight;
    const g = cv.getContext('2d');
    const R = p.result;
    let overlayFn = null;
    const sx = R ? cv.width / R.width : 1, sy = R ? cv.height / R.height : 1;
    const draw = () => {
      const on = (k) => d.querySelector(`[data-l=${k}]`)?.checked;
      g.globalAlpha = 1;
      g.drawImage(img, 0, 0);
      g.globalAlpha = 0.28;
      if (roadL && on('road')) g.drawImage(roadL, 0, 0, cv.width, cv.height);
      if (walkL && on('walk')) g.drawImage(walkL, 0, 0, cv.width, cv.height);
      g.globalAlpha = 1;
      if (R && on('tiles'))
        for (const tl of R.tiles) {
          if (!tl.state) continue;
          g.fillStyle = `rgba(${TILE_COLOR[tl.state]},0.28)`;
          g.fillRect(tl.x * sx, tl.y * sy, tl.w * sx, tl.h * sy);
          g.strokeStyle = `rgba(${TILE_COLOR[tl.state]},0.9)`;
          g.lineWidth = Math.max(1, cv.width / 900);
          g.strokeRect(tl.x * sx + 1, tl.y * sy + 1, tl.w * sx - 2, tl.h * sy - 2);
          if (tl.surface === 'sidewalk') {
            // šaligatvis – brūkšniuotas kraštas (atskirti nuo kelio)
            g.setLineDash([6, 5]);
            g.strokeStyle = 'rgba(255,255,255,0.8)';
            g.strokeRect(tl.x * sx + 3, tl.y * sy + 3, tl.w * sx - 6, tl.h * sy - 6);
            g.setLineDash([]);
          }
        }
      g.globalAlpha = 0.55;
      if (snowL && on('snow')) g.drawImage(snowL, 0, 0, cv.width, cv.height);
      g.globalAlpha = 0.9;
      if (marksL && on('marks')) g.drawImage(marksL, 0, 0, cv.width, cv.height);
      g.globalAlpha = 1;
      overlayFn?.(g);
    };
    draw();
    d.querySelectorAll('[data-l]').forEach((x) => x.addEventListener('change', draw));
    if (teach) setupTeach(d, p, cv, draw, (fn) => (overlayFn = fn));
  }

  // ---------------------------------------------------------------- pažymėjimai (AI mokymas)
  /** Teptukas ant nuotraukos: klasės masyvas lab (0 – nepažymėta, 1 – kelias, 2 – šaligatvis, 3 – kita) ir jo vaizdas. */
  async function setupTeach(d, p, cv, redraw, setOverlay) {
    const W = cv.width, H = cv.height;
    const lab = new Uint8Array(W * H);
    const sc = document.createElement('canvas');
    sc.width = W;
    sc.height = H;
    const sg = sc.getContext('2d');
    let tool = null;
    let dirty = false;
    let brushM = 1.5;
    const gsd = p.result?.gsd ? (p.result.gsd * p.result.width) / W : p.gsd || 0.05;
    const msg = d.querySelector('[data-teach-msg]');
    const saveBtn = d.querySelector('[data-teach=save]');
    const brushV = d.querySelector('[data-brush-v]');
    const setBrush = () => (brushV.textContent = `${nf(brushM, 1)} m`);
    setBrush();
    setOverlay((g) => {
      g.globalAlpha = 0.75;
      g.drawImage(sc, 0, 0);
      g.globalAlpha = 1;
    });
    redraw();
    const colorOfClass = Object.fromEntries(PAINT.filter((x) => x.v).map((x) => [x.v, x.color]));
    const markDirty = () => {
      dirty = true;
      saveBtn.disabled = false;
    };
    // anksčiau išsaugoti štrichai
    try {
      const ai = await app.ai();
      const sha = [...new Uint8Array(await crypto.subtle.digest('SHA-256', await p.blob.arrayBuffer()))].map((b) => b.toString(16).padStart(2, '0')).join('');
      const png = await ai.snowLabelsGet(sha);
      if (png && d.open) {
        const bmp = await createImageBitmap(png);
        const tmp = document.createElement('canvas');
        tmp.width = W;
        tmp.height = H;
        const tg = tmp.getContext('2d');
        tg.drawImage(bmp, 0, 0, W, H);
        const src = tg.getImageData(0, 0, W, H).data;
        const out = sg.createImageData(W, H);
        for (let i = 0; i < W * H; i++) {
          const c = src[i * 4];
          if (c < 1 || c > 3) continue;
          lab[i] = c;
          const [r, g, b] = hexRgb(colorOfClass[c]);
          out.data.set([r, g, b, 255], i * 4);
        }
        sg.putImageData(out, 0, 0);
        msg.textContent = t('Įkelti ankstesni šios nuotraukos štrichai.');
        redraw();
      }
    } catch {
      /* be ankstesnių štrichų */
    }

    const stamp = (x, y) => {
      const r = Math.max(1, brushM / gsd / 2);
      const x0 = Math.max(0, Math.floor(x - r)), x1 = Math.min(W - 1, Math.ceil(x + r));
      const y0 = Math.max(0, Math.floor(y - r)), y1 = Math.min(H - 1, Math.ceil(y + r));
      for (let yy = y0; yy <= y1; yy++)
        for (let xx = x0; xx <= x1; xx++) if ((xx - x) ** 2 + (yy - y) ** 2 <= r * r) lab[yy * W + xx] = tool;
      sg.globalCompositeOperation = tool ? 'source-over' : 'destination-out';
      sg.fillStyle = tool ? colorOfClass[tool] : '#000';
      sg.beginPath();
      sg.arc(x, y, r, 0, Math.PI * 2);
      sg.fill();
      sg.globalCompositeOperation = 'source-over';
    };
    let last = null;
    let raf = 0;
    const pos = (e) => {
      const b = cv.getBoundingClientRect();
      return [((e.clientX - b.left) / b.width) * W, ((e.clientY - b.top) / b.height) * H];
    };
    const line = ([x, y]) => {
      if (last) {
        const step = Math.max(1, brushM / gsd / 4);
        const n = Math.ceil(Math.hypot(x - last[0], y - last[1]) / step);
        for (let k = 1; k <= n; k++) stamp(last[0] + ((x - last[0]) * k) / n, last[1] + ((y - last[1]) * k) / n);
      } else stamp(x, y);
      last = [x, y];
      markDirty();
      if (!raf) raf = requestAnimationFrame(() => ((raf = 0), redraw()));
    };
    cv.addEventListener('pointerdown', (e) => {
      if (tool == null) return;
      e.preventDefault();
      cv.setPointerCapture(e.pointerId);
      last = null;
      line(pos(e));
    });
    cv.addEventListener('pointermove', (e) => {
      if (tool == null || !cv.hasPointerCapture(e.pointerId)) return;
      line(pos(e));
    });
    const end = () => (last = null);
    cv.addEventListener('pointerup', end);
    cv.addEventListener('pointercancel', end);

    d.querySelectorAll('[data-tool]').forEach((b) =>
      b.addEventListener('click', () => {
        const v = +b.dataset.tool;
        tool = tool === v ? null : v;
        d.querySelectorAll('[data-tool]').forEach((x) => x.classList.toggle('active', +x.dataset.tool === tool));
        cv.classList.toggle('sn-painting', tool != null);
      }),
    );
    d.querySelector('[data-brush]').addEventListener('input', (e) => {
      brushM = +e.target.value;
      setBrush();
    });
    d.querySelector('[data-teach=clear]').addEventListener('click', () => {
      lab.fill(0);
      sg.clearRect(0, 0, W, H);
      markDirty();
      redraw();
    });
    d.querySelector('[data-teach=reset]').addEventListener('click', async () => {
      if (!confirm(t('Pamiršti visus pažymėjimus visose nuotraukose? Vėl bus naudojamas tik bendras AI modelis.'))) return;
      try {
        await (await app.ai()).snowLabelsReset();
        msg.textContent = t('Išmokta pamiršta. Perskaičiuokite nuotraukas mygtuku „Perskaičiuoti visas“.');
      } catch (e) {
        app.toast(e.message, 'error', 9000);
      }
    });
    d.addEventListener('cancel', (e) => {
      if (dirty && !confirm(t('Štrichai neišsaugoti. Uždaryti?'))) e.preventDefault();
    });
    saveBtn.addEventListener('click', async () => {
      saveBtn.disabled = true;
      msg.textContent = t('Išsaugoma ir mokomasi…');
      try {
        const ai = await app.ai();
        const tmp = document.createElement('canvas');
        tmp.width = W;
        tmp.height = H;
        const tg = tmp.getContext('2d');
        const im = tg.createImageData(W, H);
        for (let i = 0; i < W * H; i++) {
          const c = lab[i];
          im.data[i * 4] = im.data[i * 4 + 1] = im.data[i * 4 + 2] = c;
          im.data[i * 4 + 3] = 255;
        }
        tg.putImageData(im, 0, 0);
        const png = await new Promise((res) => tmp.toBlob(res, 'image/png'));
        const r = await ai.snowLabels(p.blob, png, p.name);
        dirty = false;
        msg.textContent = t('Išmokta iš {n} nuotraukų. Perskaičiuojama…', { n: r.learned?.images ?? 0 });
        p.result = await ai.snow(p.blob, p.gsd, { lat: p.lat, lon: p.lon });
        p.street = p.result.street || p.street;
        render();
        d.close();
        showDetail(p);
        if (photos.length > 1) app.toast(t('Kitoms nuotraukoms pritaikykite mygtuku „Perskaičiuoti visas“.'), 'info', 7000);
      } catch (e) {
        msg.textContent = '';
        saveBtn.disabled = false;
        app.toast(e.message, 'error', 9000);
      }
    });
  }

  // ---------------------------------------------------------------- portalas
  function serialize() {
    return {
      version: 2,
      created: new Date().toISOString(),
      territory: terr || null,
      photos: photos.map((p, k) => ({
        name: p.name,
        file: p.blob ? `photo_${String(k + 1).padStart(4, '0')}.jpg` : null,
        lat: p.lat,
        lon: p.lon,
        heading: p.heading ?? null,
        gsd: p.gsd ?? null,
        W: p.W ?? null,
        H: p.H ?? null,
        foot: p.foot ?? null,
        street: p.street || '',
        error: p.error || null,
        result: p.result || null,
      })),
    };
  }
  async function publish() {
    const data = serialize();
    const files = [{ blob: new Blob([JSON.stringify(data)], { type: 'application/json' }), name: 'inspection.json' }];
    data.photos.forEach((q, k) => q.file && files.push({ blob: photos[k].blob, name: q.file }));
    await app.publish({ title: `${t('Kelių valymo patikra')} ${new Date().toLocaleDateString(locale())}`, files });
  }

  /** Patikra iš portalo (klientui ar administratoriui) – tik peržiūra. */
  async function openItem(item) {
    if (editor.active) editor.start(null, null), map.clear();
    reset();
    viewer = true;
    title = item.title;
    open();
    const byName = new Map(item.files.map((f) => [f.name.split('/').pop(), f]));
    const jf = byName.get('inspection.json');
    if (!jf) return app.toast(t('Patikros duomenų (inspection.json) nėra'), 'error');
    app.loading(true, t('Įkeliama patikra…'), null);
    try {
      const r = await fetch(fileUrl(item, jf), { credentials: 'same-origin' });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const data = await r.json();
      photos = (data.photos || []).map((q, k) => ({
        ...q,
        id: k + 1,
        url: q.file && byName.get(q.file) ? fileUrl(item, byName.get(q.file)) : '',
      }));
      setTerritory(data.territory ? normalizeTerritory(data.territory) : null, null);
      if (zoneStates) listMode = 'zones';
    } catch (e) {
      app.toast(t('Patikros atidaryti nepavyko: {e}', { e: e.message }), 'error', 9000);
    } finally {
      app.loading(false);
    }
    render();
    fitAll();
  }

  function open() {
    page.hidden = false;
    render();
    map.redraw();
  }
  function close() {
    page.hidden = true;
    clearTimeout(streetTimer);
  }
  /** Nauja analizė (administratorius). */
  function openNew() {
    if (viewer) reset(), setTerritory(null, null);
    viewer = false;
    open();
    if (terrList == null) loadTerritories();
    if (photos.length) fitAll();
    // Laukė gatvių duomenų, kol puslapis buvo uždarytas – tęsiame
    const pending = photos.filter((p) => !p.result && !p.error);
    if (pending.length && !run) analyzeAll(pending);
  }

  return {
    open: openNew,
    openItem,
    close,
    get isOpen() {
      return !page.hidden;
    },
  };
}
