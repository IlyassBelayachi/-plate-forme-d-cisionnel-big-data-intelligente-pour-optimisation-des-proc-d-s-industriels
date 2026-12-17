import contextlib
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score

pd.set_option("display.width", 220)
pd.set_option("display.max_rows", 300)
pd.set_option("display.max_columns", 30)

SEUIL_ZERO = 0.01
DEBUT = 60            # lignes ignorées au début (démarrage + retards)
RETARDS = (15, 30, 60)  # en lignes (≈ secondes)
FENETRE = 60          # moyenne glissante, en lignes
NIVEAU_RECENT = 1000  # lignes de train pour la baseline "niveau récent"


def construire_features(df, colonnes):
    base = df[colonnes]
    morceaux = [base]
    for r in RETARDS:
        morceaux.append(base.shift(r).add_suffix(f"__lag{r}"))
    morceaux.append(base.rolling(FENETRE).mean().add_suffix(f"__moy{FENETRE}"))
    return pd.concat(morceaux, axis=1)


def main():
    df = pd.read_csv(
        "data/raw/continuous_factory_process.csv", parse_dates=["time_stamp"]
    )
    coupe = int(len(df) * 0.8)
    entrees_etape1 = list(df.columns[1:42])
    entrees_etape2 = [c for c in df.columns[72:86]
                      if c != "Machine4.Temperature4.C.Actual"]  # doublon
    jeux = {
        1: (entrees_etape1, [2, 4, 10, 13]),
        2: (entrees_etape2, [1, 2, 3, 14]),
    }
    print("Coupe à la ligne", coupe, "| lignes ignorées au début :", DEBUT)

    lignes = []
    for etape, (entrees_toutes, mesures) in jeux.items():
        entrees_c = [c for c in entrees_toutes if ".C." in c]
        jeux_entrees = {
            "toutes": construire_features(df, entrees_toutes),
            "C seules": construire_features(df, entrees_c),
        }
        for k in mesures:
            y = f"Stage{etape}.Output.Measurement{k}.U.Actual"
            valide = (df[y].abs() >= SEUIL_ZERO) & (df.index >= DEBUT)
            idx_train = df.index[valide & (df.index < coupe)]
            idx_test = df.index[valide & (df.index >= coupe)]
            y_train, y_test = df.loc[idx_train, y], df.loc[idx_test, y]
            mae_b1 = mean_absolute_error(y_test, [y_train.mean()] * len(y_test))
            mae_b2 = mean_absolute_error(
                y_test, [y_train.iloc[-NIVEAU_RECENT:].mean()] * len(y_test)
            )
            for nom, X in jeux_entrees.items():
                modele = RandomForestRegressor(
                    n_estimators=100, min_samples_leaf=5, max_features=0.33,
                    n_jobs=-1, random_state=42
                )
                modele.fit(X.loc[idx_train], y_train)
                pred = modele.predict(X.loc[idx_test])
                mae_m = mean_absolute_error(y_test, pred)
                lignes.append({
                    "cible": f"S{etape}-M{k}",
                    "entrees": nom,
                    "n_test": len(y_test),
                    "std_test": round(y_test.std(), 3),
                    "MAE_moy_train": round(mae_b1, 3),
                    "MAE_niveau_recent": round(mae_b2, 3),
                    "MAE_modele": round(mae_m, 3),
                    "gain_vs_recent_pct": round((1 - mae_m / mae_b2) * 100, 1),
                    "R2": round(r2_score(y_test, pred), 3),
                })
    print(pd.DataFrame(lignes).to_string(index=False))


with open("diagnostic_retards.txt", "w", encoding="utf-8") as f, \
        contextlib.redirect_stdout(f):
    main()
print("Terminé : voir diagnostic_retards.txt")