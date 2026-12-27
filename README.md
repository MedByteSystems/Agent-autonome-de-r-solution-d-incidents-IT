# ARI · Assistant multi-agents pour le diagnostic Windows

[English](README.en.md) · [Guide du technicien](AIMS/README.md) · [Orchestration des agents](AIMS/workflow.py) · [Évaluation](AIMS/evaluation.py)

ARI aide le technicien à identifier la cause d’un incident sur un poste Windows. Les agents recueillent des mesures système et réseau, recherchent des cas similaires déjà résolus et proposent des vérifications ciblées. **Le technicien examine les preuves et autorise chaque intervention.**

**Python · FastAPI · LangGraph · Streamlit · Ollama · SQLite**

## Exemple de diagnostic d’une panne d’impression

1. **Signalement.** L’utilisateur indique qu’un document reste dans la file d’attente. ARI enregistre l’incident et recherche des cas similaires.
2. **Diagnostic.** L’agent système vérifie le spouleur d’impression. Si la mesure est indisponible, il ne conclut pas que le service est arrêté.
3. **Décision.** Le technicien consulte les observations. Il peut intervenir manuellement, refuser la proposition ou autoriser le redémarrage du service lorsque les conditions le permettent.
4. **Vérification.** ARI contrôle à nouveau l’état du service. Le technicien vérifie ensuite que le document s’imprime avant de clôturer le dossier.

Le modèle de langage choisit ses observations dans un catalogue limité. Il ne peut pas fournir de commandes arbitraires à exécuter. Si une API distante devient indisponible, le [mécanisme de basculement](AIMS/providers.py) peut solliciter un modèle local avec Ollama.

## Repères dans le code

| Question | Modules à consulter |
| --- | --- |
| Quelles observations les agents peuvent-ils demander ? | [Investigation](AIMS/investigation.py) et [collecteurs](AIMS/probes.py) |
| Quand peut-on réutiliser un diagnostic passé ? | [Comparaison des observations](AIMS/evidence_match.py) et [règles de diagnostic](AIMS/diagnostic.py) |
| Où l’application attend-elle l’accord du technicien ? | [Graphe LangGraph](AIMS/workflow.py) et [routes FastAPI](AIMS/api.py) |
| Que se passe-t-il si deux fournisseurs renvoient une erreur HTTP 503 ? | [Tests du basculement](AIMS/test_routage_relais.py) |
| Comment le technicien suit-il un dossier ? | [Interface Streamlit](AIMS/interface.py) et [tableau de bord](AIMS/dashboard_ui.py) |

## Tester le diagnostic hors ligne

Utiliser un environnement virtuel Python 3.11 ou 3.12. Les tests reposent sur des observations fictives, des réponses simulées et un service local. Ils ne nécessitent ni clé d’API, ni modèle installé, ni droits d’administration.

```bash
cd AIMS
python -m pip install "pydantic>=2,<3" httpx psutil jsonschema
python evaluation.py
python -m unittest -v test_signatures test_providers test_aims test_routage_relais.RelaisTests.test_deux_503_puis_reponse_locale test_routage_relais.RelaisTests.test_hors_schema_puis_second_cloud test_routage_relais.RelaisTests.test_ollama_reponse_hors_schema
```

Les dix scénarios vérifient les règles de diagnostic, y compris lorsque les preuves sont insuffisantes pour conclure. Ils ne mesurent pas la précision sur des incidents réels. Le test HTTP 503 simule les deux pannes distantes et la réponse du modèle local.

## Installation sous Windows

Sur un poste de test équipé de Python 3.11 et du lanceur Python, démarrer Ollama. Lors de la première installation, ouvrir PowerShell à la racine du dépôt. Si le fichier `AIMS\.env` existe déjà, conserver sa configuration et sauter la première commande.

```powershell
Copy-Item AIMS\.env.example AIMS\.env
ollama pull llama3.2:3b
.\demarrer.cmd
```

Au premier lancement, le script crée un environnement virtuel et demande de créer un administrateur local. Dans **Comptes**, créer un compte technicien et un compte utilisateur. Ouvrir [l’interface](http://127.0.0.1:8501) ou [la documentation de l’API](http://127.0.0.1:8765/docs). Arrêter le lanceur avec Ctrl+C.

## Confidentialité et limites

La configuration proposée utilise un modèle local. Pour tester le basculement, configurer le fournisseur principal dans le fichier privé `AIMS/.env` et définir `AIMS_LLM_FALLBACKS=ollama`. Des fournisseurs distants peuvent recevoir la description de l’incident et des observations filtrées. Utiliser des données fictives et limiter l’accès au poste local. Certains contrôles réseau contactent des sites de référence même avec un modèle local.

Ce prototype académique diagnostique le poste qui héberge l’application. Vérifier les autorisations, les périphériques et les résultats des interventions sur un poste Windows de test.
