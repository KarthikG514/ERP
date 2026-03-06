import time
from services.firebase_service import get_orders, get_department_config, update_stage, update_order, save_report

STAGE = "Manufacturing"

def run(order_id: str | None = None):
    orders = get_orders()
    results = []

    for oid, order in orders.items():
        if order_id and oid != order_id:
            continue
        if order.get("status") != STAGE:
            continue

        dept_cfg = get_department_config("manufacturing")
        product  = order.get("product", "Widget A")
        quantity = int(order.get("quantity", 1))

        machine    = "m1" if product == "Widget A" else "m2"
        capacity   = int(dept_cfg.get(f"{machine}_capacity", 500))
        # Sum loads of all active manufacturing orders
        load = sum(
            int(o.get("quantity", 0))
            for o in orders.values()
            if o.get("status") == STAGE and (o.get("product") == "Widget A") == (machine == "m1")
        )
        overloaded = load > capacity

        submitted_data = order.get("progress", {}).get(STAGE, {}).get("data", {})
        completion = submitted_data.get("completion_pct", 0)

        # Automation logic: marked as delayed if overloaded or extremely low completion pct (< 5%)
        if completion >= 100:
            delay = False
        else:
            delay = overloaded or completion < 5

        context = (f"Machine={machine}, Capacity={capacity}, TotalLoad={load}, "
                   f"Overloaded={overloaded}, DeptCompletionPct={completion}%")
        
        if delay:
            ai_insight = f"AUTOMATION SYSTEM ALERT: Delay detected ({context}). Reason and image proof required from the department."
        else:
            ai_insight = f"AUTOMATION SYSTEM: On schedule ({context}). No delays detected."

        report = {
            "order_id": oid, "stage": STAGE, "delay": delay,
            "machine": machine, "capacity": capacity, "load": load,
            "ai_insight": ai_insight, "ts": time.time()
        }
        save_report("manufacturing_agent", report)
        update_stage(oid, STAGE, {"ai_insight": ai_insight, "predicted_delay": delay})
        if not overloaded:
            update_order(oid, {"ai_reports": {STAGE: report}})

        results.append(report)
    return results
