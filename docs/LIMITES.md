# Limites connues (classées par priorité)

1. **Le modèle ne justifie aucun réglage réel.** Forêt aléatoire sur S1-M4 : MAE 0,212, RMSE 1,155, R² -0,003 sur le test temporel. Elle ne fait pas mieux qu’une constante et suit surtout le niveau récent (référence « niveau récent » : MAE 0,246).
2. **Un seul run de 3 h 55** (14 088 lignes, 6 mars 2019). Les données montrent des associations dans le temps, pas l’effet causal d’un réglage. Aucune expérimentation n’est disponible.
3. **Le simulateur de réglages est pédagogique.** Son gain (0,75 par pas) est fixé à la main : l’« amélioration simulée » est vraie par construction.
4. **Flux simulé.** Les lignes 11 270 et suivantes viennent du même CSV : un simulateur les écrit dans un fichier que Kafka Connect (FileStreamSource) publie dans Kafka. La chaîne d’ingestion est réelle, la source ne l’est pas. Avec un vrai automate, on remplacerait le connecteur fichier par un connecteur MQTT, OPC UA ou Debezium sur la base de l’atelier.
5. **Agent LLM.** Le petit modèle local (qwen3:4b) peut mal choisir un outil ou ajouter des phrases non fondées. Les chiffres affichés sont donc construits à partir des sorties d’outils, pas du texte du LLM. La recherche documentaire est lexicale (BM25), sans embeddings.
6. **Garde-fous par règles.** Le filtrage des demandes dangereuses repose sur des motifs de texte : une reformulation peut passer. L’agent reste toutefois en lecture seule (outils sans écriture, recommandations soumises à validation).
7. **Données.** 56 lignes de l’étape 1 ont leurs 15 mesures et leur consigne à zéro (lignes 3717 à 4241, cause inconnue). La cible dérive par paliers entre 4 segments de matière. Une colonne est dupliquée (Machine4_Temperature4_C_Actual, retirée en Silver).
8. **Reproductibilité.** Le CSV Kaggle doit être téléchargé à la main. Kafka et Kafka Connect sont figés en 4.3.1 ; les images Metabase et Grafana sont encore en `latest`. Les tableaux Metabase ne sont pas versionnés.
9. **Jeu de test de l’agent.** 34 questions écrites par l’équipe : il n’est ni indépendant ni représentatif d’opérateurs réels. La référence par règles a été écrite en même temps que le jeu, ce qui favorise son score.
