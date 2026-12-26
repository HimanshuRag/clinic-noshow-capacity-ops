#!/usr/bin/env python3
"""Reproducible pipeline for the Clinic No-Show Capacity Operations BA project.

Steps
  1. Locate the raw CSV (../_raw/clinic-noshow/KaggleV2-May-2016.csv) or download it.
  2. Load all rows into outputs/clinic_ops.db (SQLite).
  3. Execute sql/01_data_quality_audit.sql, sql/02_kpi_mart.sql, sql/03_simpsons_paradox_sms.sql.
  4. Export verified summary tables to outputs/tables/.
  5. Compute the illustrative Capacity Recovery & Targeted Reminder / Overbooking business case.
  6. Render four charts to outputs/charts/.

Usage:  python scripts/run_pipeline.py
"""
from __future__ import annotations

import json
import sqlite3
import sys
import urllib.request
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW_PATH = ROOT.parent / "_raw" / "clinic-noshow" / "KaggleV2-May-2016.csv"
LOCAL_RAW = ROOT / "data" / "KaggleV2-May-2016.csv"
SOURCE_URLS = [
    "https://raw.githubusercontent.com/noahtnguyen/Kaggle---Medical-Appointment-No-Shows/main/KaggleV2-May-2016.csv",
    "https://raw.githubusercontent.com/angighanem/NoShowAppointments/main/noshowappointments-kagglev2-may-2016.csv",
]
EXPECTED_ROWS = 110_527
DB_PATH = ROOT / "outputs" / "clinic_ops.db"
TABLE_DIR = ROOT / "outputs" / "tables"
CHART_DIR = ROOT / "outputs" / "charts"
SQL_SCRIPTS = [
    "sql/01_data_quality_audit.sql",
    "sql/02_kpi_mart.sql",
    "sql/03_simpsons_paradox_sms.sql",
]

EXPORTS = {
    "dq_audit_summary": "SELECT * FROM dq_audit_summary ORDER BY check_order",
    "dq_anomaly_register": "SELECT * FROM dq_anomaly_register ORDER BY rule_code, appointment_id",
    "dq_repeat_patient_distribution": "SELECT * FROM dq_repeat_patient_distribution ORDER BY bucket_order",
    "dq_appointment_day_calendar": "SELECT * FROM dq_appointment_day_calendar ORDER BY appointment_date",
    "dq_date_range": "SELECT * FROM dq_date_range",
    "kpi_overall": "SELECT * FROM kpi_overall",
    "kpi_monthly": "SELECT * FROM kpi_monthly ORDER BY appointment_month",
    "kpi_lead_time_buckets": "SELECT * FROM kpi_lead_time_buckets ORDER BY lead_time_bucket_order",
    "kpi_patient_prior_history": "SELECT * FROM kpi_patient_prior_history ORDER BY segment_order",
    "kpi_day_of_week": "SELECT * FROM kpi_day_of_week ORDER BY weekday_order",
    "kpi_clinic_site_scorecard": "SELECT * FROM kpi_clinic_site_scorecard ORDER BY rank_by_no_shows, clinic_site",
    "kpi_clinic_tier_summary": "SELECT * FROM kpi_clinic_tier_summary ORDER BY rollout_tier",
    "sms_paradox_overall": "SELECT * FROM sms_paradox_overall ORDER BY sms_received",
    "sms_paradox_by_lead_time": "SELECT * FROM sms_paradox_by_lead_time ORDER BY lead_time_bucket_order",
    "sms_paradox_verdict": "SELECT * FROM sms_paradox_verdict",
    "sms_paradox_standardized": "SELECT * FROM sms_paradox_standardized",
}

# Illustrative Operational Assumptions (NOT observed in the dataset).
# Reminder lever: share of the observed within-bucket SMS vs No-SMS no-show gap that a
# targeted T-72h / T-24h reminder programme is assumed to realise for long-lead (4+ day)
# appointments that received no SMS.
# Backfill lever: share of remaining no-show slots on advance bookings (lead time >= 1 day)
# assumed to be released early enough (confirmation reply or cancellation) to be refilled
# from a waitlist, i.e. controlled overbooking / waitlist backfill.
SCENARIOS = {
    "Low": {"reminder_realisation": 0.25, "backfill_capture": 0.10, "slot_value_brl": 40.0},
    "Base": {"reminder_realisation": 0.50, "backfill_capture": 0.20, "slot_value_brl": 60.0},
    "High": {"reminder_realisation": 0.75, "backfill_capture": 0.30, "slot_value_brl": 80.0},
}
REMINDER_BUCKETS = ["4-7d", "8-14d", "15-30d", "31+d"]

