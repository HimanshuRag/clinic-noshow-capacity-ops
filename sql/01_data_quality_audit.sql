-- =============================================================================
-- 01_data_quality_audit.sql
-- Medical Appointment No-Shows (Vitoria, Brazil public clinics) - 110,527 rows
-- Engine: SQLite 3.x. Input table: raw_appointments (loaded by scripts/run_pipeline.py)
--
-- Purpose: detect the real anomalies in the extract before any KPI is trusted.
--   1. Negative Age
--   2. Negative lead time (AppointmentDay earlier than the scheduling date)
--   3. Handcap > 1 (column is a count of disabilities, not a 0/1 flag)
--   4. Duplicate AppointmentID
--   5. Repeat-patient distribution
--   6. Date range and sparse weekend appointment days
--
-- Lead time definition used across the project:
--   lead_time_days = julianday(date(AppointmentDay)) - julianday(date(ScheduledDay))
--   i.e. calendar days between the scheduling date and the appointment date.
-- =============================================================================

DROP VIEW IF EXISTS v_appointments_typed;
CREATE VIEW v_appointments_typed AS
SELECT
    CAST(PatientId AS INTEGER)                                   AS patient_id,
    CAST(AppointmentID AS INTEGER)                               AS appointment_id,
    Gender                                                       AS gender,
    ScheduledDay                                                 AS scheduled_ts,
    AppointmentDay                                               AS appointment_ts,
    date(ScheduledDay)                                           AS scheduled_date,
    date(AppointmentDay)                                         AS appointment_date,
    CAST(Age AS INTEGER)                                         AS age,
    Neighbourhood                                                AS neighbourhood,
    CAST(Scholarship AS INTEGER)                                 AS scholarship,
    CAST(Hipertension AS INTEGER)                                AS hypertension,
    CAST(Diabetes AS INTEGER)                                    AS diabetes,
    CAST(Alcoholism AS INTEGER)                                  AS alcoholism,
    CAST(Handcap AS INTEGER)                                     AS handicap,
    CAST(SMS_received AS INTEGER)                                AS sms_received,
    "No-show"                                                    AS no_show_flag,
    CASE WHEN "No-show" = 'Yes' THEN 1 ELSE 0 END                AS is_no_show,
    CAST(julianday(date(AppointmentDay)) - julianday(date(ScheduledDay)) AS INTEGER) AS lead_time_days,
    CAST(strftime('%w', date(AppointmentDay)) AS INTEGER)        AS appt_dow_num
FROM raw_appointments;

-- Analysis population used by 02 and 03: rows with a valid (non-negative) lead time
-- and a valid (non-negative) age. Excluded rows are reported in dq_audit_summary.
DROP VIEW IF EXISTS v_appointments_clean;
CREATE VIEW v_appointments_clean AS
SELECT *
FROM v_appointments_typed
WHERE lead_time_days >= 0
  AND age >= 0;

-- -----------------------------------------------------------------------------
-- Row-level anomaly register
-- -----------------------------------------------------------------------------
DROP TABLE IF EXISTS dq_anomaly_register;
CREATE TABLE dq_anomaly_register AS
SELECT appointment_id, patient_id, 'NEGATIVE_AGE' AS rule_code,
       'Age = ' || age AS detail, scheduled_ts, appointment_ts, no_show_flag
FROM v_appointments_typed WHERE age < 0
UNION ALL
SELECT appointment_id, patient_id, 'NEGATIVE_LEAD_TIME',
       'lead_time_days = ' || lead_time_days, scheduled_ts, appointment_ts, no_show_flag
FROM v_appointments_typed WHERE lead_time_days < 0
UNION ALL
SELECT appointment_id, patient_id, 'HANDICAP_COUNT_GT_1',
       'Handcap = ' || handicap, scheduled_ts, appointment_ts, no_show_flag
FROM v_appointments_typed WHERE handicap > 1
UNION ALL
SELECT appointment_id, patient_id, 'AGE_OVER_100',
       'Age = ' || age, scheduled_ts, appointment_ts, no_show_flag
FROM v_appointments_typed WHERE age > 100
UNION ALL
SELECT appointment_id, patient_id, 'SCHEDULED_BEFORE_2016',
       'ScheduledDay = ' || scheduled_ts, scheduled_ts, appointment_ts, no_show_flag
