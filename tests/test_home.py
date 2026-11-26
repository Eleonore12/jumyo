"""The home dashboard: built by code from the record, in the user's language, with prompts that fit the team."""

from __future__ import annotations

import json
import re

from test_engine import labs, person


def build(cli, lang="en"):
    from jumyo.home import build as make

    return make("me", lang)


def test_new_person_gets_an_empty_dashboard_with_a_first_step(cli, tmp_path):
    assert cli("init", "--instance", "me", "--birth-year", "1975", "--sex", "F", "--relation", "self")["ok"]
    p = build(cli, "fr")
    assert p["kpis"][0]["empty"] and p["latest"] == [] and p["areas"] == []
    assert p["prompts"][0]["title"] == "Calculer mon âge biologique"
    assert len(p["idle_areas"]) == 16


def test_blood_panel_fills_the_dashboard(cli, tmp_path):
    person(cli, tmp_path)
    p = build(cli, "fr")
    bio = p["kpis"][0]
    assert not bio.get("empty") and re.fullmatch(r"\d+(,\d)?", bio["value"])
    assert bio["tone"] in ("good", "watch") and "ans" in bio["note"]
    assert p["areas"][0]["present"] == p["areas"][0]["total"]
    assert {r["label"] for r in p["latest"]} >= {"Albumin", "Glucose"}
    assert p["prompts"][0]["title"] == "Où je vais ?"


def test_prompts_follow_the_team(cli, tmp_path):
    person(cli, tmp_path)
    assert "Build my exercise plan" not in {q["title"] for q in build(cli)["prompts"]}
    cli("team", "set", "--specialists", "coach,sleep")
    titles = [q["title"] for q in build(cli)["prompts"]]
    assert "Build my exercise plan" in titles and "Sleep better" in titles and "Connect my watch" not in titles
    assert len(titles) <= 6


def test_dashboard_command_writes_one_safe_page(cli, tmp_path):
    person(cli, tmp_path)
    out = cli("dashboard", "--instance", "me", "--lang", "fr")
    assert out["ok"] and out["data"]["path"].endswith("reports/home.html") and out["data"]["prompts"]
    html = open(out["data"]["path"], encoding="utf-8").read()
    assert "sha256-" in html and "__JUMYO_PAYLOAD__" not in html and "__JUMYO_SCRIPT_HASH__" not in html
    payload = re.search(r'id="jumyo-payload">(.*?)</script>', html, re.S).group(1)
    assert "<" not in payload and json.loads(payload)["lang"] == "fr"
    again = cli("dashboard", "--instance", "me")
    assert again["data"]["path"] == out["data"]["path"]


def test_second_panel_updates_the_latest_values(cli, tmp_path):
    person(cli, tmp_path)
    cli("ingest", "--instance", "me", "--csv", labs(tmp_path / "b.csv", "2026-03-01", crp=0.8))
    cli("project", "--instance", "me", "--map", "blood_phenoage")
    rows = {r["label"]: r for r in build(cli)["latest"]}
    assert rows["C-reactive protein"]["date"] == "2026-03-01"


def test_devices_are_offered_until_data_arrives(cli, tmp_path):
    person(cli, tmp_path)
    p = build(cli, "fr")
    assert "Ajoute le Device Technician" in p["devices"]["prompt"]
    assert p["prompts"][1]["title"] == "Connecter ma montre ou ma bague"
    cli("team", "set", "--specialists", "wearables")
    assert build(cli, "fr")["devices"]["prompt"].startswith("Connecte ma montre")
    steps = tmp_path / "steps.csv"
    steps.write_text("effective_at,text,value,unit,code_system,code\n2026-10-15T00:00:00Z,Steps,8200,/d,loinc,41950-7\n", encoding="utf-8")
    cli("ingest", "--instance", "me", "--csv", str(steps))
    cli("project", "--instance", "me", "--map", "sleep_activity")
    p = build(cli, "fr")
    assert "2026-10-15" in p["devices"]["last"] and "prompt" not in p["devices"]
    assert all("montre" not in q["title"] for q in p["prompts"])


def test_measurements_count_only_what_was_recorded(cli, tmp_path):
    person(cli, tmp_path)
    assert build(cli)["kpis"][2]["value"] == "9"
