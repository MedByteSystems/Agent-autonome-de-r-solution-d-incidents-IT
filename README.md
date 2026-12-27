# ARI · Assistant multi-agents pour le diagnostic Windows

[English](README.en.md) · [Guide du technicien](AIMS/README.md)

## « Mon document ne s’imprime plus. » Que vérifier en premier ?

Un utilisateur relance trois fois son impression. Le document reste dans la file d’attente. À distance, le technicien ignore encore si le problème vient du service d’impression de Windows, du périphérique ou de l’application utilisée. Le dernier ticket similaire a été résolu en démarrant un service. Peut-il appliquer la même procédure aujourd’hui ?

Le symptôme seul ne suffit pas. Une intervention inutile peut perturber le poste et faire perdre la trace de la cause initiale. **Le technicien a besoin de savoir ce qui a été observé, pourquoi une action est proposée et comment vérifier son effet.**

## Trois acteurs autour d’un même incident

- **L’utilisateur** décrit ce qui ne fonctionne plus et confirme le retour à la normale.
- **Le technicien** examine les mesures, choisit une intervention et vérifie son résultat.
- **L’administrateur** gère les comptes, supervise les dossiers et consulte l’historique des décisions.

ARI accompagne ce parcours sur le poste Windows où tourne le service. Plusieurs agents spécialisés recueillent les observations utiles. Un coordinateur les rapproche de l’historique et un modèle de langage peut proposer des vérifications supplémentaires. La décision d’intervenir appartient au technicien.

## Le parcours d’un ticket d’impression

1. **Déclaration.** ARI enregistre le symptôme et recherche des dossiers similaires. Une ancienne résolution fournit une piste à vérifier.
2. **Collecte.** L’agent système relève l’état du spouleur, le service Windows qui gère la file d’impression. Le diagnostic dépend de la mesure obtenue.
3. **Décision.** Le technicien consulte les éléments du dossier. Il peut refuser, intervenir lui-même ou approuver une opération prédéfinie si le poste l’autorise.
4. **Exécution.** Avant de démarrer le service, le [module Windows](AIMS/windows_actions.py) vérifie à nouveau son état, son mode de démarrage et les autorisations disponibles.
5. **Contrôle.** ARI relit l’état du service. Le technicien demande ensuite une impression réelle. Un service actif ne prouve pas que le document est sorti.
6. **Suivi.** Le dossier conserve les observations, la décision et le résultat. Si le contrôle échoue, le circuit prévoit une nouvelle analyse puis une escalade après deux tentatives infructueuses.

| Ce que l’agent observe | Ce que le technicien peut en déduire |
| --- | --- |
| Le spouleur est arrêté. | Le démarrage peut être proposé sous réserve des droits et de l’accord du technicien. |
| Le spouleur fonctionne. | La piste du service arrêté est écartée. Il faut poursuivre le diagnostic. |
| La mesure est indisponible. | L’état du service reste inconnu. Une nouvelle vérification est nécessaire. |

## Que se passe-t-il lorsqu’un modèle devient indisponible ?

Une panne réseau peut aussi empêcher le diagnostic de joindre un fournisseur d’IA. Le [mécanisme de relais](AIMS/providers.py) essaie les fournisseurs configurés dans l’ordre prévu. Dans le [test de basculement](AIMS/test_routage_relais.py), deux API simulées renvoient une erreur HTTP 503. La troisième tentative reçoit une réponse locale simulée au format attendu.

Le modèle peut demander des observations dans un catalogue limité. Il ne peut pas transmettre une commande arbitraire au poste. Le [graphe de décision](AIMS/workflow.py) suspend le traitement pour recueillir la décision du technicien. L’accord est associé au dossier, à sa révision et à la tentative en cours.

## Ce que les tests permettent de vérifier

L’[évaluation](AIMS/evaluation.py) couvre dix cas synthétiques liés à l’impression, au son, au réseau et aux disques. Elle vérifie aussi que le système sait s’abstenir. Par exemple, une adresse réseau qui renvoie vers le poste local ne suffit pas à incriminer le fichier de configuration Windows sans entrée correspondante.

**Python · FastAPI · LangGraph · Streamlit · Ollama · SQLite**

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