-- Non-destructive, repeatable provisioning. No application table privileges.
\getenv monitor_password MONITOR_PASSWORD
SELECT 'CREATE ROLE studio_monitor LOGIN' WHERE NOT EXISTS (
    SELECT FROM pg_roles WHERE rolname = 'studio_monitor'
) \gexec
SELECT format('ALTER ROLE studio_monitor PASSWORD %L', :'monitor_password') \gexec
GRANT pg_monitor TO studio_monitor;
SELECT format('GRANT CONNECT ON DATABASE %I TO studio_monitor', current_database()) \gexec
