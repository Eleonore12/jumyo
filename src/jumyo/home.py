"""`jumyo dashboard`: the home dashboard, built by code from the record (no agent, no judgment) and rendered to one
self-contained HTML file, <instance>/reports/home.html, overwritten on each run. It also returns the prompts the
orchestrator offers in the chat, so the page and the chat suggest the same next steps."""

from __future__ import annotations

from datetime import date
from typing import Any

from jumyo import team
from jumyo.clock import now
from jumyo.files import atomic_write_text
from jumyo.life.store import EventStore
from jumyo.map import mapper, registry
from jumyo.paths import instance_dir, safe_join
from jumyo.policy.plan import list_plans
from jumyo.policy.score import due
from jumyo.report import render_template
from jumyo.vocab import MatchKind, ValueStatus

LANGS = ("en", "fr")
LIVE_PLANS = {"proposed", "adopted"}
AREA_TITLES = {
    "en": {"blood_phenoage": "Blood-test age (PhenoAge)", "methylation_clocks": "DNA methylation clocks"},
    "fr": {"body_composition": "Composition corporelle et force", "blood_phenoage": "Âge biologique sanguin (PhenoAge)",
           "care_context": "Traitements et antécédents", "diet": "Alimentation", "cardiometabolic": "Marqueurs cardio-métaboliques",
           "cgm": "Glycémie en continu", "methylation_clocks": "Horloges de méthylation de l'ADN", "imaging_scores": "Scores d'imagerie",
           "hormones": "Hormones sexuelles et surrénales", "lifestyle_context": "Mode de vie", "physical_function": "Tests de capacité physique",
           "personal_context": "Objectifs et préférences", "sleep_activity": "Sommeil, récupération et activité",
           "routine_blood": "Bilan sanguin courant", "womens_health": "Santé hormonale féminine", "wellbeing": "Stress et humeur"},
}

TEXT = {
    "en": {
        "title": "Your health dashboard", "greeting": "Here is where you stand",
        "bio_age": "Blood-test age", "bio_age_none": "Not yet", "bio_age_hint": "Send a blood test to compute it",
        "years": "years", "younger": "{d} years below your age", "older": "{d} years above your age", "same": "same as your age",
        "areas": "Areas started", "measurements": "Measurements recorded", "not_started_list": "Not started yet", "plans": "Active plans", "due": "{n} due to measure",
        "nothing_due": "nothing due", "cta": "Where to start", "cta_hint": "Copy a question and send it to jūmyō in the chat.",
        "copy": "Copy", "copied": "Copied", "areas_title": "Your health areas", "latest": "Latest results",
        "latest_none": "No results yet. Send a lab report, a photo of it, or an export from a health app.",
        "next": "Most useful next measurements", "next_none": "Nothing missing in the areas you started.",
        "team": "Your team", "core": "Core team", "specialists": "Your specialists", "no_specialists": "none chosen",
        "not_started": "not started", "started": "started", "complete": "complete",
        "age": "{n} years", "notice": "Generated automatically by AI and not reviewed by a clinician. Check with your clinician before acting on it.",
        "updated": "Updated",
        "devices_title": "Connect your watch or ring", "devices_text": "Import your sleep, heart rate, heart rate variability, steps and VO2max, without typing anything.",
        "devices_sources": "Apple Watch · Oura · Garmin · Whoop · Withings · Fitbit · Apple Health · Google Health",
        "devices_last": "Devices: data imported up to {d}",
    },
    "fr": {
        "title": "Ton tableau de bord santé", "greeting": "Voici où tu en es",
        "bio_age": "Âge biologique (sang)", "bio_age_none": "Pas encore", "bio_age_hint": "Envoie une prise de sang pour le calculer",
        "years": "ans", "younger": "{d} ans de moins que ton âge", "older": "{d} ans de plus que ton âge", "same": "comme ton âge",
        "areas": "Domaines commencés", "measurements": "Mesures enregistrées", "not_started_list": "Pas encore commencés", "plans": "Plans actifs", "due": "{n} à mesurer",
        "nothing_due": "rien à mesurer", "cta": "Par où commencer", "cta_hint": "Copie une question et envoie-la à jūmyō dans le chat.",
        "copy": "Copier", "copied": "Copié", "areas_title": "Tes domaines de santé", "latest": "Derniers résultats",
        "latest_none": "Pas encore de résultat. Envoie un bilan, sa photo ou un export d'application santé.",
        "next": "Mesures les plus utiles à faire", "next_none": "Rien ne manque dans les domaines commencés.",
        "team": "Ton équipe", "core": "Équipe de base", "specialists": "Tes spécialistes", "no_specialists": "aucun choisi",
        "not_started": "pas commencé", "started": "commencé", "complete": "complet",
        "age": "{n} ans", "notice": "Généré automatiquement par une IA, sans relecture par un clinicien. Vérifie avec ton médecin avant d'agir.",
        "updated": "Mis à jour",
        "devices_title": "Connecte ta montre ou ta bague", "devices_text": "Importe ton sommeil, ta fréquence cardiaque, ta variabilité cardiaque, tes pas et ta VO2max, sans rien saisir.",
        "devices_sources": "Apple Watch · Oura · Garmin · Whoop · Withings · Fitbit · Apple Health · Google Health",
        "devices_last": "Appareils : données importées jusqu'au {d}",
    },
}

