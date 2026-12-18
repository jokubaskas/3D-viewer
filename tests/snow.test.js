import { test } from 'node:test';
import assert from 'node:assert/strict';
import { photoProblem, gsdOf, pixelToLatLon, footprint, toCsv, toGeoJson } from '../src/snow/geo.js';

const meta = { lat: 54.68, lon: 25.28, relAlt: 60, f35: 24, gimbalPitch: -90, gimbalYaw: 0 };
const M = 111320;

test('nuotraukos tinkamumas', () => {
  assert.equal(photoProblem(meta), null);
  assert.match(photoProblem({ ...meta, lat: null }), /GPS/);
  assert.match(photoProblem({ ...meta, relAlt: undefined }), /aukščio/);
  assert.match(photoProblem({ ...meta, gimbalPitch: -45 }), /ne statmenai/);
});

test('GSD: 60 m, 24 mm ekv. – 5472 × 3648 px ~1,64 cm', () => {
  const g = gsdOf(meta, 5472, 3648);
  assert.ok(Math.abs(g - (60 * 43.27) / 24 / Math.hypot(5472, 3648)) < 1e-12);
  assert.ok(g > 0.016 && g < 0.0166);
  // Sumažinta nuotrauka – GSD didesnis tiek pat kartų
  assert.ok(Math.abs(gsdOf(meta, 2048, 1365) / g - 5472 / 2048) < 0.01);
});

test('pikselis → koordinatės pagal kryptį', () => {
  const W = 2000, H = 1500, g = gsdOf(meta, W, H);
  // Centras – drono vieta
  assert.deepEqual(pixelToLatLon(meta, W, H, W / 2, H / 2), [meta.lat, meta.lon]);
  // Kryptis 0° (šiaurė): viršus – šiaurė, dešinė – rytai
  let [la, lo] = pixelToLatLon(meta, W, H, W / 2, 0);
  assert.ok(Math.abs((la - meta.lat) * M - (H / 2) * g) < 1e-6 && Math.abs(lo - meta.lon) < 1e-12);
  [la, lo] = pixelToLatLon(meta, W, H, W, H / 2);
  assert.ok(Math.abs((lo - meta.lon) * M * Math.cos((meta.lat * Math.PI) / 180) - (W / 2) * g) < 1e-6);
  // Kryptis 90° (rytai): viršus – rytai, dešinė – pietūs
  const m90 = { ...meta, gimbalYaw: 90 };
  [la, lo] = pixelToLatLon(m90, W, H, W / 2, 0);
  assert.ok(lo > meta.lon && Math.abs(la - meta.lat) < 1e-12);
  [la, lo] = pixelToLatLon(m90, W, H, W, H / 2);
  assert.ok(la < meta.lat && Math.abs(lo - meta.lon) < 1e-12);
  // Be gimbal krypties – drono kryptis
  [la] = pixelToLatLon({ ...meta, gimbalYaw: undefined, yaw: 180 }, W, H, W / 2, 0);
  assert.ok(la < meta.lat);
  assert.equal(footprint(meta, W, H).length, 4);
});

test('CSV ir GeoJSON', () => {
  const photos = [{ name: 'DJI_1.JPG', lat: 54.68, lon: 25.28, street: 'Gedimino pr.', result: { summary: { verdict: 'bad', road: { cleared_pct: 40 }, sidewalk: { cleared_pct: null }, markings: { with_markings: 1, road_clear_tiles: 4 } } } }];
  const csv = toCsv(photos).split('\r\n');
  assert.equal(csv.length, 2);
  assert.match(csv[1], /"DJI_1.JPG","54.6800000","25.2800000","Gedimino pr.","Nenuvalyta","40","","1\/4"/);
  const gj = toGeoJson(photos);
  assert.deepEqual(gj.features[0].geometry.coordinates, [25.28, 54.68]);
  assert.equal(gj.features[0].properties.verdict_lt, 'Nenuvalyta');
});

// ---------------------------------------------------------------- teritorijos žemėlapis
import { latLonToPixel, normalizeTerritory, zonesForPhoto, aggregate, featureSize, territoryCsv, stateOf } from '../src/snow/territory.js';

test('latLonToPixel – atvirkštinis pixelToLatLon (su kryptimi)', () => {
  const meta = { lat: 54.9, lon: 23.87, relAlt: 50, f35: 24, gimbalYaw: 37 };
  for (const [x, y] of [[0, 0], [4000, 0], [1234, 2500], [2000, 1500]]) {
    const [la, lo] = pixelToLatLon(meta, 4000, 3000, x, y);
    const [px, py] = latLonToPixel(meta, 4000, 3000, la, lo);
    assert.ok(Math.abs(px - x) < 1e-3 && Math.abs(py - y) < 1e-3, `${px},${py}`);
  }
});

