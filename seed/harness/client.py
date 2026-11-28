# Continuous write client. Every attempt is recorded in the ledger, one JSON object per line.
# ok=true means the service acknowledged the write and returned the new object id.
import json, os, time, random, base64, hashlib, urllib.request, urllib.error, sys

URL = os.environ.get("TARGET_URL", "http://kanboard/jsonrpc.php")
USER = os.environ["API_USER"]
TOKEN = os.environ["API_TOKEN"]
LEDGER = os.environ.get("LEDGER", "/ledger/ledger.jsonl")
STATE = os.environ.get("STATE", "/ledger/client-state.json")
INTERVAL = float(os.environ.get("INTERVAL", "0.4"))
PROJECTS = [int(x) for x in os.environ["PROJECT_IDS"].split(",")]
AUTH = "Basic " + base64.b64encode(("%s:%s" % (USER, TOKEN)).encode()).decode()

def call(method, params):
    body = json.dumps({"jsonrpc": "2.0", "method": method, "id": 1, "params": params}).encode()
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json", "Authorization": AUTH})
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.loads(r.read().decode())
    if "error" in data and data["error"]:
        raise RuntimeError("rpc error: %s" % data["error"])
    return data.get("result")

state = {"seq": 0, "run": 0}
if os.path.exists(STATE):
    try:
        state = json.load(open(STATE))
    except Exception:
        pass
state["run"] = state.get("run", 0) + 1
my_tasks = []  # (task_id, project_id) acknowledged in this run
ledger = open(LEDGER, "a", buffering=1)

def record(entry):
    ledger.write(json.dumps(entry, sort_keys=True) + "\n")
    ledger.flush()
    os.fsync(ledger.fileno())

while True:
    state["seq"] += 1
    seq = state["seq"]
    r = random.random()
    entry = {"seq": seq, "run": state["run"]}
    try:
        if r < 0.70 or not my_tasks:
            pid = random.choice(PROJECTS)
            title = "load-%d-%d-%06x" % (state["run"], seq, random.getrandbits(24))
            entry.update(op="task", project_id=pid, title=title)
            entry["t0"] = time.time()
            res = call("createTask", {"project_id": pid, "title": title, "description": "written by client seq %d" % seq})
        elif r < 0.90:
            tid, pid = random.choice(my_tasks[-200:])
            content = "comment seq %d %06x" % (seq, random.getrandbits(24))
            entry.update(op="comment", task_id=tid, content=content)
            entry["t0"] = time.time()
            res = call("createComment", {"task_id": tid, "user_id": int(os.environ["API_USER_ID"]), "content": content})
        else:
            tid, pid = random.choice(my_tasks[-200:])
            blob = os.urandom(random.randint(512, 4096))
            name = "att-%d-%d.bin" % (state["run"], seq)
            entry.update(op="file", task_id=tid, project_id=pid, filename=name, sha256=hashlib.sha256(blob).hexdigest(), size=len(blob))
            entry["t0"] = time.time()
            res = call("createTaskFile", {"project_id": pid, "task_id": tid, "filename": name, "blob": base64.b64encode(blob).decode()})
        entry["t1"] = time.time()
        if isinstance(res, int) and not isinstance(res, bool) and res > 0:
            entry.update(ok=True, id=res)
            if entry["op"] == "task":
                my_tasks.append((res, entry["project_id"]))
        else:
            entry.update(ok=False, err="unexpected result %r" % (res,))
    except Exception as e:
        entry["t1"] = time.time()
        entry.update(ok=False, err=str(e)[:200])
    entry.setdefault("t0", entry["t1"])
    record(entry)
    if seq % 20 == 0:
        with open(STATE + ".tmp", "w") as f:
            json.dump(state, f)
        os.replace(STATE + ".tmp", STATE)
    time.sleep(INTERVAL)
