# BI Semantic Model and KPI Specification

Author: Himanshu Raghav
Tools: Power BI (DAX), Tableau (LOD expressions), SQLite mart produced by `scripts/run_pipeline.py`.

## 1. Star schema

```mermaid
erDiagram
    fact_appointments }o--|| dim_patient : patient_key
    fact_appointments }o--|| dim_clinic_site : clinic_site_key
    fact_appointments }o--|| dim_date : appointment_date_key
    fact_appointments }o--|| dim_date : scheduled_date_key
    fact_appointments {
        int appointment_id PK
        int patient_key FK
        int clinic_site_key FK
        date appointment_date_key FK
        date scheduled_date_key FK
        int lead_time_days
        string lead_time_bucket
        int sms_received
        int is_no_show
        int prior_appointments
        int prior_no_shows
        string history_segment
        int appointment_count
    }
    dim_patient {
        int patient_key PK
        int patient_id
        string gender
        int age_band
        int scholarship
        int hypertension
        int diabetes
        int alcoholism
        int handicap_count
    }
    dim_clinic_site {
        int clinic_site_key PK
        string neighbourhood
        string rollout_tier
        int site_appointments
        decimal site_no_show_rate
    }
    dim_date {
        date date_key PK
        int year
        string month
        string weekday
        int is_weekend
        int is_sparse_day
    }
```

Design notes

- Grain of `fact_appointments`: one row per AppointmentID. `appointment_count` = 1 supports additive counts.
- `dim_date` plays two roles (appointment date and scheduled date). Mark appointment date as the active relationship; use `USERELATIONSHIP` for scheduled-date analysis.
- `dim_patient` stores Handcap as `handicap_count` because values 2-4 occur (199 rows with Handcap > 1).
- Rows with negative lead time (5) or negative age (1) are quarantined in `dq_anomaly_register` and excluded from the fact table (analysis population 110,521).
- `history_segment` is computed from appointments of the same patient whose appointment date is earlier than the current scheduling date.

## 2. KPI dictionary

| KPI | Definition | Formula | Verified value |
|---|---|---|---:|
| Appointments | Analysis population | COUNT(appointment_id) | 110,521 |
| No-shows | Appointments with No-show = Yes | SUM(is_no_show) | 22,314 |
| No-show rate | No-shows / Appointments | SUM(is_no_show) / COUNT(*) | 20.19% |
| Attendance rate | 1 - No-show rate | | 79.81% |
| SMS coverage | Appointments with SMS received / Appointments | | 32.10% |
| Same-day share | Lead time 0 appointments / Appointments | | 34.89% |
| Same-day no-show rate | No-show rate where lead time = 0 | | 4.65% |
| Long-lead no-show rate | No-show rate where lead time >= 31 days | | 33.00% |
| No-SMS no-show rate (overall) | | | 16.70% |
| SMS no-show rate (overall) | | | 27.57% |
| Advance No-SMS no-show rate | Lead time >= 1, SMS = 0 | | 29.44% |
| Advance SMS no-show rate | Lead time >= 1, SMS = 1 | | 27.57% |
| Tier 1 sites | Sites meeting Tier 1 rule | | 22 |
| Tier 1 share of no-shows | | | 59.68% |

## 3. Power BI DAX measures

```DAX
Appointments = SUM ( fact_appointments[appointment_count] )

No-Shows = SUM ( fact_appointments[is_no_show] )

No-Show Rate = DIVIDE ( [No-Shows], [Appointments] )

Attendance Rate = 1 - [No-Show Rate]

SMS Coverage = DIVIDE ( SUM ( fact_appointments[sms_received] ), [Appointments] )

No-Show Rate No SMS =
CALCULATE ( [No-Show Rate], fact_appointments[sms_received] = 0 )

No-Show Rate SMS =
CALCULATE ( [No-Show Rate], fact_appointments[sms_received] = 1 )

SMS Gap pp = ( [No-Show Rate SMS] - [No-Show Rate No SMS] ) * 100

Advance Bookings No-Show Rate =
CALCULATE ( [No-Show Rate], fact_appointments[lead_time_days] >= 1 )

No-Show Rate vs Overall =
VAR OverallRate = CALCULATE ( [No-Show Rate], ALL ( dim_clinic_site ) )
RETURN DIVIDE ( [No-Show Rate], OverallRate )

Site Rank by No-Shows =
RANKX ( ALL ( dim_clinic_site[neighbourhood] ), [No-Shows], , DESC, DENSE )

Scheduled Month Appointments =
CALCULATE ( [Appointments], USERELATIONSHIP ( fact_appointments[scheduled_date_key], dim_date[date_key] ) )

Targeted Reminder Eligible =
CALCULATE (
    [Appointments],
    fact_appointments[lead_time_days] >= 4,
    fact_appointments[sms_received] = 0
)
```

