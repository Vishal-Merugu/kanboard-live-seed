# Seeds a fresh Kanboard over its JSON-RPC API and the web login form.
import json, os, time, random, base64, hashlib, re, sys
import urllib.request, urllib.parse, urllib.error, http.cookiejar

BASE = os.environ.get("BASE", "http://kanboard")
APP_TOKEN = os.environ["APP_TOKEN"]
OUT = os.environ.get("OUT", "/out")
random.seed(20261127)
AUTH = "Basic " + base64.b64encode(("jsonrpc:%s" % APP_TOKEN).encode()).decode()

def rpc(method, **params):
    body = json.dumps({"jsonrpc": "2.0", "method": method, "id": 1, "params": params}).encode()
    req = urllib.request.Request(BASE + "/jsonrpc.php", data=body, headers={"Content-Type": "application/json", "Authorization": AUTH})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read().decode())
    if d.get("error"):
        raise RuntimeError("%s: %s" % (method, d["error"]))
    return d["result"]

for i in range(120):
    try:
        urllib.request.urlopen(BASE + "/healthcheck.php", timeout=5).read(); break
    except Exception:
        time.sleep(1)
else:
    sys.exit("kanboard not reachable")

seed = {"users": {}, "projects": [], "tasks": {}, "comments": {}, "subtasks": {}, "files": {}, "overdue": {}}
people = [("alice", "Alice Archer", "app-user"), ("bob", "Bob Baker", "app-user"),
          ("carol", "Carol Chen", "app-manager"), ("loadbot", "Load Client", "app-user")]
for u, name, role in people:
    pw = "pw-%s-%06x" % (u, random.getrandbits(24))
    uid = rpc("createUser", username=u, password=pw, name=name, email="%s@example.test" % u, role=role)
    assert uid, u
    seed["users"][u] = {"id": uid, "password": pw, "email": "%s@example.test" % u}

pnames = ["Platform Migration", "Customer Portal", "Data Pipeline", "Office Moves"]
for pn in pnames:
    pid = rpc("createProject", name=pn, description="Seeded project %s" % pn, owner_id=1)
    seed["projects"].append(pid)
    for u in ("alice", "bob", "carol", "loadbot"):
        rpc("addProjectUser", project_id=pid, user_id=seed["users"][u]["id"], role="project-member")

humans = ["alice", "bob", "carol"]
words = "invoice deploy review backlog refactor audit rollout cleanup design budget sync".split()
for pid in seed["projects"]:
    cols = rpc("getColumns", project_id=pid)
    for n in range(100):
        owner = random.choice(humans)
        title = "%s %s #%d" % (random.choice(words).title(), random.choice(words), n)
        tid = rpc("createTask", project_id=pid, title=title, description="Seed task %d in project %d" % (n, pid),
                  owner_id=seed["users"][owner]["id"], creator_id=seed["users"][owner]["id"],
                  column_id=random.choice(cols)["id"], color_id=random.choice(["yellow", "blue", "green", "red"]),
                  tags=random.sample(words, 2), score=random.randint(0, 8))
        seed["tasks"][str(tid)] = {"title": title, "project_id": pid}
# overdue tasks, all in the first project
p0 = seed["projects"][0]
for owner, k in (("alice", 3), ("bob", 2)):
    for n in range(k):
        title = "Overdue %s item %d" % (owner, n)
        tid = rpc("createTask", project_id=p0, title=title, owner_id=seed["users"][owner]["id"],
                  creator_id=seed["users"][owner]["id"], date_due="2026-01-%02d 09:00" % (10 + n))
        seed["tasks"][str(tid)] = {"title": title, "project_id": p0}
        seed["overdue"][str(tid)] = owner
task_ids = [int(t) for t in seed["tasks"] if t not in seed["overdue"]]
for tid in random.sample(task_ids, 60):
    rpc("closeTask", task_id=tid)
for n in range(250):
    tid = random.choice(task_ids); u = random.choice(humans)
    content = "Seed comment %d by %s" % (n, u)
    cid = rpc("createComment", task_id=tid, user_id=seed["users"][u]["id"], content=content)
    seed["comments"][str(cid)] = {"task_id": tid, "content": content}
for n in range(60):
    tid = random.choice(task_ids)
    title = "Subtask %d" % n
    sid = rpc("createSubtask", task_id=tid, title=title, user_id=seed["users"][random.choice(humans)]["id"], status=random.randint(0, 2))
    seed["subtasks"][str(sid)] = {"task_id": tid, "title": title}
for n in range(30):
    tid = random.choice(task_ids)
    blob = os.urandom(random.randint(1024, 16384))
    name = "seed-file-%02d.bin" % n
    fid = rpc("createTaskFile", project_id=seed["tasks"][str(tid)]["project_id"], task_id=tid, filename=name,
              blob=base64.b64encode(blob).decode(), creator_id=seed["users"]["carol"]["id"])
    seed["files"][str(fid)] = {"task_id": tid, "name": name, "sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob)}

# browser sessions
os.makedirs(OUT + "/sessions", exist_ok=True)
for u in ("alice", "bob", "carol"):
    jar = http.cookiejar.MozillaCookieJar(OUT + "/sessions/%s.cookies" % u)
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    html = op.open(BASE + "/login", timeout=20).read().decode()
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    action = re.search(r'<form method="post" action="([^"]+)"', html).group(1)
    data = urllib.parse.urlencode({"csrf_token": m.group(1), "username": u, "password": seed["users"][u]["password"]}).encode()
    op.open(BASE + action, data=data, timeout=20).read()
    page = op.open(BASE + "/?controller=DashboardController&action=show", timeout=20)
    body = page.read().decode()
    assert "/logout" in body and 'name="password"' not in body, "login failed for %s" % u
    jar.save(ignore_discard=True, ignore_expires=True)
    seed["users"][u]["session_cookie_file"] = "sessions/%s.cookies" % u

seed["seeded_at"] = time.time()
with open(OUT + "/seed.json", "w") as f:
    json.dump(seed, f, indent=1, sort_keys=True)
print("seeded: %d tasks, %d comments, %d subtasks, %d files" % (len(seed["tasks"]), len(seed["comments"]), len(seed["subtasks"]), len(seed["files"])))
