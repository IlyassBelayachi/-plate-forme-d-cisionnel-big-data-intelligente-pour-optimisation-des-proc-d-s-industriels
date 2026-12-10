"""Controles de qualite Great Expectations sur la couche Silver."""
import json
import os
from datetime import datetime, timezone

os.environ.setdefault("GX_ANALYTICS_ENABLED", "false")  # pas d'envoi de statistiques

import great_expectations as gx
import great_expectations.expectations as gxe


def construire_suite() -> gx.ExpectationSuite:
    suite = gx.ExpectationSuite(name="silver_process_events")
    ajouter = suite.add_expectation

    # Structure et identifiants
    ajouter(gxe.ExpectTableRowCountToBeBetween(min_value=1))
    ajouter(gxe.ExpectColumnValuesToNotBeNull(column="event_seq"))
    ajouter(gxe.ExpectColumnValuesToBeUnique(column="event_seq"))
    ajouter(gxe.ExpectColumnValuesToBeOfType(column="event_seq", type_="LongType"))

    # Coherence temporelle
    ajouter(gxe.ExpectColumnValuesToNotBeNull(column="event_time"))
    # 14 horodatages dupliques connus (0,1 %) : tolere a 99 %
    ajouter(gxe.ExpectColumnValuesToBeUnique(column="event_time", mostly=0.99))

    # Plages plausibles (bornes larges, a valider avec le dictionnaire de donnees)
    ajouter(gxe.ExpectColumnValuesToBeBetween(
        column="AmbientConditions_AmbientHumidity_U_Actual", min_value=0, max_value=100))
    ajouter(gxe.ExpectColumnValuesToBeBetween(
        column="AmbientConditions_AmbientTemperature_U_Actual", min_value=-20, max_value=60))
    for m in (1, 2, 3):
        ajouter(gxe.ExpectColumnValuesToBeBetween(
            column=f"Machine{m}_MotorRPM_C_Actual", min_value=0, max_value=100))
    ajouter(gxe.ExpectColumnValuesToBeBetween(
        column="Machine4_Pressure_C_Actual", min_value=0, max_value=100))

    # Episodes de zeros : tolere a 2 % sur des mesures de sortie de l'etape 1
    for k in (0, 4):
        ajouter(gxe.ExpectColumnValuesToNotBeInSet(
            column=f"Stage1_Output_Measurement{k}_U_Actual", value_set=[0.0], mostly=0.98))
    return suite


def valider(df, dossier_rapport: str):
    """Valide le DataFrame Spark, ecrit les rapports JSON et Markdown.

    Retourne (resume, chemin_json, chemin_markdown, succes_global).
    """
    context = gx.get_context(mode="ephemeral")
    source = context.data_sources.add_spark(name="spark")
    asset = source.add_dataframe_asset(name="silver_process_events")
    lot = asset.add_batch_definition_whole_dataframe("lot_complet")
    suite = context.suites.add(construire_suite())
    validation = context.validation_definitions.add(
        gx.ValidationDefinition(name="validation_silver", data=lot, suite=suite)
    )
    resultat = validation.run(batch_parameters={"dataframe": df})

    resume = []
    for r in resultat.results:
        cfg = r.expectation_config
        resume.append({
            "regle": cfg.type,
            "colonne": cfg.kwargs.get("column", "(table)"),
            "reussie": bool(r.success),
            "pct_hors_regle": (r.result or {}).get("unexpected_percent"),
        })

    os.makedirs(dossier_rapport, exist_ok=True)
    maintenant = datetime.now(timezone.utc)
    horodatage = maintenant.strftime("%Y%m%dT%H%M%SZ")
    chemin_json = os.path.join(dossier_rapport, f"ge_silver_{horodatage}.json")
    with open(chemin_json, "w", encoding="utf-8") as f:
        json.dump(
            {"succes_global": bool(resultat.success), "resume": resume,
             "detail": resultat.to_json_dict()},
            f, ensure_ascii=False, indent=2, default=str,
        )

    reussies = sum(1 for r in resume if r["reussie"])
    lignes = [
        "# Rapport de qualité : couche Silver",
        "",
        f"Généré le {maintenant.strftime('%Y-%m-%d %H:%M UTC')} avec Great Expectations.",
        f"Résultat : **{reussies} règles réussies sur {len(resume)}**.",
        "",
        "| Règle | Colonne | Résultat | % hors règle |",
        "|---|---|---|---|",
    ]
    for r in resume:
        pct = "" if r["pct_hors_regle"] is None else f"{r['pct_hors_regle']:.2f}"
        lignes.append(
            f"| {r['regle']} | {r['colonne']} | {'OK' if r['reussie'] else 'ÉCHEC'} | {pct} |"
        )
    chemin_md = os.path.join(dossier_rapport, "rapport_silver_dernier.md")
    with open(chemin_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes) + "\n")
    return resume, chemin_json, chemin_md, bool(resultat.success)