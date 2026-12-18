// Teritorijos žemėlapio redaktorius (kelių valymo patikros puslapyje, tik administratoriui): gatvės ir šaligatviai
// brėžiami ašine linija su pločiu (m) arba plotu ant palydovinės nuotraukos, savo ortofoto (GeoTIFF) ar pačių drono
// nuotraukų. Išsaugoma portale (įrašas „territory“) arba GeoJSON failu.
import { icon } from '../icons.js';
import { t, locale } from '../i18n.js';
import { CLASSES, emptyTerritory, nextId, featureSize, hitTest, normalizeTerritory } from './territory.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const nf = (v, d = 0) => new Intl.NumberFormat(locale(), { minimumFractionDigits: d, maximumFractionDigits: d }).format(v);
const TOOLS = [
  { id: 'road-line', cls: 'road', line: true, label: 'Gatvė (ašis)' },
  { id: 'sidewalk-line', cls: 'sidewalk', line: true, label: 'Šaligatvis (ašis)' },
  { id: 'road-poly', cls: 'road', line: false, label: 'Gatvės plotas' },
  { id: 'sidewalk-poly', cls: 'sidewalk', line: false, label: 'Šaligatvio plotas' },
];
const clone = (o) => JSON.parse(JSON.stringify(o));

/**
 * @param {{map:import('../plan/map.js').PlanMap, side:HTMLElement, app:any, redraw:()=>void,
 *   openOrthoFile:(f:File)=>Promise<void>, openOrthoItem:(it:any)=>Promise<void>, listOrthos:()=>Promise<any[]>,
 *   photosOnMap:()=>boolean, setPhotosOnMap:(on:boolean)=>void, onExit:(r:{terr:any,item:any}|null)=>void,
 *   draft?:(a:{terr:any, signal?:AbortSignal, onStage:(text:string, p:number)=>void})=>Promise<{features:any[], source:string}>}} o
 */
