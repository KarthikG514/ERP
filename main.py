from fastapi import FastAPI, HTTPException, Body, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Optional, Dict, Any
import time, json, os, requests, datetime

from services.firebase_service import (
    create_order, get_orders, get_order, update_order,
    get_department_config, update_department_config,
    get_all_reports, update_stage
)
import agents.production_planning_agent as planning_agent
import agents.production_agent          as prod_agent
import agents.packing_agent             as pack_agent
import agents.delivery_agent             as dispatch_agent
import agents.root_agent                 as root_agent

# Load company mock data
_DATA_FILE = os.path.join(os.path.dirname(__file__), "data", "company_data.json")
with open(_DATA_FILE) as f:
    COMPANY_DATA = json.load(f)

# Pre-seed department configs from JSON on startup
def _seed_dept_configs():
    for dept in ["production", "inventory", "packing", "dispatch", "delivery"]:
        existing = get_department_config(dept)
        if not existing:
            update_department_config(dept, COMPANY_DATA.get(dept, {}))

_seed_dept_configs()

app = FastAPI(title="NexaForge AI ERP Monitor", version="4.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve uploaded images
os.makedirs("uploads", exist_ok=True)
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")

# ── Auth ──────────────────────────────────────────────────────────
USERS = {
    "root@erp.com":          {"password": "hackathon", "role": "root",          "name": "Root Administrator"},
    "production@erp.com":    {"password": "hackathon", "role": "production",    "name": "Arjun Sharma"},
    "manufacturing@erp.com": {"password": "hackathon", "role": "manufacturing", "name": "Manufacturing Team"},
    "packing@erp.com":       {"password": "hackathon", "role": "packing",       "name": "Ravi Krishnan"},
    "dispatch@erp.com":      {"password": "hackathon", "role": "dispatch",      "name": "Sneha Reddy"},
    "customer@erp.com":      {"password": "hackathon", "role": "customer",      "name": "Customer Portal"},
}

class LoginReq(BaseModel):
    email: str
    password: str

@app.post("/auth/login")
def login(req: LoginReq):
    user = USERS.get(req.email.lower().strip())
    if user and user["password"] == req.password:
        return {"status": "ok", "role": user["role"], "email": req.email,
                "name": user["name"], "token": f"token-{user['role']}"}
    raise HTTPException(401, "Invalid email or password. Use 'hackathon' as password.")

# ── Company data endpoint ─────────────────────────────────────────
@app.get("/company/data")
def get_company_data():
    return COMPANY_DATA

@app.get("/company/data/{dept}")
def get_dept_data(dept: str):
    if dept not in COMPANY_DATA:
        raise HTTPException(404, "Department not found")
    return COMPANY_DATA[dept]

# ── Orders ────────────────────────────────────────────────────────
class OrderCreate(BaseModel):
    product: str
    quantity: int
    customer: str

@app.post("/orders")
def api_create_order(body: OrderCreate):
    order = create_order(body.dict())
    if order:
        # Automatically run Production Planning prediction on new order
        try:
            planning_agent.run(order["order_id"], COMPANY_DATA)
        except Exception as e:
            print(f"Planning agent error on create: {e}")
        return order
    raise HTTPException(500, "Failed to create order")

@app.get("/orders")
def api_get_orders():
    return get_orders()

@app.get("/orders/{order_id}")
def api_get_order(order_id: str):
    o = get_order(order_id)
    if not o:
        raise HTTPException(404, "Order not found")
    return o

# ── Department config (read-only from JSON, no manual UI entry) ───
@app.get("/department/{dept}/config")
def get_dept_config(dept: str):
    return get_department_config(dept) or COMPANY_DATA.get(dept, {})

# ── Department Stage Submit (with optional image) ─────────────────
# New pipeline: Production Planning → Production → Packing → Dispatch → Completed
DEPT_STAGE_MAP = {
    "production":    "Production Planning",
    "manufacturing": "Production",
    "packing":       "Packing",
    "dispatch":      "Dispatch",
}
NEXT_STAGE = {
    "Production Planning": "Production",
    "Production":          "Packing",
    "Packing":             "Dispatch",
    "Dispatch":            "Completed",
}

@app.post("/department/{dept}/submit")
async def dept_submit(
    dept:           str,
    order_id:       str  = Form(...),
    completion_pct: int  = Form(...),
    approved:       bool = Form(False),
    delay_reason:   str  = Form(""),
    notes:          str  = Form(""),
    image:          Optional[UploadFile] = File(None),
):
    stage = DEPT_STAGE_MAP.get(dept)
    if not stage:
        raise HTTPException(400, f"Unknown department: {dept}")

    order = get_order(order_id)
    if not order:
        raise HTTPException(404, "Order not found")

    # Save image if uploaded
    image_url = ""
    if image and image.filename:
        ext = image.filename.rsplit(".", 1)[-1]
        fname = f"{order_id}_{dept}_{int(time.time())}.{ext}"
        fpath = os.path.join("uploads", fname)
        with open(fpath, "wb") as f:
            f.write(await image.read())
        image_url = f"/uploads/{fname}"

    # 1. Update stage with dept submission
    stage_update = {
        "completion": completion_pct,
        "notes": notes,
        "data": {"completion_pct": completion_pct},
        "status": "submitted",
    }
    if image_url:
        stage_update["image_url"] = image_url

    update_stage(order_id, stage, stage_update)

    # 2. Log delay reason if provided
    if delay_reason:
        order_update = {"delay_reason": delay_reason, "predicted_delay": True}
        if image_url:
            order_update["delay_image"] = image_url
        update_order(order_id, order_update)

        # Append to delay_alerts
        alert = {
            "stage": stage,
            "reason": delay_reason,
            "timestamp": time.time(),
            "image": image_url,
        }
        existing_alerts = order.get("delay_alerts", [])
        if isinstance(existing_alerts, list):
            existing_alerts.append(alert)
        else:
            existing_alerts = [alert]
        update_order(order_id, {"delay_alerts": existing_alerts})
        
        # Webhook for Delay
        try:
            o_data = get_order(order_id)
            webhook_payload = {
                "order_id": order_id,
                "customer_name": o_data.get("customer", "Unknown"),
                "ordered_date": datetime.datetime.fromtimestamp(o_data.get("created_at", time.time())).isoformat(),
                "delay_reason": delay_reason
            }
            requests.post("https://karthik5147.app.n8n.cloud/webhook/930ea94f-dba2-411b-9b0c-ef92ad7759ef", json=webhook_payload, timeout=5)
        except Exception as e:
            print(f"Webhook error: {e}")

    # 3. Set correct status for AI agent to pick up
    update_order(order_id, {"status": stage})

    # 4. Run AI agent
    runners = {
        "production":  planning_agent.run,
        "production2": prod_agent.run,
        "packing":     pack_agent.run,
        "dispatch":    dispatch_agent.run,
    }
    agent_results = runners[dept](order_id)
    delay     = agent_results[0]["delay"]     if agent_results else False
    ai_insight = agent_results[0].get("ai_insight", "") if agent_results else ""

    # 5. Advance or flag
    moved_to = stage
    if (approved or int(completion_pct) >= 100) and not delay:
        next_s = NEXT_STAGE.get(stage, "Completed")
        update_order(order_id, {"status": next_s, "predicted_delay": False})
        update_stage(order_id, stage, {"status": "approved", "completion": 100})
        moved_to = next_s
    elif delay:
        update_order(order_id, {"status": stage, "predicted_delay": True})
        update_stage(order_id, stage, {"predicted_delay": True})
    else:
        update_order(order_id, {"status": stage, "predicted_delay": False})

    return {
        "stage": stage,
        "delay_detected": delay,
        "agent_insight": ai_insight,
        "moved_to": moved_to,
        "image_uploaded": bool(image_url),
    }

# ── Order prediction endpoint ────────────────────────────────────
@app.get("/orders/{order_id}/prediction")
def api_get_prediction(order_id: str):
    """Return the delivery prediction and schedule for an order."""
    order = get_order(order_id)
    if not order:
        raise HTTPException(404, "Order not found")
    return {
        "delivery_date": order.get("delivery_date", ""),
        "delivery_timestamp": order.get("delivery_timestamp", 0),
        "predicted_total_days": order.get("predicted_total_days", 0),
        "department_estimates": order.get("department_estimates", {}),
        "schedule": order.get("schedule", []),
        "delay_alerts": order.get("delay_alerts", []),
    }

# ── Progress monitoring endpoint ─────────────────────────────────
@app.get("/orders/{order_id}/progress")
def api_get_progress(order_id: str):
    """Return progress data with threshold checks for all stages."""
    from services.workflow_engine import calculate_progress_threshold, PIPELINE_STAGES
    from datetime import datetime as dt

    order = get_order(order_id)
    if not order:
        raise HTTPException(404, "Order not found")

    delivery_ts = order.get("delivery_timestamp", 0)
    now = dt.now()

    remaining_days = 0
    if delivery_ts:
        delivery_dt = dt.fromtimestamp(delivery_ts)
        remaining_days = max((delivery_dt - now).days, 0)

    threshold = calculate_progress_threshold(remaining_days)

    stages_progress = []
    for stage in PIPELINE_STAGES:
        prog = order.get("progress", {}).get(stage, {})
        completion = int(prog.get("completion", prog.get("completion_pct", 0)))
        stages_progress.append({
            "stage": stage,
            "completion": completion,
            "status": prog.get("status", "pending"),
            "predicted_delay": prog.get("predicted_delay", False),
            "ai_insight": prog.get("ai_insight", ""),
        })

    return {
        "order_id": order_id,
        "current_status": order.get("status"),
        "remaining_days": remaining_days,
        "required_threshold": threshold,
        "delivery_date": order.get("delivery_date", ""),
        "stages": stages_progress,
    }

# ── Root Dashboard ────────────────────────────────────────────────
@app.get("/root/dashboard")
def api_root_dashboard():
    return root_agent.run()
