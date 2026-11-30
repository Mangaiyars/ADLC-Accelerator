from typing import Dict, List, Optional, Any, Union

# In-memory store for user claims
_USERS = {
    # user_id: list of claims
    'user_1': [
        {
            'claim_id': 'CLAIM001',
            'type': 'Auto',
            'amount': 3500.00,
            'status': 'Processing',
            'progress': [
                {'step': 'Submitted', 'timestamp': '2024-06-01T09:35:00'},
                {'step': 'In Review', 'timestamp': '2024-06-02T10:15:00'},
            ],
        },
        {
            'claim_id': 'CLAIM002',
            'type': 'Home',
            'amount': 1200.00,
            'status': 'Completed',
            'progress': [
                {'step': 'Submitted', 'timestamp': '2024-06-05T14:12:00'},
                {'step': 'In Review', 'timestamp': '2024-06-06T09:45:00'},
                {'step': 'Completed', 'timestamp': '2024-06-07T17:33:00'},
            ],
        },
    ],
    'user_2': [],  # No claims submitted
}

def _validate_payload(payload: Any) -> Optional[Dict[str, str]]:
    if not isinstance(payload, dict):
        return {"error": "Payload must be a dictionary."}
    if 'user_id' not in payload:
        return {"error": "Missing required field: user_id."}
    if not isinstance(payload['user_id'], str) or not payload['user_id']:
        return {"error": "user_id must be a non-empty string."}
    return None

def _get_claims_for_user(user_id: str) -> List[Dict[str, Any]]:
    return _USERS.get(user_id, [])

def run(payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Returns status and progress for each submitted claim of the logged in user.
    :param payload: dict with key 'user_id'
    :return: dict with 'claims': list of claims, or {'error': str}
    """
    if payload is None:
        return {"error": "Payload required."}
    err = _validate_payload(payload)
    if err:
        return err

    user_id = payload['user_id']
    claims = _get_claims_for_user(user_id)
    if not claims:
        return {"error": "No submitted claims found for user."}

    result_claims = []
    for claim in claims:
        result_claims.append({
            "claim_id": claim["claim_id"],
            "type": claim["type"],
            "amount": claim["amount"],
            "status": claim["status"],
            "progress": claim["progress"],
        })
    return {"claims": result_claims}
