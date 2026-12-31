-- =====================================================================
-- LAB 8a - singular test: no earthquake happened in the future
-- A singular test is a SELECT that returns the BAD rows.
-- 0 rows returned -> test passes. Any row -> test fails.
--
-- Return the rows of {{ ref('fct_earthquakes') }} whose event_time is
-- later than now. Hint: DuckDB  now()  /  current_timestamp
--
-- Try it: break it on purpose (e.g. compare with now() - interval 10 years),
-- watch it fail, then put it back.
-- =====================================================================

SELECT *
FROM {{ ref('fct_earthquakes') }}
WHERE event_time > CURRENT_TIMESTAMP