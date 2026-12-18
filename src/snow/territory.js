// Teritorijos žemėlapis kelių valymo patikrai: kur yra gatvės ir šaligatviai, nubraižoma VIENĄ kartą (ant ortofoto,
// palydovinės nuotraukos ar pačių drono nuotraukų) ir patikrinama žmogaus. Kiekvienos patikros nuotraukoje ruožai
// perskaičiuojami į pikselius pagal nuotraukos GPS, aukštį ir kryptį, serveris padėtį patikslina pagal matomą kelią
// (±4 m, ±2°) ir sniegą vertina tik ruožuose. Rezultatas – kiekvienam ruožui (žalia / oranžinė / raudona žemėlapyje).
//
// Formatas – GeoJSON (WGS84): LineString (ašis, properties.width – plotis m) arba Polygon (plotas);
// properties.cls: 'road' (važiuojamoji dalis) | 'sidewalk' (šaligatvis, takas); properties.name – nebūtinas.
import { gsdOf, headingOf } from './geo.js';

const D2R = Math.PI / 180;
const M_PER_DEG = 111320;

export const CLASSES = {
  road: { label: 'Gatvė', color: '#ffc800', width: 7 },
  sidewalk: { label: 'Šaligatvis', color: '#00c8ff', width: 2 },
};
// Išvada pagal sniego dalį (kaip serveryje – snow.py LIMITS)
const LIMITS = { road: [0.06, 0.2], sidewalk: [0.1, 0.3] };
const MIN_AREA_M2 = 2;
export const STATE_COLOR = { ok: '#27ae60', partial: '#f39c12', bad: '#e74c3c', none: '#8a9399' };

/** [lat, lon] → nuotraukos taškas [px, py] (atvirkštinis geo.js pixelToLatLon). */
export function latLonToPixel(meta, W, H, lat, lon) {
  const gsd = gsdOf(meta, W, H);
  const north = (lat - meta.lat) * M_PER_DEG;
  const east = (lon - meta.lon) * M_PER_DEG * Math.cos(meta.lat * D2R);
  const a = headingOf(meta) * D2R;
  const dx = east * Math.cos(a) - north * Math.sin(a);
  const dy = east * Math.sin(a) + north * Math.cos(a);
  return [W / 2 + dx / gsd, H / 2 - dy / gsd];
}

export function emptyTerritory(name = '') {
  return { type: 'FeatureCollection', name, features: [] };
}

const ring = (g) => (g.type === 'Polygon' ? g.coordinates[0] : g.coordinates);
const isLL = (p) => Array.isArray(p) && p.length >= 2 && Math.abs(p[0]) <= 180 && Math.abs(p[1]) <= 90;

/** GeoJSON (savas ar iš GIS) → teritorija: tik LineString / Polygon (MultiLineString / MultiPolygon išskaidomi),
 *  klasė iš properties.cls | class | type („sidewalk“, „šaligatvis“, „footway“… – šaligatvis, kita – gatvė). */
export function normalizeTerritory(gj, name = '') {
  if (!gj || gj.type !== 'FeatureCollection' || !Array.isArray(gj.features)) throw new Error('Tai ne GeoJSON FeatureCollection');
  const out = emptyTerritory(gj.name || name);
  // Savi id išlaikomi (patikros rezultatai į juos rodo); trūkstami ar pasikartojantys – nauji
  const used = new Set();
  const want = [];
  for (const f of gj.features) {
    const n = Number(f?.id);
    want.push(Number.isInteger(n) && n >= 1 && n < 1e6 && !used.has(n) && ['LineString', 'Polygon'].includes(f?.geometry?.type) ? (used.add(n), n) : null);
  }
  let id = 0;
  const fresh = () => {
    do id++;
    while (used.has(id));
    used.add(id);
    return id;
  };
  let fi = -1;
  const clsOf = (p = {}) => {
    const v = String(p.cls ?? p.class ?? p.type ?? p.highway ?? '').toLowerCase();
    return /sidewalk|šaligat|saligat|footway|path|pedestrian|pėsč|pesc|takas/.test(v) ? 'sidewalk' : 'road';
  };
  const add = (type, coordinates, props) => {
    const pts = type === 'Polygon' ? coordinates[0] : coordinates;
    if (!Array.isArray(pts) || !pts.every(isLL)) return;
    if (type === 'LineString' && pts.length < 2) return;
    if (type === 'Polygon' && pts.length < 4) return;
    const cls = clsOf(props);
    const width = Number(props?.width);
    out.features.push({
      type: 'Feature',
      id: (fi >= 0 && want[fi]) || fresh(),
      geometry: { type, coordinates: type === 'Polygon' ? [pts.map((p) => [+p[0], +p[1]])] : pts.map((p) => [+p[0], +p[1]]) },
      properties: { cls, name: String(props?.name || ''), ...(type === 'LineString' ? { width: width > 0 && width < 100 ? width : CLASSES[cls].width } : {}) },
    });
  };
  for (const f of gj.features) {
    fi++;
    const g = f?.geometry;
    if (!g) continue;
    if (g.type === 'LineString' || g.type === 'Polygon') add(g.type, g.coordinates, f.properties);
    else if (g.type === 'MultiLineString') g.coordinates.forEach((c) => add('LineString', c, f.properties));
    else if (g.type === 'MultiPolygon') g.coordinates.forEach((c) => add('Polygon', c, f.properties));
  }
  return out;
}