FROM v_appointments_typed WHERE scheduled_date < '2016-01-01'
UNION ALL
SELECT appointment_id, patient_id, 'WEEKEND_APPOINTMENT',
       'Appointment weekday = ' || CASE appt_dow_num WHEN 6 THEN 'Saturday' WHEN 0 THEN 'Sunday' END,
       scheduled_ts, appointment_ts, no_show_flag
FROM v_appointments_typed WHERE appt_dow_num IN (0, 6);

-- -----------------------------------------------------------------------------
-- Duplicate AppointmentID check
-- -----------------------------------------------------------------------------
DROP TABLE IF EXISTS dq_duplicate_appointment_ids;
CREATE TABLE dq_duplicate_appointment_ids AS
SELECT appointment_id, COUNT(*) AS occurrences
FROM v_appointments_typed
GROUP BY appointment_id
HAVING COUNT(*) > 1;

-- -----------------------------------------------------------------------------
-- Repeat-patient distribution (appointments per PatientId)
-- -----------------------------------------------------------------------------
DROP TABLE IF EXISTS dq_repeat_patient_distribution;
CREATE TABLE dq_repeat_patient_distribution AS
WITH per_patient AS (
    SELECT patient_id, COUNT(*) AS appts, SUM(is_no_show) AS no_shows
    FROM v_appointments_typed
    GROUP BY patient_id
),
bucketed AS (
    SELECT patient_id, appts, no_shows,
           CASE
               WHEN appts = 1 THEN '1 appointment'
               WHEN appts = 2 THEN '2 appointments'
               WHEN appts = 3 THEN '3 appointments'
               WHEN appts BETWEEN 4 AND 5 THEN '4-5 appointments'
               WHEN appts BETWEEN 6 AND 10 THEN '6-10 appointments'
               ELSE '11+ appointments'
           END AS appointment_bucket,
           CASE
               WHEN appts = 1 THEN 1 WHEN appts = 2 THEN 2 WHEN appts = 3 THEN 3
               WHEN appts BETWEEN 4 AND 5 THEN 4 WHEN appts BETWEEN 6 AND 10 THEN 5 ELSE 6
           END AS bucket_order
    FROM per_patient
)
SELECT
    appointment_bucket,
    bucket_order,
    COUNT(*)                                   AS patients,
    SUM(appts)                                 AS appointments,
    SUM(no_shows)                              AS no_shows,
    ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM per_patient), 2) AS pct_of_patients,
    ROUND(100.0 * SUM(appts) / (SELECT SUM(appts) FROM per_patient), 2) AS pct_of_appointments,
    ROUND(100.0 * SUM(no_shows) / SUM(appts), 2) AS no_show_rate_pct
FROM bucketed
GROUP BY appointment_bucket, bucket_order
ORDER BY bucket_order;

-- -----------------------------------------------------------------------------
-- Appointment-day calendar: date range and sparse weekend days
-- -----------------------------------------------------------------------------
DROP TABLE IF EXISTS dq_appointment_day_calendar;
CREATE TABLE dq_appointment_day_calendar AS
SELECT
    appointment_date,
    CASE appt_dow_num WHEN 0 THEN 'Sunday' WHEN 1 THEN 'Monday' WHEN 2 THEN 'Tuesday'
         WHEN 3 THEN 'Wednesday' WHEN 4 THEN 'Thursday' WHEN 5 THEN 'Friday' ELSE 'Saturday' END AS weekday,
    COUNT(*)        AS appointments,
    SUM(is_no_show) AS no_shows,
    CASE WHEN appt_dow_num IN (0, 6) THEN 1 ELSE 0 END AS is_weekend,
    CASE WHEN COUNT(*) < 100 THEN 1 ELSE 0 END          AS is_sparse_day
FROM v_appointments_typed
GROUP BY appointment_date, appt_dow_num
ORDER BY appointment_date;

-- -----------------------------------------------------------------------------
-- Audit summary (one row per check)
-- -----------------------------------------------------------------------------
DROP TABLE IF EXISTS dq_audit_summary;
CREATE TABLE dq_audit_summary AS
SELECT 1 AS check_order, 'Total rows loaded' AS check_name,
       (SELECT COUNT(*) FROM v_appointments_typed) AS affected_rows,
       'Expected 110,527' AS note
