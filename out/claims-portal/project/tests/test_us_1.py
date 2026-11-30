from claims_portal.us_1 import run


def test_us_1_happy_path():
    """US-1 / REQ-1"""
    assert run()["status"] == "ok"
