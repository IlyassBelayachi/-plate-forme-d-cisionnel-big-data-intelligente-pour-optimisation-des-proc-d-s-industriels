# Amélioration du modèle S1-M4 (2026-12-21 21:13 UTC)

Découpage chronologique : entraînement avant event_seq 11 270, test après. Paramètres du GBT choisis sur les 20 % les plus récents de l'entraînement.

## 1. Capteur logiciel : S1-M4 à l'instant t, depuis l'amont

| Modèle | MAE | RMSE | R² |
|---|---|---|---|
| Référence : moyenne d'entraînement | 1.233 | 1.640 | -1.022 |
| Forêt, 41 entrées brutes | 0.267 | 1.166 | -0.023 |
| GBT, entrées + moyennes glissantes + retards | 0.488 | 1.989 | -1.975 |

Paramètres retenus : {'maxDepth': 3, 'maxIter': 60, 'stepSize': 0.1}

## 2. Prévision de S1-M4 à 60 s

| Modèle | MAE | RMSE | R² |
|---|---|---|---|
| Référence : persistance (valeur actuelle) | 0.203 | 1.652 | -0.975 |
| Référence : moyenne des 60 dernières secondes | 0.689 | 2.240 | -2.632 |
| GBT réglé | 0.298 | 1.222 | -0.081 |

Gain de MAE du GBT face à la persistance : -46.7% ; face à la meilleure référence : -46.7%. Un gain proche de 0 signifie que le modèle n'apporte rien de plus que de recopier la dernière valeur.

## 3. Quelles mesures de l'étape 1 sont prédictibles depuis l'amont ?

| Cible | R² | MAE | Gain MAE vs moyenne | Écart-type test |
|---|---|---|---|---|
| Stage1_Output_Measurement4_U_Actual | -0.015 | 0.239 | 80.6% | 1.153 |
| Stage1_Output_Measurement9_U_Actual | -0.327 | 0.132 | -15.5% | 0.149 |
| Stage1_Output_Measurement14_U_Actual | -0.616 | 1.030 | -98.6% | 1.270 |
| Stage1_Output_Measurement6_U_Actual | -0.864 | 1.136 | -43.5% | 1.075 |
| Stage1_Output_Measurement3_U_Actual | -1.598 | 0.112 | -66.7% | 0.086 |
| Stage1_Output_Measurement12_U_Actual | -3.644 | 0.095 | 32.3% | 0.052 |
| Stage1_Output_Measurement2_U_Actual | -4.116 | 0.338 | -109.6% | 0.230 |
| Stage1_Output_Measurement10_U_Actual | -4.890 | 0.152 | 26.1% | 0.079 |
| Stage1_Output_Measurement0_U_Actual | -5.184 | 0.073 | -16.8% | 0.047 |
| Stage1_Output_Measurement13_U_Actual | -23.422 | 0.276 | 45.5% | 0.074 |
| Stage1_Output_Measurement8_U_Actual | -48.523 | 0.135 | -152.3% | 0.076 |
| Stage1_Output_Measurement1_U_Actual | – | – | trop de valeurs nulles | – |
| Stage1_Output_Measurement5_U_Actual | – | – | trop de valeurs nulles | – |
| Stage1_Output_Measurement7_U_Actual | – | – | trop de valeurs nulles | – |
| Stage1_Output_Measurement11_U_Actual | – | – | trop de valeurs nulles | – |

## Lecture (équipe, 21/12/2026)

- **Capteur logiciel :** les variables temporelles n'aident pas. Le GBT (MAE 0,488, R² −1,975) fait moins bien que la forêt sur les 41 entrées brutes (MAE 0,267, R² −0,023), qui reste elle-même au niveau d'une constante. Hypothèse probable : avec 164 variables pour un seul run, le GBT s'ajuste à des variations propres à la période d'entraînement qui ne se répètent pas dans le test.
- **Prévision à 60 s :** la persistance a la meilleure MAE (0,203) mais une RMSE de 1,652 : elle est très bonne tant que la mesure ne bouge pas, et rate complètement les sauts de palier. Le GBT perd sur la MAE (0,298, soit 47 % de plus) mais divise les grosses erreurs (RMSE 1,222, R² −0,081). Il ne bat donc aucune référence sur le critère principal.
- **Balayage des cibles :** aucune des 11 mesures exploitables n'a un R² positif. Les « gains de MAE » positifs de M10, M12 et M13 viennent de mesures presque constantes dans le test (écart-type de 0,05 à 0,08) : la moyenne d'entraînement en est simplement loin, le modèle ne les explique pas.
- **Conclusion :** la limite vient des données, pas du choix du modèle. Un seul run de 4 heures, une cible qui dérive par paliers, et une période de test (les 47 dernières minutes, toutes dans le segment de matière 4) qui ne contient aucune variation de réglage permettant d'apprendre un effet. Aucune autre mesure de l'étape 1 n'est une meilleure cible. Pour la décision, la plateforme s'appuie sur la surveillance de l'écart à la consigne et sur le détecteur de dérive, pas sur une prédiction.
