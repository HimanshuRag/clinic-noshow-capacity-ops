"""Verification suite for the clinic no-show capacity operations project.

Run the pipeline first:  python scripts/run_pipeline.py
Then:                    python -m pytest tests/test_verification.py -v
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "outputs" / "clinic_ops.db"
TABLES = ROOT / "outputs" / "tables"
CHARTS = ROOT / "outputs" / "charts"
README = ROOT / "README.md"


@pytest.fixture(scope="module")
def con():
    assert DB.exists(), "Run scripts/run_pipeline.py before the tests"
    c = sqlite3.connect(DB)
    yield c
    c.close()


def scalar(con, sql):
    return con.execute(sql).fetchone()[0]


def test_raw_row_count(con):
    assert scalar(con, "SELECT COUNT(*) FROM raw_appointments") == 110_527


def test_analysis_population(con):
    assert scalar(con, "SELECT COUNT(*) FROM v_appointments_clean") == 110_521
    assert scalar(con, "SELECT COUNT(*) FROM kpi_overall") == 1
    assert scalar(con, "SELECT appointments FROM kpi_overall") == 110_521
    assert scalar(con, "SELECT no_shows FROM kpi_overall") == 22_314
    assert scalar(con, "SELECT no_show_rate_pct FROM kpi_overall") == 20.19


def test_dq_anomaly_counts(con):
    dq = dict(con.execute("SELECT check_name, affected_rows FROM dq_audit_summary").fetchall())
    assert dq["Negative Age"] == 1
    assert dq["Negative lead time (AppointmentDay before scheduling date)"] == 5
    assert dq["Handcap > 1 (disability count, not binary flag)"] == 199
    assert dq["Duplicate AppointmentID values"] == 0
    assert dq["Distinct AppointmentID"] == 110_527
    assert dq["Distinct PatientId"] == 62_299
    assert dq["Distinct neighbourhoods (clinic sites)"] == 81
    assert dq["Saturday appointments"] == 39
    assert dq["Sunday appointments"] == 0
    assert dq["Null values in key columns"] == 0
    assert scalar(con, "SELECT COUNT(*) FROM dq_duplicate_appointment_ids") == 0
    assert scalar(con, "SELECT COUNT(*) FROM dq_anomaly_register WHERE rule_code='NEGATIVE_LEAD_TIME'") == 5
    # every negative lead-time row is recorded as a no-show
    assert scalar(con, "SELECT COUNT(*) FROM dq_anomaly_register WHERE rule_code='NEGATIVE_LEAD_TIME' AND no_show_flag='Yes'") == 5


def test_repeat_patient_distribution(con):
    assert scalar(con, "SELECT SUM(patients) FROM dq_repeat_patient_distribution") == 62_299
    assert scalar(con, "SELECT SUM(appointments) FROM dq_repeat_patient_distribution") == 110_527
    assert scalar(con, "SELECT patients FROM dq_repeat_patient_distribution WHERE bucket_order=1") == 37_920


def test_date_range_and_weekend(con):
    row = con.execute("SELECT min_appointment_date, max_appointment_date, distinct_appointment_days, weekend_appointment_days, weekend_appointments FROM dq_date_range").fetchone()
    assert row == ("2016-04-29", "2016-06-08", 27, 1, 39)


def test_lead_time_buckets(con):
    rows = con.execute("SELECT lead_time_bucket, appointments, no_show_rate_pct FROM kpi_lead_time_buckets ORDER BY lead_time_bucket_order").fetchall()
    assert [r[0] for r in rows] == ["Same-day (0d)", "1-3d", "4-7d", "8-14d", "15-30d", "31+d"]
    assert sum(r[1] for r in rows) == 110_521
    rates = [r[2] for r in rows]
    assert rates == sorted(rates), "no-show rate should increase with lead time"
    assert rates[0] == 4.65 and rates[-1] == 33.00


def test_simpsons_paradox(con):
    v = pd.read_sql_query("SELECT * FROM sms_paradox_verdict", con).iloc[0]
    assert v["overall_no_sms_no_show_rate_pct"] == 16.70
    assert v["overall_sms_no_show_rate_pct"] == 27.57
    assert v["overall_sms_minus_no_sms_pp"] == 10.87
    assert v["comparable_buckets"] == 5
    assert v["buckets_sms_lower"] == 5
    assert v["same_day_sms_received"] == 0
    assert v["same_day_appointments"] == 38_562
    assert v["advance_no_sms_no_show_rate_pct"] == 29.44
    assert v["advance_sms_no_show_rate_pct"] == 27.57
    assert str(v["verdict"]).startswith("Simpson's Paradox confirmed")
    strat = pd.read_sql_query("SELECT * FROM sms_paradox_by_lead_time WHERE sms_appointments > 0", con)
    assert (strat["sms_no_show_rate_pct"] < strat["no_sms_no_show_rate_pct"]).all()
    std = pd.read_sql_query("SELECT * FROM sms_paradox_standardized", con).iloc[0]
    assert std["standardized_sms_minus_no_sms_pp"] < 0


def test_prior_history_segments(con):
    assert scalar(con, "SELECT SUM(appointments) FROM kpi_patient_prior_history") == 110_521
    assert scalar(con, "SELECT COUNT(*) FROM kpi_patient_prior_history") == 4


def test_site_scorecard_tiers(con):
    assert scalar(con, "SELECT COUNT(*) FROM kpi_clinic_site_scorecard") == 81
    tiers = dict(con.execute("SELECT rollout_tier, clinic_sites FROM kpi_clinic_tier_summary").fetchall())
    assert tiers == {"Tier 1 Priority Rollout": 22, "Tier 2 Standard": 43, "Tier 3 Low-Volume": 16}
    assert scalar(con, "SELECT SUM(appointments) FROM kpi_clinic_site_scorecard") == 110_521
    # tier rules hold for every site
    bad = scalar(con, """
        SELECT COUNT(*) FROM kpi_clinic_site_scorecard
        WHERE (rollout_tier = 'Tier 3 Low-Volume' AND appointments >= 300)
           OR (rollout_tier <> 'Tier 3 Low-Volume' AND appointments < 300)
           OR (rollout_tier = 'Tier 1 Priority Rollout' AND NOT (no_shows >= 450 OR no_show_rate_pct >= 23))
           OR (rollout_tier = 'Tier 2 Standard' AND (no_shows >= 450 OR no_show_rate_pct >= 23))
    """)
    assert bad == 0


@pytest.mark.parametrize("name", [
    "dq_audit_summary", "dq_anomaly_register", "dq_repeat_patient_distribution", "dq_appointment_day_calendar",
    "dq_date_range", "kpi_overall", "kpi_monthly", "kpi_lead_time_buckets", "kpi_patient_prior_history",
    "kpi_day_of_week", "kpi_clinic_site_scorecard", "kpi_clinic_tier_summary", "sms_paradox_overall",
    "sms_paradox_by_lead_time", "sms_paradox_verdict", "sms_paradox_standardized",
    "business_case_reminder_opportunity", "business_case_scenarios", "business_case_sensitivity_matrix",
    "business_case_assumptions", "business_case_inputs",
])
def test_exported_csv_exists(name):
    p = TABLES / f"{name}.csv"
    assert p.exists() and p.stat().st_size > 0
    assert len(pd.read_csv(p)) >= 1


def test_exported_csv_matches_db(con):
    sc = pd.read_csv(TABLES / "kpi_clinic_site_scorecard.csv")
    db = pd.read_sql_query("SELECT * FROM kpi_clinic_site_scorecard ORDER BY rank_by_no_shows, clinic_site", con)
    assert len(sc) == 81
    pd.testing.assert_frame_equal(sc.reset_index(drop=True), db.reset_index(drop=True), check_dtype=False)
    assert (TABLES / "pipeline_summary.json").exists()


def test_business_case_consistency():
    opp = pd.read_csv(TABLES / "business_case_reminder_opportunity.csv")
    assert list(opp["lead_time_bucket"]) == ["4-7d", "8-14d", "15-30d", "31+d"]
    assert opp["eligible_no_sms_appointments"].sum() == 22_708
    scen = pd.read_csv(TABLES / "business_case_scenarios.csv").set_index("scenario")
    assert list(scen.index) == ["Low", "Base", "High"]
    assert (scen["assumption_label"] == "Illustrative Operational Assumptions").all()
    gross = opp["gross_addressable_no_shows"].sum()
    assert scen.loc["Base", "targeted_reminder_slots_recovered"] == pytest.approx(gross * 0.5, abs=0.1)
    for s in scen.index:
        assert scen.loc[s, "total_slots_recovered"] == pytest.approx(
            scen.loc[s, "targeted_reminder_slots_recovered"] + scen.loc[s, "waitlist_backfill_slots_recovered"], abs=0.11)
    assert scen.loc["Low", "total_slots_recovered"] < scen.loc["Base", "total_slots_recovered"] < scen.loc["High", "total_slots_recovered"]
    mat = pd.read_csv(TABLES / "business_case_sensitivity_matrix.csv")
    assert mat.shape == (3, 4)
    assert mat.loc[1, "backfill_base_20pct"] == scen.loc["Base", "total_slots_recovered"]


@pytest.mark.parametrize("name", [
    "01_simpsons_paradox_sms.png", "02_lead_time_decay.png",
    "03_clinic_site_tier_scorecard.png", "04_capacity_recovery_sensitivity.png",
])
def test_charts(name):
    p = CHARTS / name
    assert p.exists()
    data = p.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(data) > 20_000
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    assert width >= 1200 and height >= 800


def fmt_int(n):
    return f"{int(n):,}"


def test_readme_numbers_match_sqlite(con):
    text = README.read_text(encoding="utf-8")
    expected = {
        "raw rows": fmt_int(scalar(con, "SELECT COUNT(*) FROM raw_appointments")),
        "analysis appointments": fmt_int(scalar(con, "SELECT appointments FROM kpi_overall")),
        "no-shows": fmt_int(scalar(con, "SELECT no_shows FROM kpi_overall")),
        "no-show rate": f"{scalar(con, 'SELECT no_show_rate_pct FROM kpi_overall'):.2f}%",
        "negative age": str(scalar(con, "SELECT affected_rows FROM dq_audit_summary WHERE check_name='Negative Age'")),
        "overall no sms": f"{scalar(con, 'SELECT overall_no_sms_no_show_rate_pct FROM sms_paradox_verdict'):.2f}%",
        "overall sms": f"{scalar(con, 'SELECT overall_sms_no_show_rate_pct FROM sms_paradox_verdict'):.2f}%",
        "advance no sms": f"{scalar(con, 'SELECT advance_no_sms_no_show_rate_pct FROM sms_paradox_verdict'):.2f}%",
    }
    for label, value in expected.items():
        assert value in text, f"README missing {label}: {value}"

    # Every percentage and thousands-separated integer in README must be traceable to a
    # value produced by the pipeline (tables, scenarios) or a documented assumption.
    allowed = set()
    for csv in TABLES.glob("*.csv"):
        df = pd.read_csv(csv)
        for col in df.columns:
            for v in df[col]:
                if isinstance(v, (int, float)) and pd.notna(v):
                    allowed.add(f"{v:,.2f}")
                    allowed.add(f"{v:,.1f}")
                    allowed.add(f"{v:,.0f}")
                    allowed.add(f"{v:.2f}")
                    allowed.add(f"{v:.1f}")
                    allowed.add(f"{int(v):,}" if float(v).is_integer() else f"{v:,.2f}")
    # documented assumptions and thresholds
    allowed |= {"25%", "50%", "75%", "10%", "20%", "30%", "23%", "4", "40", "60", "80", "300", "450"}
    pct_tokens = re.findall(r"\d+(?:\.\d+)?%", text)
    missing_pct = sorted({t for t in pct_tokens if t.rstrip("%") + "%" not in allowed and f"{float(t.rstrip('%')):,.2f}%" not in allowed
                          and f"{float(t.rstrip('%')):.2f}" not in allowed and f"{float(t.rstrip('%')):.1f}" not in allowed
                          and f"{float(t.rstrip('%')):,.0f}" not in allowed})
    assert not missing_pct, f"README percentages not found in outputs: {missing_pct}"
    int_tokens = re.findall(r"\b\d{1,3}(?:,\d{3})+\b", text)
    allowed_ints = set()
    for csv in TABLES.glob("*.csv"):
        df = pd.read_csv(csv)
        for col in df.columns:
            for v in df[col]:
                if isinstance(v, (int, float)) and pd.notna(v):
                    allowed_ints.add(f"{v:,.0f}")
                    allowed_ints.add(f"{int(v):,}")
    missing_ints = sorted({t for t in int_tokens if t not in allowed_ints})
    assert not missing_ints, f"README integers not found in outputs: {missing_ints}"


def test_readme_disclosures_and_links():
    text = README.read_text(encoding="utf-8")
    assert "Real Public Data" in text
    assert "Illustrative Operational Assumptions" in text
    for chart in ["01_simpsons_paradox_sms.svg", "02_lead_time_decay.svg",
                  "03_clinic_site_tier_scorecard.svg", "04_capacity_recovery_sensitivity.svg"]:
        assert f"outputs/charts/{chart}" in text