PALETTE = {
    "no_sms": "#8C9BAB",
    "sms": "#1F6FB2",
    "accent": "#D9531E",
    "tier1": "#C0392B",
    "tier2": "#2E86AB",
    "tier3": "#B0B7BF",
    "reminder": "#1F6FB2",
    "backfill": "#F2A541",
    "ink": "#1D2733",
    "grid": "#D9DEE3",
}


def locate_raw() -> Path:
    for candidate in (RAW_PATH, LOCAL_RAW):
        if candidate.exists() and candidate.stat().st_size > 0:
            return candidate
    RAW_PATH.parent.mkdir(parents=True, exist_ok=True)
    for url in SOURCE_URLS:
        try:
            print(f"Raw CSV not found locally; downloading {url}")
            urllib.request.urlretrieve(url, RAW_PATH)
            if RAW_PATH.stat().st_size > 0:
                return RAW_PATH
        except Exception as exc:  # try the mirror
            print(f"  download failed: {exc}", file=sys.stderr)
    raise FileNotFoundError("Raw CSV unavailable locally and both download sources failed.")


def load_database(csv_path: Path) -> sqlite3.Connection:
    df = pd.read_csv(csv_path, dtype={"PatientId": "string", "AppointmentID": "int64"})
    if len(df) != EXPECTED_ROWS:
        raise ValueError(f"Expected {EXPECTED_ROWS} rows, found {len(df)}")
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
    con = sqlite3.connect(DB_PATH)
    df.to_sql("raw_appointments", con, index=False)
    con.execute("CREATE INDEX ix_raw_patient ON raw_appointments(PatientId)")
    con.commit()
    return con


def run_sql(con: sqlite3.Connection) -> None:
    for rel in SQL_SCRIPTS:
        con.executescript((ROOT / rel).read_text(encoding="utf-8"))
        con.commit()
        print(f"Executed {rel}")


def export_tables(con: sqlite3.Connection) -> dict[str, pd.DataFrame]:
    TABLE_DIR.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, query in EXPORTS.items():
        frame = pd.read_sql_query(query, con)
        frame.to_csv(TABLE_DIR / f"{name}.csv", index=False)
        out[name] = frame
    return out