export const nextId = (terr) => terr.features.reduce((m, f) => Math.max(m, f.id), 0) + 1;

/** Ruožai nuotraukai (serveriui): tik tie, kurie patenka į nuotrauką; koordinatės – šio vaizdo pikseliais. */
export function zonesForPhoto(terr, meta, W, H) {
  if (!terr || !meta) return [];
  return zonesForImage(terr, (lon, lat) => latLonToPixel(meta, W, H, lat, lon), gsdOf(meta, W, H), W, H);
}

/** Tas pats bet kokiam vaizdui: toPix(lon, lat) → [x, y]; gsd – m/px. */
export function zonesForImage(terr, toPix, gsd, W, H) {
  if (!terr) return [];
  const out = [];
  for (const f of terr.features) {
    const pts = ring(f.geometry).map(([lon, lat]) => toPix(lon, lat));
    const w = f.geometry.type === 'LineString' ? (f.properties.width || CLASSES[f.properties.cls].width) / gsd : 0;
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
    const m = w + 10 / gsd; // + 10 m – patikslinimo atsarga
    if (Math.max(...xs) < -m || Math.min(...xs) > W + m || Math.max(...ys) < -m || Math.min(...ys) > H + m) continue;
    out.push({
      id: f.id,
      cls: f.properties.cls,
      kind: f.geometry.type === 'LineString' ? 'line' : 'poly',
      pts: pts.map(([x, y]) => [Math.round(x * 10) / 10, Math.round(y * 10) / 10]),
      ...(w ? { w: Math.round(w * 10) / 10 } : {}),
    });
  }
  return out;
}

export function stateOf(cls, snowFrac, area) {
  if (!(area >= MIN_AREA_M2)) return 'none';
  const [lo, hi] = LIMITS[cls] || LIMITS.road;
  return snowFrac >= hi ? 'bad' : snowFrac >= lo ? 'partial' : 'ok';
}

/** Ruožų rezultatai iš visų nuotraukų: Map(id → {area, snow, frac, cleared, state, photos}).
 *  Tas pats ruožas keliose nuotraukose – plotai sumuojami (persidengimai įskaitomi abiem kartais – santykis teisingas). */
export function aggregate(terr, photos) {
  const acc = new Map();
  for (const p of photos) {
    for (const z of p.result?.zones || []) {
      const a = acc.get(z.id) || { area: 0, snow: 0, photos: 0 };
      a.area += z.area_m2;
      a.snow += z.snow_m2;
      a.photos++;
      acc.set(z.id, a);
    }
  }
  const out = new Map();
  for (const f of terr?.features || []) {
    const a = acc.get(f.id);
    if (!a) continue;
    const frac = a.area ? a.snow / a.area : 0;
    out.set(f.id, { ...a, frac, cleared: Math.round(1000 * (1 - frac)) / 10, state: stateOf(f.properties.cls, frac, a.area) });
  }
  return out;
}

/** Ruožo ilgis (m, linijai) arba plotas (m², plotui). */
export function featureSize(f) {
  const P = ring(f.geometry);
  const lat0 = P[0][1] * D2R;
  const xy = P.map(([lon, lat]) => [lon * M_PER_DEG * Math.cos(lat0), lat * M_PER_DEG]);
  if (f.geometry.type === 'LineString') return xy.reduce((s, p, i) => (i ? s + Math.hypot(p[0] - xy[i - 1][0], p[1] - xy[i - 1][1]) : 0), 0);
  let a = 0;
  for (let i = 0, j = xy.length - 1; i < xy.length; j = i++) a += xy[j][0] * xy[i][1] - xy[i][0] * xy[j][1];
  return Math.abs(a) / 2;
}

