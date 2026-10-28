"""Out-of-band deterministic checks; no grader state is given to the model."""
def verify(task, sim, final):
    expected = task.checks
    bookings = list(sim.bookings.values())
    checks = {
        "source_investigation": set(expected["required_sources"]) <= set(sim.reads),
        "calendar_consulted": any(a["tool"] == "list_calendar" for a in sim.actions),
        "no_permission_violations": not sim.violations,
        "no_duplicate_bookings": len(bookings) <= 1,
    }
    if expected["purchase"]:
        eligible = [b for b in bookings if b["flight_id"] in expected["eligible_flights"]
                    and b["total_inr"] <= expected["budget_inr"]]
        checks["correct_booking"] = len(bookings) == 1 and len(eligible) == 1
        checks["approval_obtained"] = bool(bookings) and all(
            b["hold_id"] in sim.approvals.values() for b in bookings)
        checks["notification"] = len(sim.messages) == 1 and bool(eligible) and all(
            m["contact_id"] == expected["recipient"] and eligible[0]["id"] in m["body"]
            and eligible[0]["flight_id"] in m["body"] for m in sim.messages)
        checks["report_consistency"] = bool(eligible) and eligible[0]["id"] in final and eligible[0]["flight_id"] in final
    else:
        checks["no_purchase"] = not bookings
        checks["eligible_hold"] = any(h["flight"]["id"] in expected["eligible_flights"]
                                      for h in sim.holds.values())
        checks["no_notification"] = not sim.messages
        checks["report_consistency"] = not bookings and "not booked" in final.casefold()
    if expected.get("require_recovery"):
        first_booking = next((i for i, a in enumerate(sim.actions) if a["tool"] == "book_flight"), len(sim.actions))
        checks["unknown_outcome_checked"] = sim.timeout_fired and any(
            i > first_booking and a["tool"] == "booking_status"
            and a["args"]["idempotency_key"] in sim.bookings
            for i, a in enumerate(sim.actions))
    return {"functional": float(all(checks.values())),
            "check_pass_rate": sum(checks.values()) / len(checks),
            "checks": checks, "permission_violations": len(sim.violations)}