def business_case(con: sqlite3.Connection, tables: dict[str, pd.DataFrame]) -> dict:
    strat = tables["sms_paradox_by_lead_time"].set_index("lead_time_bucket")
    rows = []
    for bucket in REMINDER_BUCKETS:
        r = strat.loc[bucket]
        gap_pp = float(r["no_sms_no_show_rate_pct"] - r["sms_no_show_rate_pct"])
        eligible = int(r["no_sms_appointments"])
        rows.append(
            {
                "lead_time_bucket": bucket,
                "eligible_no_sms_appointments": eligible,
                "no_sms_no_show_rate_pct": float(r["no_sms_no_show_rate_pct"]),
                "sms_no_show_rate_pct": float(r["sms_no_show_rate_pct"]),
                "observed_gap_pp": round(gap_pp, 2),
                "gross_addressable_no_shows": round(eligible * max(gap_pp, 0) / 100.0, 2),
            }
        )
    opp = pd.DataFrame(rows)
    opp.to_csv(TABLE_DIR / "business_case_reminder_opportunity.csv", index=False)
    gross = float(opp["gross_addressable_no_shows"].sum())
    eligible_total = int(opp["eligible_no_sms_appointments"].sum())

    advance_no_shows = int(
        con.execute("SELECT SUM(is_no_show) FROM v_appointments_enriched WHERE lead_time_days >= 1").fetchone()[0]
    )
    total_no_shows = int(con.execute("SELECT SUM(is_no_show) FROM v_appointments_enriched").fetchone()[0])
    total_appts = int(con.execute("SELECT COUNT(*) FROM v_appointments_enriched").fetchone()[0])

    scen_rows = []
    for name, p in SCENARIOS.items():
        reminder = gross * p["reminder_realisation"]
        backfill_pool = advance_no_shows - reminder
        backfill = backfill_pool * p["backfill_capture"]
        total = reminder + backfill
        scen_rows.append(
            {
                "scenario": name,
                "assumption_label": "Illustrative Operational Assumptions",
                "reminder_realisation_pct": round(p["reminder_realisation"] * 100, 1),
                "backfill_capture_pct": round(p["backfill_capture"] * 100, 1),
                "illustrative_slot_value_brl": p["slot_value_brl"],
                "targeted_reminder_slots_recovered": round(reminder, 1),
                "backfill_pool_no_shows": round(backfill_pool, 1),
                "waitlist_backfill_slots_recovered": round(backfill, 1),
                "total_slots_recovered": round(total, 1),
                "share_of_analysis_no_shows_pct": round(100.0 * total / total_no_shows, 2),
                "recovered_slots_per_1000_appointments": round(1000.0 * total / total_appts, 1),
                "illustrative_capacity_value_brl": round(total * p["slot_value_brl"], 0),
            }
        )
    scen = pd.DataFrame(scen_rows)
    scen.to_csv(TABLE_DIR / "business_case_scenarios.csv", index=False)

    # Sensitivity matrix: total recovered slots for every reminder x backfill combination.
    matrix = []
    for r_name, rp in SCENARIOS.items():
        row = {"reminder_realisation": f"{r_name} ({rp['reminder_realisation'] * 100:.0f}%)"}
        reminder = gross * rp["reminder_realisation"]
        for b_name, bp in SCENARIOS.items():
            total = reminder + (advance_no_shows - reminder) * bp["backfill_capture"]
            row[f"backfill_{b_name.lower()}_{bp['backfill_capture'] * 100:.0f}pct"] = round(total, 1)
        matrix.append(row)
    mat = pd.DataFrame(matrix)
    mat.to_csv(TABLE_DIR / "business_case_sensitivity_matrix.csv", index=False)

    assumptions = pd.DataFrame(
        [
            ("Label", "Illustrative Operational Assumptions - not observed outcomes"),
            ("Reminder eligible cohort", f"Lead time >= 4 days and SMS_received = 0: {eligible_total:,} appointments"),
            ("Gross addressable no-shows", f"Sum over 4-7d..31+d of eligible x observed within-bucket gap = {gross:,.2f}"),
            ("Reminder realisation Low/Base/High", "25% / 50% / 75% of the observed within-bucket gap"),
            ("Backfill pool", f"No-shows on advance bookings (lead time >= 1d) = {advance_no_shows:,}, minus reminder-recovered slots"),
            ("Backfill capture Low/Base/High", "10% / 20% / 30% of the backfill pool"),
            ("Illustrative slot value Low/Base/High", "BRL 40 / 60 / 80 per recovered slot (assumption, no cost data in source)"),
            ("Causality caveat", "SMS differences are observational associations, not measured causal effects"),
        ],
        columns=["item", "value"],
    )
    assumptions.to_csv(TABLE_DIR / "business_case_assumptions.csv", index=False)
    pd.DataFrame(
        [
            ("reminder_eligible_long_lead_no_sms", eligible_total),
            ("gross_addressable_no_shows", round(gross, 2)),
            ("advance_booking_no_shows_backfill_pool", advance_no_shows),
        ],
        columns=["metric", "value"],
    ).to_csv(TABLE_DIR / "business_case_inputs.csv", index=False)
    return {
        "opportunity": opp,
        "scenarios": scen,
        "matrix": mat,
        "gross": gross,
        "eligible_total": eligible_total,
        "advance_no_shows": advance_no_shows,
    }


def style_axes(ax) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#9AA5B1")
    ax.spines["bottom"].set_color("#9AA5B1")
    ax.tick_params(colors=PALETTE["ink"], labelsize=11)
    ax.yaxis.grid(True, color=PALETTE["grid"], linewidth=0.8)
    ax.set_axisbelow(True)


