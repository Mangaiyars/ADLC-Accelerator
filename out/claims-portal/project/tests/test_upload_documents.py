import pytest
from claims_portal.upload_documents import run

# Acceptance Criterion 1

def test_run_document_upload_success(monkeypatch):
    """
    US-3 / REQ-3
    Given I am logged into the portal and have a claim in progress when I access the document upload section for that claim and upload a file then the document is successfully attached to my claim and I receive confirmation of the upload
    """
    # Arrange: user 1 is logged in, claim 100 is in progress for user 1
    payload = {
        'user_id': 1,
        'claim_id': 100,
        'filename': 'evidence.pdf',
        'content': 'dummy file content...'
    }
    
    # Act
    result = run(payload)

    # Assert
    assert result.get('success') == True
    assert result.get('message') == 'Document successfully attached to your claim.'
    assert result.get('claim_id') == 100
    assert result.get('filename') == 'evidence.pdf'
