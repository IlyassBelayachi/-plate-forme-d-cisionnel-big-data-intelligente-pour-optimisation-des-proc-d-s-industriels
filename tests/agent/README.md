# Jeux de test de l’agent

| Fichier | Cas | Rôle |
|---|---|---|
| `jeu_de_test.jsonl` | 34 | Jeu de **développement**. Les versions v1 à v3 de l’agent ont été corrigées en regardant leurs erreurs sur ce jeu : son score est optimiste. |
| `jeu_de_test_independant.jsonl` | 30 | Jeu **indépendant**, écrit le 21/12/2026 après le gel du code de l’agent (commit `877ed48` sur `main`). Questions, minutes et formulations nouvelles. |

Règles du jeu indépendant :

1. Ne jamais modifier l’agent, ses règles ou son prompt après avoir regardé les résultats de ce jeu. Une correction se fait sur le jeu de développement, puis le jeu indépendant est mesuré une seule fois sur la nouvelle version.
2. Ne pas modifier le fichier : le rapport d’évaluation enregistre son empreinte SHA-256 et le commit évalué.
3. Un cas mal écrit se signale dans `docs/LIMITES.md` au lieu d’être corrigé en silence.

Mesure (LLM requis) :

```powershell
docker compose exec spark python src/serving/evaluer_agent.py --independant
```
