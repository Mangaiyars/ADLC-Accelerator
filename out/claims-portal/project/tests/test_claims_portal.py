import pytest
from claims_portal.claims_portal import run

# US-2 / REQ-2

def test_view_claim_status_and_progress_logged_in_with_claims():
    """
    US-2 / REQ-2: Given I am logged into the portal and have submitted at least one claim when I access the claims status page then I see the current status and progress updates for each of my submitted claims
    """
    payload = {"user_id": "user_1"}
    result = run(payload)
    # Should return a dict with 'claims' key, which is a non-empty list for user_1
    assert isinstance(result, dict)
    assert "claims" in result
    claims = result["claims"]
    assert isinstance(claims, list)
    assert len(claims) == 2

    # Each claim should have claim_id, type, amount, status, progress
    for claim in claims:
        assert set(claim.keys()) == {"claim_id", "type", "amount", "status", "progress"}
        assert isinstance(claim["claim_id"], str)
        assert isinstance(claim["type"], str)
        assert isinstance(claim["amount"], (float, int))
        assert isinstance(claim["status"], str)
        assert isinstance(claim["progress"], list)
        for progress_update in claim["progress"]:
            assert set(progress_update.keys()) == {"step", "timestamp"}
            assert isinstance(progress_update["step"], str)
            assert isinstance(progress_update["timestamp"], str)
