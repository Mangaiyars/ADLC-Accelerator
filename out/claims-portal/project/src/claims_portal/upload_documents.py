import threading
from typing import Dict, List, Any, Optional

# In-memory storage
_USERS = {1: {'username': 'customer1'}}
_CLAIMS = {100: {'user_id': 1, 'status': 'in_progress'}}
_DOCUMENTS: Dict[int, List[Dict[str, Any]]] = {}
_LOCK = threading.Lock()

# Helper validation functions
def _validate_payload(payload: Optional[dict]) -> Optional[dict]:
    if payload is None:
        return {'error': 'Missing payload'}
    user_id = payload.get('user_id')
    claim_id = payload.get('claim_id')
    filename = payload.get('filename')
    content = payload.get('content')
    if not isinstance(user_id, int):
        return {'error': 'Missing or invalid user_id'}
    if not isinstance(claim_id, int):
        return {'error': 'Missing or invalid claim_id'}
    if not isinstance(filename, str) or not filename.strip():
        return {'error': 'Missing or invalid filename'}
    if not isinstance(content, str) or not content.strip():
        return {'error': 'Missing or invalid content'}
    return None

def _is_user_logged_in(user_id: int) -> bool:
    return user_id in _USERS

def _get_claim(claim_id: int) -> Optional[dict]:
    return _CLAIMS.get(claim_id)

def _is_claim_in_progress(claim: dict, user_id: int) -> bool:
    return claim.get('user_id') == user_id and claim.get('status') == 'in_progress'

def _attach_document(claim_id: int, user_id: int, filename: str, content: str) -> None:
    with _LOCK:
        if claim_id not in _DOCUMENTS:
            _DOCUMENTS[claim_id] = []
        _DOCUMENTS[claim_id].append({
            'user_id': user_id,
            'filename': filename,
            'content': content
        })

def run(payload: dict | None = None) -> dict:
    """
    Upload a document for a claim.
    Payload:
      - user_id: int
      - claim_id: int
      - filename: str
      - content: str
    Returns a dict with confirmation or error.
    """
    # Validate input
    validation_error = _validate_payload(payload)
    if validation_error:
        return validation_error
    user_id = payload['user_id']
    claim_id = payload['claim_id']
    filename = payload['filename']
    content = payload['content']

    # Check login
    if not _is_user_logged_in(user_id):
        return {'error': 'User not logged in'}

    claim = _get_claim(claim_id)
    if claim is None:
        return {'error': 'Claim not found'}
    if not _is_claim_in_progress(claim, user_id):
        return {'error': 'Claim not in progress or not owned by user'}

    _attach_document(claim_id, user_id, filename, content)
    return {
        'success': True,
        'message': 'Document successfully attached to your claim.',
        'claim_id': claim_id,
        'filename': filename
    }
