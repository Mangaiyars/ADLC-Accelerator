# Security baseline

## Authentication and registration
Use the corporate identity provider with OIDC. User registration requires email verification. Passwords are never stored by application code. Sessions use short-lived tokens with refresh.

## Secrets and data protection
Secrets come from a managed vault, never from source control. Personal data is encrypted at rest and in transit. Log identifiers, never personal data or credentials.

## Audit
Security-relevant actions (login, claim changes, document access) emit audit events with actor, action, target and timestamp.
