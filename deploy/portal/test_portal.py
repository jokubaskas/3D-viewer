"""Portalo saugumo ir veikimo testai: python -m pytest deploy/portal/test_portal.py (reikia fastapi, httpx, pytest)."""
import importlib
import os
import sys
import tempfile
from pathlib import Path

import pytest

H = {"X-Atea": "1"}


@pytest.fixture()
def env(monkeypatch):
    d = tempfile.mkdtemp()
    monkeypatch.setenv("PORTAL_DATA", d)
    sys.path.insert(0, str(Path(__file__).parent))
    sys.modules.pop("app", None)
    app = importlib.import_module("app")
    from fastapi.testclient import TestClient

    def client():
        return TestClient(app.app, base_url="http://testserver")

    # Administratorius per CLI kvietimą
    with app.db() as con:
        uid = con.execute("INSERT INTO users(email,name,role,created) VALUES('admin@a.lt','Admin','admin',0)").lastrowid
        link = app.new_invite(con, uid)
    adm = client()
    tok = link.split("#invite=")[1]
    r = adm.post("/api/auth/invite", json={"token": tok, "password": "Labai-slaptas-1"}, headers=H)
    assert r.status_code == 200, r.text
    return app, client, adm


def make_client(adm, client, email, pw="Kliento-slaptas-1"):
    r = adm.post("/api/users", json={"email": email, "name": email, "role": "client"}, headers=H)
    assert r.status_code == 200, r.text
    c = client()
    tok = r.json()["invite"].split("#invite=")[1]
    assert c.post("/api/auth/invite", json={"token": tok, "password": pw}, headers=H).status_code == 200
    # Kvietimas vienkartinis
    assert c.post("/api/auth/invite", json={"token": tok, "password": pw}, headers=H).status_code == 404
    return r.json()["id"], c


def test_flow_and_isolation(env):
    app, client, adm = env
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    b_id, cb = make_client(adm, client, "b@klientas.lt")
    # Modelis klientui A
    it = adm.post("/api/items", json={"kind": "model", "title": "Objektas A", "clients": [a_id]}, headers=H).json()
    up = adm.put(f"/api/items/{it['id']}/files", params={"name": "../../etc/passwd"}, content=b"0123456789" * 100, headers=H)
    assert up.status_code == 200 and up.json()["name"] == "etc/passwd"  # kelias „nuvalytas“
    fid = up.json()["id"]
    # A mato, B – ne
    assert [x["id"] for x in ca.get("/api/items").json()] == [it["id"]]
    assert cb.get("/api/items").json() == []
    assert "meta" not in ca.get("/api/items").json()[0]
    url = f"/api/items/{it['id']}/files/{fid}/passwd"
    assert ca.get(url).status_code == 200
    assert cb.get(url).status_code == 404
    assert client().get(url).status_code == 401
    # Range (vaizdo įrašų peršokimas)
    r = ca.get(url, headers={"Range": "bytes=10-19"})
    assert r.status_code == 206 and r.content == b"0123456789"
    # Talpykla naršyklėje: antrą kartą – 304 be turinio; teisės tikrinamos ir tada
    r = ca.get(url)
    et = r.headers["etag"]
    assert "private" in r.headers["cache-control"] and "no-store" not in r.headers["cache-control"]
    r = ca.get(url, headers={"If-None-Match": et})
    assert r.status_code == 304 and r.content == b""
    assert cb.get(url, headers={"If-None-Match": et}).status_code == 404
    assert client().get(url, headers={"If-None-Match": et}).status_code == 401
    # OBJ atsisiunčiamas kaip tekstas (Cloudflare suspaudžia), bet ne atidaromas naršyklėje
    o = adm.put(f"/api/items/{it['id']}/files", params={"name": "m.obj"}, content=b"v 0 0 0\n" * 200, headers=H).json()
    r = ca.get(f"/api/items/{it['id']}/files/{o['id']}/m.obj?download=1")
    assert r.headers["content-type"].startswith("text/plain") and "attachment" in r.headers["content-disposition"]
    # Klientas negali keisti / kurti / matyti vartotojų
    assert ca.get("/api/users").status_code == 403
    assert ca.post("/api/items", json={"kind": "model", "title": "x"}, headers=H).status_code == 403
    assert ca.put(f"/api/items/{it['id']}/files", params={"name": "x"}, content=b"x", headers=H).status_code == 403
    assert ca.delete(f"/api/items/{it['id']}", headers=H).status_code == 403
    # CSRF: be antraštės keičiančios užklausos atmetamos
    assert adm.post("/api/items", json={"kind": "model", "title": "x"}).status_code == 403


