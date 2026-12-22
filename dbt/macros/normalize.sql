{# Lower-case, turn every run of characters that are not letters, digits, + or # into one space. #}
{% macro normalize(column) -%}
trim(regexp_replace(lower(coalesce({{ column }}, '')), '[^\pL\pN+#]+', ' ', 'g'))
{%- endmacro %}
