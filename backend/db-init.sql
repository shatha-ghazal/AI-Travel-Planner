\set ON_ERROR_STOP on
\set VERBOSITY terse
\getenv app_password TRAVEL_POSTGRES_APP_PASSWORD

SET log_statement = 'none';
SET log_min_error_statement = 'panic';
CREATE ROLE ai_travel_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
CREATE DATABASE ai_travel_planner OWNER ai_travel_app;
REVOKE CONNECT, TEMPORARY ON DATABASE ai_travel_planner FROM PUBLIC;
CREATE DATABASE ai_travel_planner_test OWNER ai_travel_app;
REVOKE CONNECT, TEMPORARY ON DATABASE ai_travel_planner_test FROM PUBLIC;
