-- Outliers of the downloads
-- An outlier is a record whose duration is more than 2 standard deviations from the mean.
-- The query computes the mean and the standard deviation for each file and metric type, 
-- and selects the records outside the interval [mean - 2*standard deviation, mean + 2*standard deviation].
WITH stats AS (
    SELECT 
        file_name,
        metric_type,
        COUNT(*) AS observation_count, -- Number of observations
        AVG(duration_ms) AS avg_duration,
        STDDEV(duration_ms) AS stddev_duration
    FROM file_metrics
    WHERE metric_type = 'download'
    GROUP BY file_name, metric_type
)
SELECT 
    fm.file_name,
    fm.metric_type,
    fm.duration_ms,
    s.observation_count, -- Number of observations
    s.avg_duration,
    s.stddev_duration
FROM file_metrics fm
JOIN stats s
    ON fm.file_name = s.file_name AND fm.metric_type = s.metric_type
WHERE fm.metric_type = 'download'
  AND (fm.duration_ms > s.avg_duration + 2 * s.stddev_duration 
       OR fm.duration_ms < s.avg_duration - 2 * s.stddev_duration)
ORDER BY fm.file_name, fm.duration_ms;

-- Identificar outliers para uploads
-- Same logic as the previous query, applied to the 'upload' metric type.
WITH stats AS (
    SELECT 
        file_name,
        metric_type,
        COUNT(*) AS observation_count, -- Number of observations
        AVG(duration_ms) AS avg_duration,
        STDDEV(duration_ms) AS stddev_duration
    FROM file_metrics
    WHERE metric_type = 'upload'
    GROUP BY file_name, metric_type
)
SELECT 
    fm.file_name,
    fm.metric_type,
    fm.duration_ms,
    s.observation_count, -- Number of observations
    s.avg_duration,
    s.stddev_duration
FROM file_metrics fm
JOIN stats s
    ON fm.file_name = s.file_name AND fm.metric_type = s.metric_type
WHERE fm.metric_type = 'upload'
  AND (fm.duration_ms > s.avg_duration + 2 * s.stddev_duration 
       OR fm.duration_ms < s.avg_duration - 2 * s.stddev_duration)
ORDER BY fm.file_name, fm.duration_ms;

-- Outliers by transfer rate (file_size / duration_ms)
-- An outlier is a record whose transfer rate is more than 2 standard deviations from the mean.
WITH stats AS (
    SELECT 
        file_name,
        metric_type,
        COUNT(*) AS observation_count, -- Number of observations
        AVG(file_size / duration_ms) AS avg_transfer_rate, -- Mean transfer rate
        STDDEV(file_size / duration_ms) AS stddev_transfer_rate -- Standard deviation of the transfer rate
    FROM file_metrics
    GROUP BY file_name, metric_type
)
SELECT 
    fm.file_name,
    fm.metric_type,
    fm.file_size,
    fm.duration_ms,
    (fm.file_size / fm.duration_ms) AS transfer_rate, -- Transfer rate of the record
    s.observation_count, -- Number of observations
    s.avg_transfer_rate, -- Mean transfer rate
    s.stddev_transfer_rate -- Standard deviation of the transfer rate
FROM file_metrics fm
JOIN stats s
    ON fm.file_name = s.file_name AND fm.metric_type = s.metric_type
WHERE (fm.file_size / fm.duration_ms) > s.avg_transfer_rate + 2 * s.stddev_transfer_rate 
   OR (fm.file_size / fm.duration_ms) < s.avg_transfer_rate - 2 * s.stddev_transfer_rate
ORDER BY fm.file_name, transfer_rate;


-- File size ranges
-- The ranges were defined from the observed distribution.
WITH file_with_size_ranges AS (
    SELECT 
        file_name,
        metric_type,
        file_size,
        duration_ms,
        (file_size / duration_ms) AS file_transfer_rate, -- Transfer rate of the record
        CASE 
            WHEN file_size <= 500 THEN '0-500'
            WHEN file_size <= 1000 THEN '501-1000'
            WHEN file_size <= 2000 THEN '1001-2000'
            WHEN file_size <= 3000 THEN '2001-3000'
            WHEN file_size <= 4000 THEN '3001-4000'
            WHEN file_size <= 5000 THEN '4001-5000'
            ELSE '5001+'
        END AS size_range
    FROM file_metrics
),
stats AS (
    -- Mean and standard deviation of the transfer rate by size range
    SELECT 
        size_range,
        metric_type,
        COUNT(*) AS observation_count, -- Number of observations
        MAX(file_transfer_rate) AS max_transfer_rate, -- Maximum transfer rate
        MIN(file_transfer_rate) AS min_transfer_rate, -- Minimum transfer rate
        AVG(file_transfer_rate) AS avg_transfer_rate, -- Mean transfer rate
        STDDEV(file_transfer_rate) AS stddev_transfer_rate -- Standard deviation of the transfer rate
    FROM file_with_size_ranges
    GROUP BY size_range, metric_type
)
-- Outliers by transfer rate within each size range
SELECT 
    fsr.file_name,
    fsr.metric_type,
    fsr.file_size,
    fsr.size_range,
    fsr.duration_ms,
    fsr.file_transfer_rate,
    s.observation_count,
    s.max_transfer_rate,
    s.min_transfer_rate,
    s.avg_transfer_rate,
    s.stddev_transfer_rate
