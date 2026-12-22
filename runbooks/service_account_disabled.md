# Service account is disabled

Signs: The service account is DISABLED. Logins fail quickly with HTTP 401. Logs show client_disabled. All containers are running.

Diagnosis: `service_account_disabled`
Action: `enable_service_account`

Notes: Rotating the secret does not help. Enabling an account needs approval.
