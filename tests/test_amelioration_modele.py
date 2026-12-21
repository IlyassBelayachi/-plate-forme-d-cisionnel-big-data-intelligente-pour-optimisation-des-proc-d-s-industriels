"""Les variables du modèle amélioré n'utilisent que le passé, et le découpage ne fuit pas."""
import os
import sys

import pytest

pytest.importorskip("pyspark")
from pyspark.sql import SparkSession  # noqa: E402

import ameliorer_modele as am  # noqa: E402

pytestmark = pytest.mark.spark


@pytest.fixture(scope="module")
def spark():
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    s = (SparkSession.builder.master("local[1]").appName("tests-amelioration")
         .config("spark.ui.enabled", "false").config("spark.sql.shuffle.partitions", "1").getOrCreate())
    yield s
    s.stop()


@pytest.fixture
def serie(spark):
    lignes = [{"event_seq": i, "Machine1_X": float(i), "Stage1_Output_Measurement4_U_Actual": 10.0 + i}
              for i in range(10)]
    return spark.createDataFrame(lignes)


def test_moyennes_et_retards_ne_regardent_que_le_passe(serie):
    df, noms = am.variables_temporelles(serie, ["Machine1_X"], fenetres=(3,), retards=(2,))
    assert noms == ["Machine1_X__moy3", "Machine1_X__ret2"]
    r = {x["event_seq"]: x for x in df.collect()}
    assert r[5]["Machine1_X__moy3"] == pytest.approx(4.0)     # moyenne de 3, 4, 5
    assert r[5]["Machine1_X__ret2"] == 3.0
    assert r[0]["Machine1_X__ret2"] == 0.0                     # pas de passé : valeur actuelle, jamais NaN


def test_horizon_decale_la_cible_vers_le_futur(serie):
    df, propres = am.ajouter_horizon(serie, "Stage1_Output_Measurement4_U_Actual", 3)
    r = {x["event_seq"]: x for x in df.collect()}
    assert propres == ["cible_actuelle", "cible_moy60"]
    assert r[2]["cible_future"] == 15.0 and r[2]["cible_actuelle"] == 12.0
    assert r[8]["cible_future"] is None


def test_decoupage_chronologique_avec_marge(serie):
    train, test = am.decouper(serie, "Stage1_Output_Measurement4_U_Actual", point_de_coupe=7, marge=2)
    assert max(x["event_seq"] for x in train.collect()) == 4   # 5 et 6 auraient un label dans le test
    assert min(x["event_seq"] for x in test.collect()) == 7


def test_gain_relatif():
    assert am.gain({"mae": 0.5}, {"mae": 1.0}) == pytest.approx(0.5)
    assert am.gain({"mae": 1.2}, {"mae": 1.0}) == pytest.approx(-0.2)
