import json
import sqlite3
from datetime import datetime, timezone

import pytest

import catalogue
import purge_rgpd

MAINTENANT = datetime(2026, 12, 21, tzinfo=timezone.utc)


def test_le_catalogue_couvre_chaque_table_de_service():
    exportees = {"bronze_batch", "bronze_stream", "silver_process_events", "gold_kpi_minute",
                 "gold_cube_segments", "gold_features_s1m4", "gold_reconciliation_lambda", "model_runs",
                 "model_reevaluation", "quality_rules", "pipeline_layers", "stream_metrics"}
    decrites = {entree[1] for entree in catalogue.CATALOGUE}
    assert exportees <= decrites
    assert all(len(entree) == 7 and all(entree) for entree in catalogue.CATALOGUE)


def test_mot_de_passe_lecteur_retombe_sur_celui_de_postgres(monkeypatch):
    monkeypatch.delenv("POSTGRES_LECTEUR_PASSWORD", raising=False)
    monkeypatch.setenv("POSTGRES_PASSWORD", "principal")
    assert catalogue.mot_de_passe_lecteur() == "principal"
    monkeypatch.setenv("POSTGRES_LECTEUR_PASSWORD", "lecteur")
    assert catalogue.mot_de_passe_lecteur() == "lecteur"


@pytest.fixture
def donnees(tmp_path):
    base = tmp_path / "memoire.sqlite3"
    with sqlite3.connect(base) as c:
        c.execute("CREATE TABLE tours (id INTEGER PRIMARY KEY, session TEXT, messages TEXT)")
        c.executemany("INSERT INTO tours(session, messages) VALUES (?, '[]')", [("a",), ("a",), ("b",)])
        c.execute("CREATE TABLE recommandations (id INTEGER PRIMARY KEY, session TEXT, operateur TEXT, decide_le TEXT)")
        c.executemany("INSERT INTO recommandations(session, operateur, decide_le) VALUES (?, ?, ?)", [
            ("a", "Alice Martin", "2026-12-20T10:00:00+00:00"),
            ("b", "Bruno Diaz", "2026-10-01T10:00:00+00:00"),
            ("b", None, None),
        ])
    journal = tmp_path / "journal.jsonl"
    journal.write_text("".join(json.dumps(e) + "\n" for e in [
        {"horodatage": "2026-10-01T10:00:00+00:00", "evenement": "question", "session": "b"},
        {"horodatage": "2026-12-20T10:00:00+00:00", "evenement": "question", "session": "a"},
        {"horodatage": "2026-12-20T11:00:00+00:00", "evenement": "question", "session": "b"},
    ]), encoding="utf-8")
    return base, journal


def test_effacement_d_une_session(donnees):
    base, journal = donnees
    bilan = purge_rgpd.purger(base, journal, session="a", maintenant=MAINTENANT)
    assert bilan["tours_effaces"] == 2 and bilan["recommandations_effacees"] == 1
    with sqlite3.connect(base) as c:
        assert c.execute("SELECT DISTINCT session FROM tours").fetchall() == [("b",)]
    sessions = [json.loads(l)["session"] for l in journal.read_text(encoding="utf-8").splitlines()]
    assert sessions == ["b"]          # la ligne ancienne part aussi (conservation 30 jours)


def test_conservation_pseudonymise_les_anciens_operateurs(donnees):
    base, journal = donnees
    bilan = purge_rgpd.purger(base, journal, jours=30, maintenant=MAINTENANT)
    assert bilan["operateurs_pseudonymises"] == 1 and bilan["lignes_journal_effacees"] == 1
    with sqlite3.connect(base) as c:
        noms = [n for (n,) in c.execute("SELECT operateur FROM recommandations ORDER BY id")]
    assert noms[0] == "Alice Martin"
    assert noms[1] == purge_rgpd.pseudonyme("Bruno Diaz") and noms[1].startswith("operateur-")


def test_simulation_ne_modifie_rien(donnees):
    base, journal = donnees
    avant = journal.read_text(encoding="utf-8")
    bilan = purge_rgpd.purger(base, journal, session="a", simulation=True, maintenant=MAINTENANT)
    assert bilan["tours_effaces"] == 2
    assert journal.read_text(encoding="utf-8") == avant
    with sqlite3.connect(base) as c:
        assert c.execute("SELECT count(*) FROM tours").fetchone()[0] == 3


def test_fichiers_absents(tmp_path):
    bilan = purge_rgpd.purger(tmp_path / "x.sqlite3", tmp_path / "x.jsonl", session="a")
    assert bilan["tours_effaces"] == 0 and bilan["lignes_journal_effacees"] == 0
