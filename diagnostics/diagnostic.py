import contextlib
import pandas as pd

pd.set_option("display.width", 220)
pd.set_option("display.max_rows", 300)
pd.set_option("display.max_columns", 30)


def main():
    df = pd.read_csv(
        "data/raw/continuous_factory_process.csv", parse_dates=["time_stamp"]
    )

    print("=== 1. TEMPS ===")
    print("Début :", df["time_stamp"].min(), "| Fin :", df["time_stamp"].max())
    ecarts = df["time_stamp"].diff().dropna().dt.total_seconds()
    print("Écarts entre lignes (secondes), fréquence :")
    print(ecarts.value_counts().head(10))
    print("Horodatages dupliqués :", df["time_stamp"].duplicated().sum())
    print("Lignes entièrement dupliquées hors temps :",
          df.drop(columns="time_stamp").duplicated().sum())

    print("\n=== 2. LISTE COMPLÈTE DES COLONNES ===")
    for i, c in enumerate(df.columns):
        print(i, c)

    print("\n=== 3. COLONNES À 3 VALEURS DISTINCTES OU MOINS ===")
    nun = df.drop(columns="time_stamp").nunique().sort_values()
    print(nun[nun <= 3])

    print("\n=== 4. SORTIES DES ÉTAPES 1 ET 2 (Actual vs Setpoint) ===")
    lignes = []
    cols = [c for c in df.columns
            if c.startswith(("Stage1.", "Stage2.")) and c.endswith(".Actual")]
    for col in cols:
        sp = col.replace(".Actual", ".Setpoint")
        a_sp = sp in df.columns
        lignes.append({
            "colonne": col,
            "moyenne": df[col].mean(),
            "ecart_type": df[col].std(),
            "min": df[col].min(),
            "max": df[col].max(),
            "pct_zeros": (df[col] == 0).mean() * 100,
            "1ere_ligne_non_nulle": int((df[col] != 0).idxmax()),
            "setpoint_nunique": df[sp].nunique() if a_sp else None,
            "ecart_abs_moyen": (df[col] - df[sp]).abs().mean() if a_sp else None,
        })
    print(pd.DataFrame(lignes).round(2).to_string(index=False))


with open("diagnostic.txt", "w", encoding="utf-8") as f, \
        contextlib.redirect_stdout(f):
    main()
print("Terminé : voir diagnostic.txt")