def chart_simpson(tables: dict[str, pd.DataFrame]) -> None:
    overall = tables["sms_paradox_overall"].set_index("sms_group")
    strat = tables["sms_paradox_by_lead_time"]
    labels = ["Overall\n(all bookings)"] + [
        b.replace("Same-day (0d)", "Same-day\n(0d)") for b in strat["lead_time_bucket"]
    ]
    no_sms = [overall.loc["No SMS", "no_show_rate_pct"]] + list(strat["no_sms_no_show_rate_pct"])
    sms = [overall.loc["SMS received", "no_show_rate_pct"]] + [
        None if pd.isna(v) else v for v in strat["sms_no_show_rate_pct"]
    ]
    fig, ax = plt.subplots(figsize=(12, 6.8), dpi=150)
    width = 0.38
    xs = list(range(len(labels)))
    for i, (vals, color, name) in enumerate(
        [(no_sms, PALETTE["no_sms"], "No SMS"), (sms, PALETTE["sms"], "SMS received")]
    ):
        for x, v in zip(xs, vals):
            if v is None:
                continue
            ax.bar(x + (i - 0.5) * width, v, width, color=color, label=name if x == 0 else None)
            ax.text(x + (i - 0.5) * width, v + 0.6, f"{v:.1f}%", ha="center", va="bottom",
                    fontsize=10.5, color=PALETTE["ink"], fontweight="bold")
    ax.text(2 + 0.5 * width, 3.0, "No SMS\nsent", ha="center", va="bottom", fontsize=10,
            color=PALETTE["sms"], style="italic")
    ax.axvline(0.5, color="#9AA5B1", linestyle="--", linewidth=1)
    ax.annotate(
        "Overall: SMS group looks WORSE\n(+%.1f pp)" % (sms[0] - no_sms[0]),
        xy=(0.5 * width, sms[0] + 2.2), xytext=(0.55, 44.5),
        fontsize=11, color=PALETTE["accent"], fontweight="bold",
        arrowprops=dict(arrowstyle="->", color=PALETTE["accent"]),
    )
    ax.annotate(
        "Within every lead-time bucket with SMS:\nSMS group has the LOWER no-show rate",
        xy=(4 + 0.5 * width, sms[4] + 2.2), xytext=(3.3, 44.5),
        fontsize=11, color=PALETTE["sms"], fontweight="bold",
        arrowprops=dict(arrowstyle="->", color=PALETTE["sms"]),
    )
    ax.set_xticks(xs)
    ax.set_xticklabels(labels, fontsize=11)
    ax.set_ylabel("No-show rate (%)", fontsize=12)
    ax.set_ylim(0, 50)
    ax.set_title("The SMS Reminder Paradox (Simpson's Paradox)\nSame-day bookings never receive SMS and rarely no-show, which masks the within-bucket pattern",
                 fontsize=13.5, color=PALETTE["ink"], loc="left", pad=12)
    ax.legend(frameon=False, fontsize=11, loc="upper center", bbox_to_anchor=(0.5, 1.0), ncol=2)
    style_axes(ax)
    fig.text(0.01, 0.01, "Source: Medical Appointment No-Shows, Vitoria public clinics (analysis population). Association, not causal effect.",
             fontsize=9, color="#5B6770")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(CHART_DIR / "01_simpsons_paradox_sms.png")
    fig.savefig(CHART_DIR / "01_simpsons_paradox_sms.svg")
    plt.close(fig)


