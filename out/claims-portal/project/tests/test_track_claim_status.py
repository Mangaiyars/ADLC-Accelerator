import pytest
from unittest.mock import MagicMock, patch
from claims_portal.track_claim_status import run

@pytest.fixture
def mock_user():
    return {
        "id": 123,
        "username": "testuser",
        "is_logged_in": True
    }

@pytest.fixture
def mock_claim():
    return {
        "claim_id": "CLM456",
        "user_id": 123,
        "status": "In Review",
        "updates": [
            {"date": "2024-06-01", "message": "Claim submitted."},
            {"date": "2024-06-02", "message": "Claim assigned to adjuster."}
        ]
    }

def test_view_claim_status_and_updates_logged_in_user(monkeypatch, mock_user, mock_claim):
    # Patch authentication check
    monkeypatch.setattr("claims_portal.track_claim_status.is_user_logged_in", lambda user_id: True)
    # Patch claim fetching method
    monkeypatch.setattr("claims_portal.track_claim_status.get_claim_by_user", lambda user_id: mock_claim)

    # Simulate running the status tracking logic
    result = run(user_id=mock_user["id"])

    assert isinstance(result, dict)
    assert result["status"] == mock_claim["status"]
    assert result["updates"] == mock_claim["updates"]

def test_view_claim_status_unauthenticated_user(monkeypatch, mock_user):
    # Patch authentication check to fail
    monkeypatch.setattr("claims_portal.track_claim_status.is_user_logged_in", lambda user_id: False)
    # Patch claim fetching method to ensure it's not called (side effect)
    monkeypatch.setattr("claims_portal.track_claim_status.get_claim_by_user", lambda user_id: None)

    # Simulate running the status tracking logic
    result = run(user_id=mock_user["id"])

    assert result is None or result.get("error") == "User not authenticated"

def test_view_claim_status_no_registered_claim(monkeypatch, mock_user):
    # Patch authentication positive
    monkeypatch.setattr("claims_portal.track_claim_status.is_user_logged_in", lambda user_id: True)
    # Patch claim fetching method to return None (no claim)
    monkeypatch.setattr("claims_portal.track_claim_status.get_claim_by_user", lambda user_id: None)

    result = run(user_id=mock_user["id"])
    
    assert result is None or result.get("error") == "No claim found"
