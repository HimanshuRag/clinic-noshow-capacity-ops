-- =============================================================================
-- 02_kpi_mart.sql
-- Analytical mart for clinic no-show and capacity operations.
-- Population: v_appointments_clean (lead_time_days >= 0 AND age >= 0), created by
-- 01_data_quality_audit.sql.
--
-- Outputs:
--   kpi_overall                      overall no-show KPIs
--   kpi_monthly                      monthly no-show KPIs (by appointment month)
--   kpi_lead_time_buckets            lead-time bucket decay
--   kpi_patient_prior_history        prior no-show history segmentation
--   kpi_day_of_week                  day-of-week utilization
--   kpi_clinic_site_scorecard        81-site neighbourhood scorecard with rollout tiers
--   kpi_clinic_tier_summary          tier roll-up
-- =============================================================================

-- Enriched analysis view -------------------------------------------------------
DROP VIEW IF EXISTS v_appointments_enriched;
CREATE VIEW v_appointments_enriched AS
SELECT
    c.*,
    CASE c.appt_dow_num WHEN 0 THEN 'Sunday' WHEN 1 THEN 'Monday' WHEN 2 THEN 'Tuesday'
         WHEN 3 THEN 'Wednesday' WHEN 4 THEN 'Thursday' WHEN 5 THEN 'Friday' ELSE 'Saturday' END AS weekday,
    strftime('%Y-%m', c.appointment_date) AS appointment_month,
    CASE
        WHEN c.lead_time_days = 0 THEN 'Same-day (0d)'
        WHEN c.lead_time_days BETWEEN 1 AND 3 THEN '1-3d'
        WHEN c.lead_time_days BETWEEN 4 AND 7 THEN '4-7d'
        WHEN c.lead_time_days BETWEEN 8 AND 14 THEN '8-14d'
        WHEN c.lead_time_days BETWEEN 15 AND 30 THEN '15-30d'
        ELSE '31+d'
    END AS lead_time_bucket,
    CASE
        WHEN c.lead_time_days = 0 THEN 1
        WHEN c.lead_time_days BETWEEN 1 AND 3 THEN 2
        WHEN c.lead_time_days BETWEEN 4 AND 7 THEN 3
        WHEN c.lead_time_days BETWEEN 8 AND 14 THEN 4
        WHEN c.lead_time_days BETWEEN 15 AND 30 THEN 5
        ELSE 6
    END AS lead_time_bucket_order
FROM v_appointments_clean c;

-- 1. Overall KPIs --------------------------------------------------------------
DROP TABLE IF EXISTS kpi_overall;
CREATE TABLE kpi_overall AS
SELECT
    COUNT(*)                                              AS appointments,
    SUM(is_no_show)                                       AS no_shows,
    COUNT(*) - SUM(is_no_show)                            AS attended,
    ROUND(100.0 * SUM(is_no_show) / COUNT(*), 2)           AS no_show_rate_pct,
    ROUND(100.0 * (COUNT(*) - SUM(is_no_show)) / COUNT(*), 2) AS attendance_rate_pct,
    COUNT(DISTINCT patient_id)                            AS distinct_patients,
    COUNT(DISTINCT neighbourhood)                         AS clinic_sites,
    SUM(sms_received)                                     AS sms_received_appointments,
    ROUND(100.0 * SUM(sms_received) / COUNT(*), 2)        AS sms_coverage_pct,
    SUM(CASE WHEN lead_time_days = 0 THEN 1 ELSE 0 END)   AS same_day_appointments,
    ROUND(100.0 * SUM(CASE WHEN lead_time_days = 0 THEN 1 ELSE 0 END) / COUNT(*), 2) AS same_day_share_pct,
    ROUND(AVG(lead_time_days), 2)                         AS avg_lead_time_days
FROM v_appointments_enriched;

-- 2. Monthly KPIs --------------------------------------------------------------
DROP TABLE IF EXISTS kpi_monthly;
CREATE TABLE kpi_monthly AS
SELECT
    appointment_month,
    COUNT(*)                                     AS appointments,
    SUM(is_no_show)                              AS no_shows,
    ROUND(100.0 * SUM(is_no_show) / COUNT(*), 2)  AS no_show_rate_pct,
    COUNT(DISTINCT appointment_date)             AS operating_days,
    ROUND(1.0 * COUNT(*) / COUNT(DISTINCT appointment_date), 1) AS avg_appointments_per_operating_day,
    ROUND(100.0 * SUM(sms_received) / COUNT(*), 2) AS sms_coverage_pct