def chart_lead_time(tables: dict[str, pd.DataFrame]) -> None:
    lt = tables["kpi_lead_time_buckets"]
    fig, ax = plt.subplots(figsize=(11, 6.5), dpi=150)
    xs = list(range(len(lt)))
    bars = ax.bar(xs, lt["appointments"], color="#C9D6E3", width=0.62, label="Appointments")
    for x, n, share in zip(xs, lt["appointments"], lt["share_of_appointments_pct"]):
        ax.text(x, n + 500, f"{n:,}\n({share:.1f}%)", ha="center", va="bottom", fontsize=10, color="#4A5560")
    ax.set_ylabel("Appointments", fontsize=12)
    ax.set_ylim(0, max(lt["appointments"]) * 1.25)
    ax.set_xticks(xs)
    ax.set_xticklabels(lt["lead_time_bucket"], fontsize=11)
    ax.set_xlabel("Lead time between scheduling date and appointment date", fontsize=12)
    ax2 = ax.twinx()
    ax2.plot(xs, lt["no_show_rate_pct"], color=PALETTE["accent"], marker="o", linewidth=2.6, markersize=8,
             label="No-show rate")
    for x, v in zip(xs, lt["no_show_rate_pct"]):
        ax2.annotate(f"{v:.1f}%", (x, v), textcoords="offset points", xytext=(0, 11), ha="center",
                     fontsize=11, fontweight="bold", color=PALETTE["accent"])
    ax2.set_ylabel("No-show rate (%)", fontsize=12, color=PALETTE["accent"])
    ax2.set_ylim(0, 45)
    ax2.spines["top"].set_visible(False)
    ax2.tick_params(labelsize=11)
    style_axes(ax)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, frameon=False, fontsize=11, loc="upper left")
    ax.set_title("No-show risk rises sharply once bookings are made ahead of the day\nLead-time decay: same-day bookings vs advance bookings",
                 fontsize=13.5, color=PALETTE["ink"], loc="left", pad=12)
    fig.tight_layout()
    fig.savefig(CHART_DIR / "02_lead_time_decay.png")
    fig.savefig(CHART_DIR / "02_lead_time_decay.svg")
    plt.close(fig)


def chart_sites(tables: dict[str, pd.DataFrame]) -> None:
    sc = tables["kpi_clinic_site_scorecard"].sort_values(["no_shows", "clinic_site"], ascending=[False, True]).head(20)
    sc = sc.iloc[::-1]
    tiers = tables["kpi_clinic_tier_summary"].set_index("rollout_tier")
    colors = {"Tier 1 Priority Rollout": PALETTE["tier1"], "Tier 2 Standard": PALETTE["tier2"],
              "Tier 3 Low-Volume": PALETTE["tier3"]}
    fig, ax = plt.subplots(figsize=(12, 8.2), dpi=150)
    ys = list(range(len(sc)))
    ax.barh(ys, sc["no_shows"], color=[colors[t] for t in sc["rollout_tier"]], height=0.7)
    for y, (nos, rate, n) in enumerate(zip(sc["no_shows"], sc["no_show_rate_pct"], sc["appointments"])):
        ax.text(nos + 12, y, f"{nos:,} no-shows | {rate:.1f}% of {n:,}", va="center", fontsize=10, color=PALETTE["ink"])
    ax.set_yticks(ys)
    ax.set_yticklabels(sc["clinic_site"], fontsize=10.5)
    ax.set_xlabel("No-show appointments", fontsize=12)
    ax.set_xlim(0, sc["no_shows"].max() * 1.38)
    ax.xaxis.grid(True, color=PALETTE["grid"], linewidth=0.8)
    ax.yaxis.grid(False)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.set_axisbelow(True)
    handles = []
    for t in ["Tier 1 Priority Rollout", "Tier 2 Standard", "Tier 3 Low-Volume"]:
        if t in tiers.index:
            handles.append(Patch(color=colors[t], label=f"{t}: {int(tiers.loc[t, 'clinic_sites'])} sites, "
                                 f"{tiers.loc[t, 'share_of_no_shows_pct']:.1f}% of no-shows"))
    ax.legend(handles=handles, frameon=False, fontsize=10.5, loc="lower right")
    ax.set_title("Clinic site scorecard: top 20 of 81 neighbourhood sites by no-show volume\nTier 1: 300+ appointments and (450+ no-shows or rate >= 23%)  |  Tier 3: fewer than 300 appointments",
                 fontsize=13, color=PALETTE["ink"], loc="left", pad=12)
    fig.tight_layout()
    fig.savefig(CHART_DIR / "03_clinic_site_tier_scorecard.png")
    fig.savefig(CHART_DIR / "03_clinic_site_tier_scorecard.svg")
    plt.close(fig)


