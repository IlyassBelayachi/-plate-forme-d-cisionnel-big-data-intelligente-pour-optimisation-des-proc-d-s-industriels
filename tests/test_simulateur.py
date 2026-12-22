import json
import sys

import simuler_capteurs as sim


def ecrire_csv(chemin, lignes):
    chemin.write_text("time_stamp,Machine1.MotorRPM.C.Actual\n"
                      + "".join(f"2019-03-06 10:52:{i:02d},{i}\n" for i in range(lignes)),
                      encoding="utf-8")


def lancer(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["simuler_capteurs.py", *args])
    sim.main()


def test_evenement_renomme_les_colonnes_et_ajoute_la_provenance():
    e = sim.evenement({"time_stamp": "t", "Machine1.MotorRPM.C.Actual": "12"}, 7)
    assert e["Machine1_MotorRPM_C_Actual"] == "12"
    assert e["event_seq"] == 7 and e["source"] == "simulated_replay" and "emit_ts" in e


def test_fichier_absent_ou_vide_renvoie_moins_un(tmp_path):
    assert sim.dernier_event_seq(tmp_path / "absent.jsonl") == -1
    (tmp_path / "vide.jsonl").write_text("", encoding="utf-8")
    assert sim.dernier_event_seq(tmp_path / "vide.jsonl") == -1


def test_ecrit_une_ligne_json_par_mesure_a_partir_de_start(tmp_path, monkeypatch):
    ecrire_csv(tmp_path / "s.csv", 10)
    sortie = tmp_path / "flux" / "e.jsonl"
    lancer(monkeypatch, "--csv", str(tmp_path / "s.csv"), "--fichier", str(sortie), "--start", "6", "--rate", "0")
    lignes = [json.loads(l) for l in sortie.read_text(encoding="utf-8").splitlines()]
    assert [l["event_seq"] for l in lignes] == [6, 7, 8, 9]


def test_reprise_sans_doublon(tmp_path, monkeypatch):
    ecrire_csv(tmp_path / "s.csv", 10)
    sortie = tmp_path / "e.jsonl"
    base = ["--csv", str(tmp_path / "s.csv"), "--fichier", str(sortie), "--start", "2", "--rate", "0"]
    lancer(monkeypatch, *base, "--max", "3")
    lancer(monkeypatch, *base)
    seqs = [json.loads(l)["event_seq"] for l in sortie.read_text(encoding="utf-8").splitlines()]
    assert seqs == list(range(2, 10))
    assert sim.dernier_event_seq(sortie) == 9
