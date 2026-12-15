"""Smoke test: python3 tests/test_api.py (starts the server on a temp dir)."""
import json, os, subprocess, sys, tempfile, time, urllib.request, http.cookiejar
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = tempfile.mkdtemp()
env = dict(os.environ, DATA_DIR=tmp, PORT="8199", INVITE_CODE="abc", QUIET="1")
p = subprocess.Popen([sys.executable, os.path.join(root, "server.py")], env=env)
time.sleep(1)
B = "http://127.0.0.1:8199/api"

def client():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

def call(op, method, path, body=None):
    req = urllib.request.Request(B + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with op.open(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())

try:
    a, b = client(), client()
    assert call(a, "POST", "/register", {"username": "vincent", "password": "secret1"})[0] == 403  # no invite
    assert call(a, "POST", "/register", {"username": "vincent", "password": "secret1", "invite": "abc"})[0] == 201
    assert call(b, "POST", "/register", {"username": "Vincent", "password": "secret1", "invite": "abc"})[0] == 409
    assert call(b, "POST", "/register", {"username": "friend", "password": "secret2", "invite": "abc"})[0] == 201
    ex = json.load(open(os.path.join(root, "examples", "vincent.json")))
    s, d = call(a, "POST", "/import", ex)
    assert s == 200 and len(d["areas"]) == 4 and len(d["courses"]) == 19, (s, d)
    s, d = call(b, "GET", "/data")
    assert d["courses"] == [] and d["areas"] == []                  # users are isolated
    cid = call(a, "GET", "/data")[1]["courses"][0]["id"]
    assert call(b, "DELETE", f"/courses/{cid}")[0] == 404          # can't touch other user's data
    s, d = call(b, "POST", "/areas", {"name": "Core", "required_credits": 60})
    aid = d["areas"][0]["id"]
    s, d = call(b, "POST", "/courses", {"area_id": aid, "name": "Macro", "credits": 6, "grade": "1,7"})
    assert s == 201 and d["courses"][0]["grade"] == 1.7
    assert call(b, "POST", "/courses", {"area_id": aid, "name": "X", "credits": 5, "grade": 0.5})[0] == 400
    s, exp = call(a, "GET", "/export")
    assert exp["areas"][3]["courses"][0]["credits"] == 30
    assert call(a, "POST", "/logout")[0] == 200
    assert call(a, "GET", "/data")[0] == 401
    assert call(a, "POST", "/login", {"username": "VINCENT", "password": "wrong"})[0] == 401
    assert call(a, "POST", "/login", {"username": "vincent", "password": "secret1"})[0] == 200
    print("all API tests passed")
finally:
    p.terminate()
