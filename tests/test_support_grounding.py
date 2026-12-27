from tomato_live.services.support import grounded_answer


def test_support_does_not_claim_an_unrecorded_delay_cause():
    answer = grounded_answer({"status": "READY", "payment_status": "SUCCEEDED",
                              "rider_assigned": False, "eta_minutes": None})
    assert "READY" in answer
    assert "estimate is currently unavailable" in answer
    assert "No verified cause" in answer


def test_support_uses_actual_eta():
    answer = grounded_answer({"status": "PICKED_UP", "payment_status": "SUCCEEDED",
                              "rider_assigned": True, "eta_minutes": 7})
    assert "7 minutes" in answer
