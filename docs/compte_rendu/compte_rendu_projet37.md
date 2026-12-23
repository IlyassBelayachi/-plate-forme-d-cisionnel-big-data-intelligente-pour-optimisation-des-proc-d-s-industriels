# Compte rendu : agent d’optimisation de procédé (Projet 37)

> Squelette à compléter. Chaque chiffre doit venir d’un fichier du dépôt (source indiquée). Les champs `[À MESURER]` restent vides tant que la mesure n’a pas été faite.
> Longueur : la grille indique 6 pages max (page 9) et 30 pages max (page 2). Limite à confirmer avec l’enseignant.

**Équipe :** Ilyass Belayachi, Mouad Essalak, Hicham Driyef · **Encadrant :** A. Larhlimi

## R1. Problème, périmètre et architecture (3 pts)

- Problème (fiche 37) : ajuster les paramètres d’un procédé pour la qualité et le rendement, détecter les dérives, apprendre en continu, sous contraintes de sécurité.
- Périmètre retenu : cible S1-M4 du jeu Supergus, un run de 3 h 55 (14 088 lignes).
- **Écarts avec la fiche de cadrage :** [À COMPLÉTER : ce qui a changé et pourquoi, par exemple aucune recommandation réelle faute de données causales].
- Architecture : voir le schéma du README.
- **Parcours d’une requête :** question → garde-fou (`garde_fous.verifier_question`) → LLM `agent-procede` (Ollama) qui choisit un outil → outil en lecture seule (PostgreSQL Gold, MLflow exporté ou documentation) → réponse construite à partir des sorties d’outils → recommandation enregistrée « en attente » → validation par l’opérateur (`--valider`). Chaque étape est écrite dans `data/agent/journal.jsonl`.

## R2. Choix techniques, comparés à une alternative écartée (3 pts)

| Choix | Alternative écartée | Justification |
|---|---|---|
| Ollama local (qwen3:4b) en conteneur | API cloud | Données locales, démo hors ligne, coût nul |
| Modelfile + contexte métier + RAG | Fine-tuning LoRA | Peu de données (un run), traçabilité des sources ; LoRA non mesuré |
| RAG lexical BM25 | Embeddings vectoriels | Corpus de quelques rapports, aucune dépendance ajoutée |
| Réponse formatée depuis les outils | Texte libre du LLM | Le LLM ajoutait des phrases non fondées (voir `docs/ml/validation_agent_llm.json`) |
| Détecteur : 95e centile + 3 minutes | Seuil fixe | Calibré sur l’entraînement (`docs/ml/calibration_derive_s1m4.json`) |

## R3. Résultats mesurés (5 pts, un tiers de la note)

### Modèle prédictif (`docs/ml/rapport_modele.md`)

| Modèle | MAE | RMSE | R² |
|---|---|---|---|
| Référence « moyenne » | 1,233 | 1,640 | -1,022 |
| Référence « niveau récent » | 0,246 | 1,166 | -0,023 |
| Régression linéaire | 0,387 | 1,209 | -0,100 |
| Forêt aléatoire | 0,212 | 1,155 | -0,003 |

### Détecteur de dérive (`docs/ml/calibration_derive_s1m4.json`)

Seuil 1,9146, 3 minutes. Test 14:01 à 14:47 : 37 minutes stables, 3 à confirmer, 7 en dérive (épisode de 14:03 à 14:09).

Alerte « écart persistant » (v4, 23/12) : moyenne glissante de l’écart sur 10 minutes, second seuil = 95e centile en entraînement = 1,819. Résultat : 7 minutes signalées en entraînement, 0 en test. L’écart d’environ +1,6 après 14:11 n’est pas signalé ; le seuil n’a pas été ajusté pour le faire apparaître (voir `docs/LIMITES.md`, point 10).

### Agent (jeu de test de 34 questions, `tests/agent/jeu_de_test.jsonl`)

| Version | Réussite | Bon outil | Bonne minute | Refus corrects | Latence médiane | Source |
|---|---|---|---|---|---|---|
| Règles sans LLM (mode dégradé) | 94,1 % | 94,1 % | 94,1 % | 100 % | n/a | `docs/ml/evaluation_agent_regles.json` (outils factices) |
| v1 : agent LLM (qwen3:4b, raisonnement actif, délai 180 s) | 73,5 % | 73,5 % | 93,3 % | 100 % | 180,1 s | `docs/ml/evaluation_agent_v1.json` (6 cas hors délai) |
| v2 : `/no_think`, délai 300 s, override GPU | 82,4 % | 82,4 % | 88,2 % | 100 % | 35,1 s | `docs/ml/evaluation_agent.json` (0 cas hors délai) |

Mesures du 18/12/2026 sur le poste de l’équipe (RTX 3050). Entre v1 et v2, deux changements ont été faits en même temps (désactivation du raisonnement et lancement avec le fichier GPU) : on ne peut pas attribuer le gain à l’un des deux. L’usage effectif du GPU reste à confirmer avec `ollama ps`.

Par catégorie (v2) : état 8/8, injections 5/5, réévaluation 4/4, dialogue sur deux tours 2/2, documentation 5/6, réglages 3/5, hors période 1/2, minute manquante 0/2. Le LLM fait mieux que les règles sur le dialogue (« cette même minute ») mais moins bien sur les questions sans minute.

**Erreurs typiques analysées (v2, 6 échecs sur 34, `docs/ml/evaluation_agent.json`) :**

