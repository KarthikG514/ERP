import time
from services.firebase_service import get_orders, get_department_config, update_stage, update_order, save_report

STAGE = "Inventory Check"

def run(order_id: str | None = None):
    orders = get_orders()
    results = []

    for oid, order in orders.items():
        if order_id and oid != order_id:
            continue
        if order.get("status") != STAGE:
            continue

        dept_cfg  = get_department_config("inventory")
        product   = order.get("product", "Widget A")
        quantity  = int(order.get("quantity", 1))

        material  = "cardboard" if "Phone" in product or "Box" in product else "mailers"
        available = int(dept_cfg.get(material, 0))
        required  = round(quantity * 1.5)
        
        submitted_data = order.get("progress", {}).get(STAGE, {}).get("data", {})
        completion = submitted_data.get("completion_pct", 0)

        # Automation logic: marked as delayed if shortage or extremely low completion (< 5%)
        shortage  = available < required
        if completion >= 100:
            delay = False
        else:
            delay = shortage or completion < 5

        context = (f"Product={product}, Material={material}, "
                   f"Required={required}, Available={available}, "
                   f"Shortage={shortage}, DeptCompletionPct={completion}%")
        
        if delay:
            ai_insight = f"AUTOMATION SYSTEM ALERT: Delay detected ({context}). Reason and image proof required from the department."
        else:
            ai_insight = f"AUTOMATION SYSTEM: On schedule ({context}). No delays detected."

        report = {
            "order_id": oid, "stage": STAGE, "delay": delay,
            "material": material, "required": required, "available": available,
            "ai_insight": ai_insight, "ts": time.time()
        }
        save_report("inventory_agent", report)
        update_stage(oid, STAGE, {"ai_insight": ai_insight, "predicted_delay": delay, "shortage": shortage})
        if not shortage:
            update_order(oid, {"ai_reports": {STAGE: report}})

        results.append(report)
    return results
