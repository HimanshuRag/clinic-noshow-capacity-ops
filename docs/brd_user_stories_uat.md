# BRD / FRD, User Stories, UAT and Multi-Site Rollout Governance

Author: Himanshu Raghav

## 1. Business Requirements Document (BRD)

### 1.1 Background
Public clinic appointments in the Vitoria extract show 22,314 no-shows out of 110,521 analysis appointments (20.19%). Missed slots are unused capacity. Same-day bookings rarely no-show (4.65%), while bookings made 15 or more days ahead no-show above 32%.

### 1.2 Business objectives
| ID | Objective | Measure |
|---|---|---|
| BO-01 | Reduce no-shows on advance bookings | Advance-booking no-show rate vs baseline |
| BO-02 | Recover released slots | Share of cancelled / released slots refilled from waitlist |
| BO-03 | Target effort where no-show volume is concentrated | Tier 1 sites (22 sites, 59.68% of no-shows) covered in Wave 1 |
| BO-04 | Stop misleading SMS reporting | SMS performance reported stratified by lead time |

### 1.3 Scope
In scope: targeted reminders for lead time >= 4 days, confirmation capture, waitlist backfill, manager escalation, site scorecard, data-quality quarantine.
Out of scope: clinical scheduling rules, changes to same-day booking policy, patient billing.

### 1.4 Stakeholders
Municipal health operations, clinic site managers, scheduling desk, patients, IT / Power Platform team, data protection officer.

### 1.5 Assumptions and constraints
- SMS association is observational; impact must be confirmed in a pilot.
- Business case figures are Illustrative Operational Assumptions.
- Patient contact requires consent.

## 2. Functional Requirements Document (FRD)

| FR ID | Requirement | Priority |
|---|---|---|
| FR-01 | Quarantine appointments with negative lead time or negative age before scoring | Must |
| FR-02 | Classify each appointment into lead-time buckets: Same-day (0d), 1-3d, 4-7d, 8-14d, 15-30d, 31+d | Must |
| FR-03 | Compute prior no-show history segment using only visits completed before the scheduling date | Must |
| FR-04 | Assign each clinic site a rollout tier using the documented tier rules | Must |
| FR-05 | Send T-72h reminder to eligible appointments (lead time >= 4 days, consent) | Must |
| FR-06 | Parse confirmation replies into Confirmed, Cancelled, Unclear | Must |
| FR-07 | Send T-24h reminder when no reply is received | Must |
| FR-08 | Offer released slots to waitlist candidates in priority order with SLA expiry | Must |
| FR-09 | Escalate to clinic manager when waitlist is exhausted or SLA breached | Should |
| FR-10 | Report SMS no-show rates by lead-time bucket on the dashboard | Must |
| FR-11 | Enforce row-level security by clinic site manager | Must |

## 3. User stories (INVEST) with acceptance criteria

### US-01 Data-quality quarantine
As a data analyst, I want invalid appointments quarantined so that KPIs are not distorted.
```gherkin
Given the raw extract of 110,527 appointments
When the data-quality audit runs
Then 5 appointments with negative lead time and 1 appointment with negative age are written to the anomaly register
And the analysis population contains 110,521 appointments
```

### US-02 Lead-time risk visibility
As a clinic operations lead, I want no-show rates by lead-time bucket so that I can focus reminders on high-risk bookings.
```gherkin
Given the analysis population
When I open the lead-time view
Then six buckets are shown from Same-day (0d) to 31+d
And the same-day no-show rate is 4.65% and the 31+d no-show rate is 33.00%
```

### US-03 Correct SMS performance reporting
As a performance manager, I want SMS results stratified by lead time so that I do not conclude that reminders increase no-shows.
```gherkin
Given SMS and No-SMS appointments
When the SMS report is generated
Then the overall rates and the lead-time stratified rates are both displayed
And each comparable lead-time bucket shows whether the SMS group is lower or higher
```

### US-04 Targeted reminder
As a scheduling coordinator, I want reminders sent at T-72h to long-lead appointments that need them so that patients can confirm or cancel early.
```gherkin
Given an appointment with lead time of at least 4 days and patient SMS consent
When the appointment reaches 72 hours before its start
Then a reminder with confirm and cancel options is sent
And the reminder status is recorded as "T-72h sent"
And same-day appointments receive no targeted reminder
```

