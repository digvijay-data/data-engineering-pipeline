{# How a table is rebuilt month by month: partition overwrite on BigQuery, delete+insert on DuckDB. #}
{% macro monthly_config() %}
    {% if target.name == 'bigquery_emulator' %}
        {# the emulator has neither partitions nor scripting, so it always builds in full #}
        {{ config(materialized='table') }}
    {% elif target.type == 'bigquery' %}
        {{ config(
            materialized='incremental',
            incremental_strategy='insert_overwrite',
            partition_by={'field': 'trip_month', 'data_type': 'date', 'granularity': 'month'},
            cluster_by=['city'],
            on_schema_change='fail'
        ) }}
    {% else %}
        {{ config(
            materialized='incremental',
            incremental_strategy='delete+insert',
            unique_key='trip_month',
            on_schema_change='fail'
        ) }}
    {% endif %}
{% endmacro %}

{# Trip months touched by files loaded after `watermark` was taken; none on a first build.
   A file holds trips of its own month and a few that began in the month before.
   Literal dates (not a subquery) let BigQuery skip the other partitions. #}
{% macro months_to_build(relation, column='_loaded_at') %}
    {% if not execute or target.name == 'bigquery_emulator' or not is_incremental() %}{{ return(none) }}{% endif %}
    {% set sql %}
        select distinct file_month
        from (
            {% for city in var('cities') %}
            select _file_month as file_month, max(_loaded_at) as loaded_at
            from {{ source('raw', 'trips_' ~ city.key) }} group by 1
            {% if not loop.last %}union all{% endif %}
            {% endfor %}
        ) as files
        where loaded_at > (select max({{ column }}) from {{ relation }})
        order by 1
    {% endset %}
    {% set months = [] %}
    {% for row in run_query(sql).rows %}
        {% set m = row[0] %}
        {% set before = modules.datetime.date(m.year if m.month > 1 else m.year - 1,
                                              m.month - 1 if m.month > 1 else 12, 1) %}
        {% for value in (before, m) %}
            {% if value not in months %}{% do months.append(value) %}{% endif %}
        {% endfor %}
    {% endfor %}
    {{ return(months) }}
{% endmacro %}

{% macro date_list(months) %}
    {%- if months -%}
        {%- for m in months -%}date '{{ m }}'{{ ', ' if not loop.last }}{%- endfor -%}
    {%- else -%}date '1900-01-01'{%- endif -%}
{% endmacro %}