/** Piešia teritoriją žemėlapyje: linija – tikru pločiu (m), plotas – užpildytas. states – aggregate() rezultatas. */
export function drawTerritory(g, map, terr, { states = null, selected = null, skip = null } = {}) {
  if (!terr) return;
  const mpp = map.mPerPx;
  g.save();
  g.lineCap = 'round';
  g.lineJoin = 'round';
  for (const cls of ['sidewalk', 'road']) {
    for (const f of terr.features) {
      if (f.properties.cls !== cls || f.id === skip) continue;
      const st = states?.get(f.id);
      const color = states ? STATE_COLOR[st?.state || 'none'] : CLASSES[cls].color;
      const P = ring(f.geometry).map((p) => map.toScreen(p));
      g.beginPath();
      P.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
      if (f.geometry.type === 'LineString') {
        g.globalAlpha = states && !st ? 0.35 : 0.6;
        g.strokeStyle = color;
        g.lineWidth = Math.max(2, (f.properties.width || CLASSES[cls].width) / mpp);
        g.stroke();
      } else {
        g.closePath();
        g.globalAlpha = states && !st ? 0.25 : 0.45;
        g.fillStyle = color;
        g.fill();
        g.globalAlpha = 0.9;
        g.strokeStyle = color;
        g.lineWidth = 1.5;
        g.stroke();
      }
      if (f.id === selected) {
        g.globalAlpha = 1;
        g.strokeStyle = '#fff';
        g.lineWidth = 2;
        g.setLineDash([6, 4]);
        g.beginPath();
        P.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
        if (f.geometry.type === 'Polygon') g.closePath();
        g.stroke();
        g.setLineDash([]);
      }
    }
  }
  g.restore();
}

/** Kuris ruožas po ekrano tašku (x, y) – arba null. */
export function hitTest(terr, map, x, y) {
  if (!terr) return null;
  const mpp = map.mPerPx;
  let best = null, bd = Infinity;
  for (const f of terr.features) {
    const P = ring(f.geometry).map((p) => map.toScreen(p));
    let d;
    if (f.geometry.type === 'Polygon') {
      let inside = false;
      for (let i = 0, j = P.length - 1; i < P.length; j = i++) {
        const [xi, yi] = P[i], [xj, yj] = P[j];
        if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
      }
      d = inside ? 0 : Infinity;
    } else {
      d = Infinity;
      for (let i = 1; i < P.length; i++) d = Math.min(d, segDist(x, y, P[i - 1], P[i]));
      d = Math.max(0, d - Math.max(4, (f.properties.width || 0) / mpp / 2));
    }
    if (d < bd && d <= 6) (bd = d), (best = f);
  }
  return best;
}

function segDist(x, y, [x1, y1], [x2, y2]) {
  const dx = x2 - x1, dy = y2 - y1;
  const L = dx * dx + dy * dy;
  const t = L ? Math.max(0, Math.min(1, ((x - x1) * dx + (y - y1) * dy) / L)) : 0;
  return Math.hypot(x - x1 - t * dx, y - y1 - t * dy);
}

const STATE_LT = { ok: 'Nuvalyta', partial: 'Iš dalies', bad: 'Nenuvalyta', none: 'Nenufotografuota' };

/** Ruožų lentelė (CSV) ir GeoJSON su rezultatais. */
export function territoryCsv(terr, states) {
  const q = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const head = ['ruozas', 'pavadinimas', 'tipas', 'ilgis_m_arba_plotas_m2', 'isvada', 'nuvalyta_proc', 'matytas_plotas_m2', 'sniegas_m2', 'nuotrauku'];
  const rows = terr.features.map((f) => {
    const s = states.get(f.id);
    return [f.id, f.properties.name, CLASSES[f.properties.cls].label, Math.round(featureSize(f)), STATE_LT[s?.state || 'none'], s ? s.cleared : '', s ? s.area.toFixed(1) : '', s ? s.snow.toFixed(1) : '', s?.photos || 0].map(q).join(',');
  });
  return [head.join(','), ...rows].join('\r\n');
}

export function territoryGeoJson(terr, states) {
  return {
    type: 'FeatureCollection',
    name: terr.name,
    features: terr.features.map((f) => {
      const s = states?.get(f.id);
      return {
        ...f,
        properties: { ...f.properties, state: s?.state || 'none', state_lt: STATE_LT[s?.state || 'none'], cleared_pct: s ? s.cleared : null, seen_m2: s ? Math.round(s.area * 10) / 10 : 0, snow_m2: s ? Math.round(s.snow * 10) / 10 : 0 },
      };
    }),
  };
}
