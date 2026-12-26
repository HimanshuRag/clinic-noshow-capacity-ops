# Clinic No-Show Capacity Operations

Business analyst case study on real public clinic appointments in Vitória, Brazil: where missed appointments consume capacity, why a blanket reading of SMS reminders is misleading, which clinic sites should go first in a rollout, and what a targeted reminder and waitlist backfill programme could recover under explicit assumptions.

**Author:** Himanshu Raghav ([GitHub: HimanshuRag](https://github.com/HimanshuRag)) · Business Analyst & Operations

## Executive summary

The extract holds **110,527** appointments. After excluding **5** appointments with a negative lead time and **1** with a negative age, the analysis population is **110,521** appointments with **22,314** no-shows, a no-show rate of **20.19%**.

- **Lead time drives risk.** Same-day bookings are 34.89% of appointments and no-show at only **4.65%**. The rate jumps to 22.89% for 1-3 day lead times and reaches **33.00%** for 31+ days.
- **The SMS reminder paradox.** Overall, appointments that received an SMS no-show at **27.57%**, against **16.70%** for appointments with no SMS. Split by lead time, the SMS group is lower in **all 5** buckets where both groups exist. Same-day bookings never receive an SMS (0 of 38,562) and rarely no-show, so they pull the overall No-SMS rate down. This is Simpson's Paradox. Across advance bookings, the No-SMS rate is **29.44%** and the SMS rate is **27.57%**.
- **Prior behaviour matters.** Appointments by patients who never missed a prior completed visit no-show at 13.50%, against 24.18% where the prior no-show rate was 50% or more.
- **Rollout focus.** Of 81 clinic neighbourhood sites, **22** are Tier 1 Priority Rollout and account for **59.68%** of no-shows. The largest no-show volumes are JARDIM CAMBURI (1,465), MARIA ORTIZ (1,219), ITARARÉ (923), RESISTÊNCIA (905) and CENTRO (703).
- **Illustrative business case.** Under the base assumptions, targeted reminders plus waitlist backfill recover **4,614** slots in the observation window (637 from reminders, 3,977 from backfill), about 20.68% of analysis no-shows.

## Data disclosure

| Category | What it covers |
|---|---|
| **Real Public Data** | Medical Appointment No-Shows (KaggleV2-May-2016): 110,527 rows, appointment dates 2016-04-29 to 2016-06-08, 81 neighbourhoods. All counts, rates, data-quality findings, segments and tiers come from this data via SQLite. |
| **Illustrative Operational Assumptions** | Reminder realisation (25% / 50% / 75% of the observed within-bucket SMS gap), waitlist backfill capture (10% / 20% / 30%), and slot value (BRL 40 / 60 / 80). These are planning assumptions, not observed savings. SMS differences are observational associations, not measured causal effects. |

## Key verified metrics

| Metric | Value |
|---|---:|
| Raw rows | 110,527 |
| Analysis population | 110,521 |
| No-shows (analysis) | 22,314 |
| No-show rate (analysis) | 20.19% |
| Distinct patients (raw) | 62,299 |
| Clinic neighbourhood sites | 81 |
| Negative Age | 1 |
| Negative lead time | 5 |
| Handcap > 1 | 199 |
| Duplicate AppointmentID | 0 |
| Saturday appointments (1 sparse weekend day) | 39 |
| Same-day appointments | 38,562 |
| Same-day no-show rate | 4.65% |
| 31+d no-show rate | 33.00% |
| Overall No-SMS no-show rate | 16.70% |
| Overall SMS no-show rate | 27.57% |
| Advance No-SMS no-show rate | 29.44% |
| Advance SMS no-show rate | 27.57% |
| Lead-time standardized SMS gap (advance bookings) | -4.82 pp |
| Tier 1 / Tier 2 / Tier 3 sites | 22 / 43 / 16 |
| Long-lead (4+ days) appointments without SMS | 22,708 |
| Base-case illustrative slots recovered | 4,614 |

All values are produced by `scripts/run_pipeline.py` and stored in `outputs/tables/`.

## Data-quality audit

| Check | Result | Treatment |
|---|---|---|
| Negative Age | 1 row (Age = -1) | Excluded from analysis |
| Negative lead time (AppointmentDay before scheduling date) | 5 rows, all No-show = Yes | Excluded from analysis |
| Handcap > 1 | 199 rows (values 2, 3, 4) | Retained; Handcap modelled as a disability count |
| Duplicate AppointmentID | 0 | None needed |
| Age over 100 | 7 rows | Flagged, retained |
| Scheduled before 2016 | 62 rows | Informational (long-lead bookings) |
| Weekend days | 39 Saturday appointments on 1 day; no Sunday | Flagged as sparse |
| Repeat patients | 37,920 of 62,299 patients have 1 appointment; 248 patients have 11+ | Used for history segmentation |

## SMS Reminder Paradox

| Lead-time bucket | No SMS appointments | No SMS no-show rate | SMS appointments | SMS no-show rate | SMS minus No SMS |
|---|---:|---:|---:|---:|---:|
| Overall (all bookings) | 75,039 | 16.70% | 35,482 | 27.57% | +10.87 pp |
| Same-day (0d) | 38,562 | 4.65% | 0 | n/a | n/a |
| 1-3d | 13,769 | 22.99% | 906 | 21.30% | -1.69 pp |
| 4-7d | 6,868 | 27.11% | 10,642 | 23.97% | -3.14 pp |
| 8-14d | 5,021 | 33.76% | 7,004 | 28.11% | -5.65 pp |
| 15-30d | 6,851 | 36.87% | 10,520 | 29.80% | -7.07 pp |
| 31+d | 3,968 | 37.53% | 6,410 | 30.20% | -7.33 pp |

Decision implication: do not withdraw SMS on the overall comparison. Target reminders at advance bookings, and evaluate them with a controlled pilot.

## Charts

![SMS Reminder Paradox](outputs/charts/01_simpsons_paradox_sms.svg)

![Lead-time decay](outputs/charts/02_lead_time_decay.svg)

![Clinic site tier scorecard](outputs/charts/03_clinic_site_tier_scorecard.svg)

![Capacity recovery sensitivity](outputs/charts/04_capacity_recovery_sensitivity.svg)

## Site tiering rules

- **Tier 3 Low-Volume:** fewer than 300 appointments.
- **Tier 1 Priority Rollout:** at least 300 appointments and (450 or more no-shows, or no-show rate of 23% or more).
- **Tier 2 Standard:** at least 300 appointments and not Tier 1.

| Tier | Sites | Appointments | No-shows | No-show rate | Share of no-shows |
|---|---:|---:|---:|---:|---:|
| Tier 1 Priority Rollout | 22 | 64,392 | 13,316 | 20.68% | 59.68% |
| Tier 2 Standard | 43 | 44,077 | 8,582 | 19.47% | 38.46% |
| Tier 3 Low-Volume | 16 | 2,052 | 416 | 20.27% | 1.86% |

## Illustrative capacity recovery business case

Eligible reminder cohort: **22,708** appointments with lead time of 4+ days and no SMS. Applying the observed within-bucket gap to each bucket gives **1,274.57** gross addressable no-shows.

| Scenario | Reminder realisation | Backfill capture | Reminder slots | Backfill slots | Total slots recovered | Share of no-shows | Illustrative value (BRL) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Low | 25% | 10% | 318.6 | 2,020.3 | 2,339.0 | 10.48% | 93,559 |
| Base | 50% | 20% | 637.3 | 3,976.9 | 4,614.2 | 20.68% | 276,854 |
| High | 75% | 30% | 955.9 | 5,869.8 | 6,825.7 | 30.59% | 546,060 |

Sensitivity matrix, total slots recovered:

| Reminder realisation \ Backfill capture | Low (10%) | Base (20%) | High (30%) |
|---|---:|---:|---:|
| Low (25%) | 2,339.0 | 4,359.3 | 6,379.6 |
| Base (50%) | 2,625.8 | 4,614.2 | 6,602.7 |
| High (75%) | 2,912.5 | 4,869.1 | 6,825.7 |

Backfill pool = 20,522 no-shows on advance bookings (lead time of 1+ days), minus slots already recovered by reminders. All figures in this section are Illustrative Operational Assumptions.

## Recommendations

1. Report SMS performance by lead-time bucket; the overall comparison is confounded by same-day bookings.
2. Send targeted T-72h and T-24h reminders to long-lead appointments, prioritising patients with a prior no-show rate of 50% or more and Tier 1 sites.
3. Capture confirm / cancel replies and backfill released slots from a waitlist, with clinic manager escalation.
4. Pilot in the top Tier 1 sites before scaling (see rollout governance).
5. Quarantine negative lead-time and negative-age records in the scheduling feed.

## Repository structure

```text
clinic-noshow-capacity-ops/
  sql/
    01_data_quality_audit.sql
    02_kpi_mart.sql
    03_simpsons_paradox_sms.sql
  scripts/run_pipeline.py
  docs/
    bpmn_process_and_power_automate.md
    bi_semantic_model_and_kpis.md
    brd_user_stories_uat.md
  outputs/
    tables/        exported CSV summaries and pipeline_summary.json
    charts/        four SVG charts (PNG copies are generated locally)
  tests/test_verification.py
  requirements.txt
  LICENSE
```

## Reproduce

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python scripts/run_pipeline.py
python -m pytest tests/test_verification.py -v
```

The pipeline uses `../_raw/clinic-noshow/KaggleV2-May-2016.csv` when present (or `data/KaggleV2-May-2016.csv`), and otherwise downloads the public file from the GitHub mirror. The raw CSV and the generated SQLite database are gitignored.

## BA skills demonstrated

SQL data-quality auditing and KPI marts · Simpson's Paradox diagnosis · segmentation and site tiering · scenario business case with sensitivity · BPMN 2.0 As-Is / To-Be · Power Automate flow design · Power BI star schema, DAX, Tableau LOD and RLS · BRD/FRD, INVEST user stories, Gherkin, UAT · multi-site rollout governance.
