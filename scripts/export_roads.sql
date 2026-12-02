-- DuckDB SQL: OSM PBF -> GeoParquet (road centerlines export)
-- Placeholder tokens __INPUT_PBF__, __OUTPUT_PARQUET__, __OSMCONF__, __COUNTRY_CODE__, __EXPORTED_AT__
-- are substituted by convert.sh using sed before the script is piped to duckdb stdin.

LOAD spatial;

-- Parse GDAL other_tags HSTORE string into MAP(VARCHAR, VARCHAR)
CREATE OR REPLACE MACRO hstore_to_map(hstore_str) AS
CASE
    WHEN hstore_str IS NULL OR trim(hstore_str) = '' THEN CAST(NULL AS MAP(VARCHAR, VARCHAR))
    ELSE
        map(
            [replace(split_part(p, '"=>"', 1), '\"', '"') for p in string_split(trim(hstore_str, '"'), '","')],
            [replace(split_part(p, '"=>"', 2), '\"', '"') for p in string_split(trim(hstore_str, '"'), '","')]
        )
END;

-- Extract localized & alternative names into MAP(VARCHAR, VARCHAR) ('en', 'de', 'alt_name', etc.)
CREATE OR REPLACE MACRO extract_alt_names(props) AS
CASE
    WHEN props IS NULL THEN CAST(NULL AS MAP(VARCHAR, VARCHAR))
    ELSE
        CASE
            WHEN len([k for k in map_keys(props)
                      if ((k LIKE 'name:%' AND k NOT LIKE 'name:%:%' AND substring(k, 6) NOT IN ('etymology', 'source', 'botanical', 'prefix', 'genitive', 'left', 'right', 'signed'))
                          OR k IN ('alt_name', 'int_name', 'official_name', 'loc_name', 'reg_name', 'short_name', 'old_name'))
                         AND props[k] IS NOT NULL AND props[k] != '']) = 0
            THEN CAST(NULL AS MAP(VARCHAR, VARCHAR))
            ELSE
                map(
                    [CASE WHEN k LIKE 'name:%' THEN substring(k, 6) ELSE k END for k in map_keys(props)
                     if ((k LIKE 'name:%' AND k NOT LIKE 'name:%:%' AND substring(k, 6) NOT IN ('etymology', 'source', 'botanical', 'prefix', 'genitive', 'left', 'right', 'signed'))
                         OR k IN ('alt_name', 'int_name', 'official_name', 'loc_name', 'reg_name', 'short_name', 'old_name'))
                        AND props[k] IS NOT NULL AND props[k] != ''],
                    [props[k] for k in map_keys(props)
                     if ((k LIKE 'name:%' AND k NOT LIKE 'name:%:%' AND substring(k, 6) NOT IN ('etymology', 'source', 'botanical', 'prefix', 'genitive', 'left', 'right', 'signed'))
                         OR k IN ('alt_name', 'int_name', 'official_name', 'loc_name', 'reg_name', 'short_name', 'old_name'))
                        AND props[k] IS NOT NULL AND props[k] != '']
                )
        END
END;

COPY (
    SELECT
        CAST(osm_id AS BIGINT)                       AS osm_id,
        'way'                                         AS osm_type,
        name                                          AS name,
        CASE
            WHEN other_tags IS NULL OR other_tags NOT LIKE '%name%' THEN CAST(NULL AS MAP(VARCHAR, VARCHAR))
            ELSE extract_alt_names(hstore_to_map(other_tags))
        END                                           AS alt_names,
        highway                                       AS highway,
        CASE
            WHEN oneway IN ('yes', '1', 'true') THEN 'yes'
            WHEN oneway IN ('-1', 'reverse') THEN '-1'
            WHEN oneway IN ('no', '0', 'false') THEN 'no'
            ELSE NULL
        END                    AS oneway,
        service                                       AS service,
        wikidata                                      AS wikidata,
        ST_XMin(geom)                                 AS bbox_minx,
        ST_YMin(geom)          AS bbox_miny,
        ST_XMax(geom)          AS bbox_maxx,
        ST_YMax(geom)          AS bbox_maxy,
        geom                   AS geometry
    FROM ST_Read(
        '__INPUT_PBF__',
        layer        = 'lines',
        open_options = ['CONFIG_FILE=__OSMCONF__', 'INTERLEAVED_READING=YES']
    )
    WHERE geom IS NOT NULL
      AND ST_IsValid(geom)
      AND (
          highway IN (
              'residential',
              'unclassified',
              'tertiary',
              'tertiary_link',
              'secondary',
              'secondary_link',
              'primary',
              'primary_link',
              'trunk',
              'trunk_link',
              'living_street',
              'service'
          )
          OR (
              highway = 'pedestrian'
              AND (
                  name IS NOT NULL
                  OR COALESCE(access, motor_vehicle, motorcar) IN ('destination', 'delivery', 'yes', 'permissive')
                  OR COALESCE(delivery, '') IN ('yes', 'destination')
                  OR other_tags ILIKE '%delivery%'
              )
          )
          OR (
              highway IN ('track', 'path', 'footway', 'cycleway')
              AND name IS NOT NULL
          )
      )
      -- Exclude sections where motor vehicular access is prohibited, EXCEPT for named streets
      -- (which serve as postal and physical street axes for addresses) and delivery/vehicular access streets.
      AND (
          name IS NOT NULL
          OR COALESCE(access, motor_vehicle, motorcar) IN ('destination', 'delivery', 'yes', 'permissive')
          OR COALESCE(delivery, '') IN ('yes', 'destination')
          OR other_tags ILIKE '%delivery%'
          OR (
              (access IS NULL OR access NOT IN ('no'))
              AND (motor_vehicle IS NULL OR motor_vehicle NOT IN ('no'))
              AND (motorcar IS NULL OR motorcar NOT IN ('no'))
          )
      )
    ORDER BY ST_Hilbert(ST_PointOnSurface(geom), ST_Extent(ST_MakeEnvelope(-180.0, -90.0, 180.0, 90.0)))
) TO '__OUTPUT_PARQUET__' (
    FORMAT PARQUET,
    COMPRESSION 'ZSTD',
    ROW_GROUP_SIZE 50000,
    GEOPARQUET_VERSION 'BOTH',
    KV_METADATA {
        'source': 'OpenStreetMap',
        'origin': 'OpenStreetMap (https://www.openstreetmap.org)',
        'dataset': 'OpenStreetMap Roads',
        'attribution': '© OpenStreetMap contributors',
        'attribution_url': 'https://www.openstreetmap.org/copyright',
        'license': 'ODbL-1.0 (https://opendatacommons.org/licenses/odbl/)',
        'license_url': 'https://opendatacommons.org/licenses/odbl/',
        'copyright': 'Data © OpenStreetMap contributors, licensed under Open Data Commons Open Database License 1.0 (ODbL)',
        'schema': 'https://github.com/krizleebear/osm-addresses',
        'schema_url': 'https://github.com/krizleebear/osm-addresses',
        'compiler': 'osm-addresses (https://github.com/krizleebear/osm-addresses)',
        'compiler_version': '__COMPILER_VERSION__',
        'country_code': '__COUNTRY_CODE__',
        'exported_at': '__EXPORTED_AT__',
        'osm_data_timestamp': '__OSM_DATA_TIMESTAMP__'
    }
);
