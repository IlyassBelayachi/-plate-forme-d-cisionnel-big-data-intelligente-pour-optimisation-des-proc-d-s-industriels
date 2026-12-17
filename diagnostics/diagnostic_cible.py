import contextlib
import pandas as pd

pd.set_option("display.width", 220)
pd.set_option("display.max_rows", 300)
pd.set_option("display.max_columns", 30)

SEUIL_ZERO = 0.01
CIBLES = [0, 2, 3, 4, 8, 9, 10, 13]


def sequences_de_zeros(est_zero):
    """Retourne (nombre de séquences de zéros, longueur de la plus longue)."""
    groupes = (est_zero != est_zero.shift()).cumsum()
    tailles = est_zero.groupby(groupes).agg(["first", "size"])
    tailles = tailles[tailles["first"].astype(bool)]["size"]
    if tailles.empty:
        return 0, 0
    return len(tailles), int(tailles.max())


def main():
    df = pd.read_csv(
        "data/raw/continuous_factory_process.csv", parse_dates=["time_stamp"]
    )

    print("=== 1. TIMESTAMPS DUPLIQUÉS : position et voisins ===")
    positions = df.index[df["time_stamp"].diff() == pd.Timedelta(0)]
    for i in positions:
        voisins = df["time_stamp"].iloc[max(i - 2, 0): i + 3].astype(str).tolist()
        print(i, voisins)

    print("\n=== 2. CONSIGNES DE L'ÉTAPE 1 : valeurs et 1er changement ===")
    for k in range(15):
        sp = f"Stage1.Output.Measurement{k}.U.Setpoint"
        diff = df.index[df[sp] != df[sp].iloc[0]]
        if len(diff):
            ligne = int(diff[0])
            quand = f"ligne {ligne} ({df.loc[ligne, 'time_stamp']})"
        else:
            quand = "aucun"
        print(sp, "| valeurs :", sorted(df[sp].unique().tolist()),
              "| changement :", quand)

    print("\n=== 3. CIBLES CANDIDATES (zéro = |valeur| < 0,01) ===")
    lignes = []
    for k in CIBLES:
        a = f"Stage1.Output.Measurement{k}.U.Actual"
        sp = f"Stage1.Output.Measurement{k}.U.Setpoint"
        est_zero = df[a].abs() < SEUIL_ZERO
        hors_zero = df.loc[~est_zero, a]
        nb_seq, plus_longue = sequences_de_zeros(est_zero)
        lignes.append({
            "mesure": k,
            "pct_zeros": round(est_zero.mean() * 100, 2),
            "nb_sequences_zero": nb_seq,
            "plus_longue_sequence": plus_longue,
            "zeros_20_premieres_lignes": int(est_zero.iloc[:20].sum()),
            "moyenne_hors_zero": round(hors_zero.mean(), 3),
            "std_hors_zero": round(hors_zero.std(), 3),
            "consigne_min": df[sp].min(),
            "consigne_max": df[sp].max(),
        })
    print(pd.DataFrame(lignes).to_string(index=False))

    print("\n=== 4. VARIABLES LES PLUS CORRÉLÉES AUX CIBLES ===")
    print("(machines 1 à 3 + combineur ; hors zéros et hors 20 premières lignes)")
    X = df.iloc[:, 1:42]
    X = X.loc[:, X.std() > 0]
    for k in CIBLES:
        a = f"Stage1.Output.Measurement{k}.U.Actual"
        masque = (df[a].abs() >= SEUIL_ZERO) & (df.index >= 20)
        corr = X[masque].corrwith(df.loc[masque, a]).dropna()
        top = corr.reindex(corr.abs().sort_values(ascending=False).index).head(5)
        print("\n" + a)
        print(top.round(2).to_string())

    print("\n=== 5. VARIABLES '.C.' : VARIATION OBSERVÉE ===")
    cols_c = [c for c in df.columns if ".C." in c]
    print(df[cols_c].agg(["nunique", "std", "min", "max"]).T.round(2).to_string())


with open("diagnostic_cible.txt", "w", encoding="utf-8") as f, \
        contextlib.redirect_stdout(f):
    main()
print("Terminé : voir diagnostic_cible.txt")