"""Backend de recette. Seuls les appels aux LLM cloud sont simulés."""
import os
import sys
from unittest.mock import patch

import httpx


def panne_cloud(provider, model, key, facts, schema, instruction):
    request = httpx.Request("POST", "https://test.invalid")
    httpx.Response(503, request=request).raise_for_status()


if __name__ == "__main__":
    import uvicorn
    import providers

    os.environ.update(AIMS_LLM_PROVIDER="gemini", AIMS_LLM_FALLBACKS="groq,ollama")
    print("RECETTE : Gemini et Groq renverront un HTTP 503 simulé. Ollama et les agents sont réels.", flush=True)
    with patch.object(providers, "cloud_request", panne_cloud):
        if "--sonde" in sys.argv:
            import json
            from investigation import choose
            with providers.trace_calls() as entries:
                try:
                    model, result = choose({
                        "signalement":"www.google.com ne s’ouvre plus. Windows renvoie 127.0.0.1.",
                        "catalogue":{"connectivite":"DNS, hosts et HTTPS du site nommé",
                                     "processus":"Nom d’une application Windows en cours d’exécution"},
                        "mesures":{}, "controles_effectues":[],
                    })
                finally:
                    for call in entries:
                        print(call["fournisseur"], call["modele"], call["resultat"], sep=" · ")
            print(json.dumps(result, ensure_ascii=False))
        else:
            uvicorn.run("api:app", host="127.0.0.1", port=8765)
