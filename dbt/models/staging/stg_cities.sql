-- config/cities.yml as a table
{% for c in var('cities') %}
select
    '{{ c.key }}' as city,
    '{{ c.label }}' as city_label,
    '{{ c.timezone }}' as timezone,
    '{{ c.weather_station }}' as weather_station,
    {{ c.bbox[0] }} as south,
    {{ c.bbox[1] }} as west,
    {{ c.bbox[2] }} as north,
    {{ c.bbox[3] }} as east
{% if not loop.last %}union all{% endif %}
{% endfor %}
