# Database is down

Signs: The database (Postgres) container is exited. The database is NOT reachable. The identity server is still running but is NOT ready, and logins fail with HTTP 500 or time out.

Diagnosis: `database_down`
Action: `restart_database`

Notes: The identity server reconnects by itself. Do not restart it. Restarting the database needs approval.
