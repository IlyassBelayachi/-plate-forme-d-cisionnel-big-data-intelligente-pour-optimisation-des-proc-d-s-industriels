from connaissances import decouper, jetons, rechercher


def test_jetons_sans_accents_ni_mots_vides():
    assert jetons("Le seuil de la dérive") == ["seuil", "derive"]


def test_decoupage_markdown_par_section():
    passages = decouper("a.md", "# A\ntexte un\n## B\ntexte deux")
    assert passages == ["# A\ntexte un", "## B\ntexte deux"]


def test_decoupage_json_aplati():
    passages = decouper("a.json", '{"seuil": 1.9, "test": {"debut": "14:01"}}')
    assert passages == ['seuil : 1.9\ntest.debut : "14:01"']


def test_recherche_dans_le_corpus_du_depot():
    resultats = rechercher("calibration du seuil de dérive percentile")
    assert resultats
    assert resultats[0]["source"].endswith("calibration_derive_s1m4.json")


def test_recherche_sans_resultat():
    assert rechercher("zzzz qqqq") == []


def test_corpus_injecte(tmp_path):
    (tmp_path / "doc.md").write_text("# Pompe\nLa pompe P1 tourne à 50 Hz.", encoding="utf-8")
    resultats = rechercher("pompe", racine=tmp_path, corpus=("doc.md",))
    assert resultats[0]["source"] == "doc.md"
