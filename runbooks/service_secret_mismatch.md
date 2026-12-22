# Service-account secret does not match

Signs: Logins fail quickly with HTTP 401 and invalid client credentials. The service account is enabled. Logs show invalid_client_credentials. All containers are running.

Diagnosis: `service_secret_mismatch`
Action: `rotate_service_secret`

Notes: This sets a new secret in Keycloak and in the application together. It needs approval.