# (condition, title, prompt) per language; the condition reads the facts below.
PROMPTS = {
    "en": [
        ("no_blood", "Find my blood-test age", "Here are my latest blood test results. What is my blood-test age, and what could I try over the next three months to lower it?"),
        ("blood", "Where am I heading?", "Where am I heading over the next years, with and without a plan?"),
        ("devices_on", "Connect my watch or ring", "Connect my watch, ring or health app (Apple Health, Oura, Garmin…) and import my sleep and activity data."),
        ("devices_add", "Connect my watch or ring", "Add the Device Technician to my team, then connect my watch, ring or health app and import my sleep and activity data."),
        ("coach", "Build my exercise plan", "Build me an exercise plan for the next three months that fits my goals."),
        ("sleep", "Sleep better", "Help me sleep better: what does my record say, and what could I try?"),
        ("nutritionist", "Review what I eat", "Here is what I usually eat. What could I change for my goals?"),
        ("biohacker", "Check my supplements", "Which supplements have real evidence for my goals, and which risks should I know?"),
        ("explorer", "What's new for me", "What's new in longevity research that matters for me?"),
        ("gaps", "What to measure first", "Which measurements should I do first, and where?"),
        ("always", "Draw my life arrow", "Here is my life story so far. Continue it and show me my life arrow."),
    ],
    "fr": [
        ("no_blood", "Calculer mon âge biologique", "Voici mes dernières analyses de sang. Quel est mon âge biologique, et que puis-je essayer sur trois mois pour le faire baisser ?"),
        ("blood", "Où je vais ?", "Où vais-je dans les prochaines années, avec et sans plan ?"),
        ("devices_on", "Connecter ma montre ou ma bague", "Connecte ma montre, ma bague ou mon application santé (Apple Health, Oura, Garmin…) et importe mes données de sommeil et d'activité."),
        ("devices_add", "Connecter ma montre ou ma bague", "Ajoute le Device Technician à mon équipe, puis connecte ma montre, ma bague ou mon application santé et importe mes données de sommeil et d'activité."),
        ("coach", "Mon programme d'exercice", "Construis-moi un programme d'exercice pour les trois prochains mois, adapté à mes objectifs."),
        ("sleep", "Mieux dormir", "Aide-moi à mieux dormir : que dit mon dossier, et que puis-je essayer ?"),
        ("nutritionist", "Mon alimentation", "Voici ce que je mange habituellement. Que pourrais-je changer pour mes objectifs ?"),
        ("biohacker", "Mes compléments", "Quels compléments ont de vraies preuves pour mes objectifs, et quels risques dois-je connaître ?"),
        ("explorer", "Les nouveautés pour moi", "Quoi de neuf dans la recherche sur la longévité qui me concerne ?"),
        ("gaps", "Quoi mesurer d'abord", "Quelles mesures devrais-je faire en premier, et où ?"),
        ("always", "Ma flèche de vie", "Voici mon histoire jusqu'ici. Continue-la et montre-moi ma flèche de vie."),
    ],
}