export function createTerritoryEditor(o) {
  const { map, side, app } = o;
  let terr = emptyTerritory();
  let item = null; // portalo įrašas
  let sel = null; // pasirinkto ruožo id
  let tool = null;
  let dirty = false;
  let active = false;
  let orthos = null;
  let lastWidth = { road: CLASSES.road.width, sidewalk: CLASSES.sidewalk.width };
  let draftIds = []; // paskutinio automatinio juodraščio ruožai (galima atšaukti)

  const feat = (id) => terr.features.find((f) => f.id === id);
  const toolDef = () => TOOLS.find((x) => x.id === tool);

  function start(t0, it) {
    terr = t0 ? clone(t0) : emptyTerritory();
    item = it || null;
    sel = null;
    tool = null;
    dirty = false;
    draftIds = [];
    active = true;
    map.editable = true;
    map.clear();
    render();
    if (!o.listOrthos) return;
    o.listOrthos()
      .then((l) => ((orthos = l), active && render()))
      .catch(() => (orthos = []));
  }

  function exit(result) {
    active = false;
    tool = null;
    sel = null;
    map.line = false;
    map.editable = false;
    map.clear();
    o.onExit(result);
  }

  // ---------------------------------------------------------------- žemėlapis
  function setTool(id) {
    if (map.mode === 'draw') map.clear();
    tool = tool === id ? null : id;
    select(null);
    if (tool) {
      const d = toolDef();
      map.line = d.line;
      map.color = CLASSES[d.cls].color;
      map.startDrawing();
    }
    render();
  }

  function select(id) {
    sel = id;
    const f = id && feat(id);
    if (!f) {
      sel = null;
      if (map.mode !== 'draw') map.clear();
    } else {
      map.line = f.geometry.type === 'LineString';
      map.color = '#ffffff';
      const P = f.geometry.type === 'Polygon' ? f.geometry.coordinates[0].slice(0, -1) : f.geometry.coordinates;
      map.setPolygon(P);
    }
    o.redraw();
  }

  /** PlanMap onChange: brėžiant – taškai; uždarius – naujas ruožas; tempiant viršūnes – pasirinkto ruožo forma. */
  function onMapChange() {
    if (!active) return;
    if (tool && map.mode === null && map.closed && !sel) {
      const d = toolDef();
      const P = map.poly.map((p) => [p[0], p[1]]);
      const f = {
        type: 'Feature',
        id: nextId(terr),
        geometry: d.line ? { type: 'LineString', coordinates: P } : { type: 'Polygon', coordinates: [[...P, P[0]]] },
        properties: { cls: d.cls, name: '', ...(d.line ? { width: lastWidth[d.cls] } : {}) },
      };
      terr.features.push(f);
      dirty = true;
      map.clear();
      map.startDrawing(); // įrankis lieka – galima brėžti kitą
      render();
      return;
    }
    if (sel && map.mode === null) {
      const f = feat(sel);
      if (!f) return;
      const P = map.poly.map((p) => [p[0], p[1]]);
      f.geometry.coordinates = f.geometry.type === 'Polygon' ? [[...P, P[0]]] : P;
      dirty = true;
      renderSel();
    }
    o.redraw();
  }

  /** Spustelėjimas žemėlapyje (ne brėžiant): pasirinkti ruožą. */
  function onMapClick(ll, [x, y]) {
    if (!active) return false;
    const f = hitTest(terr, map, x, y);
    select(f ? f.id : null);
    render();
    return true;
  }

  function onKey(e) {
    if (!active || e.target.closest('input, select, textarea')) return;
    if (e.key === 'Escape') {
      if (map.mode === 'draw' && map.poly.length) map.startDrawing();
      else if (tool) setTool(tool);
      else select(null), render();
    } else if ((e.key === 'Delete' || e.key === 'Backspace') && sel) {
      e.preventDefault();
      remove(sel);
    } else if (e.key === 'Enter' && map.mode === 'draw') map.finish();
  }

  function remove(id) {
    terr.features = terr.features.filter((f) => f.id !== id);
    dirty = true;
    select(null);
    render();
  }

  // ---------------------------------------------------------------- šoninis skydelis
  function render() {
    if (!active) return;
    const nRoad = terr.features.filter((f) => f.properties.cls === 'road').length;
    const nWalk = terr.features.length - nRoad;
    side.innerHTML = `
      <div class="or-side-head sn-terr-edit">
        <h3>${esc(t('Teritorijos žemėlapis'))}</h3>
        <input class="sn-terr-name" data-te="name" placeholder="${esc(t('Pavadinimas, pvz. „Centras – sutartis 2026/27“'))}" value="${esc(terr.name || '')}" />
        <p class="small muted">${esc(t('Nubraižykite gatves ir šaligatvius, kuriuos reikia tikrinti, – vieną kartą. Patikroje sniegas bus vertinamas tik juose; padėtis kiekvienoje nuotraukoje patikslinama automatiškai (±4 m).'))}</p>
        <div class="seg sn-tools sn-tools-4">
          ${TOOLS.map((x) => `<button type="button" data-tool="${x.id}" class="${tool === x.id ? 'active' : ''}"><i style="background:${CLASSES[x.cls].color}"></i>${esc(t(x.label))}</button>`).join('')}
        </div>
        <p class="small sn-hint">${esc(!tool ? t('Pasirinkite įrankį arba spustelėkite ruožą, kad jį pakeistumėte.') : toolDef().line ? t('Spustelėkite taškus išilgai gatvės ar šaligatvio vidurio; dukart arba Enter – užbaigti, Esc – nutraukti. Plotis keičiamas pasirinkus ruožą.') : t('Spustelėkite ploto kampus; dukart arba pirmas taškas – užbaigti, Esc – nutraukti.'))}</p>
        <div data-te="sel"></div>
        <div class="sn-bg">
          <b class="small">${esc(t('Automatinis juodraštis'))}</b>
          <p class="small muted">${esc(t('Priartinkite norimą vietą ir paspauskite – AI pažymės matomos srities gatves ir šaligatvius plotais. Vaizdas – iš įkelto ortofoto (tik ta dalis, kurią jis dengia), kitaip iš palydovinės nuotraukos. Patikrinkite: klaidingus ruožus ištrinkite, kraštus patempkite.'))}</p>
          <div class="pane-actions">
            <button class="btn btn-outline btn-sm" type="button" data-te="draft" ${o.draft ? '' : 'disabled'}>${icon('magic')}${esc(t('Atpažinti matomą sritį'))}</button>
            ${draftIds.length ? `<button class="btn btn-ghost btn-sm" type="button" data-te="undo-draft">${icon('undo')}${esc(t('Atšaukti juodraštį ({n})', { n: draftIds.length }))}</button>` : ''}
          </div>
        </div>
        <p class="small muted">${esc(t('Gatvių: {a}, šaligatvių: {b}.', { a: nRoad, b: nWalk }))}</p>
        <div class="sn-bg">
          <b class="small">${esc(t('Fonas'))}</b>
          <div class="pane-actions">
            <button class="btn btn-outline btn-sm" type="button" data-te="basemap">${icon('map')}${esc(t(map.basemap === 'satellite' ? 'Palydovinė' : 'Žemėlapis'))}</button>
            <button class="btn btn-outline btn-sm" type="button" data-te="ortho">${icon('upload')}${esc(t('Ortofoto (.tif)'))}</button>
            ${orthos?.length ? `<select class="btn-sm" data-te="ortho-item"><option value="">${esc(t('Ortofoto iš portalo…'))}</option>${orthos.map((x) => `<option value="${x.id}">${esc(x.title)}</option>`).join('')}</select>` : ''}
          </div>
          <label class="check small"><input type="checkbox" data-te="photos" ${o.photosOnMap() ? 'checked' : ''} /> ${esc(t('Rodyti drono nuotraukas žemėlapyje'))}</label>
          <p class="small muted">${esc(t('Tiksliausia brėžti ant savo ortofoto (pvz. vasaros skrydžio iš ODM). Palydovinės nuotraukos paklaida dažnai 1–3 m.'))}</p>
        </div>
        <div class="pane-actions">
          <button class="btn btn-primary btn-sm" type="button" data-te="save" ${terr.features.length ? '' : 'disabled'}>${icon('check')}${esc(t(app.territories ? 'Išsaugoti' : 'Naudoti'))}</button>
          <button class="btn btn-outline btn-sm" type="button" data-te="export" ${terr.features.length ? '' : 'disabled'}>${icon('save')}GeoJSON</button>
          <button class="btn btn-outline btn-sm" type="button" data-te="import">${icon('upload')}${esc(t('Importuoti'))}</button>
          <button class="btn btn-ghost btn-sm" type="button" data-te="exit">${esc(t('Uždaryti'))}</button>
        </div>
        ${item && app.territories ? `<button class="btn btn-ghost btn-sm sn-danger" type="button" data-te="delete">${icon('trash')}${esc(t('Ištrinti teritoriją'))}</button>` : ''}
        <input type="file" data-te="ortho-file" accept=".tif,.tiff,image/tiff" hidden />
        <input type="file" data-te="import-file" accept=".geojson,.json,application/geo+json,application/json" hidden />
      </div>`;
    renderSel();
  }

  function renderSel() {
    const box = side.querySelector('[data-te=sel]');
    if (!box) return;
    const f = sel && feat(sel);
    if (!f) return (box.innerHTML = '');
    const line = f.geometry.type === 'LineString';
    const size = featureSize(f);
    box.innerHTML = `<div class="sn-sel">
      <div class="seg">${['road', 'sidewalk'].map((c) => `<button type="button" data-cls="${c}" class="${f.properties.cls === c ? 'active' : ''}"><i style="background:${CLASSES[c].color}"></i>${esc(t(CLASSES[c].label))}</button>`).join('')}</div>
      ${line ? `<label class="row small">${esc(t('Plotis, m'))} <input type="number" class="num" data-te="width" min="0.5" max="60" step="0.5" value="${f.properties.width}" /></label>` : ''}
      <label class="row small">${esc(t('Pavadinimas'))} <input data-te="fname" value="${esc(f.properties.name || '')}" placeholder="${esc(t('nebūtina'))}" /></label>
      <p class="small muted">${esc(line ? t('Ilgis: {v} m. Tempkite taškus; vidurio taškas – naujas taškas; dešiniu pelės mygtuku – pašalinti.', { v: nf(size, 1) }) : t('Plotas: {v} m². Tempkite taškus; vidurio taškas – naujas taškas; dešiniu pelės mygtuku – pašalinti.', { v: nf(size, 1) }))}</p>
      <button class="btn btn-outline btn-sm" type="button" data-te="del">${icon('trash')}${esc(t('Ištrinti ruožą'))}</button>
    </div>`;
  }

  side.addEventListener('click', async (e) => {
    if (!active) return;
    const tb = e.target.closest('[data-tool]');
    if (tb) return setTool(tb.dataset.tool);
    const cb = e.target.closest('[data-cls]');
    if (cb && sel) {
      feat(sel).properties.cls = cb.dataset.cls;
      dirty = true;
      renderSel();
      return o.redraw();
    }
    const a = e.target.closest('[data-te]')?.dataset.te;
    if (a === 'basemap') {
      map.basemap = map.basemap === 'satellite' ? 'osm' : 'satellite';
      map.redraw();
      render();
    } else if (a === 'ortho') side.querySelector('[data-te=ortho-file]').click();
    else if (a === 'import') side.querySelector('[data-te=import-file]').click();
    else if (a === 'del' && sel) remove(sel);
    else if (a === 'draft') draft();
    else if (a === 'undo-draft') {
      const ids = new Set(draftIds);
      terr.features = terr.features.filter((f) => !ids.has(f.id));
      draftIds = [];
      dirty = true;
      select(null);
      render();
    }
    else if (a === 'export') download();
    else if (a === 'save') save();
    else if (a === 'exit') {
      if (dirty && !confirm(t('Pakeitimai neišsaugoti. Uždaryti?'))) return;
      exit(null);
    } else if (a === 'delete' && item) {
      if (!confirm(t('Ištrinti teritoriją „{n}“? To atšaukti negalima.', { n: item.title }))) return;
      try {
        await app.territories.remove(item.id);
        app.toast(t('Teritorija ištrinta'), 'success');
        exit({ terr: null, item: null, deleted: item.id });
      } catch (err) {
        app.toast(err.message, 'error', 9000);
      }
    }
  });
  side.addEventListener('input', (e) => {
    if (!active) return;
    const k = e.target.dataset.te;
    if (k === 'name') {
      terr.name = e.target.value;
      dirty = true;
    } else if (k === 'width' && sel) {
      const v = +e.target.value;
      if (v > 0 && v <= 60) {
        feat(sel).properties.width = v;
        lastWidth[feat(sel).properties.cls] = v;
        dirty = true;
        o.redraw();
      }
    } else if (k === 'fname' && sel) {
      feat(sel).properties.name = e.target.value;
      dirty = true;
    }
  });
  side.addEventListener('change', async (e) => {
    if (!active) return;
    const k = e.target.dataset.te;
    if (k === 'photos') o.setPhotosOnMap(e.target.checked);
    else if (k === 'ortho-file' && e.target.files[0]) {
      const f = e.target.files[0];
      e.target.value = '';
      await o.openOrthoFile(f);
    } else if (k === 'ortho-item' && e.target.value) {
      const it = orthos.find((x) => x.id === +e.target.value);
      if (it) await o.openOrthoItem(it);
    } else if (k === 'import-file' && e.target.files[0]) {
      const f = e.target.files[0];
      e.target.value = '';
      try {
        const add = normalizeTerritory(JSON.parse(await f.text()), f.name.replace(/\.[^.]+$/, ''));
        let id = nextId(terr);
        for (const x of add.features) terr.features.push({ ...x, id: id++ });
        if (!terr.name) terr.name = add.name;
        dirty = true;
        app.toast(t('Importuota ruožų: {n}', { n: add.features.length }), 'success');
        const pts = add.features.flatMap((x) => (x.geometry.type === 'Polygon' ? x.geometry.coordinates[0] : x.geometry.coordinates));
        if (pts.length) map.fit(pts);
        render();
        o.redraw();
      } catch (err) {
        app.toast(t('Importuoti nepavyko: {e}', { e: err.message }), 'error', 9000);
      }
    }
  });

  /** Automatinis juodraštis matomai sričiai (o.draft – serverio darbas, žr. draft.js runDraft). */
  async function draft() {
    if (map.mode === 'draw') map.clear();
    tool = null;
    select(null);
    const ac = app.cancellable ? app.cancellable(t('Ruošiamas vaizdas…'), 0) : null;
    try {
      const r = await o.draft({ terr, signal: ac?.signal, onStage: (text, p) => app.loading(true, text, p) });
      let id = nextId(terr);
      const added = [];
      for (const f of r.features) {
        if (f.ring.length < 3) continue;
        const P = f.ring.map(([lon, lat]) => [+lon.toFixed(8), +lat.toFixed(8)]);
        terr.features.push({ type: 'Feature', id, geometry: { type: 'Polygon', coordinates: [[...P, P[0]]] }, properties: { cls: f.cls, name: '' } });
        added.push(id++);
      }
      draftIds = added;
      if (added.length) dirty = true;
      const nRoad = r.features.filter((f) => f.cls === 'road').length;
      app.toast(
        added.length
          ? t('Pažymėta: gatvių {a}, šaligatvių {b} ({s}). Peržiūrėkite ir pataisykite.', { a: nRoad, b: added.length - nRoad, s: t(r.source === 'ortho' ? 'iš ortofoto' : 'iš palydovinės nuotraukos') })
          : t('Naujų gatvių ar šaligatvių šioje srityje nerasta.'),
        added.length ? 'success' : 'info',
        8000,
      );
    } catch (err) {
      if (err?.name !== 'AbortError') app.toast(t('Juodraščio paruošti nepavyko: {e}', { e: err.message }), 'error', 9000);
    } finally {
      app.loading(false);
      render();
      o.redraw();
    }
  }

  function download() {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(terr)], { type: 'application/geo+json' }));
    a.download = `${(terr.name || 'teritorija').replace(/[^\p{L}\p{N}_-]+/gu, '_')}.geojson`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }

  async function save() {
    if (!terr.name?.trim()) terr.name = `${t('Teritorija')} ${new Date().toLocaleDateString(locale())}`;
    if (!app.territories) return exit({ terr: clone(terr), item: null }); // be portalo – naudojama šioje patikroje (ir GeoJSON)
    app.loading(true, t('Išsaugoma…'), null);
    try {
      item = await app.territories.save({ id: item?.id, title: terr.name.trim(), data: terr });
      dirty = false;
      app.toast(t('Teritorija išsaugota: {n}', { n: terr.name }), 'success');
      exit({ terr: clone(terr), item });
    } catch (err) {
      app.toast(t('Išsaugoti nepavyko: {e}', { e: err.message }), 'error', 9000);
    } finally {
      app.loading(false);
    }
  }

  document.addEventListener('keydown', onKey);
  return {
    start,
    onMapChange,
    onMapClick,
    get active() {
      return active;
    },
    get terr() {
      return terr;
    },
    get selected() {
      return sel;
    },
  };
}
