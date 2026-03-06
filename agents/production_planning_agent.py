"""
Production Planning Agent
─────────────────────────
Responsible for predicting delivery timelines when a new order enters the pipeline.

Algorithm:
  1. Read company operational data (JSON)
  2. Calculate production_days = quantity / production_rate_per_day
  3. Calculate packing_days    = quantity / packing_rate_per_day
  4. Calculate dispatch_days   = quantity / dispatch_capacity_per_day
  5. total_days = production_days + packing_days + dispatch_days
  6. delivery_date = order_created_date + total_days
  7. Save prediction to database
"""

import time
from services.firebase_service import (
    get_orders, get_order, update_stage, update_order, save_report,
)
from services.workflow_engine import (
    predict_delivery_date, build_order_schedule, detect_delay,
)

STAGE = "Production Planning"


def run(order_id: str | None = None, company_data: dict | None = None):
    """
    Analyse all/one Production Planning stage orders.

    For each order in this stage:
      • Run the delivery-date prediction algorithm
      • Build department schedule
      • Check for immediate bottleneck signals
      • Store prediction to database
      • Generate agent report
    """
    from main import COMPANY_DATA  # deferred import to avoid circular
    if company_data is None:
        company_data = COMPANY_DATA

    orders = get_orders()
    results = []

    for oid, order in orders.items():
        if order_id and oid != order_id:
            continue
        if order.get("status") != STAGE:
            continue

        product  = order.get("product", "Unknown")
        quantity = int(order.get("quantity", 1))
        created  = order.get("created_at", time.time())

        # ── Step 1-6: Run prediction algorithm ──
        prediction = predict_delivery_date(
            order_id=oid,
            product=product,
            quantity=quantity,
            company_data=company_data,
            order_created_at=created,
        )

        # ── Build schedule ──
        schedule = build_order_schedule(prediction)

        # ── Check for immediate bottleneck signals ──
        prod_cfg = company_data.get("production", {})
        machine_status = prod_cfg.get("machine_status", "Online").lower()
        workers = int(prod_cfg.get("workers", prod_cfg.get("workers_on_shift", 10)))

        bottleneck = False
        bottleneck_reasons = []

        if machine_status == "offline":
            bottleneck = True
            bottleneck_reasons.append("Machine breakdown")
        if workers < 5:
            bottleneck = True
            bottleneck_reasons.append("Worker shortage")
        if prediction["total_days"] > 30:
            bottleneck = True
            bottleneck_reasons.append("Extremely long lead time")

        # ── Submitted completion from UI ──
        submitted_data = order.get("progress", {}).get(STAGE, {}).get("data", {})
        completion = submitted_data.get("completion_pct", 0)

        # Planning stage delay: bottleneck or extremely low start
        if completion >= 100:
            delay = False
        else:
            delay = bottleneck or (completion < 2)

        # ── Build context summary ──
        context = (
            f"Qty={quantity}, "
            f"ProdDays={prediction['production_days']}, "
            f"PackDays={prediction['packing_days']}, "
            f"DispatchDays={prediction['dispatch_days']}, "
            f"TotalDays={prediction['total_days']}, "
            f"DeliveryDate={prediction['delivery_date']}, "
            f"Machine={machine_status}, Workers={workers}, "
            f"Completion={completion}%"
        )

        if delay:
            reasons_str = ", ".join(bottleneck_reasons) if bottleneck_reasons else "Slow start"
            ai_insight = (
                f"AUTOMATION ALERT: Delay detected in planning ({context}). "
                f"Bottleneck: {reasons_str}. "
                f"Image proof required from department."
            )
        else:
            ai_insight = (
                f"AUTOMATION: Planning complete ({context}). "
                f"Schedule mapped. Ready to advance to Production."
            )

        # ── Step 7: Save prediction to database ──
        report = {
            "order_id": oid,
            "stage": STAGE,
            "delay": delay,
            "prediction": prediction,
            "schedule": schedule,
            "bottleneck": bottleneck,
            "bottleneck_reasons": bottleneck_reasons,
            "completion_pct": completion,
            "ai_insight": ai_insight,
            "ts": time.time(),
        }
        save_report("production_planning_agent", report)

        # Update stage data
        stage_update = {
            "ai_insight": ai_insight,
            "predicted_delay": delay,
            "required_days": prediction["total_days"],
            "delivery_date": prediction["delivery_date"],
            "delivery_timestamp": prediction["delivery_timestamp"],
            "schedule": schedule,
        }
        update_stage(oid, STAGE, stage_update)

        # Save prediction at order level for downstream departments
        order_update = {
            "predicted_total_days": prediction["total_days"],
            "delivery_date": prediction["delivery_date"],
            "delivery_timestamp": prediction["delivery_timestamp"],
            "department_estimates": prediction["department_estimates"],
            "schedule": schedule,
        }
        if not delay:
            order_update["ai_reports"] = {STAGE: report}
        update_order(oid, order_update)

        results.append(report)

    return results
