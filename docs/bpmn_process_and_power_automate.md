# Process Design: As-Is vs To-Be BPMN 2.0 and Power Automate Specification

Project: Clinic No-Show Capacity Operations
Author: Himanshu Raghav
Scope: appointment reminder, confirmation and slot backfill for public clinic sites (neighbourhoods) in the Medical Appointment No-Shows extract.

All process timings below are design proposals. The source data records only whether an SMS was received, not when it was sent or whether the patient replied.

## 1. Problem statement from the data

- Analysis population: 110,521 appointments; 22,314 no-shows (20.19%).
- Same-day bookings: 38,562 appointments (34.89%), no-show rate 4.65%, and none received an SMS.
- Advance bookings (lead time >= 1 day) carry most of the no-show volume. No-show rate rises from 22.89% (1-3d) to 33.00% (31+d).
- Overall, SMS-received appointments no-show at 27.57% vs 16.70% for No-SMS. Stratified by lead time, the SMS group is lower in all 5 comparable buckets (for example 15-30d: 29.80% vs 36.87%). The overall comparison is a Simpson's Paradox driven by same-day bookings.
- 22,708 long-lead appointments (lead time >= 4 days) received no SMS and are the targeted reminder cohort.

## 2. As-Is process

Observed behaviour inferred from the data: reminders are not sent to same-day bookings, coverage of advance bookings is partial (about 60% for lead times of 4 days or more, 6.17% for 1-3d), and there is no recorded confirmation or backfill step.

```mermaid
flowchart LR
    subgraph P["Patient"]
        A1([Need for appointment])
        A2[Receive SMS reminder?]
        A3{Attend?}
    end
    subgraph R["Clinic scheduling desk"]
        B1[Book appointment in scheduling system]
        B2{Lead time allows SMS batch?}
        B3[Include in daily SMS batch]
        B4[No reminder]
        B5[Appointment day: register attendance or no-show]
        B6[Slot unused - capacity lost]
    end
    A1 --> B1 --> B2
    B2 -- "Yes, partial coverage" --> B3 --> A2
    B2 -- "No / not selected" --> B4
    A2 --> A3
    B4 --> A3
    A3 -- Yes --> B5
    A3 -- No --> B6
```

As-Is pain points

| # | Pain point | Evidence in data |
|---|---|---|
| 1 | Reminder coverage is not targeted by risk | 1-3d SMS coverage 6.17%; 22,708 long-lead appointments without SMS |
| 2 | No confirmation loop | No reply field exists; attendance only known on the day |
| 3 | No backfill of released slots | 22,314 no-shows in the analysis population |
| 4 | Blanket reading of SMS performance | Overall SMS rate 27.57% vs No-SMS 16.70% misleads decisions |
| 5 | Data-quality defects unmonitored | 5 negative lead times, 1 negative age, 199 Handcap > 1 |

## 3. To-Be process (BPMN 2.0)

```mermaid
flowchart LR
    S([Appointment booked]) --> G1{Lead time >= 4 days?}
    G1 -- "No: same-day / 1-3d" --> L1[Standard booking - no targeted reminder]
    G1 -- Yes --> R1[Score risk: lead-time bucket, prior no-show history, site tier]
    R1 --> T1[/Timer T-72h/]
    T1 --> M1[Send targeted reminder with confirm / cancel options]
    M1 --> E1{Reply by T-48h?}
    E1 -- Confirm --> C1[Mark confirmed]
    E1 -- Cancel --> X1[Release slot]
    E1 -- No reply --> T2[/Timer T-24h/]
    T2 --> M2[Send second reminder]
    M2 --> E2{Reply by T-12h?}
    E2 -- Confirm --> C1
    E2 -- Cancel --> X1
    E2 -- No reply --> N1[Flag unconfirmed - keep slot, monitor]
    X1 --> W1[Offer slot to waitlist in priority order]
    W1 --> E3{Waitlist patient accepts within SLA?}
    E3 -- Yes --> C2[Reassign slot and confirm]
    E3 -- No --> W2{More waitlist candidates?}
    W2 -- Yes --> W1
    W2 -- No --> K1[Escalate to clinic manager]
    K1 --> K2[Manager decides controlled overbooking or release]
    C1 --> D([Appointment day])
    C2 --> D
    N1 --> D
    L1 --> D
    K2 --> D
```

BPMN elements used: start/end events, timer intermediate events (T-72h, T-24h), exclusive gateways, send tasks, user task (manager escalation).

## 4. Business rules

