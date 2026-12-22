{# Small wrappers for the few places where DuckDB and BigQuery SQL differ. #}

{% macro parse_local_ts(col) %}{{ return(adapter.dispatch('parse_local_ts')(col)) }}{% endmacro %}
{% macro duckdb__parse_local_ts(col) %}try_cast({{ col }} as timestamp){% endmacro %}
{% macro bigquery__parse_local_ts(col) %}safe_cast({{ col }} as datetime){% endmacro %}

{% macro to_float(col) %}{{ return(adapter.dispatch('to_float')(col)) }}{% endmacro %}
{% macro duckdb__to_float(col) %}try_cast({{ col }} as double){% endmacro %}
{% macro bigquery__to_float(col) %}safe_cast({{ col }} as float64){% endmacro %}

{% macro month_start(col) %}{{ return(adapter.dispatch('month_start')(col)) }}{% endmacro %}
{% macro duckdb__month_start(col) %}cast(date_trunc('month', {{ col }}) as date){% endmacro %}
{% macro bigquery__month_start(col) %}date_trunc(cast({{ col }} as date), month){% endmacro %}

{% macro seconds_between(a, b) %}{{ return(adapter.dispatch('seconds_between')(a, b)) }}{% endmacro %}
{% macro duckdb__seconds_between(a, b) %}date_diff('second', {{ a }}, {{ b }}){% endmacro %}
{% macro bigquery__seconds_between(a, b) %}datetime_diff({{ b }}, {{ a }}, second){% endmacro %}

{% macro add_hours(ts, n) %}{{ return(adapter.dispatch('add_hours')(ts, n)) }}{% endmacro %}
{% macro duckdb__add_hours(ts, n) %}({{ ts }} + interval ({{ n }}) hour){% endmacro %}
{% macro bigquery__add_hours(ts, n) %}datetime_add({{ ts }}, interval {{ n }} hour){% endmacro %}

{% macro add_months(d, n) %}{{ return(adapter.dispatch('add_months')(d, n)) }}{% endmacro %}
{% macro duckdb__add_months(d, n) %}cast({{ d }} + interval ({{ n }}) month as date){% endmacro %}
{% macro bigquery__add_months(d, n) %}date_add({{ d }}, interval {{ n }} month){% endmacro %}

{% macro add_days(d, n) %}{{ return(adapter.dispatch('add_days')(d, n)) }}{% endmacro %}
{% macro duckdb__add_days(d, n) %}cast({{ d }} + interval ({{ n }}) day as date){% endmacro %}
{% macro bigquery__add_days(d, n) %}date_add({{ d }}, interval {{ n }} day){% endmacro %}

{# 1 = Monday ... 7 = Sunday #}
{% macro iso_weekday(d) %}{{ return(adapter.dispatch('iso_weekday')(d)) }}{% endmacro %}
{% macro duckdb__iso_weekday(d) %}isodow({{ d }}){% endmacro %}
{% macro bigquery__iso_weekday(d) %}(mod(extract(dayofweek from {{ d }}) + 5, 7) + 1){% endmacro %}

{% macro median(col) %}{{ return(adapter.dispatch('median')(col)) }}{% endmacro %}
{% macro duckdb__median(col) %}median({{ col }}){% endmacro %}
{% macro bigquery__median(col) %}approx_quantiles({{ col }}, 100)[offset(50)]{% endmacro %}

{% macro keep_alnum(col) %}{{ return(adapter.dispatch('keep_alnum')(col)) }}{% endmacro %}
{% macro duckdb__keep_alnum(col) %}regexp_replace({{ col }}, '[^a-z0-9]+', '', 'g'){% endmacro %}
{% macro bigquery__keep_alnum(col) %}regexp_replace({{ col }}, r'[^a-z0-9]+', ''){% endmacro %}

{# Local wall-clock time <-> UTC, both without a zone attached. #}
{% macro to_utc(ts, tz) %}{{ return(adapter.dispatch('to_utc')(ts, tz)) }}{% endmacro %}
{% macro duckdb__to_utc(ts, tz) %}(({{ ts }} at time zone {{ tz }}) at time zone 'UTC'){% endmacro %}
{% macro bigquery__to_utc(ts, tz) %}datetime(timestamp({{ ts }}, {{ tz }}), 'UTC'){% endmacro %}

{% macro to_local(ts, tz) %}{{ return(adapter.dispatch('to_local')(ts, tz)) }}{% endmacro %}
{% macro duckdb__to_local(ts, tz) %}(({{ ts }} at time zone 'UTC') at time zone {{ tz }}){% endmacro %}
{% macro bigquery__to_local(ts, tz) %}datetime(timestamp({{ ts }}, 'UTC'), {{ tz }}){% endmacro %}

{# Straight-line metres. Good to well under 1% at city scale, and identical on both engines. #}
{% macro metres_between(lat1, lng1, lat2, lng2) %}
(111320 * sqrt(
    power({{ lat1 }} - {{ lat2 }}, 2)
    + power(({{ lng1 }} - {{ lng2 }}) * cos({{ lat1 }} * 0.017453292519943295), 2)
))
{% endmacro %}

{# Station name reduced to what identifies it: no case, punctuation or "(temporary)" notes. #}
{% macro station_name_key(name) %}
{{ keep_alnum("replace(replace(lower(coalesce(" ~ name ~ ", '')), 'public rack', ''), '(temporary)', '')") }}
{% endmacro %}
