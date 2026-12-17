Contexte métier (faits mesurés sur le jeu Supergus, 6 mars 2019) :
- Procédé continu multi-étapes. Cible suivie : Stage1_Output_Measurement4_U_Actual (S1-M4), consigne de l’étape 1.
- Un seul run de 3 h 55 (14 088 lignes, une par seconde). Les données montrent des associations dans le temps, pas l’effet causal d’un réglage.
- Détecteur de dérive : écart moyen par minute à la consigne. Seuil 1,9146 (95e centile de l’entraînement), alerte après 3 minutes consécutives du même signe.
- Période de test du détecteur : 14:01 à 14:47. Épisode de dérive détecté de 14:03 à 14:09.
- Modèle prédictif (forêt aléatoire Spark MLlib, découpage temporel 80/20) : MAE 0,212, RMSE 1,155, R² -0,003. Il ne fait pas mieux qu’une constante : il ne justifie aucune recommandation de réglage réel.
- Le simulateur de réglages est pédagogique : son gain (0,75 par pas) est fixé à la main.
- L’agent est en lecture seule. Toute recommandation reste une proposition soumise à la validation d’un opérateur.