def num(value: float, lang: str, digits: int = 2) -> str:
    text = f"{round(value, digits):g}"
    return text.replace(".", ",") if lang == "fr" else text


def _labels(instance: str, lang: str) -> tuple[dict[str, str], dict[str, str]]:
    """Area titles (translated where known) and coordinate labels by id."""
    maps = registry.load_all(instance)
    return ({m.id: AREA_TITLES[lang].get(m.id, m.title) for m in maps.values()},
            {c.id: c.label for m in maps.values() for c in m.coordinates})


def _bio_age(states: dict[str, Any], t: dict[str, str], lang: str) -> dict[str, Any]:
    s = states.get("blood_phenoage")
    pheno = s.coordinates.get("phenoage") if s else None
    chrono = s.coordinates.get("chronological_age") if s else None
    if not pheno or not isinstance(pheno.value, (int, float)) or pheno.status != ValueStatus.PRESENT:
        return {"label": t["bio_age"], "value": t["bio_age_none"], "note": t["bio_age_hint"], "empty": True}
    note, tone = "", ""
    if chrono and isinstance(chrono.value, (int, float)):
        gap = round(pheno.value - chrono.value, 1)
        note = t["same"] if abs(gap) < 0.5 else (t["older"] if gap > 0 else t["younger"]).format(d=num(abs(gap), lang, 1))
        tone = "watch" if gap >= 0.5 else "good"
    return {"label": t["bio_age"], "value": num(pheno.value, lang, 1), "unit": t["years"], "note": note, "tone": tone}


def _latest(states: dict[str, Any], labels: dict[str, str], titles: dict[str, str], lang: str) -> list[dict[str, Any]]:
    rows = []
    for s in states.values():
        for cid, cv in s.coordinates.items():
            derived = cv.provenance is not None and cv.provenance.match == MatchKind.DERIVED
            if derived or cv.status != ValueStatus.PRESENT or not isinstance(cv.value, (int, float)) or not cv.observed_at:
                continue
            rows.append({"label": labels.get(cid, cid), "value": num(cv.value, lang), "unit": cv.unit or "",
                         "date": cv.observed_at.date().isoformat(), "area": titles.get(s.map_id, s.map_id)})
    unique = {r["label"]: r for r in sorted(rows, key=lambda r: r["date"])}  # one row per measure, the latest
    return sorted(unique.values(), key=lambda r: r["date"], reverse=True)[:8]


def _next(states: dict[str, Any], labels: dict[str, str], titles: dict[str, str]) -> list[dict[str, str]]:
    out, seen = [], set()
    started = sorted(states.values(), key=lambda s: -sum(cv.status == ValueStatus.PRESENT for cv in s.coordinates.values()))
    for s in started:
        for g in s.gaps:
            if g.coordinate not in seen:
                seen.add(g.coordinate)
                out.append({"label": labels.get(g.coordinate, g.coordinate), "area": titles.get(s.map_id, s.map_id)})
    return out[:5]


def _devices(states: dict[str, Any]) -> str | None:
    """The date of the last device value (sleep_activity), or None when nothing was imported."""
    s = states.get("sleep_activity")
    dates = [cv.observed_at for cv in (s.coordinates.values() if s else []) if cv.status == ValueStatus.PRESENT and cv.observed_at]
    return max(dates).date().isoformat() if dates else None


