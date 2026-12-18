// Kelių valymo patikra: drono nuotraukos (statmenai žemyn) pikselių → žemės koordinatės (WGS84).
// GSD (m/px): skrydžio aukštis virš pakilimo vietos × 35 mm ekvivalento įstrižainė (43,27 mm) / židinio nuotolis (35 mm
// ekv.) / nuotraukos įstrižainė pikseliais. Kryptis – kameros (gimbal) posūkis, kitaip – drono: nuotraukos viršus
// žiūri ta kryptimi (laipsniai pagal laikrodžio rodyklę nuo šiaurės).
const D2R = Math.PI / 180;
const M_PER_DEG = 111320;

/** Ar nuotrauka tinka: GPS, aukštis, židinys ir kamera statmenai žemyn (±10°). */
export function photoProblem(meta) {
  if (!meta || meta.lat == null || meta.lon == null) return 'nėra GPS koordinačių';
  if (!(meta.relAlt > 2)) return 'nėra skrydžio aukščio (DJI XMP RelativeAltitude)';
  if (!(meta.f35 > 0)) return 'nėra židinio nuotolio (35 mm ekv.)';
  if (meta.gimbalPitch != null && meta.gimbalPitch > -80) return `kamera ne statmenai žemyn (${Math.round(meta.gimbalPitch)}°)`;
  return null;
}

/** Žemės dydis vienam pikseliui (m) nuotraukoje, kurios dydis W × H. */
export function gsdOf(meta, W, H) {
  return (meta.relAlt * 43.27) / meta.f35 / Math.hypot(W, H);
}

export function headingOf(meta) {
  // Kai kurie dronai (pvz. Anzu Raptor) gimbalo kryptį rašo drono atžvilgiu – tada kryptis = drono + gimbalo
  // (žr. yawRelative); rotFix – rankinis pataisymas (pvz. 180°), jei nuotrauka vis tiek padėta ne ta kryptimi.
  const y = (meta.yawRel ? (meta.yaw ?? 0) + (meta.gimbalYaw ?? 0) : meta.gimbalYaw ?? meta.yaw ?? 0) + (meta.rotFix || 0);
  return ((y % 360) + 360) % 360;
}

const wrap180 = (a) => ((((a + 180) % 360) + 360) % 360) - 180;

/**
 * Ar rinkinio gimbalo kryptis santykinė (drono atžvilgiu). DJI „GimbalYawDegree“ – nuo šiaurės, ir statmenai
 * fotografuojant beveik sutampa su drono kryptimi. Jei gimbalo kryptis visose nuotraukose ~0°, o drono kryptis
 * nuo jos smarkiai skiriasi (skrendant pirmyn–atgal – ~180°), ji santykinė.
 */
export function yawRelative(metas) {
  const both = metas.filter((m) => m && m.gimbalYaw != null && m.yaw != null && (m.gimbalPitch == null || m.gimbalPitch < -75));
  if (!both.length) return false;
  if (!both.every((m) => Math.abs(wrap180(m.gimbalYaw)) < 5)) return false;
  return both.some((m) => Math.abs(wrap180(m.yaw - m.gimbalYaw)) > 45);
}

/** Nuotraukos taškas (px, py) → [lat, lon]. */
export function pixelToLatLon(meta, W, H, px, py) {
  const gsd = gsdOf(meta, W, H);
  const dx = (px - W / 2) * gsd; // dešinėn
  const dy = (H / 2 - py) * gsd; // pirmyn (nuotraukos viršus)
  const a = headingOf(meta) * D2R;
  const east = dx * Math.cos(a) + dy * Math.sin(a);
  const north = -dx * Math.sin(a) + dy * Math.cos(a);
  return [meta.lat + north / M_PER_DEG, meta.lon + east / (M_PER_DEG * Math.cos(meta.lat * D2R))];
}

/** Nuotraukos kontūras žemėje: 4 kampai [lon, lat] (žemėlapiui). */
export function footprint(meta, W, H) {
  return [[0, 0], [W, 0], [W, H], [0, H]].map(([x, y]) => {
    const [la, lo] = pixelToLatLon(meta, W, H, x, y);
    return [lo, la];
  });
}

export const VERDICT = {
  ok: { color: '#27ae60', label: 'Nuvalyta' },
  partial: { color: '#f39c12', label: 'Iš dalies' },
  bad: { color: '#e74c3c', label: 'Nenuvalyta' },
  none: { color: '#8a9399', label: 'Kelio nerasta' },
};
export const TILE_COLOR = { clear: '39,174,96', partial: '243,156,18', snow: '231,76,60' };

/** Sąrašo / CSV eilutė vienai nuotraukai. */
export function rowOf(p) {
  const s = p.result?.summary || {};
  return {
    name: p.name,
    lat: p.lat,
    lon: p.lon,
    street: p.street || '',
    verdict: s.verdict || '',
    road: s.road?.cleared_pct ?? '',
    sidewalk: s.sidewalk?.cleared_pct ?? '',
    markings: s.markings ? `${s.markings.with_markings}/${s.markings.road_clear_tiles}` : '',
  };
}

export function toCsv(photos) {
  const head = ['nuotrauka', 'platuma', 'ilguma', 'gatve', 'isvada', 'kelias_nuvalyta_proc', 'saligatvis_nuvalyta_proc', 'zenklinimas_matomas'];
  const q = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const lines = photos.map((p) => {
    const r = rowOf(p);
    return [r.name, r.lat?.toFixed(7), r.lon?.toFixed(7), r.street, VERDICT[r.verdict]?.label || r.verdict, r.road, r.sidewalk, r.markings].map(q).join(',');
  });
  return [head.join(','), ...lines].join('\r\n');
}

export function toGeoJson(photos) {
  return {
    type: 'FeatureCollection',
    features: photos
      .filter((p) => p.lat != null)
      .map((p) => {
        const r = rowOf(p);
        return { type: 'Feature', geometry: { type: 'Point', coordinates: [p.lon, p.lat] }, properties: { ...r, verdict_lt: VERDICT[r.verdict]?.label || '' } };
      }),
  };
}
