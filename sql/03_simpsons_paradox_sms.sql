-- =============================================================================
-- 03_simpsons_paradox_sms.sql
-- The SMS Reminder Paradox (Simpson's Paradox).
--
-- Question: appointments that received an SMS show a HIGHER no-show rate overall
-- than appointments that did not. Does that mean SMS reminders increase no-shows?
--
-- Test: stratify by lead-time bucket. Same-day bookings (lead time 0) never
-- receive an SMS and have a very low no-show rate, so they sit entirely in the
-- No-SMS group and pull its overall rate down. Within every lead-time bucket
-- where both groups exist, SMS-received appointments have the LOWER no-show rate.
--
-- Population: v_appointments_enriched (analysis population).
-- =============================================================================

-- 1. Overall comparison (the misleading view) ----------------------------------
DROP TABLE IF EXISTS sms_paradox_overall;
CREATE TABLE sms_paradox_overall AS
SELECT
    CASE WHEN sms_received = 1 THEN 'SMS received' ELSE 'No SMS' END AS sms_group,
    sms_received,
    COUNT(*)                                     AS appointments,
    SUM(is_no_show)                              AS no_shows,
    ROUND(100.0 * SUM(is_no_show) / COUNT(*), 2)  AS no_show_rate_pct,
    SUM(CASE WHEN lead_time_days = 0 THEN 1 ELSE 0 END) AS same_day_appointments,
    ROUND(100.0 * SUM(CASE WHEN lead_time_days = 0 THEN 1 ELSE 0 END) / COUNT(*), 2) AS same_day_share_pct
FROM v_appointments_enriched
GROUP BY sms_received
ORDER BY sms_received;

-- 2. Lead-time stratified comparison -------------------------------------------
DROP TABLE IF EXISTS sms_paradox_by_lead_time;
CREATE TABLE sms_paradox_by_lead_time AS
WITH g AS (
    SELECT
        lead_time_bucket,
        lead_time_bucket_order,
        sms_received,
        COUNT(*)        AS appointments,
        SUM(is_no_show) AS no_shows
    FROM v_appointments_enriched
    GROUP BY lead_time_bucket, lead_time_bucket_order, sms_received
)
SELECT
    lead_time_bucket,
    lead_time_bucket_order,
    SUM(CASE WHEN sms_received = 0 THEN appointments ELSE 0 END) AS no_sms_appointments,
    SUM(CASE WHEN sms_received = 0 THEN no_shows ELSE 0 END)     AS no_sms_no_shows,
    ROUND(100.0 * SUM(CASE WHEN sms_received = 0 THEN no_shows ELSE 0 END)
          / NULLIF(SUM(CASE WHEN sms_received = 0 THEN appointments ELSE 0 END), 0), 2) AS no_sms_no_show_rate_pct,
    SUM(CASE WHEN sms_received = 1 THEN appointments ELSE 0 END) AS sms_appointments,
    SUM(CASE WHEN sms_received = 1 THEN no_shows ELSE 0 END)     AS sms_no_shows,
    ROUND(100.0 * SUM(CASE WHEN sms_received = 1 THEN no_shows ELSE 0 END)
          / NULLIF(SUM(CASE WHEN sms_received = 1 THEN appointments ELSE 0 END), 0), 2) AS sms_no_show_rate_pct,
    ROUND(100.0 * SUM(CASE WHEN sms_received = 1 THEN appointments ELSE 0 END)
          / SUM(appointments), 2) AS sms_coverage_pct
FROM g
GROUP BY lead_time_bucket, lead_time_bucket_order
ORDER BY lead_time_bucket_order;

ALTER TABLE sms_paradox_by_lead_time ADD COLUMN sms_minus_no_sms_pp REAL;
UPDATE sms_paradox_by_lead_time
SET sms_minus_no_sms_pp = ROUND(sms_no_show_rate_pct - no_sms_no_show_rate_pct, 2);

ALTER TABLE sms_paradox_by_lead_time ADD COLUMN sms_association TEXT;
UPDATE sms_paradox_by_lead_time
SET sms_association = CASE
    WHEN sms_appointments = 0 THEN 'No SMS sent in bucket (same-day bookings)'
    WHEN sms_no_show_rate_pct < no_sms_no_show_rate_pct THEN 'SMS group lower no-show rate'
    ELSE 'SMS group higher no-show rate'
END;

-- 3. Paradox verdict ------------------------------------------------------------
DROP TABLE IF EXISTS sms_paradox_verdict;
CREATE TABLE sms_paradox_verdict AS
WITH o AS (
    SELECT
        MAX(CASE WHEN sms_received = 1 THEN no_show_rate_pct END) AS overall_sms_rate,
        MAX(CASE WHEN sms_received = 0 THEN no_show_rate_pct END) AS overall_no_sms_rate
    FROM sms_paradox_overall
),
strat AS (
    SELECT
        COUNT(*) AS comparable_buckets,
        SUM(CASE WHEN sms_no_show_rate_pct < no_sms_no_show_rate_pct THEN 1 ELSE 0 END) AS buckets_sms_lower,
        SUM(no_sms_appointments) AS adv_no_sms_appointments,
        SUM(no_sms_no_shows)     AS adv_no_sms_no_shows,
        SUM(sms_appointments)    AS adv_sms_appointments,
        SUM(sms_no_shows)        AS adv_sms_no_shows
    FROM sms_paradox_by_lead_time
    WHERE sms_appointments > 0 AND no_sms_appointments > 0
),
sd AS (
    SELECT COUNT(*) AS same_day_appointments,
           SUM(is_no_show) AS same_day_no_shows,
           SUM(sms_received) AS same_day_sms
    FROM v_appointments_enriched WHERE lead_time_days = 0
)
SELECT
    o.overall_no_sms_rate                                   AS overall_no_sms_no_show_rate_pct,
    o.overall_sms_rate                                      AS overall_sms_no_show_rate_pct,
    ROUND(o.overall_sms_rate - o.overall_no_sms_rate, 2)    AS overall_sms_minus_no_sms_pp,
    strat.comparable_buckets,
    strat.buckets_sms_lower,
    ROUND(100.0 * strat.adv_no_sms_no_shows / strat.adv_no_sms_appointments, 2) AS advance_no_sms_no_show_rate_pct,
    ROUND(100.0 * strat.adv_sms_no_shows / strat.adv_sms_appointments, 2)       AS advance_sms_no_show_rate_pct,
    sd.same_day_appointments,
    sd.same_day_no_shows,
    ROUND(100.0 * sd.same_day_no_shows / sd.same_day_appointments, 2) AS same_day_no_show_rate_pct,
    sd.same_day_sms AS same_day_sms_received,
    CASE
        WHEN o.overall_sms_rate > o.overall_no_sms_rate
         AND strat.buckets_sms_lower = strat.comparable_buckets
        THEN 'Simpson''s Paradox confirmed: SMS looks worse overall but is lower in every comparable lead-time bucket'
        ELSE 'Simpson''s Paradox not confirmed'
    END AS verdict
FROM o, strat, sd;

-- 4. Standardized (lead-time adjusted) comparison -------------------------------
-- Direct standardization: apply each group's lead-time-specific rate to the
-- combined lead-time distribution of advance bookings (lead time >= 1).
DROP TABLE IF EXISTS sms_paradox_standardized;
CREATE TABLE sms_paradox_standardized AS
WITH b AS (
    SELECT *,
           no_sms_appointments + sms_appointments AS bucket_appointments
    FROM sms_paradox_by_lead_time
    WHERE sms_appointments > 0 AND no_sms_appointments > 0
)
SELECT
    'Advance bookings (lead time >= 1d), lead-time standardized' AS comparison,
    SUM(bucket_appointments) AS appointments,
    ROUND(SUM(no_sms_no_show_rate_pct * bucket_appointments) / SUM(bucket_appointments), 2) AS standardized_no_sms_rate_pct,
    ROUND(SUM(sms_no_show_rate_pct * bucket_appointments) / SUM(bucket_appointments), 2)    AS standardized_sms_rate_pct,
    ROUND(SUM((sms_no_show_rate_pct - no_sms_no_show_rate_pct) * bucket_appointments) / SUM(bucket_appointments), 2) AS standardized_sms_minus_no_sms_pp
FROM b;
