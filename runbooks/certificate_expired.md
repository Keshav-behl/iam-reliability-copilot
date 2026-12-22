# TLS certificate has expired

Signs: The TLS certificate is EXPIRED. Logins fail with CERTIFICATE_VERIFY_FAILED, certificate has expired. All containers are running and the database is reachable.

Diagnosis: `certificate_expired`
Action: `renew_certificate`

Notes: The gateway loads the new certificate without dropping connections.
