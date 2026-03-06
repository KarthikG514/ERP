import firebase_admin
from firebase_admin import credentials, db
import os, uuid, time
from dotenv import load_dotenv

load_dotenv()

is_mock = False
_mock = {
    "orders": {},
    "departments": {
        "production": {"capacity_per_day": 8000, "machine_status": "Online"},
        "inventory": {"cardboard": 15000, "mailers": 6500},
        "manufacturing": {"m1_capacity": 5000, "m2_capacity": 4000},
        "delivery": {"trucks_available": 5, "avg_delivery_days": 3}
    },
    "agent_reports": {}
}

def _init():
    global is_mock
    if firebase_admin._apps:
        return
    try:
        cred_file = os.getenv("FIREBASE_CREDENTIALS_FILE", "firebase_credentials.json")
        db_url = os.getenv("FIREBASE_DATABASE_URL", "")
        if os.path.exists(cred_file) and db_url:
            cred = credentials.Certificate(cred_file)
            firebase_admin.initialize_app(cred, {"databaseURL": db_url})
            print("Firebase initialized.")
        else:
            is_mock = True
            print("Mock mode: Firebase not configured.")
    except Exception as e:
        is_mock = True
        print(f"Firebase error, mock mode: {e}")

_init()

# ─────────────────────────── helpers ───────────────────────────
def _ref(path):
    return db.reference(path)

def _get(path, mock_default=None):
    if is_mock:
        parts = path.strip("/").split("/")
        node = _mock
        for p in parts:
            node = node.get(p, {}) if isinstance(node, dict) else {}
        return node if node else (mock_default or {})
    try:
        return _ref(path).get() or (mock_default or {})
    except Exception as e:
        print(f"GET {path} failed: {e}")
        return mock_default or {}

def _set(path, data):
    if is_mock:
        parts = path.strip("/").split("/")
        node = _mock
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = data
        return True
    try:
        _ref(path).set(data)
        return True
    except Exception as e:
        print(f"SET {path} failed: {e}")
        return False

def _update(path, data):
    if is_mock:
        parts = path.strip("/").split("/")
        node = _mock
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        target = node.get(parts[-1], {})
        if isinstance(target, dict):
            target.update(data)
            node[parts[-1]] = target
        else:
            node[parts[-1]] = data
        return True
    try:
        _ref(path).update(data)
        return True
    except Exception as e:
        print(f"UPDATE {path} failed: {e}")
        return False

def _push(path, data):
    if is_mock:
        parts = path.strip("/").split("/")
        node = _mock
        for p in parts:
            node = node.setdefault(p, {})
        new_id = str(uuid.uuid4())[:8]
        node[new_id] = data
        return new_id
    try:
        ref = _ref(path).push(data)
        return ref.key
    except Exception as e:
        print(f"PUSH {path} failed: {e}")
        return None

# ─────────────────────────── Orders ───────────────────────────
PIPELINE = ["Production Planning", "Production", "Packing", "Dispatch"]

def get_orders():
    return _get("orders")

def create_order(data):
    data.update({
        "created_at": time.time(),
        "status": "Production Planning",
        "progress": {
            "Production Planning": {"status": "pending", "completion": 0, "approved_by": "", "data": {}},
            "Production":          {"status": "pending", "completion": 0, "approved_by": "", "data": {}},
            "Packing":             {"status": "pending", "completion": 0, "approved_by": "", "data": {}},
            "Dispatch":            {"status": "pending", "completion": 0, "approved_by": "", "data": {}},
        },
        "predicted_delay": False,
        "delay_reason": "",
        "delivery_date": "",
        "delivery_timestamp": 0,
        "predicted_total_days": 0,
        "department_estimates": {},
        "schedule": [],
        "delay_alerts": [],
        "ai_reports": {}
    })
    oid = _push("orders", data)
    if oid:
        _update(f"orders/{oid}", {"order_id": oid})
        data["order_id"] = oid
        return data
    return None

def get_order(order_id):
    return _get(f"orders/{order_id}")

def update_order(order_id, data):
    return _update(f"orders/{order_id}", data)

def update_stage(order_id, stage, stage_data):
    """Update a stage's progress data, set completion% and status."""
    return _update(f"orders/{order_id}/progress/{stage}", stage_data)

# ─────────────────────────── Department ───────────────────────────
def get_department_config(dept):
    return _get(f"departments/{dept}")

def update_department_config(dept, data):
    return _update(f"departments/{dept}", data)

# ─────────────────────────── Agent Reports ───────────────────────
def save_report(agent_name, data):
    _push(f"agent_reports/{agent_name}", data)

def get_all_reports():
    return _get("agent_reports")