FROM v_appointments_enriched
GROUP BY appointment_month
ORDER BY appointment_month;

-- 3. Lead-time bucket decay ----------------------------------------------------
DROP TABLE IF EXISTS kpi_lead_time_buckets;
CREATE TABLE kpi_lead_time_buckets AS
SELECT
    lead_time_bucket,
    lead_time_bucket_order,
    COUNT(*)                                     AS appointments,
    SUM(is_no_show)                              AS no_shows,
    ROUND(100.0 * SUM(is_no_show) / COUNT(*), 2)  AS no_show_rate_pct,
    ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM v_appointments_enriched), 2) AS share_of_appointments_pct,
    ROUND(100.0 * SUM(is_no_show) / (SELECT SUM(is_no_show) FROM v_appointments_enriched), 2) AS share_of_no_shows_pct,
    SUM(sms_received)                            AS sms_received_appointments,
    ROUND(100.0 * SUM(sms_received) / COUNT(*), 2) AS sms_coverage_pct,
    ROUND(AVG(lead_time_days), 1)                AS avg_lead_time_days
FROM v_appointments_enriched
GROUP BY lead_time_bucket, lead_time_bucket_order
ORDER BY lead_time_bucket_order;

-- 4. Patient prior no-show history segmentation --------------------------------
-- Prior history = appointments of the same patient whose AppointmentDay is strictly
-- earlier than the current appointment's scheduling date, so the outcome was already
-- known when the current appointment was booked (no leakage from future outcomes).
DROP TABLE IF EXISTS kpi_patient_prior_history;
CREATE TABLE kpi_patient_prior_history AS
WITH patient_day AS (
    SELECT patient_id, appointment_date, COUNT(*) AS n, SUM(is_no_show) AS ns
    FROM v_appointments_enriched
    GROUP BY patient_id, appointment_date
),
prior AS (
    SELECT
        c.appointment_id,
        c.is_no_show,
        COALESCE(SUM(h.n), 0)  AS prior_appointments,
        COALESCE(SUM(h.ns), 0) AS prior_no_shows
    FROM v_appointments_enriched c
    LEFT JOIN patient_day h
           ON h.patient_id = c.patient_id
          AND h.appointment_date < c.scheduled_date
    GROUP BY c.appointment_id, c.is_no_show
),
segmented AS (
    SELECT
        is_no_show,
        prior_appointments,
        prior_no_shows,
        CASE
            WHEN prior_appointments = 0 THEN 'No prior completed visit'
            WHEN prior_no_shows = 0 THEN 'Prior visits, never missed'
            WHEN 1.0 * prior_no_shows / prior_appointments < 0.5 THEN 'Prior no-show rate below 50%'
            ELSE 'Prior no-show rate 50% or more'
        END AS history_segment,
        CASE
            WHEN prior_appointments = 0 THEN 1
            WHEN prior_no_shows = 0 THEN 2
            WHEN 1.0 * prior_no_shows / prior_appointments < 0.5 THEN 3
            ELSE 4
        END AS segment_order
    FROM prior
)
SELECT
    history_segment,
    segment_order,
    COUNT(*)                                     AS appointments,
    SUM(is_no_show)                              AS no_shows,
    ROUND(100.0 * SUM(is_no_show) / COUNT(*), 2)  AS no_show_rate_pct,
    ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM segmented), 2) AS share_of_appointments_pct,
    ROUND(AVG(prior_appointments), 2)            AS avg_prior_appointments
FROM segmented
GROUP BY history_segment, segment_order
ORDER BY segment_order;

