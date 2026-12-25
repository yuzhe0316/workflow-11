"""Check real sealed packages without touching a user's delivery or starting a second HTTP port."""
from email.message import Message
from unittest.mock import patch
from hashlib import sha256


def check_preview(engine, run):
    from workflow.showcase import Showcase
    manager = Showcase()
    run_id = run["id"]
    digest = run["package"]["sha256"]
    info = engine.get_run(run_id)
    manager.describe(info)
    if run["variant"] == "rest":
        assert "preview_app" not in info
        assert manager.start(engine, run_id, digest)[0] == 409
        return
    assert info["preview_app"]["title"] == run["title"], run["title"]
    assert manager.start(engine, run_id, "0"*64)[0] == 409
    bad = b"not the approved package"
    with patch.object(engine, "package_bytes", return_value=(bad, "bad.zip")):
        assert manager.start(engine, run_id, digest)[0] == 409
    domain = info["preview_app"]["domain"]
    headers = Message()
    headers["X-User"] = "admin" if domain == "registry" else "alice"

    def open_session():
        status, data = manager.start(engine, run_id, digest)
        assert status == 200, data
        key = data["session"]
        html = manager.asset(key, "index.html")[0]
        assert b'./app.js' in html and b'./style.css' in html
        assert key.encode() in manager.asset(key, "app.js")[0]
        assert not manager.asset(key, "../backend/server.py")
        return key

    def get(key):
        return manager.request("GET", key+"/dashboard", headers, {})

    try:
        first, second = open_session(), open_session()
        assert first != second
        if domain == "finance":
            assert get(first)[0] == 403
            headers["X-Finance-Role"] = "finance"
        status, page = get(first)
        assert status == 200, page
        if domain in ("reservation", "marketplace"):
            row = page["resources"][0]
            payload = dict(resource_id=row["id"], slot=row["slots"][0]["id"])
            assert manager.request("POST", first+"/bookings", headers, payload)[0] == 201
            assert manager.request("POST", first+"/bookings", headers, payload)[0] == 409
            assert len(get(first)[1]["bookings"]) == 1
            assert not get(second)[1]["bookings"]
        if domain == "finance":
            assert manager.request("POST", first+"/claims", headers, {})[0] == 403
            headers.replace_header("X-Finance-Role", "teacher")
            assert manager.request("POST", first+"/claims", headers, {})[0] == 400
        assert manager.request("POST", first+"/close", headers, {})[0] == 200
        assert get(first)[0] == 410 and not manager.asset(first, "index.html")
        assert get(second)[0] == 200
    finally:
        manager.close()
    assert get(second)[0] == 410 and not manager.sessions
    assert sha256(engine.package_bytes(run_id)[0]).hexdigest() == digest
    print("PASS isolated preview", domain, flush=True)