test('normalizeTerritory – klasės, plotis, Multi* išskaidomi, netinkami atmetami', () => {
  const t = normalizeTerritory({
    type: 'FeatureCollection',
    features: [
      { type: 'Feature', geometry: { type: 'LineString', coordinates: [[23.87, 54.9], [23.871, 54.9]] }, properties: { highway: 'footway', width: 3 } },
      { type: 'Feature', geometry: { type: 'MultiLineString', coordinates: [[[23.87, 54.9], [23.87, 54.901]], [[23.872, 54.9], [23.873, 54.9]]] }, properties: {} },
      { type: 'Feature', geometry: { type: 'Polygon', coordinates: [[[23.87, 54.9], [23.871, 54.9], [23.871, 54.901], [23.87, 54.9]]] }, properties: { cls: 'šaligatvis' } },
      { type: 'Feature', geometry: { type: 'Point', coordinates: [23.87, 54.9] }, properties: {} },
      { type: 'Feature', geometry: { type: 'LineString', coordinates: [[500, 54.9], [23.871, 54.9]] }, properties: {} },
    ],
  });
  assert.deepEqual(t.features.map((f) => [f.id, f.geometry.type, f.properties.cls, f.properties.width]), [
    [1, 'LineString', 'sidewalk', 3], [2, 'LineString', 'road', 7], [3, 'LineString', 'road', 7], [4, 'Polygon', 'sidewalk', undefined],
  ]);
  assert.ok(Math.abs(featureSize(t.features[0]) - 64) < 1);
  assert.throws(() => normalizeTerritory({ type: 'Feature' }));
});

test('zonesForPhoto – tik nuotraukoje esantys ruožai, plotis pikseliais; aggregate – ruožo išvada', () => {
  const meta = { lat: 54.9, lon: 23.87, relAlt: 50, f35: 24, gimbalYaw: 0 };
  const W = 2000, H = 1500;
  const gsd = gsdOf(meta, W, H);
  const [la0, lo0] = pixelToLatLon(meta, W, H, 1000, 0);
  const [la1, lo1] = pixelToLatLon(meta, W, H, 1000, 1500);
  const terr = normalizeTerritory({ type: 'FeatureCollection', features: [
    { type: 'Feature', geometry: { type: 'LineString', coordinates: [[lo0, la0], [lo1, la1]] }, properties: { cls: 'road', width: 7 } },
    { type: 'Feature', geometry: { type: 'LineString', coordinates: [[lo0 + 0.01, la0], [lo1 + 0.01, la1]] }, properties: { cls: 'road' } },
  ] });
  const z = zonesForPhoto(terr, meta, W, H);
  assert.equal(z.length, 1);
  assert.equal(z[0].kind, 'line');
  assert.ok(Math.abs(z[0].pts[0][0] - 1000) < 0.2 && Math.abs(z[0].pts[0][1]) < 0.2 && Math.abs(z[0].w - 7 / gsd) < 0.2);
  const photos = [{ result: { zones: [{ id: 1, area_m2: 100, snow_m2: 2 }] } }, { result: { zones: [{ id: 1, area_m2: 100, snow_m2: 30 }] } }];
  const s = aggregate(terr, photos);
  assert.equal(s.get(1).state, 'partial');
  assert.equal(s.get(1).cleared, 84);
  assert.ok(!s.has(2));
  assert.match(territoryCsv(terr, s).split('\r\n')[2], /Nenufotografuota/);
  assert.equal(stateOf('sidewalk', 0.05, 10), 'ok');
  assert.equal(stateOf('road', 0.5, 1), 'none');
});

test('normalizeTerritory – savi ruožų id išlaikomi (rezultatai į juos rodo)', () => {
  const L = (id) => ({ type: 'Feature', id, geometry: { type: 'LineString', coordinates: [[23.87, 54.9], [23.871, 54.9]] }, properties: { cls: 'road', width: 7 } });
  const t2 = normalizeTerritory({ type: 'FeatureCollection', features: [L(5), L(5), L(2), L('x')] });
  assert.deepEqual(t2.features.map((f) => f.id), [5, 1, 2, 3]);
});

test('gimbalo kryptis drono atžvilgiu (Anzu): pirmyn–atgal skrydis neapverčia nuotraukų', async () => {
  const { headingOf, yawRelative } = await import('../src/snow/geo.js');
  // DJI: gimbalas nuo šiaurės, sutampa su dronu
  const dji = [{ yaw: 90, gimbalYaw: 90.4, gimbalPitch: -90 }, { yaw: -90, gimbalYaw: -89.6, gimbalPitch: -90 }];
  assert.equal(yawRelative(dji), false);
  assert.equal(headingOf(dji[1]), 270.4);
  // Anzu: gimbalas ~0 (drono atžvilgiu), dronas skrenda 12° ir 192°
  const anzu = [{ yaw: 12, gimbalYaw: 0, gimbalPitch: -90 }, { yaw: -168, gimbalYaw: 0.2, gimbalPitch: -90 }, { yaw: 12, gimbalYaw: 0, gimbalPitch: -90 }];
  assert.equal(yawRelative(anzu), true);
  for (const m of anzu) m.yawRel = true;
  assert.equal(headingOf(anzu[0]), 12);
  assert.ok(Math.abs(headingOf(anzu[1]) - 192.2) < 1e-9);
  // Dronas visą laiką į šiaurę, gimbalas 0 – neaišku, laikoma absoliučia (tas pats rezultatas)
  assert.equal(yawRelative([{ yaw: 1, gimbalYaw: 0 }, { yaw: 2, gimbalYaw: 0 }]), false);
  // Rankinis pasukimas
  assert.equal(headingOf({ ...anzu[0], rotFix: 180 }), 192);
});