-- 5. Day-of-week utilization ---------------------------------------------------
DROP TABLE IF EXISTS kpi_day_of_week;
CREATE TABLE kpi_day_of_week AS
SELECT
    weekday,
    CASE appt_dow_num WHEN 0 THEN 7 ELSE appt_dow_num END AS weekday_order,
    COUNT(*)                                     AS appointments,
    SUM(is_no_show)                              AS no_shows,
    ROUND(100.0 * SUM(is_no_show) / COUNT(*), 2)  AS no_show_rate_pct,
    COUNT(DISTINCT appointment_date)             AS operating_days,
    ROUND(1.0 * COUNT(*) / COUNT(DISTINCT appointment_date), 1) AS avg_appointments_per_operating_day,
    ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM v_appointments_enriched), 2) AS share_of_appointments_pct,
    CASE WHEN appt_dow_num IN (0, 6) THEN 'Sparse weekend day' ELSE 'Regular weekday' END AS operating_pattern
FROM v_appointments_enriched
GROUP BY weekday, appt_dow_num
ORDER BY weekday_order;

-- 6. Clinic site (neighbourhood) scorecard, 81 sites ----------------------------
-- Tiering rules (deterministic, applied to the analysis population):
--   Tier 3 Low-Volume        : fewer than 300 appointments (rates unstable)
--   Tier 1 Priority Rollout  : at least 300 appointments AND
--                              (no-shows >= 450 OR no-show rate >= 23%)
--   Tier 2 Standard          : at least 300 appointments and not Tier 1
DROP TABLE IF EXISTS kpi_clinic_site_scorecard;
CREATE TABLE kpi_clinic_site_scorecard AS
WITH site AS (
    SELECT
        neighbourhood,
        COUNT(*)            AS appointments,
        SUM(is_no_show)     AS no_shows,
        SUM(sms_received)   AS sms_received_appointments,
        SUM(CASE WHEN lead_time_days >= 4 THEN 1 ELSE 0 END) AS long_lead_appointments,
        SUM(CASE WHEN lead_time_days >= 4 AND sms_received = 0 THEN 1 ELSE 0 END) AS long_lead_no_sms,
        COUNT(DISTINCT patient_id) AS distinct_patients
    FROM v_appointments_enriched
    GROUP BY neighbourhood
),
scored AS (
    SELECT
        s.*,
        1.0 * no_shows / appointments AS rate,
        CASE
            WHEN appointments < 300 THEN 'Tier 3 Low-Volume'
            WHEN no_shows >= 450 OR 1.0 * no_shows / appointments >= 0.23 THEN 'Tier 1 Priority Rollout'
            ELSE 'Tier 2 Standard'
        END AS rollout_tier
    FROM site s
)
SELECT
    RANK() OVER (ORDER BY no_shows DESC, neighbourhood)  AS rank_by_no_shows,
    neighbourhood                                       AS clinic_site,
    appointments,
    no_shows,
    ROUND(100.0 * rate, 2)                              AS no_show_rate_pct,
    ROUND(100.0 * rate / (SELECT 1.0 * SUM(is_no_show) / COUNT(*) FROM v_appointments_enriched), 2) AS rate_index_vs_overall,
    distinct_patients,
    ROUND(100.0 * sms_received_appointments / appointments, 2) AS sms_coverage_pct,
    long_lead_appointments,
    long_lead_no_sms,
    ROUND(100.0 * no_shows / (SELECT SUM(is_no_show) FROM v_appointments_enriched), 2) AS share_of_all_no_shows_pct,
    rollout_tier
FROM scored
ORDER BY rank_by_no_shows;

DROP TABLE IF EXISTS kpi_clinic_tier_summary;
CREATE TABLE kpi_clinic_tier_summary AS
SELECT
    rollout_tier,
    COUNT(*)                                     AS clinic_sites,
    SUM(appointments)                            AS appointments,
    SUM(no_shows)                                AS no_shows,
    ROUND(100.0 * SUM(no_shows) / SUM(appointments), 2) AS no_show_rate_pct,
    ROUND(100.0 * SUM(appointments) / (SELECT SUM(appointments) FROM kpi_clinic_site_scorecard), 2) AS share_of_appointments_pct,
    ROUND(100.0 * SUM(no_shows) / (SELECT SUM(no_shows) FROM kpi_clinic_site_scorecard), 2) AS share_of_no_shows_pct
FROM kpi_clinic_site_scorecard
GROUP BY rollout_tier
ORDER BY rollout_tier;