### US-05 Confirmation reply parsing
As a scheduling coordinator, I want patient replies classified automatically so that cancellations release slots quickly.
```gherkin
Given a reminder has been sent
When the patient replies "SIM" or "NAO"
Then the appointment is marked Confirmed or Cancelled respectively
And any other reply is routed to the scheduling desk as Unclear
```

### US-06 Waitlist backfill and escalation
As a clinic site manager, I want released slots offered to the waitlist and escalated to me if unfilled so that capacity is recovered.
```gherkin
Given an appointment is cancelled after a reminder
When the slot is released
Then the slot is offered to waitlist candidates for the same site in priority order
And if no candidate accepts before the waitlist is exhausted, I receive an escalation within the SLA
```

## 4. UAT test matrix

| Test ID | Story | Scenario | Expected result | Type |
|---|---|---|---|---|
| UAT-01 | US-01 | Load raw extract | 110,527 rows loaded; anomaly register populated | Data |
| UAT-02 | US-01 | Negative lead time row | Excluded from analysis population | Data |
| UAT-03 | US-02 | Lead-time bucket boundaries 0, 1, 3, 4, 7, 8, 14, 15, 30, 31 | Each maps to the correct bucket | Functional |
| UAT-04 | US-03 | Overall SMS comparison | Shows 27.57% SMS vs 16.70% No-SMS | Reporting |
| UAT-05 | US-03 | Stratified SMS comparison | SMS lower in all 5 comparable buckets | Reporting |
| UAT-06 | US-04 | Lead time 3 days | No targeted reminder scheduled | Functional |
| UAT-07 | US-04 | Lead time 10 days, consent Yes | T-72h reminder sent once | Functional |
| UAT-08 | US-04 | Consent No | No reminder sent | Compliance |
| UAT-09 | US-05 | Reply " sim " | Confirmed | Functional |
| UAT-10 | US-05 | Reply "talvez" | Unclear, routed to desk | Negative |
| UAT-11 | US-06 | Cancellation with waitlist candidate | Slot offered and reassigned on acceptance | Functional |
| UAT-12 | US-06 | Waitlist exhausted | Manager escalation created | Functional |
| UAT-13 | RLS | Site manager signs in | Only assigned site visible | Security |
| UAT-14 | US-02 | Saturday appointments | Shown as sparse weekend day (39 appointments) | Reporting |

## 5. Three-wave multi-site rollout governance

### 5.1 Waves
| Wave | Sites | Entry criteria | Exit criteria |
|---|---|---|---|
| Wave 1 Pilot | Tier 1 Priority Rollout sites with highest no-show volume (JARDIM CAMBURI, MARIA ORTIZ, ITARARÉ, RESISTÊNCIA, CENTRO) | DQ quarantine live, UAT passed, consent process approved | 4 weeks stable operation; reminder delivery and reply parsing within tolerance; pilot comparison reviewed |
| Wave 2 Scale | Remaining Tier 1 sites and Tier 2 Standard sites (43) | Wave 1 exit met; defects closed | All Wave 2 sites live; KPI reporting stratified by lead time |
| Wave 3 Complete | Tier 3 Low-Volume sites (16) | Wave 2 exit met | All 81 sites live; hypercare closed |

### 5.2 RACI
| Activity | Operations sponsor | BA | Site manager | Scheduling desk | Power Platform team | Data protection |
|---|---|---|---|---|---|---|
| Approve business case | A | R | C | I | C | C |
| Requirements and UAT design | C | R/A | C | C | I | I |
| Flow build and integration | I | C | I | I | R/A | C |
| UAT execution | I | A | R | R | C | I |
| Consent and privacy review | C | C | I | I | C | R/A |
| Go/no-go decision | A | R | C | I | C | C |
| Hypercare support | I | C | A | R | R | I |

R = Responsible, A = Accountable, C = Consulted, I = Informed.

### 5.3 Go/No-Go gates
| Gate | Criteria |
|---|---|
| G1 Requirements sign-off | BRD/FRD approved; KPI definitions agreed |
| G2 Build complete | Flow steps pass system tests; error handling verified |
| G3 UAT sign-off | All Must test cases pass; no open Severity 1 defects |
| G4 Privacy | Consent capture and RLS verified |
| G5 Wave go-live | Site readiness checklist complete; rollback plan agreed |
| G6 Wave exit | KPI review; decision to proceed, adjust or stop |

Rollback: disable reminder flow per site and revert to the As-Is SMS batch without changing booked appointments.