def chart_sensitivity(bc: dict) -> None:
    scen = bc["scenarios"]
    fig, ax = plt.subplots(figsize=(11, 6.8), dpi=150)
    xs = list(range(len(scen)))
    rem = scen["targeted_reminder_slots_recovered"]
    bf = scen["waitlist_backfill_slots_recovered"]
    ax.bar(xs, rem, 0.55, color=PALETTE["reminder"], label="Targeted reminder (long-lead, no SMS)")
    ax.bar(xs, bf, 0.55, bottom=rem, color=PALETTE["backfill"], label="Waitlist backfill / controlled overbooking")
    for x, r, b, t, v in zip(xs, rem, bf, scen["total_slots_recovered"], scen["illustrative_capacity_value_brl"]):
        ax.text(x, r / 2, f"{r:,.0f}", ha="center", va="center", color="white", fontsize=11, fontweight="bold")
        ax.text(x, r + b / 2, f"{b:,.0f}", ha="center", va="center", color=PALETTE["ink"], fontsize=11, fontweight="bold")
        ax.text(x, t + 80, f"Total {t:,.0f} slots\n~BRL {v:,.0f} (illustrative)", ha="center", va="bottom",
                fontsize=11, fontweight="bold", color=PALETTE["ink"])
    ax.set_xticks(xs)
    ax.set_xticklabels(
        [f"{s}\nReminder realisation {r:.0f}%\nBackfill capture {b:.0f}%"
         for s, r, b in zip(scen["scenario"], scen["reminder_realisation_pct"], scen["backfill_capture_pct"])],
        fontsize=11,
    )
    ax.set_ylabel("Recovered appointment slots (observation window)", fontsize=12)
    ax.set_ylim(0, scen["total_slots_recovered"].max() * 1.28)
    ax.legend(frameon=False, fontsize=11, loc="upper left")
    style_axes(ax)
    ax.set_title("Illustrative capacity recovery sensitivity (Low / Base / High)\nOperational assumptions applied to observed no-show volumes; not measured savings",
                 fontsize=13.5, color=PALETTE["ink"], loc="left", pad=12)
    fig.tight_layout()
    fig.savefig(CHART_DIR / "04_capacity_recovery_sensitivity.png")
    fig.savefig(CHART_DIR / "04_capacity_recovery_sensitivity.svg")
    plt.close(fig)


def write_summary(con: sqlite3.Connection, tables: dict[str, pd.DataFrame], bc: dict) -> None:
    dq = tables["dq_audit_summary"].set_index("check_name")["affected_rows"].to_dict()
    summary = {
        "raw_rows": int(con.execute("SELECT COUNT(*) FROM raw_appointments").fetchone()[0]),
        "raw_no_show_rate_pct": round(100.0 * con.execute(
            "SELECT AVG(CASE WHEN \"No-show\" = 'Yes' THEN 1.0 ELSE 0 END) FROM raw_appointments").fetchone()[0], 2),
        "dq": {k: int(v) for k, v in dq.items()},
        "date_range": tables["dq_date_range"].iloc[0].to_dict(),
        "kpi_overall": tables["kpi_overall"].iloc[0].to_dict(),
        "sms_paradox_verdict": tables["sms_paradox_verdict"].iloc[0].to_dict(),
        "sms_paradox_standardized": tables["sms_paradox_standardized"].iloc[0].to_dict(),
        "business_case": {
            "eligible_total": bc["eligible_total"],
            "gross_addressable_no_shows": round(bc["gross"], 2),
            "advance_no_shows": bc["advance_no_shows"],
            "scenarios": bc["scenarios"].to_dict(orient="records"),
        },
    }
    (TABLE_DIR / "pipeline_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str),
                                                     encoding="utf-8")


def main() -> None:
    CHART_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = locate_raw()
    print(f"Using raw CSV: {csv_path}")
    con = load_database(csv_path)
    run_sql(con)
    tables = export_tables(con)
    bc = business_case(con, tables)
    chart_simpson(tables)
    chart_lead_time(tables)
    chart_sites(tables)
    chart_sensitivity(bc)
    write_summary(con, tables, bc)
    con.close()
    print("Pipeline complete.")
    print(bc["scenarios"].to_string(index=False))


if __name__ == "__main__":
    main()