def test_auth_check_rules(env):
    app, client, adm = env
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    s = adm.post("/api/items", json={"kind": "stream", "title": "Dronas", "meta": {"source": {"url": "rtsp://slaptas:pw@10.0.0.1/x"}}, "clients": [a_id]}, headers=H).json()
    p = adm.post("/api/items", json={"kind": "stream", "title": "Pushed", "meta": {"path": "drone"}, "clients": []}, headers=H).json()

    def chk(c, uri):
        return c.get("/api/auth/check", headers={"X-Original-URI": uri}).status_code

    for uri in ["/odm/info", "/splat/train", "/splat/files/aaaaaaaa-1111-2222-3333-444444444444/scene.spz", "/splat/files/aaaaaaaa-1111-2222-3333-444444444444/surface/odm_texturing/odm_textured_model_geo.glb", "/splat/surface", "/engine/task/list", "/engine/files/aaaaaaaa-1111-2222-3333-444444444444/odm_texturing/odm_textured_model_geo.glb", "/live/api/v3/paths/list", "/ai/train", "/ai/models/delete", "/ai/gallery", "/ai/gallery/delete", "/ai/gallery/img/0123456789abcdef.jpg", "/ai/gallery/options", "/ext/diab/atea.diab.app/x"]:
        assert chk(ca, uri) == 403, uri
        assert chk(adm, uri) == 204, uri
    assert chk(ca, f"/live/webrtc/item-{s['id']}/whep") == 204
    assert chk(ca, f"/live/hls/item-{s['id']}/index.m3u8") == 204
    assert chk(ca, "/live/hls/drone/index.m3u8") == 403  # nepriskirta
    assert chk(ca, f"/live/hls/item-{p['id']}/index.m3u8") == 403
    assert chk(ca, "/ai/detect") == 204
    assert chk(ca, "/ai/vehicle") == 204  # požymių atpažinimas – ir klientui; galerija – tik administratoriui
    for uri in ["/ai/gallery?x=1", "/ai/galleryx", "/ai/gallery/../vehicle"]:
        assert chk(ca, uri) == 403, uri
    # Keliai, kuriuos nginx normalizuoja kitaip nei jie atrodo – visada atmetami
    for uri in ["/ai/../odm/info", "/ai//train", "/ai/%74rain", "/ai/./train", "/ai/models/../models/delete",
                f"/live/hls/item-{s['id']}/../drone/index.m3u8", f"/live/hls/item-{s['id']}/%2e%2e/drone/x", "/ai/../live/api/v3/paths/list"]:
        assert chk(ca, uri) == 403, uri
    assert chk(ca, f"/live/hls/item-{s['id']}/index.m3u8?_HLS_msn=3&_HLS_part=1") == 204
    assert chk(client(), "/ai/detect") == 401
    # Klientui nerodomas šaltinio adresas su slaptažodžiu
    assert "rtsp://" not in ca.get("/api/items").text


def test_login_throttle_and_disable(env):
    app, client, adm = env
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    c = client()
    for _ in range(5):
        assert c.post("/api/auth/login", json={"email": "a@klientas.lt", "password": "blogas-slaptazodis"}, headers=H).status_code == 401
    r = c.post("/api/auth/login", json={"email": "a@klientas.lt", "password": "Kliento-slaptas-1"}, headers=H)
    assert r.status_code == 429  # užrakinta net su teisingu slaptažodžiu
    # Neegzistuojantis el. paštas – tas pats atsakymas
    assert client().post("/api/auth/login", json={"email": "nera@x.lt", "password": "kazkas-kazkas"}, headers=H).status_code == 401
    # Išjungtas klientas iškart atjungiamas
    assert ca.get("/api/me").status_code == 200
    assert adm.patch(f"/api/users/{a_id}", json={"disabled": True}, headers=H).status_code == 200
    assert ca.get("/api/me").status_code == 401
    # Silpnas slaptažodis atmetamas
    r = adm.post("/api/users", json={"email": "c@k.lt", "role": "client"}, headers=H).json()
    tok = r["invite"].split("#invite=")[1]
    assert client().post("/api/auth/invite", json={"token": tok, "password": "trumpas"}, headers=H).status_code == 400


def test_cookie_flags(env):
    app, client, adm = env
    c = client()
    r = c.post("/api/auth/login", json={"email": "admin@a.lt", "password": "Labai-slaptas-1"}, headers={**H, "X-Forwarded-Proto": "https"})
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=strict" in sc and "secure" in sc


