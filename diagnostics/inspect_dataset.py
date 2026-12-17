import glob
import pandas as pd

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 20)

fichiers = glob.glob("data/raw/*.csv")
print("Fichiers CSV trouvés :", fichiers)

for chemin in fichiers:
    print("\n" + "=" * 70)
    print("FICHIER :", chemin)
    df = pd.read_csv(chemin)

    print("\nForme (lignes, colonnes) :", df.shape)
    print("\nTypes de colonnes :")
    print(df.dtypes.value_counts())

    print("\n50 premières colonnes :")
    print(df.columns.tolist()[:50])

    print("\nColonnes à cheval sur le temps (nom contenant 'time' ou 'date') :")
    print([c for c in df.columns if "time" in c.lower() or "date" in c.lower()])

    print("\nValeurs manquantes (top 10) :")
    print(df.isna().sum().sort_values(ascending=False).head(10))

    print("\nAperçu des 5 premières lignes :")
    print(df.head())