FROM file_with_size_ranges fsr
JOIN stats s ON fsr.size_range = s.size_range AND fsr.metric_type = s.metric_type
WHERE fsr.file_transfer_rate > (s.avg_transfer_rate + 2 * s.stddev_transfer_rate)
    OR fsr.file_transfer_rate < (s.avg_transfer_rate - 2 * s.stddev_transfer_rate)
ORDER BY fsr.size_range, fsr.file_transfer_rate;



-- 1. **Percentiles**:
--    - The CTE `percentiles` computes the 5th and the 95th percentiles of the transfer rate (`file_transfer_rate`) for each size range (`size_range`) and metric type (`metric_type`).

-- 2. **Outliers**:
--    - The main query selects the records whose transfer rate is below the 5th or above the 95th percentile, that is, extreme values.

-- 3. **Why percentiles**:
--    - Percentiles are more robust to non-normal distributions and extreme outliers, which makes them useful to find anomalies in highly variable data.

-- Outliers by transfer rate, with percentiles (5th and 95th)
WITH file_with_size_ranges AS (
    SELECT 
        file_name,
        metric_type,
        file_size,
        duration_ms,
        (file_size / duration_ms) AS file_transfer_rate, -- Transfer rate of the record
        CASE 
            WHEN file_size <= 500 THEN '0-500'
            WHEN file_size <= 1000 THEN '501-1000'
            WHEN file_size <= 2000 THEN '1001-2000'
            WHEN file_size <= 3000 THEN '2001-3000'
            WHEN file_size <= 4000 THEN '3001-4000'
            WHEN file_size <= 5000 THEN '4001-5000'
            ELSE '5001+'
        END AS size_range
    FROM file_metrics
),
percentiles AS (
    -- 5th and 95th percentiles of the transfer rate by size range
    SELECT 
        size_range,
        metric_type,
        COUNT(*) AS observation_count, -- Number of observations
        MAX(file_transfer_rate) AS max_transfer_rate, -- Maximum transfer rate
        MIN(file_transfer_rate) AS min_transfer_rate, -- Minimum transfer rate
        AVG(file_transfer_rate) AS avg_transfer_rate, -- Mean transfer rate
        PERCENTILE_CONT(0.05) WITHIN GROUP (ORDER BY file_transfer_rate) AS p5_transfer_rate, -- 5º percentil
        PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY file_transfer_rate) AS p95_transfer_rate -- 95º percentil
    FROM file_with_size_ranges fsr
    GROUP BY size_range, metric_type
)
-- Identificar outliers com base nos percentis
SELECT 
    fsr.file_name,
    fsr.metric_type,
    fsr.file_size,
    fsr.size_range,
    fsr.duration_ms,
    fsr.file_transfer_rate,
    p.observation_count,
    p.max_transfer_rate,
    p.min_transfer_rate,
    p.avg_transfer_rate,
    p.p5_transfer_rate, -- 5º percentil
    p.p95_transfer_rate, -- 95º percentil
    CASE 
		WHEN fsr.file_transfer_rate < p.p5_transfer_rate THEN p.p5_transfer_rate - fsr.file_transfer_rate
		WHEN fsr.file_transfer_rate > p.p95_transfer_rate THEN fsr.file_transfer_rate - p.p95_transfer_rate
		ELSE 0
	END AS deviation_from_percentile
FROM file_with_size_ranges fsr
JOIN percentiles p ON fsr.size_range = p.size_range AND fsr.metric_type = p.metric_type
WHERE fsr.file_transfer_rate < p.p5_transfer_rate -- Abaixo do 5º percentil
   OR fsr.file_transfer_rate > p.p95_transfer_rate -- Acima do 95º percentil
ORDER BY deviation_from_percentile DESC, fsr.size_range, fsr.file_transfer_rate;