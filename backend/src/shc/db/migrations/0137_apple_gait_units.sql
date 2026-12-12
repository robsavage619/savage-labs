-- Apple length and speed values were stored under SI metric names in the units
-- Apple exported them in. The XML importer trusted its unit label over the record's
-- unit attribute, so a US export's mph, inches, ft/s and miles landed as m/s, m and
-- km (walking speed read ~2.8 "m/s", step length ~27 "m"; distance per step matched
-- the measured step length only when read as miles). XML rows are the `apple:` ids;
-- the Shortcut and HAE paths already converted.
UPDATE measurements SET value_num = round(value_num * 0.44704, 4)
WHERE source = 'apple_health' AND metric = 'walking_speed_m_s' AND external_id LIKE 'apple:%';

UPDATE measurements SET value_num = round(value_num * 0.0254, 4)
WHERE source = 'apple_health' AND metric = 'walking_step_length_m' AND external_id LIKE 'apple:%';

UPDATE measurements SET value_num = round(value_num * 0.3048, 4)
WHERE source = 'apple_health' AND metric IN ('stair_ascent_speed_m_s', 'stair_descent_speed_m_s')
  AND external_id LIKE 'apple:%';

UPDATE measurements SET value_num = round(value_num * 1.609344, 4)
WHERE source = 'apple_health' AND metric = 'distance_walking_km' AND external_id LIKE 'apple:%';

-- From 2026-11-11 the Shortcut sent the gait percentages as 0-100 while ingest still
-- multiplied them by 100 (double support ~3000). Earlier Shortcut rows were fractions
-- and are correct.
-- Stored scale is percent (double support ~30). The bad rows are 100x that (~3000), but
-- one 2026-11-12 row (30.412, 1.222) is already right, so only out-of-range values divide:
-- double support above 100, asymmetry at or above 20 (real asymmetry stays well under that).
UPDATE measurements SET value_num = round(value_num / 100, 4)
WHERE source = 'apple_health'
  AND external_id LIKE 'shortcut:%'
  AND ts >= TIMESTAMPTZ '2026-11-11 00:00:00-08:00'
  AND ((metric = 'walking_double_support_pct' AND value_num > 100)
    OR (metric = 'walking_asymmetry_pct' AND value_num >= 20));
