# API standards

## REST conventions
All services expose versioned REST APIs under /v1. Use plural nouns, JSON bodies, and RFC 7807 problem details for errors. Document every endpoint in OpenAPI before implementation (spec first).

## Pagination and idempotency
List endpoints are cursor-paginated. Mutating endpoints accept an Idempotency-Key header so client retries are safe.

## Document upload
File upload endpoints must stream to object storage, enforce a size limit, validate content type, and virus-scan before the document becomes visible to users.