## 4. Tableau LOD expressions

```text
// No-show rate
SUM([is_no_show]) / COUNT([appointment_id])

// Overall no-show rate independent of view filters on site
{ FIXED : SUM([is_no_show]) } / { FIXED : COUNT([appointment_id]) }

// Site no-show rate
{ FIXED [neighbourhood] : SUM([is_no_show]) } / { FIXED [neighbourhood] : COUNT([appointment_id]) }

// Site volume for tiering
{ FIXED [neighbourhood] : COUNT([appointment_id]) }

// Patient appointment count (repeat-patient distribution)
{ FIXED [patient_id] : COUNT([appointment_id]) }

// SMS no-show rate within lead-time bucket (Simpson check)
{ FIXED [lead_time_bucket], [sms_received] : SUM([is_no_show]) }
/ { FIXED [lead_time_bucket], [sms_received] : COUNT([appointment_id]) }

// Rollout tier
IF { FIXED [neighbourhood] : COUNT([appointment_id]) } < 300 THEN "Tier 3 Low-Volume"
ELSEIF { FIXED [neighbourhood] : SUM([is_no_show]) } >= 450
    OR { FIXED [neighbourhood] : SUM([is_no_show]) } / { FIXED [neighbourhood] : COUNT([appointment_id]) } >= 0.23
THEN "Tier 1 Priority Rollout"
ELSE "Tier 2 Standard"
END
```

## 5. Row-Level Security

| Role | Rule | DAX filter on dim_clinic_site |
|---|---|---|
| Clinic Site Manager | Sees only assigned neighbourhood | `dim_clinic_site[neighbourhood] = LOOKUPVALUE ( UserSiteMap[neighbourhood], UserSiteMap[user_email], USERPRINCIPALNAME() )` |
| Regional Coordinator | Sees assigned rollout wave / tier | `dim_clinic_site[rollout_tier] IN VALUES ( UserTierMap[rollout_tier] )` |
| Network Operations | Sees all sites | No filter |

- `UserSiteMap` maps manager email to one or more neighbourhoods and is maintained by operations administration.
- RLS filters dimension tables and propagates to `fact_appointments` through single-direction relationships.
- Patient identifiers are hidden from site manager views; only aggregated counts are exposed.
- Test each role with "View as" before each rollout wave.

## 6. Four-page executive dashboard wireframe

### Page 1 - Executive overview
```text
+--------------------------------------------------------------------------------+
| Clinic No-Show & Capacity Operations        [Month] [Site Tier] [Lead-time]    |
+----------------+----------------+----------------+----------------+------------+
| Appointments   | No-show rate   | No-shows       | SMS coverage   | Same-day % |
| 110,521        | 20.19%         | 22,314         | 32.10%         | 34.89%     |
+----------------+----------------+----------------+----------------+------------+
| Monthly no-show rate trend              | Day-of-week utilization              |
|                                         |                                      |
+-----------------------------------------+--------------------------------------+
| Data-quality banner: 5 negative lead times, 1 negative age excluded             |
+--------------------------------------------------------------------------------+
```

### Page 2 - Lead time and SMS paradox
```text
+--------------------------------------------------------------------------------+
| Lead-time decay curve (volume bars + no-show rate line)                         |
+-----------------------------------------+--------------------------------------+
| Overall SMS vs No-SMS (misleading)      | Stratified SMS vs No-SMS by bucket   |
| 27.57% vs 16.70%                        | SMS lower in 5 of 5 buckets          |
+-----------------------------------------+--------------------------------------+
| Insight: same-day bookings never receive SMS and no-show at 4.65%              |
+--------------------------------------------------------------------------------+
```

### Page 3 - Clinic site scorecard
```text
+--------------------------------------------------------------------------------+
| Tier summary: Tier 1 = 22 sites | Tier 2 = 43 sites | Tier 3 = 16 sites        |
+----------------------------------------------------+---------------------------+
| Site table: rank, site, appointments, no-shows,    | Map / bar of top sites    |
| rate, index vs overall, SMS coverage, tier         | coloured by tier          |
+----------------------------------------------------+---------------------------+
| Patient prior-history segments and no-show rates                               |
+--------------------------------------------------------------------------------+
```

### Page 4 - Capacity recovery business case (illustrative)
```text
+--------------------------------------------------------------------------------+
| ILLUSTRATIVE OPERATIONAL ASSUMPTIONS - not observed savings                    |
+----------------+----------------+----------------+-----------------------------+
| Low 2,339      | Base 4,614     | High 6,826     | Sensitivity matrix 3 x 3    |
+----------------+----------------+----------------+-----------------------------+
| Reminder opportunity by lead-time bucket (eligible no-SMS, observed gap)        |
+--------------------------------------------------------------------------------+
| Assumption controls: reminder realisation, backfill capture, slot value        |
+--------------------------------------------------------------------------------+
```
