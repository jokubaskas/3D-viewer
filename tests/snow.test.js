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
