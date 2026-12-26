# ARI · Assistance aux incidents sur les postes de travail (V4 Windows)

AIMS aide un utilisateur et un technicien à traiter un incident sur le PC qui exécute le serveur. Les comptes administrateur donnent accès à la supervision, aux dossiers passés, aux réglages et à l’audit. L’application conserve le symptôme signalé, les preuves disponibles, le plan, la décision et le résultat. Une résolution peut être établie par une mesure logicielle ou confirmée par une personne identifiée.

## Investigation adaptative

Après la mémoire et le relevé initial, une cause encore ouverte permet au modèle de demander des observations supplémentaires. Les quatre collecteurs exposent des outils de lecture réutilisables, notamment la recherche d’un service Windows nommé, d’une application, de volumes, de périphériques, de journaux, de la sortie audio ou de la connectivité. Le coordinateur peut effectuer deux tours de trois demandes chacun. Il reçoit les résultats du premier tour avant de choisir le suivant. Les demandes hors catalogue sont ignorées. En cas de doute, une question dans le dossier permet à son auteur de compléter le signalement et de relancer l’analyse. Les hypothèses du modèle sont accompagnées de références à des mesures. Les cas déjà prouvés peuvent suivre directement une règle locale même sans Internet.

Le technicien dispose aussi d’une opération générique de démarrage d’un service arrêté, si le service figure dans AIMS_SERVICES_REPARABLES et si Windows autorise le démarrage. Par défaut, Audiosrv est configuré et le spouleur dispose de sa procédure dédiée. Chaque intervention exige une approbation, un contrôle logiciel et une confirmation fonctionnelle lorsque nécessaire. La pertinence des outils dépend du symptôme, des droits, de la session Windows et des informations disponibles.

## Contrôle pour la sortie audio

La catégorie Autre reconnaît notamment « je n entend plus de son sur mon pc ». Le collecteur interroge la sortie par défaut de la session Windows pour relever son nom, son volume et le mode muet. Le constat local reste disponible si le fournisseur de modèle échoue. Une correction approuvée peut réactiver cette sortie sans changer son volume. Le technicien demande ensuite à l’utilisateur de confirmer que le son est audible. Le mélangeur propre à chaque application et les commandes matérielles du casque demandent une vérification séparée.

## Installation et mise à jour

Voir [le démarrage et les tests](../README.md) à la racine du dépôt.

## Traiter un incident

1. **L’utilisateur déclare le symptôme.** Dans *Déclarer un incident*, choisir la catégorie et préciser le site ou l’application, l’heure approximative, le geste qui échoue et le message affiché. L’utilisateur suit ensuite son propre dossier dans *Mes demandes*.
2. **AIMS interroge la mémoire en premier.** La recherche classe les dossiers résolus d’après la catégorie, les termes du signalement, le domaine, les codes d’erreur et l’origine. Une correspondance précise permet une vérification ciblée sur la machine. Si la preuve manque, a changé ou reste trop générale, les agents complètent la collecte. Une action refusée, un essai infructueux ou un simple retour à la normale ne servent pas de correction réussie.
3. **Le technicien consulte le dossier.** Les onglets présentent le plan, les mesures des agents, les précédents et la chronologie. Sur un cas courant, le modèle configuré reçoit les mesures disponibles, les limites de collecte et les précédents utiles. Pour une redirection locale ou un spouleur arrêté, AIMS conserve le fait établi et propose au modèle des contrôles complémentaires pertinents. La source du plan est affichée. Un fournisseur indisponible laisse le dossier exploitable avec les observations locales.
4. **Le technicien choisit son mode d’intervention.** *Intervenir manuellement* ouvre le compte rendu. *Autoriser la correction automatique* apparaît lorsqu’une opération prédéfinie est disponible pour la preuve et les droits actuels. *Refuser l’intervention* demande un motif. Une décision porte sur un dossier, une révision et une tentative précises.
5. **Consigner le résultat.** En manuel, le technicien peut relever de nouvelles mesures, indiquer la cause réellement constatée et consigner l’action et son contrôle. Il choisit explicitement *Résolu* ou *Non résolu*. Un résultat négatif permet une prise en charge ou une nouvelle analyse avec un indice supplémentaire. Les tentatives antérieures restent consultables et la mémoire privilégie la cause documentée à la clôture.

## Ce que les agents relèvent

| Famille | Observations disponibles sur le PC |
| --- | --- |
| Réseau | Interfaces, passerelle IPv4, serveurs DNS de chaque carte, options proxy de la session, entrée active du fichier hosts pour le nom signalé, adresses obtenues par le système, TCP et HTTPS du site et d’un site témoin, état du service AIMS et durée de sa propre requête |
| Système et applications | CPU de la machine et des processus, RAM disponible et processus les plus consommateurs, espace libre sur le volume du projet, volumes locaux en cas d’incident disque, disponibilité des applications nommées, durée de fonctionnement |
| Journaux Windows | Jusqu’à 20 événements récents par journal dans la dernière heure. System et Application, puis WLAN ou Windows Update selon le cas. Identifiant, fournisseur, heure et champs d’erreur applicatifs disponibles |
| Impression, audio, matériel et mises à jour | Services Windows pertinents, imprimantes et états déclarés, périphériques audio, périphériques en erreur et codes Windows, indicateurs de redémarrage requis après mise à jour |
| Sécurité | Échecs de connexion récents accessibles dans Security et état remonté par Microsoft Defender pour les signalements de sécurité |

