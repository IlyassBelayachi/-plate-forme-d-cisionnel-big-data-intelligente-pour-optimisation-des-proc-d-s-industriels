# Rapport du modele : cible Stage1_Output_Measurement4_U_Actual

Decoupage temporel : 11135 lignes d'entrainement, 2767 de test (ecart-type du test : 1.153).

| Modele | MAE | RMSE | R2 |
|---|---|---|---|
| baseline_moyenne_train | 1.233 | 1.640 | -1.022 |
| baseline_niveau_recent | 0.246 | 1.166 | -0.023 |
| regression_lineaire | 0.387 | 1.209 | -0.100 |
| random_forest | 0.212 | 1.155 | -0.003 |

Le R2 est calcule par rapport a la moyenne du jeu de test : une valeur negative signifie que le modele fait moins bien qu'une constante.
