import contextlib
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

pd.set_option("display.width", 220)
pd.set_option("display.max_rows", 300)
pd.set_option("display.max_columns", 30)

SEUIL_ZERO = 0.01
LIGNES_DEMARRAGE = 20
CIBLES_ETAPE1 = [2, 4, 9, 10, 13]


def main():
    df = pd.read_csv(
        "data/raw/continuous_factory_process.csv", parse_dates=["time_stamp"]
    )
    num = df.drop(columns="time_stamp")

    print("=== 1. CHANGEMENTS DES PROPRIÉTÉS MATIÈRE (machines 2 et 3) ===")
    for machine in ("Machine2", "Machine3"):
        cols = [c for c in df.columns
                if c.startswith(f"{machine}.RawMaterial.Property")]
        for c in cols:
            lignes = df.index[df[c] != df[c].shift()][1:].tolist()
            print(c, "| valeurs :", sorted(df[c].unique().tolist()),
                  "| nb changements :", len(lignes),
                  "| premières lignes :", lignes[:10])

    print("\n=== 2. COLONNES IDENTIQUES ===")
    doubles = num.T.duplicated(keep=False)
    print(doubles[doubles].index.tolist() or "aucune")
    a, b = "Machine4.Pressure.C.Actual", "Machine4.Temperature4.C.Actual"
    print("Machine4 Pressure vs Temperature4 : identiques =",
          df[a].equals(df[b]), "| corrélation =", round(df[a].corr(df[b]), 4))

    print("\n=== 3. VARIABILITÉ HORS ZÉROS DES 30 MESURES (hors 20 premières lignes) ===")
    lignes = []
    for etape in (1, 2):
        for k in range(15):
            col = f"Stage{etape}.Output.Measurement{k}.U.Actual"
            s = df[col].iloc[LIGNES_DEMARRAGE:]
            hors = s[s.abs() >= SEUIL_ZERO]
            lignes.append({
                "mesure": f"S{etape}-M{k}",
                "pct_zeros": round((s.abs() < SEUIL_ZERO).mean() * 100, 2),
                "moyenne": round(hors.mean(), 3),
                "std": round(hors.std(), 3),
                "cv_pct": round(hors.std() / abs(hors.mean()) * 100, 1),
            })
    print(pd.DataFrame(lignes).to_string(index=False))

    print("\n=== 4. TEST MODÈLE (split temporel 80/20, étape 1) ===")
    entrees_toutes = list(df.columns[1:42])
    entrees_c = [c for c in entrees_toutes if ".C." in c]
    coupe = int(len(df) * 0.8)
    print("Entrées toutes :", len(entrees_toutes),
          "| entrées .C. :", len(entrees_c), "| coupe à la ligne", coupe)
    lignes = []
    for k in CIBLES_ETAPE1:
        y = f"Stage1.Output.Measurement{k}.U.Actual"
        valide = (df[y].abs() >= SEUIL_ZERO) & (df.index >= LIGNES_DEMARRAGE)
        train = df[valide & (df.index < coupe)]
        test = df[valide & (df.index >= coupe)]
        const = [train[y].mean()] * len(test)
        for nom, cols in (("toutes", entrees_toutes), ("C seules", entrees_c)):
            modele = RandomForestRegressor(
                n_estimators=100, min_samples_leaf=5, n_jobs=-1, random_state=42
            )
            modele.fit(train[cols], train[y])
            pred = modele.predict(test[cols])
            lignes.append({
                "cible": f"S1-M{k}",
                "entrees": nom,
                "n_train": len(train),
                "n_test": len(test),
                "std_test": round(test[y].std(), 3),
                "MAE_base": round(mean_absolute_error(test[y], const), 3),
                "MAE_modele": round(mean_absolute_error(test[y], pred), 3),
                "RMSE_base": round(mean_squared_error(test[y], const) ** 0.5, 3),
                "RMSE_modele": round(mean_squared_error(test[y], pred) ** 0.5, 3),
                "R2_modele": round(r2_score(test[y], pred), 3),
            })
    print(pd.DataFrame(lignes).to_string(index=False))


with open("diagnostic_modele.txt", "w", encoding="utf-8") as f, \
        contextlib.redirect_stdout(f):
    main()
print("Terminé : voir diagnostic_modele.txt")