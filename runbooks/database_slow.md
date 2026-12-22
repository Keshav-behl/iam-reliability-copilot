# Database connection is slow

Signs: Logins are slow (more than one second) or time out, but all containers are running. The database is reachable, but one query takes hundreds of milliseconds. A normal query takes under 10 ms.

Diagnosis: `database_slow`
Action: `reset_database_connection`

Notes: Do not restart the database. The network path is slow, not the database.