| Rule ID | Rule |
|---|---|
| BR-01 | Targeted reminders apply only to appointments with lead time >= 4 days, so T-72h occurs after booking. |
| BR-02 | Priority within the cohort: prior no-show rate >= 50%, then Tier 1 Priority Rollout sites, then lead time >= 15 days. |
| BR-03 | Same-day bookings are excluded from SMS reminders. |
| BR-04 | A cancel reply releases the slot immediately; a confirm reply locks it. |
| BR-05 | No reply after the second reminder keeps the slot but flags it as unconfirmed. |
| BR-06 | Waitlist offers expire after the configured SLA (proposed 4 hours during clinic hours). |
| BR-07 | Controlled overbooking is capped per site-day and requires clinic manager approval during rollout. |
| BR-08 | Rows failing data-quality rules (negative lead time, negative age) are quarantined before scoring. |

## 5. Power Automate cloud flow specification

Flow name: `ClinicOps - Targeted Reminder and Waitlist Backfill`
Type: Scheduled cloud flow plus Dataverse triggers.

### 5.1 Trigger

- Recurrence: every 1 hour, clinic operating hours, Monday to Friday, plus the single Saturday session if the site operates.
- Alternative: Dataverse "When a row is added" on Appointments for newly booked long-lead appointments to schedule reminder timestamps.

### 5.2 Data sources

| Source | Use |
|---|---|
| Dataverse table `Appointments` | AppointmentID, PatientId, AppointmentDateTime, ScheduledDateTime, Neighbourhood, ReminderStatus, ConfirmationStatus |
| Dataverse table `PatientContact` | Mobile number, SMS consent |
| Dataverse table `Waitlist` | Site, preferred window, priority, status |
| Dataverse table `ClinicSite` | Tier, manager email, overbooking cap |
| SQL views from this project | Risk segment inputs: lead-time bucket, prior history segment, rollout tier |

### 5.3 Flow steps

1. **List rows** - Appointments where AppointmentDateTime is within the next 72 hours, LeadTimeDays >= 4, ReminderStatus = 'Not sent', consent = Yes.
2. **Filter** - apply BR-02 priority ordering.
3. **Apply to each** appointment due for T-72h:
   - Send SMS through the approved SMS connector with confirm / cancel keywords.
   - Update ReminderStatus = 'T-72h sent', ReminderSentAt = utcNow().
4. **Inbound SMS webhook** (separate automated cloud flow, "When an SMS is received"):
   - Parse reply: normalize trim + upper case.
   - Condition: reply in {SIM, S, YES, Y, 1, CONFIRMAR} -> ConfirmationStatus = 'Confirmed'.
   - Condition: reply in {NAO, NÃO, N, NO, 0, CANCELAR} -> ConfirmationStatus = 'Cancelled', call child flow **Release and Backfill**.
   - Otherwise -> ConfirmationStatus = 'Unclear', route to scheduling desk queue.
5. **T-24h branch** - List rows where T-72h sent, no reply, appointment within 24 hours; send second reminder; set ReminderStatus = 'T-24h sent'.
6. **T-12h branch** - still no reply: set ConfirmationStatus = 'Unconfirmed'.
7. **Child flow Release and Backfill**:
   - Set slot status = 'Released'.
   - List Waitlist rows for the same site and compatible window, ordered by priority.
   - Offer slot to first candidate; Delay until SLA or response.
   - If accepted, reassign and confirm; if declined or expired, move to next candidate.
   - If waitlist exhausted, start **SLA escalation**.
8. **SLA escalation** - post to clinic manager (Teams message and email) with slot details; manager approves controlled overbooking or releases the slot. Escalation SLA: 2 operating hours.
9. **Error handling** - scope with run-after "has failed"; write to FlowRunLog; notify operations support.

### 5.4 Controls and monitoring

| Control | Measure |
|---|---|
| Consent | Only patients with SMS consent receive reminders |
| Frequency cap | Maximum 2 reminders per appointment |
| Audit | Every status change logged with timestamp and flow run ID |
| KPI feed | Reminder delivery, confirmation rate, cancellation lead time, backfill rate, escalation SLA compliance |
| Pilot evaluation | Compare Tier 1 pilot sites with matched Tier 2 sites before attributing any reduction to reminders |

## 6. Rollout alignment

Wave 1 pilots Tier 1 Priority Rollout sites, Wave 2 extends to remaining Tier 1 and Tier 2 Standard sites, Wave 3 covers Tier 3 Low-Volume sites with a lighter configuration. See `docs/brd_user_stories_uat.md`.