Le nom de domaine prioritaire est le premier domaine indiqué dans le signalement réseau. Les requêtes externes sont limitées aux domaines configurés par l’administrateur dans `AIMS_DIAGNOSTIC_SITES`, par défaut `www.google.com` et `www.microsoft.com`. Le fichier hosts est examiné localement pour le nom signalé. Le contrôle HTTPS direct valide le certificat et peut différer d’un navigateur qui utilise un proxy. Un journal protégé, un test non réalisé et une absence d’événement sont distingués. Une panne intermittente, un défaut physique ou un symptôme propre à une session peuvent demander une observation de l’utilisateur.

## Corrections automatiques disponibles

| Indice et autorisation | Action | Condition de clôture |
| --- | --- | --- |
| Service HTTP témoin AIMS indisponible | Redémarrage de ce service local | HTTP 200 et identité de l’instance vérifiée |
| Charge CPU témoin AIMS identifiée | Arrêt du processus témoin précis après vérification du PID et de sa création | Processus disparu et baisse du CPU total mesurée |
| Ligne active `127.0.0.1 www.google.com # AIMS_TEST`, résolution concordante et droit d’écriture Windows | Neutralisation de cette ligne de test et demande de purge du cache DNS | Ligne inactive, résolution publique et réponse HTTPS 2xx ou 3xx pour la cible |
| Spouleur d’impression Windows arrêté, démarrage autorisé et droits suffisants | Demande de démarrage du service Spooler. Des travaux en attente peuvent repartir | AIMS contrôle le service puis le technicien confirme le résultat d’une impression réelle |

Une entrée hosts ordinaire et la modification du DNS d’une carte relèvent du technicien. AIMS utilise les droits du processus qui lance le serveur. Lorsqu’un contrôle échoue, le dossier revient à une décision, à un contrôle manuel ou à une escalade. Un nouvel essai automatique demande un nouvel accord. La réexécution d’une même décision est bloquée.

## Surveillance, historique et audit

- **Monitoring** règle les seuils CPU, RAM et disque, l’intervalle, le nombre de mesures consécutives et la surveillance du service AIMS. L’administrateur peut aussi sélectionner un site à suivre ou demander le signalement d’un spouleur Windows arrêté. La fréquence du site se règle séparément. Un nouvel incident peut ainsi être ouvert avant une déclaration utilisateur.
- **Supervision** présente les mesures actuelles, le dernier passage de la surveillance, le modèle configuré et les comptes d’incidents par état.
- **Historique et mémoire** permet à l’administrateur et au technicien de rechercher tous les dossiers, de voir ceux qui ont été réellement résolus, puis d’ouvrir les preuves, l’intervention et son résultat. Dans un dossier, *Précédents* indique les rapprochements retenus.
- **Audit** présente l’heure, l’acteur, l’événement, le signalement et le détail disponible. L’administrateur peut ouvrir le dossier correspondant. Les anciennes lignes conservent le détail qui était disponible à leur création.
- L’interface se trouve sur le port **8501**. Le service API local utilise **8765**. La documentation interactive de l’API reste accessible sur `http://127.0.0.1:8765/docs`.

## Vérifier sur son PC

Dans PowerShell, depuis la racine `ARI` de la nouvelle installation, cette commande affiche le fichier hosts pour Google, les adresses réellement obtenues, la réponse HTTPS, le site de comparaison et les DNS des cartes Windows.

~~~powershell
.\.venv\Scripts\python.exe .\AIMS\verifier_reseau.py www.google.com
~~~

Ces commandes correspondent à trois vérifications indépendantes. La première envoie une requête de test au fournisseur configuré. Les autres utilisent un espace temporaire et des réponses de modèle contrôlées.

~~~powershell
.\.venv\Scripts\python.exe .\AIMS\verifier_llm.py
.\.venv\Scripts\python.exe .\AIMS\recette.py
.\.venv\Scripts\python.exe .\AIMS\verifier_interface.py
~~~

La recette exerce le graphe, les rôles, la migration, la mémoire, les décisions et les contrôles. Le service HTTP témoin et SQLite sont réels. Les mesures spécifiques à une panne Windows, le fichier hosts et le spouleur utilisés dans cette recette sont isolés ou simulés. Le test d’interface utilise Streamlit et une instance réelle de l’API sur un port temporaire. Les tests unitaires supplémentaires se lancent avec `.\.venv\Scripts\python.exe -m unittest discover -s AIMS -v`. Sur Windows, ils incluent un essai d’ouverture exclusive et de neutralisation de la ligne témoin sur un fichier temporaire.

Les données restent dans `data` et les accès du fournisseur dans `.env`. Le texte du signalement et des observations filtrées peuvent être transmis au fournisseur configuré pour l’analyse. Éviter d’inscrire des identifiants ou des informations confidentielles dans un signalement.