UNION ALL
SELECT 2, 'Distinct AppointmentID',
       (SELECT COUNT(DISTINCT appointment_id) FROM v_appointments_typed),
       'AppointmentID should be unique per row'
UNION ALL
SELECT 3, 'Duplicate AppointmentID values',
       (SELECT COUNT(*) FROM dq_duplicate_appointment_ids),
       'Groups of AppointmentID occurring more than once'
UNION ALL
SELECT 4, 'Distinct PatientId',
       (SELECT COUNT(DISTINCT patient_id) FROM v_appointments_typed),
       'Patients repeat across appointments'
UNION ALL
SELECT 5, 'Distinct neighbourhoods (clinic sites)',
       (SELECT COUNT(DISTINCT neighbourhood) FROM v_appointments_typed),
       'Neighbourhood where the appointment takes place'
UNION ALL
SELECT 6, 'Negative Age',
       (SELECT COUNT(*) FROM v_appointments_typed WHERE age < 0),
       'Age = -1; excluded from analysis population'
UNION ALL
SELECT 7, 'Age over 100',
       (SELECT COUNT(*) FROM v_appointments_typed WHERE age > 100),
       'Age 102-115; implausible but retained and flagged'
UNION ALL
SELECT 8, 'Negative lead time (AppointmentDay before scheduling date)',
       (SELECT COUNT(*) FROM v_appointments_typed WHERE lead_time_days < 0),
       'All recorded as No-show = Yes; excluded from analysis population'
UNION ALL
SELECT 9, 'Handcap > 1 (disability count, not binary flag)',
       (SELECT COUNT(*) FROM v_appointments_typed WHERE handicap > 1),
       'Values 2, 3, 4 observed; treat Handcap as a count'
UNION ALL
SELECT 10, 'Scheduled before 2016',
       (SELECT COUNT(*) FROM v_appointments_typed WHERE scheduled_date < '2016-01-01'),
       'Long-lead bookings scheduled in Nov-Dec 2015'
UNION ALL
SELECT 11, 'Saturday appointments',
       (SELECT COUNT(*) FROM v_appointments_typed WHERE appt_dow_num = 6),
       'Sparse weekend operating day'
UNION ALL
SELECT 12, 'Sunday appointments',
       (SELECT COUNT(*) FROM v_appointments_typed WHERE appt_dow_num = 0),
       'No Sunday appointments in extract'
UNION ALL
SELECT 13, 'Null values in key columns',
       (SELECT COUNT(*) FROM raw_appointments
         WHERE PatientId IS NULL OR AppointmentID IS NULL OR ScheduledDay IS NULL
            OR AppointmentDay IS NULL OR Age IS NULL OR Neighbourhood IS NULL
            OR SMS_received IS NULL OR "No-show" IS NULL),
       'Completeness check'
UNION ALL
SELECT 14, 'Unexpected No-show values',
       (SELECT COUNT(*) FROM raw_appointments WHERE "No-show" NOT IN ('Yes', 'No')),
       'Domain check: Yes / No'
UNION ALL
SELECT 15, 'Unexpected SMS_received values',
       (SELECT COUNT(*) FROM raw_appointments WHERE SMS_received NOT IN (0, 1)),
       'Domain check: 0 / 1'
UNION ALL
SELECT 16, 'Analysis population (lead time >= 0 and Age >= 0)',
       (SELECT COUNT(*) FROM v_appointments_clean),
       'Rows used by 02_kpi_mart.sql and 03_simpsons_paradox_sms.sql'
ORDER BY check_order;

-- Date range summary
DROP TABLE IF EXISTS dq_date_range;
CREATE TABLE dq_date_range AS
SELECT
    MIN(scheduled_date)   AS min_scheduled_date,
    MAX(scheduled_date)   AS max_scheduled_date,
    MIN(appointment_date) AS min_appointment_date,
    MAX(appointment_date) AS max_appointment_date,
    COUNT(DISTINCT appointment_date) AS distinct_appointment_days,
    (SELECT SUM(is_weekend) FROM dq_appointment_day_calendar) AS weekend_appointment_days,
    (SELECT SUM(is_sparse_day) FROM dq_appointment_day_calendar) AS sparse_appointment_days,
    (SELECT SUM(appointments) FROM dq_appointment_day_calendar WHERE is_weekend = 1) AS weekend_appointments
FROM v_appointments_typed;
