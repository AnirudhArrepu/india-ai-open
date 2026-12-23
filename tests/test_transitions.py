from tomato_live.services.transitions import NEXT


def test_lifecycle():
    assert NEXT["PLACED"] == {"ACCEPTED", "CANCELLED"}
    assert "READY" in NEXT["ACCEPTED"]
    assert "PICKED_UP" in NEXT["READY"]
    assert NEXT["PICKED_UP"] == {"DELIVERED"}
    assert not NEXT["DELIVERED"]
    assert not NEXT["CANCELLED"]