def _measured(states: dict[str, Any]) -> int:
    """Distinct recorded values (one measurement read by two areas counts once), not those jumyo computed."""
    return len({tuple(cv.event_ids) for s in states.values() for cv in s.coordinates.values()
                if cv.status == ValueStatus.PRESENT and cv.event_ids
                and not (cv.provenance is not None and cv.provenance.match == MatchKind.DERIVED)})


def _prompts(lang: str, facts: set[str]) -> list[dict[str, str]]:
    return [{"title": title, "prompt": text} for cond, title, text in PROMPTS[lang] if cond in facts][:6]


def build(instance: str, lang: str = "en") -> dict[str, Any]:
    """The dashboard payload: facts from the record only, nothing inferred."""
    t = TEXT[lang]
    subject = EventStore(instance).subject
    states = {s.map_id: s for s in mapper.latest_states(instance)}
    titles, labels = _labels(instance, lang)
    coverage = registry.select(instance)
    on = {a["role"]: a for a in team.show()["agents"] if a["on_team"]}
    live = [p for p in list_plans(instance) if p["state"] in LIVE_PLANS]
    n_due = sum(1 for p in due(instance=instance)["instances"][instance] if p["state"] in ("due", "awaiting"))
    areas = [{"title": titles.get(c["map_id"], c["title"]), "present": len(c["present"]),
              "total": len(c["present"]) + len(c["missing"]), "status": t["complete"] if not c["missing"] else t["started"]}
             for c in coverage]
    latest, nxt = _latest(states, labels, titles, lang), _next(states, labels, titles)
    bio = _bio_age(states, t, lang)
    last_device = _devices(states)
    device_fact = [] if last_device else ["devices_on" if "wearables" in on else "devices_add"]
    facts = {"always", *on, "blood" if not bio.get("empty") else "no_blood", *(["gaps"] if nxt else []), *device_fact}
    prompts = _prompts(lang, facts)
    started = sum(1 for a in areas if a["present"])
    age = date.today().year - subject.birth_year if subject.birth_year else None
    profile = [x for x in (t["age"].format(n=age) if age else None, {"F": "♀", "M": "♂"}.get(subject.sex.value), subject.country) if x]
    return {
        "lang": lang, "title": t["title"], "greeting": t["greeting"], "profile": profile,
        "updated": f"{t['updated']} {now().date().isoformat()}", "text": t,
        "kpis": [bio,
                 {"label": t["areas"], "value": str(started), "unit": f"/ {len(areas)}"},
                 {"label": t["measurements"], "value": str(_measured(states))},
                 {"label": t["plans"], "value": str(len(live)), "note": t["due"].format(n=n_due) if n_due else t["nothing_due"]}],
        "prompts": prompts,
        "devices": {"last": t["devices_last"].format(d=last_device)} if last_device else
                   {"prompt": next(text for cond, _, text in PROMPTS[lang] if cond in device_fact)},
        "areas": sorted((a for a in areas if a["present"]), key=lambda a: (-a["present"] / max(a["total"], 1), a["title"])),
        "idle_areas": sorted(a["title"] for a in areas if not a["present"]),
        "latest": latest, "next": nxt,
        "team": {"core": [a["name"] for a in on.values() if a["tier"] == "core" and a["role"] != "orchestrator"],
                 "specialists": [a["name"] for a in on.values() if a["tier"] == "specialist"]},
    }


def dashboard(instance: str, lang: str = "en") -> dict[str, Any]:
    """`jumyo dashboard --instance N [--lang en|fr]`: write <instance>/reports/home.html and return its path and the prompts."""
    payload = build(instance, lang)
    path = safe_join(instance_dir(instance), "reports", "home.html")
    atomic_write_text(path, render_template("home.html", payload))
    return {"path": str(path), "uri": path.as_uri(), "prompts": payload["prompts"]}