def test_inline_types(env):
    app, client, adm = env
    it = adm.post("/api/items", json={"kind": "report", "title": "R"}, headers=H).json()
    h = adm.put(f"/api/items/{it['id']}/files", params={"name": "x.html"}, content=b"<script>alert(1)</script>", headers=H).json()
    p = adm.put(f"/api/items/{it['id']}/files", params={"name": "a.pdf"}, content=b"%PDF-1.4", headers=H).json()
    r = adm.get(f"/api/items/{it['id']}/files/{h['id']}/x.html")
    assert r.headers["content-disposition"].startswith("attachment") and r.headers["content-type"] == "application/octet-stream"
    r = adm.get(f"/api/items/{it['id']}/files/{p['id']}/a.pdf")
    assert r.headers["content-disposition"].startswith("inline") and r.headers["content-type"] == "application/pdf"


SQUARE = {"type": "Polygon", "coordinates": [[[23.9, 54.9], [23.901, 54.9], [23.901, 54.9006], [23.9, 54.9006], [23.9, 54.9]]]}


def test_orders_flow_and_isolation(env):
    app, client, adm = env
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    b_id, cb = make_client(adm, client, "b@klientas.lt")
    body = {"title": "Sandėlio aikštelė", "works": ["ortho", "volume", "nesamas"], "note": "Reikia tūrių", "geometry": SQUARE, "due": "2026-12-01", "contact": "+370 600 00000"}
    r = ca.post("/api/orders", json=body, headers=H)
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["works"] == ["ortho", "volume"] and o["status"] == "new"
    assert 4000 < o["area"] < 4400  # ~64 m × 67 m
    assert "client" not in o
    # Be X-Atea – atmesta; neteisinga geometrija / data / be darbų
    assert ca.post("/api/orders", json=body).status_code == 403
    assert ca.post("/api/orders", json={**body, "geometry": {"type": "Point", "coordinates": [1, 2]}}, headers=H).status_code == 400
    assert ca.post("/api/orders", json={**body, "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 1]]]}}, headers=H).status_code == 400
    assert ca.post("/api/orders", json={**body, "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [500, 1], [1, 2]]]}}, headers=H).status_code == 400
    assert ca.post("/api/orders", json={**body, "due": "rytoj"}, headers=H).status_code == 400
    assert ca.post("/api/orders", json={**body, "works": []}, headers=H).status_code == 400
    # B nemato A užsakymo ir negali jo keisti ar komentuoti
    assert cb.get("/api/orders").json() == []
    assert cb.get(f"/api/orders/{o['id']}").status_code == 404
    assert cb.patch(f"/api/orders/{o['id']}", json={"title": "x"}, headers=H).status_code == 404
    assert cb.post(f"/api/orders/{o['id']}/comments", json={"body": "x"}, headers=H).status_code == 404
    # Administratorius mato – neperskaitytas, su klientu
    lst = adm.get("/api/orders").json()
    assert len(lst) == 1 and lst[0]["unread"] and lst[0]["client"]["email"] == "a@klientas.lt"
    d = adm.get(f"/api/orders/{o['id']}").json()
    assert d["events"][0]["kind"] == "created"
    assert not adm.get("/api/orders").json()[0]["unread"]
    # Klientas: kol naujas – gali keisti; būsenos keisti negali (išskyrus atšaukimą)
    assert ca.patch(f"/api/orders/{o['id']}", json={"note": "Ir 3D", "works": ["ortho", "model3d"]}, headers=H).json()["works"] == ["ortho", "model3d"]
    assert ca.patch(f"/api/orders/{o['id']}", json={"status": "done"}, headers=H).status_code == 403
    assert ca.patch(f"/api/orders/{o['id']}", json={"price": "1 €", "admin_note": "x"}, headers=H).json()["price"] == ""
    # Admin priima, suplanuoja, nurodo kainą; klientas mato pakeitimą kaip neperskaitytą
    r = adm.patch(f"/api/orders/{o['id']}", json={"status": "accepted", "planned": "2026-11-20", "price": "450 € + PVM"}, headers=H)
    assert r.status_code == 200 and r.json()["status"] == "accepted"
    assert adm.patch(f"/api/orders/{o['id']}", json={"status": "kitas"}, headers=H).status_code == 400
    assert ca.get("/api/orders").json()[0]["unread"]
    assert ca.patch(f"/api/orders/{o['id']}", json={"note": "keičiu"}, headers=H).status_code == 400  # priimto keisti negalima
    # Žinutės abiem kryptimis
    assert ca.post(f"/api/orders/{o['id']}/comments", json={"body": "  "}, headers=H).status_code == 400
    ca.post(f"/api/orders/{o['id']}/comments", json={"body": "Ar galima anksčiau?"}, headers=H)
    d = adm.post(f"/api/orders/{o['id']}/comments", json={"body": "Taip, 18 d."}, headers=H).json()
    kinds = [(e["kind"], e["who"]) for e in d["events"]]
    assert ("comment", "client") in kinds and ("comment", "admin") in kinds and ("status", "admin") in kinds
    # Rezultatai: pridėtas modelis automatiškai priskiriamas užsakymo klientui (ir tik jam)
    it = adm.post("/api/items", json={"kind": "model", "title": "Rezultatas"}, headers=H).json()
    adm.patch(f"/api/orders/{o['id']}", json={"items": [it["id"], 99999], "status": "done"}, headers=H)
    assert [x["id"] for x in ca.get("/api/items").json()] == [it["id"]]
    assert cb.get("/api/items").json() == []
    assert ca.get(f"/api/orders/{o['id']}").json()["items"] == [{"id": it["id"], "kind": "model", "title": "Rezultatas"}]
    # Užbaigto atšaukti negalima; trinti – tik administratorius
    assert ca.patch(f"/api/orders/{o['id']}", json={"status": "cancelled"}, headers=H).status_code == 400
    assert ca.delete(f"/api/orders/{o['id']}", headers=H).status_code == 403
    assert adm.delete(f"/api/orders/{o['id']}", headers=H).status_code == 200
    assert ca.get("/api/orders").json() == []


def test_orders_admin_for_client_and_cancel(env):
    app, client, adm = env
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    body = {"title": "Telefonu", "works": ["inspection"], "geometry": SQUARE}
    assert adm.post("/api/orders", json=body, headers=H).status_code == 400  # be kliento
    o = adm.post("/api/orders", json={**body, "client_id": a_id}, headers=H).json()
    assert o["client"]["id"] == a_id
    assert ca.get("/api/orders").json()[0]["id"] == o["id"]
    assert ca.patch(f"/api/orders/{o['id']}", json={"status": "cancelled"}, headers=H).json()["status"] == "cancelled"
    # Išjungtas klientas nebepasiekia
    adm.patch(f"/api/users/{a_id}", json={"disabled": True}, headers=H)
    assert ca.get("/api/orders").status_code == 401


def test_ortho_items_range_and_orders(env):
    app, client, adm = env
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    b_id, cb = make_client(adm, client, "b@klientas.lt")
    it = adm.post("/api/items", json={"kind": "ortho", "title": "Aikštelės ortofoto"}, headers=H).json()
    data = bytes(range(256)) * 400
    f = adm.put(f"/api/items/{it['id']}/files", params={"name": "ortofoto.tif"}, content=data, headers=H).json()
    # Priskiriama per užsakymo rezultatus – tik užsakymo klientui
    o = ca.post("/api/orders", json={"title": "Ortofoto", "works": ["ortho"], "geometry": SQUARE}, headers=H).json()
    adm.patch(f"/api/orders/{o['id']}", json={"items": [it["id"]], "status": "done"}, headers=H)
    assert [x["kind"] for x in ca.get("/api/items").json()] == ["ortho"]
    assert cb.get("/api/items").json() == []
    assert ca.get(f"/api/orders/{o['id']}").json()["items"][0]["kind"] == "ortho"
    # Peržiūra skaito failą dalimis (HTTP Range); TIFF naršyklėje neatidaromas kaip puslapis
    url = f"/api/items/{it['id']}/files/{f['id']}/ortofoto.tif"
    r = ca.get(url, headers={"Range": "bytes=100-199"})
    assert r.status_code == 206 and r.content == data[100:200]
    assert r.headers["content-type"] == "application/octet-stream"
    assert cb.get(url, headers={"Range": "bytes=0-9"}).status_code == 404


def test_relay_push_and_auth(env, monkeypatch):
    app, client, adm = env
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    b_id, cb = make_client(adm, client, "b@klientas.lt")
    calls = []

    class FakeProc:
        def __init__(self, cmd, **kw):
            calls.append(cmd)

        def poll(self):
            return None

    monkeypatch.setattr(app, "RELAY_ON", True)
    monkeypatch.setattr(app, "RELAY_HOST", "2.29.109.25")
    monkeypatch.setattr(app, "RELAY_KEY", "slaptas123")
    monkeypatch.setattr(app.subprocess, "Popen", FakeProc)
    it = adm.post("/api/items", json={"kind": "stream", "title": "Dronas", "clients": [a_id], "meta": {"path": "drone1"}}, headers=H).json()
    # Be relay=1 (vietinis žiūrovas) – į VPS nesiunčiama
    assert ca.post(f"/api/items/{it['id']}/play", headers=H).json() == {"path": "drone1", "relay": False}
    assert calls == []
    # Iš interneto – vienas ffmpeg procesas; pakartotinis kvietimas (kas 25 s) naujo nepaleidžia
    assert ca.post(f"/api/items/{it['id']}/play?relay=1", headers=H).json() == {"path": "drone1", "relay": True}
    assert ca.post(f"/api/items/{it['id']}/play?relay=1", headers=H).json()["relay"] is True
    assert len(calls) == 1
    cmd = calls[0]
    assert cmd[0] == "ffmpeg" and "rtsp://mediamtx:8554/drone1" in cmd and "rtsps://relay:slaptas123@2.29.109.25:8322/drone1" in cmd
    # Kitas klientas – nei transliacijos, nei persiuntimo
    assert cb.post(f"/api/items/{it['id']}/play?relay=1", headers=H).status_code == 404
    # nginx prieigos tikrinimas /live/relay/: tik priskirtam klientui
    chk = lambda c, uri: c.get("/api/auth/check", headers={"X-Original-URI": uri}).status_code  # noqa: E731
    assert chk(ca, "/live/relay/drone1/whep") == 204
    assert chk(cb, "/live/relay/drone1/whep") == 403
    assert chk(ca, "/live/relay/kitas/whep") == 403
    assert chk(ca, "/live/relay/../odm/x") == 403


def test_ingest_paths_from_relay(env, monkeypatch):
    """Išorinė transliacija (drono bazinė stotis → VPS): kelias pasiima VPS srautą RTSPS su sertifikato tikrinimu;
    jau sukurtas kelias nekuriamas iš naujo."""
    app = env[0]
    calls, paths = [], {}

    def fake_mtx(path, body=None, method="GET"):
        calls.append((method, path))
        name = path.rsplit("/", 1)[-1]
        if method == "GET":
            if name not in paths:
                raise OSError("404")
            return paths[name]
        paths[name] = body
        return None

    monkeypatch.setattr(app, "mtx", fake_mtx)
    monkeypatch.setattr(app, "RELAY_ON", True)
    monkeypatch.setattr(app, "RELAY_HOST", "2.29.109.25")
    monkeypatch.setattr(app, "RELAY_KEY", "slaptas123")
    monkeypatch.setattr(app, "RELAY_FINGERPRINT", "ab" * 32)
    monkeypatch.setattr(app, "RELAY_INGEST", ["dbox"])
    assert app.ingest_sync() == 1
    conf = paths["dbox"]
    assert conf["source"] == "rtsps://relay:slaptas123@2.29.109.25:8322/in_dbox"
    assert conf["sourceFingerprint"] == "ab" * 32 and conf["sourceOnDemand"] is True
    assert ("POST", "config/paths/add/dbox") in calls
    # Antrą kartą – nieko nekeičia
    assert app.ingest_sync() == 0
    # Be persiuntėjo – nieko
    monkeypatch.setattr(app, "RELAY_ON", False)
    assert app.ingest_sync() == 0


def test_chunked_upload_resume(env):
    app, client, adm = env
    it = adm.post("/api/items", json={"kind": "recording", "title": "Skrydis"}, headers=H).json()
    data = bytes(range(256)) * 4000  # ~1 MB
    url = f"/api/items/{it['id']}/files"
    q = lambda off: {"name": "skrydis.webm", "upload": "ab" * 16, "offset": off, "total": len(data)}  # noqa: E731
    r = adm.put(url, params=q(0), content=data[:300000], headers=H)
    assert r.json() == {"have": 300000, "done": False}
    # Dalis ne iš eilės (pvz. pakartota po nutrūkimo) – serveris praneša, nuo kur tęsti
    r = adm.put(url, params=q(500000), content=data[500000:600000], headers=H)
    assert r.status_code == 409 and r.json()["have"] == 300000
    assert adm.put(url, params=q(300000), content=data[300000:800000], headers=H).json()["have"] == 800000
    f = adm.put(url, params=q(800000), content=data[800000:], headers=H).json()
    assert f["name"] == "skrydis.webm" and f["size"] == len(data)
    items = adm.get("/api/items").json()
    assert items[0]["files"][0]["size"] == len(data)
    got = adm.get(f"/api/items/{it['id']}/files/{f['id']}/skrydis.webm?download=1").content
    assert got == data
    # Per daug duomenų, neteisingas ID – atmetama
    assert adm.put(url, params={**q(0), "upload": "../x"}, content=b"x", headers=H).status_code == 400
    r = adm.put(url, params={**q(0), "upload": "cd" * 16, "total": 3}, content=b"12345", headers=H)
    assert r.status_code == 400
    # Nebaigtas įkėlimas pašalinamas kartu su įrašu
    adm.put(url, params={**q(0), "upload": "ef" * 16}, content=b"123", headers=H)
    assert list((app.FILES / str(it["id"])).glob(".part-*"))
    adm.delete(f"/api/items/{it['id']}", headers=H)
    assert not list((app.FILES / str(it["id"])).glob(".part-*"))
    # Klientas įkelti negali
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    it2 = adm.post("/api/items", json={"kind": "recording", "title": "x", "clients": [a_id]}, headers=H).json()
    assert ca.put(f"/api/items/{it2['id']}/files", params={**q(0)}, content=b"1", headers=H).status_code == 403


def test_video_normalized_after_upload(env, tmp_path):
    import shutil
    import subprocess
    import time as _t

    if not shutil.which("ffmpeg"):
        pytest.skip("nėra ffmpeg")
    app, client, adm = env
    # Fragmentuotas MP4 – kaip naršyklės MediaRecorder (moov be trukmės, duomenys fragmentais)
    src = tmp_path / "rec.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10", "-t", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-movflags", "frag_keyframe+empty_moov", str(src)], check=True)
    it = adm.post("/api/items", json={"kind": "recording", "title": "Skrydis"}, headers=H).json()
    f = adm.put(f"/api/items/{it['id']}/files", params={"name": "rec.mp4"}, content=src.read_bytes(), headers=H).json()
    for _ in range(100):
        with app.db() as con:
            if con.execute("SELECT 1 FROM media_ok WHERE file_id=?", (f["id"],)).fetchone():
                break
        _t.sleep(0.1)
    out = tmp_path / "back.mp4"
    out.write_bytes(adm.get(f"/api/items/{it['id']}/files/{f['id']}/rec.mp4?download=1").content)
    data = out.read_bytes()
    assert data.find(b"moov") < data.find(b"mdat")  # „faststart“: rodyklė pradžioje
    assert b"moof" not in data  # nebe fragmentuotas
    dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout
    assert abs(float(dur) - 3) < 0.3
    assert adm.get("/api/items").json()[0]["files"][0]["size"] == len(data)


def test_docks(env):
    app, client, adm = env
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    assert ca.get("/api/docks").json() == []
    assert client().get("/api/docks").status_code == 401
    d = [{"name": "DBOX Kaunas", "lat": 54.89, "lon": 23.92, "radius": 8000}]
    # Keisti gali tik administratorius (ir tik su X-Atea)
    assert ca.put("/api/docks", json=d, headers=H).status_code == 403
    assert adm.put("/api/docks", json=d).status_code == 403
    r = adm.put("/api/docks", json=d, headers=H)
    assert r.status_code == 200 and r.json()[0]["radius"] == 8000
    assert ca.get("/api/docks").json()[0]["name"] == "DBOX Kaunas"
    # Neteisingi duomenys
    for bad in ([{"lat": 95, "lon": 1, "radius": 1000}], [{"lat": 1, "lon": 1, "radius": 5}], [{"lat": "x", "lon": 1, "radius": 1000}], {"a": 1}):
        assert adm.put("/api/docks", json=bad, headers=H).status_code == 400
    assert adm.put("/api/docks", json=[], headers=H).json() == []


def test_backup_and_restore(env, tmp_path, monkeypatch):
    app, client, adm = env
    monkeypatch.setattr(app, "BACKUP", tmp_path)
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    o = ca.post("/api/orders", json={"title": "Aikštelė", "works": ["ortho"], "geometry": SQUARE, "due": "2026-12-01"}, headers=H).json()
    ca.post(f"/api/orders/{o['id']}/comments", json={"body": "Labas"}, headers=H)
    it = adm.post("/api/items", json={"kind": "report", "title": "Ataskaita", "clients": [a_id]}, headers=H).json()
    f = adm.put(f"/api/items/{it['id']}/files", params={"name": "a.zip"}, content=b"PK" * 500, headers=H).json()
    first = app.backup("test")
    assert first and (tmp_path / "files").is_dir()
    # „Nelaimė“: ištrinti užsakymas ir failas
    assert adm.delete(f"/api/orders/{o['id']}", headers=H).status_code == 200
    assert adm.delete(f"/api/items/{it['id']}", headers=H).status_code == 200
    app.backup("po")
    assert list((tmp_path / "deleted").rglob("*")), "ištrintas failas perkeltas į deleted/, ne pašalintas"
    app.restore(first.name.removeprefix("portal-").removesuffix(".db"))
    # Po atkūrimo – užsakymas su istorija, failas ir prieiga vėl veikia
    got = ca.get(f"/api/orders/{o['id']}").json()
    assert got["title"] == "Aikštelė" and any(e.get("body") == "Labas" for e in got["events"])
    assert ca.get(f"/api/items/{it['id']}/files/{f['id']}/a.zip").content == b"PK" * 500
    assert any("pries-atkurima" in p.name for p in app.backup_snapshots())


def test_mail_notifications(env, monkeypatch):
    app, client, adm = env
    sent = []
    monkeypatch.setenv("PORTAL_NO_BG", "1")
    monkeypatch.setattr(app, "MAIL_ON", True)
    monkeypatch.setattr(app, "SMTP_FROM", "noreply@atea.test")
    monkeypatch.setattr(app, "_deliver", lambda m: sent.append(m))
    # Kvietimas išsiunčiamas el. paštu
    r = adm.post("/api/users", json={"email": "k@klientas.lt", "name": "Klientas", "role": "client"}, headers=H)
    assert r.json()["mailed"] is True and sent[-1]["To"] == "k@klientas.lt" and "Kvietimas" in sent[-1]["Subject"]
    tok = r.json()["invite"].split("#invite=")[1]
    assert tok in sent[-1].get_body(("plain",)).get_content()
    c = client()
    c.post("/api/auth/invite", json={"token": tok, "password": "Kliento-slaptas-1"}, headers=H)
    cid = r.json()["id"]
    # Pamiršau slaptažodį: nežinomas el. paštas – tas pats atsakymas, laiško nėra
    n = len(sent)
    assert client().post("/api/auth/forgot", json={"email": "nera@x.lt"}, headers=H).json() == {"ok": True, "mail": True}
    assert len(sent) == n
    assert client().post("/api/auth/forgot", json={"email": "k@klientas.lt"}, headers=H).status_code == 200
    assert "Slaptažodžio keitimas" in sent[-1]["Subject"]
    reset = sent[-1].get_body(("plain",)).get_content().split("#invite=")[1].split()[0]
    assert client().get(f"/api/auth/invite?token={reset}").status_code == 200
    # Nauji duomenys klientui (tik naujai priskirtiems)
    it = adm.post("/api/items", json={"kind": "model", "title": "Sandėlis", "clients": [cid]}, headers=H).json()
    assert "Nauji duomenys: Sandėlis" in sent[-1]["Subject"]
    n = len(sent)
    adm.patch(f"/api/items/{it['id']}", json={"clients": [cid]}, headers=H)
    assert len(sent) == n
    # Užsakymas: kliento – administratoriams; administratoriaus pakeitimas ir žinutė – klientui
    o = c.post("/api/orders", json={"title": "Aikštelė", "works": ["ortho"], "geometry": SQUARE, "due": "2026-12-01"}, headers=H).json()
    assert sent[-1]["To"] == "admin@a.lt" and f"#order={o['id']}" in sent[-1].get_body(("plain",)).get_content()
    adm.patch(f"/api/orders/{o['id']}", json={"status": "accepted", "price": "450 €"}, headers=H)
    body = sent[-1].get_body(("plain",)).get_content()
    assert sent[-1]["To"] == "k@klientas.lt" and "priimtas" in body and "450 €" in body
    adm.post(f"/api/orders/{o['id']}/comments", json={"body": "Atvyksime pirmadienį"}, headers=H)
    assert "Atvyksime pirmadienį" in sent[-1].get_body(("plain",)).get_content()
    # Klientas išjungia pranešimus – užsakymų laiškų nebėra
    assert c.patch("/api/me", json={"notify": False}, headers=H).json()["notify"] is False
    n = len(sent)
    adm.post(f"/api/orders/{o['id']}/comments", json={"body": "Dar viena žinutė"}, headers=H)
    assert len(sent) == n
    # Be SMTP – nesiunčiama, mailed=False
    monkeypatch.setattr(app, "MAIL_ON", False)
    assert adm.post("/api/users", json={"email": "b@klientas.lt", "role": "client"}, headers=H).json()["mailed"] is False


def test_totp_rfc6238_vector(env):
    app, _, _ = env
    # RFC 6238 A priedas (SHA-1, raktas „12345678901234567890“): T = 59 s → 94287082 (8 sk.) → 6 sk. „287082“
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert app.totp_code(secret, 59 // 30) == "287082"
    assert app.totp_check(secret, "287 082", 0, now=59) == 1
    assert app.totp_check(secret, "287082", 1, now=59) is None          # jau panaudotas
    assert app.totp_check(secret, "000000", 0, now=59) is None


def test_mfa_login_flow(env):
    app, client, adm = env
    r = adm.post("/api/me/mfa/setup", json={"password": "blogas"}, headers=H)
    assert r.status_code == 400
    r = adm.post("/api/me/mfa/setup", json={"password": "Labai-slaptas-1"}, headers=H)
    secret = r.json()["secret"]
    assert r.json()["uri"].startswith("otpauth://totp/") and "secret=" + secret in r.json()["uri"]
    assert adm.post("/api/me/mfa/enable", json={"code": "123456"}, headers=H).status_code == 400
    import time
    st = int(time.time() // 30)
    me = adm.post("/api/me/mfa/enable", json={"code": app.totp_code(secret, st)}, headers=H)
    assert me.status_code == 200 and me.json()["mfa"] is True
    # Prisijungimas: be kodo – prašoma kodo; blogas kodas – ne; tas pats (panaudotas) kodas – ne; kitas – taip
    c = client()
    r = c.post("/api/auth/login", json={"email": "admin@a.lt", "password": "Labai-slaptas-1"}, headers=H)
    assert r.status_code == 401 and r.json()["mfa"] is True and "atea_sess" not in r.cookies
    r = c.post("/api/auth/login", json={"email": "admin@a.lt", "password": "Labai-slaptas-1", "code": "000000"}, headers=H)
    assert r.status_code == 401 and c.get("/api/me").status_code == 401
    r = c.post("/api/auth/login", json={"email": "admin@a.lt", "password": "Labai-slaptas-1", "code": app.totp_code(secret, st)}, headers=H)
    assert r.status_code == 401   # įjungimo kodas jau panaudotas
    r = c.post("/api/auth/login", json={"email": "admin@a.lt", "password": "Labai-slaptas-1", "code": app.totp_code(secret, st + 1)}, headers=H)
    assert r.status_code == 200 and c.get("/api/me").json()["mfa"] is True
    # Blogas slaptažodis su geru kodu – ne (kodas neatskleidžia slaptažodžio)
    r = client().post("/api/auth/login", json={"email": "admin@a.lt", "password": "blogas-slapt", "code": app.totp_code(secret, st)}, headers=H)
    assert r.status_code == 401 and "mfa" not in r.json()
    # Sesija, kurioje įjungta, lieka (kitos – atjungtos)
    assert adm.get("/api/me").status_code == 200
    # Išjungimas – reikia slaptažodžio ir naujo kodo
    assert c.post("/api/me/mfa/disable", json={"password": "Labai-slaptas-1", "code": "111111"}, headers=H).status_code == 400
    with app.db() as con:
        con.execute("UPDATE users SET totp_last=0 WHERE email='admin@a.lt'")
    r = c.post("/api/me/mfa/disable", json={"password": "Labai-slaptas-1", "code": app.totp_code(secret, st)}, headers=H)
    assert r.status_code == 200 and r.json()["mfa"] is False
    acts = [a["action"] for a in c.get("/api/audit").json()]
    assert "mfa_enable" in acts and "mfa_disable" in acts and "login_fail_mfa" in acts


def test_audit_admin_downloads_and_access(env):
    app, client, adm = env
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    it = adm.post("/api/items", json={"kind": "model", "title": "M", "clients": [a_id]}, headers=H).json()
    fid = adm.put(f"/api/items/{it['id']}/files", params={"name": "m.glb"}, content=b"x" * 10, headers=H).json()["id"]
    assert adm.get(f"/api/items/{it['id']}/files/{fid}/m.glb").status_code == 200
    u = "/odm/files/aaaaaaaa-1111-2222-3333-444444444444/odm_orthophoto/odm_orthophoto.tif"
    for _ in range(3):   # daliniai skaitymai – žurnale vieną kartą
        assert adm.get("/api/auth/check", headers={"X-Original-URI": u}).status_code == 204
    assert adm.get("/api/auth/check", headers={"X-Original-URI": "/odm/task/list"}).status_code == 204
    log = adm.get("/api/audit").json()
    assert [x["detail"] for x in log if x["action"] == "admin_download"] == [u]
    assert any(x["action"] == "file_get" and x["email"] == "admin@a.lt" for x in log)
    # Klientas žurnalo nemato
    assert ca.get("/api/audit").status_code == 403


def test_inspection_items_isolation(env):
    """Kelių valymo patikra: matoma tik administratoriui ir priskirtam klientui; AI analizė – tik administratoriui."""
    app, client, adm = env
    a_id, ca = make_client(adm, client, "a@klientas.lt")
    b_id, cb = make_client(adm, client, "b@klientas.lt")
    it = adm.post("/api/items", json={"kind": "inspection", "title": "Patikra", "clients": [a_id]}, headers=H).json()
    j = adm.put(f"/api/items/{it['id']}/files", params={"name": "inspection.json"}, content=b'{"version":1,"photos":[]}', headers=H).json()
    assert [x["kind"] for x in ca.get("/api/items").json()] == ["inspection"]
    assert cb.get("/api/items").json() == []
    url = f"/api/items/{it['id']}/files/{j['id']}/inspection.json"
    assert ca.get(url).status_code == 200 and cb.get(url).status_code == 404 and client().get(url).status_code == 401

    def chk(c, uri):
        return c.get("/api/auth/check", headers={"X-Original-URI": uri}).status_code

    for uri in ["/ai/snow", "/ai/streets", "/ai/snow/labels", "/ai/snow/labels/" + "a" * 64, "/ai/snow/status"]:
        assert chk(ca, uri) == 403, uri
        assert chk(adm, uri) == 204, uri
