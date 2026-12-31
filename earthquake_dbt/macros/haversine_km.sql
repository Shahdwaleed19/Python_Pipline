{#
=====================================================================
LAB 6 - haversine_km macro
Returns the great-circle distance in km between two points.
A macro is a Jinja function: it returns SQL TEXT that dbt pastes into
the model where you call it, e.g.

    {{ haversine_km('e.latitude', 'e.longitude', 30.04, 31.24) }}

Formula (R = 6371 km, all angles in radians):
    a = sin^2(dlat / 2) + cos(lat1) * cos(lat2) * sin^2(dlon / 2)
    d = 2 * R * asin(sqrt(a))

Hints
  - DuckDB: radians(), sin(), cos(), asin(), sqrt(), pow()
  - The arguments are pasted as text, so wrap each one in ( ) inside
    the formula: ({{ lat1 }})

Done when:
  dbt show --profiles-dir . --inline "select {{ haversine_km(30.04, 31.24, 31.20, 29.92) }} as km"
  shows ~ 180 (Cairo -> Alexandria).
=====================================================================
#}

{% macro haversine_km(lat1, lon1, lat2, lon2) %}

    2 * 6371 * asin(
        sqrt(
            pow(sin(radians(({{ lat2 }}) - ({{ lat1 }})) / 2), 2)
            +
            cos(radians(({{ lat1 }})))
            *
            cos(radians(({{ lat2 }})))
            *
            pow(sin(radians(({{ lon2 }}) - ({{ lon1 }})) / 2), 2)
        )
    )

{% endmacro %}