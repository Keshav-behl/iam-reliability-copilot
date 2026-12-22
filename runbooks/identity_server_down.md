# Identity server is down

Signs: The identity server (Keycloak) container is exited or missing. The identity server is NOT responding. Logins fail with HTTP 502 or 504 from the gateway. The database container is running and reachable.

Diagnosis: `identity_server_down`
Action: `restart_identity_server`

Notes: Keycloak needs up to a minute to start. Logins return once it is ready.
