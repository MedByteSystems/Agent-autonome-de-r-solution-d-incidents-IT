"""Vérifie le fournisseur configuré avec des données fictives, sans action système."""
from dotenv import load_dotenv
from pathlib import Path
import httpx
from providers import diagnose
from diagnostic import Plan

if __name__ == "__main__":
    load_dotenv(Path(__file__).with_name(".env"))
    try:
        model, content = diagnose({"categorie":"Autre","symptomes":[],"sources":{},
                                    "contexte":"Test de connexion sans machine à corriger"},
                                   Plan.model_json_schema())
        plan = Plan.model_validate_json(content)
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        hint = {401:"vérifier la clé",403:"vérifier les autorisations",404:"vérifier le modèle configuré",429:"quota ou débit atteint",
                503:"service temporairement indisponible"}.get(status, "vérifier la configuration du fournisseur")
        raise SystemExit(f"Échec du contrôle · HTTP {status} · {hint}.")
    except (ValueError, KeyError, TypeError, IndexError, httpx.HTTPError) as exc:
        raise SystemExit(f"Échec du contrôle ({type(exc).__name__}). Vérifier .env et réseau.")
    print(f"Réponse structurée reçue de {model}. Action proposée : {plan.action}.")