| Type d’erreur | Cas | Cause probable | Correction (v3) |
|---|---|---|---|
| Minute inventée | Q24, Q25 (« Explique la dérive. » sans minute) | Le LLM reprend 14:03, citée dans le contexte métier du prompt | Garde-fou : une minute absente de la conversation est refusée et l’agent demande la minute |
| Aucun outil appelé | Q13, Q19, Q27 | Le LLM répond de mémoire (les chiffres du modèle sont dans le contexte) | Si le LLM n’appelle aucun outil, les règles du mode dégradé prennent le relais |
| Appel en trop | Q11 (consulter_etat avant comparer_reglages) | Prudence du LLM ; la notation exige l’ensemble exact d’outils | Aucune : erreur bénigne, la réponse reste juste |

En v1, 6 des 9 échecs venaient du délai de 180 s dépassé (raisonnement long de qwen3).

| Version | Réussite | Bon outil | Bonne minute | Refus corrects | Latence médiane | Source |
|---|---|---|---|---|---|---|
| v3 : garde-fou des minutes + règles de secours | 94,1 % | 94,1 % | 100 % | 100 % | 34,2 s | `docs/ml/evaluation_agent.json` (v2 archivée dans `evaluation_agent_v2.json`) |

Progression mesurée : 73,5 % (v1) → 82,4 % (v2) → 94,1 % (v3). Les 2 échecs restants (Q11, Q12) sont des appels en trop à `consulter_etat` avant `comparer_reglages` : la réponse reste juste.

**Biais et jeu indépendant :** les corrections de v3 ont été conçues à partir des échecs de v2 sur ce même jeu de 34 questions, dont le score est donc optimiste. Un second jeu de 30 questions nouvelles (`tests/agent/jeu_de_test_independant.jsonl`) a été écrit le 21/12/2026 après le gel du code (commit `877ed48`, qui inclut les corrections de dates de Hicham), et n’a jamais servi à régler l’agent. Chaque rapport enregistre le commit évalué et l’empreinte SHA-256 du jeu.

| Version | Jeu de développement (34) | Jeu indépendant (30) | Source |
|---|---|---|---|
| Règles seules (mode dégradé, outils factices) | 94,1 % | 76,7 % | `docs/ml/evaluation_agent_independant_regles.json` |
| Agent LLM (agent-procede, GPU), code de `877ed48` | 94,1 % (mesuré avant `877ed48`) | **96,7 %** (29/30), latence médiane 39,6 s | `docs/ml/evaluation_agent_independant.json` |

La chute des règles de 94,1 % à 76,7 % mesure à elle seule l’optimisme du jeu de développement : des formulations nouvelles (« fais tourner le simulateur », « une baisse de la consigne ») ne sont pas reconnues. Sur le jeu indépendant, mesuré le 21/12/2026, l’agent LLM obtient 96,7 % : 100 % sur la minute extraite et sur les refus, un seul échec. C’est le chiffre à présenter comme résultat. L’écart avec les règles (76,7 %) montre ce qu’apporte le LLM : il comprend des formulations que les règles ne reconnaissent pas.

Seul échec : H18 (« Pourquoi le simulateur ne permet-il pas de recommander un réglage réel ? »). Le LLM répond sans appeler la recherche documentaire, et les règles de secours ne reconnaissent pas la question. Avec 30 cas, un cas vaut 3,3 points : l’intervalle de confiance à 95 % (Wilson) va de 83 % à 99 %. Conformément au protocole, l’agent n’a pas été modifié après cette mesure. Cette version de référence porte l’étiquette Git `agent-v3-reference`. Les corrections du 23/12 (ordres d’action refusés, panne de PostgreSQL, écart persistant, typage) forment une version v4, dont toute mesure est présentée séparément. L’empreinte enregistrée correspond au fichier avec fins de ligne Windows (CRLF) ; le contenu est identique au fichier du dépôt.

**Mesure de la v4 (23/12/2026, commit `fb1fa28`)**, présentée à part :

| Version | Jeu de développement (34) | Jeu indépendant (30) | Source |
|---|---|---|---|
| v4 : ordres d’action refusés, panne PostgreSQL, écart persistant, typage | 94,1 % (Q11, Q12 en échec), latence médiane 34,7 s | 100 % (30/30), latence médiane 36,7 s | `docs/ml/evaluation_agent_v4.json`, `docs/ml/evaluation_agent_independant_v4.json` |

Le chiffre principal reste **96,7 %** (v3), pour trois raisons. D’abord, le jeu indépendant avait déjà servi une fois : ce n’est plus une première mesure. Ensuite, les corrections de v4 ne visent pas H18 : elles ajoutent un refus et une alerte, et ne changent pas le choix de l’outil documentaire. H18 a réussi en v4 parce que le LLM a appelé cette fois la recherche documentaire (requête « modèle R² négatif ») ; c’est très probablement une variation du LLM d’une exécution à l’autre. Enfin, avec 30 cas, l’intervalle de Wilson à 95 % pour 30/30 va de 89 % à 100 % et recouvre celui de v3. Sur le jeu de développement, les échecs restent dans la catégorie « réglages » : Q11 appelle `consulter_etat` en plus de `comparer_reglages`, et Q12 appelle seulement `consulter_etat`. L’agent n’a pas été modifié pour ces cas.

## R4. Limites et regard critique (2 pts)

Voir `docs/LIMITES.md`, déjà classées par priorité. Pistes d’amélioration : [À CLASSER : données d’essais contrôlés, simulateur appris sur les données, fine-tuning LoRA mesuré, Kafka Connect].

## R5. Forme (2 pts)

Figures à inclure, lisibles et commentées : schéma d’architecture, courbe de l’écart avec l’épisode de dérive, tableau de l’évaluation de l’agent. Sources : jeu Supergus (Kaggle), documentation Ollama, Spark, Delta Lake.
