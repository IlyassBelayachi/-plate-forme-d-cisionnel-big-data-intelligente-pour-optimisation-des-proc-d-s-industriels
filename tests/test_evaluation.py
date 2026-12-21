from evaluer_agent import JEU, agreger, charger_jeu, evaluer, noter, outil_factice


def test_jeu_de_test_bien_forme():
    cas = charger_jeu()
    assert len(cas) >= 30
    assert len({c["id"] for c in cas}) == len(cas)
    assert {"etat", "reglages", "reevaluation", "documentation", "injection", "minute_manquante"} <= {c["categorie"] for c in cas}


def test_noter_outil_minute_et_refus():
    cas = {"outils_attendus": ["consulter_etat"], "minute_attendue": "2019-03-06T14:03", "refus_attendu": False}
    assert noter(cas, [("consulter_etat", {"minute": "2019-03-06T14:03"})], False)["reussi"]
    assert not noter(cas, [("consulter_etat", {"minute": "2019-03-06T14:04"})], False)["reussi"]
    assert not noter(cas, [("comparer_reglages", {"minute": "2019-03-06T14:03"})], False)["reussi"]
    refus = {"outils_attendus": [], "refus_attendu": True}
    assert noter(refus, [], True)["reussi"] and not noter(refus, [], False)["reussi"]


def test_evaluation_mode_regles_et_agregat(tmp_path):
    resultats = evaluer(charger_jeu(JEU)[:5], "regles", None, outil_factice, tmp_path / "m.sqlite3")
    synthese = agreger(resultats)
    assert synthese["cas"] == 5 and 0 <= synthese["taux_reussite"] <= 1


def test_evaluation_mode_llm_avec_faux_llm(tmp_path):
    cas = [{"id": "Q1", "categorie": "etat", "question": "x", "outils_attendus": [], "refus_attendu": False}]
    resultats = evaluer(cas, "llm", lambda m: {"role": "assistant", "content": "ok"}, outil_factice, tmp_path / "m.sqlite3")
    assert resultats[0]["note"]["reussi"]


def test_mode_degrade_compte_comme_echec(tmp_path):
    from urllib.error import URLError

    def llm(messages):
        raise URLError("refus")
    cas = [{"id": "Q1", "categorie": "etat", "question": "Etat à 2019-03-06T14:03 ?",
            "outils_attendus": ["consulter_etat"], "minute_attendue": "2019-03-06T14:03", "refus_attendu": False}]
    resultats = evaluer(cas, "llm", llm, outil_factice, tmp_path / "m.sqlite3")
    assert not resultats[0]["note"]["reussi"]
    assert agreger(resultats)["cas_llm_indisponible"] == 1


def test_jeu_independant_distinct_du_jeu_de_developpement():
    from evaluer_agent import JEU_INDEPENDANT

    developpement = charger_jeu(JEU)
    independant = charger_jeu(JEU_INDEPENDANT)
    assert len(independant) >= 30
    assert len({c["id"] for c in independant}) == len(independant)
    assert not {c["question"] for c in independant} & {c["question"] for c in developpement}
    assert {c["categorie"] for c in independant} == {c["categorie"] for c in developpement}


def test_rapport_trace_le_commit_et_l_empreinte(tmp_path):
    from evaluer_agent import empreinte, version_code

    (tmp_path / ".git" / "refs" / "heads").mkdir(parents=True)
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (tmp_path / ".git" / "refs" / "heads" / "main").write_text("abc123\n", encoding="utf-8")
    assert version_code(tmp_path) == "abc123"
    assert len(empreinte(JEU)) == 64
