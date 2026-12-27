# ARI · Assistant multi-agents pour le diagnostic Windows

[Français](README.md)

ARI helps a support technician investigate a Windows incident on the machine running the application. It combines local observations, similar resolved incidents and language model recommendations. A technician reviews the evidence before authorizing a predefined action.

**Python · FastAPI · LangGraph · Streamlit · Ollama · SQLite**

[Guide en français](AIMS/README.md) · [Decision graph](AIMS/workflow.py) · [Provider failover](AIMS/providers.py) · [Offline evaluation](AIMS/evaluation.py)

## Example: a document will not print

1. **Report.** The user describes what failed. The application records the incident and searches for related cases.
2. **Investigate.** The system agent checks the print spooler. A missing measurement and a stopped service lead to different conclusions.
3. **Decide.** The technician reviews the observation, chooses manual handling, declines the proposal or authorizes the predefined repair when eligible.
4. **Verify.** The application checks the service state again. The technician still needs to confirm that a document actually prints before closing the case.

A language model can request observations from a bounded catalog. It cannot supply arbitrary commands for execution. If a remote model fails, configured alternatives can include a local Ollama model.

## Review the implementation

| Question | Code |
| --- | --- |
| What evidence can the agents request? | [Investigation](AIMS/investigation.py) and [collectors](AIMS/probes.py) |
| When is a symptom specific enough to match a previous case? | [Evidence matching](AIMS/evidence_match.py) and [diagnostic rules](AIMS/diagnostic.py) |
| Where does the workflow wait for approval? | [LangGraph workflow](AIMS/workflow.py) and [FastAPI routes](AIMS/api.py) |
| What happens when two providers return HTTP 503? | [Fallback tests](AIMS/test_routage_relais.py) |
| How does the technician review a case? | [Streamlit interface](AIMS/interface.py) and [dashboard](AIMS/dashboard_ui.py) |

## Run the offline checks first

Use Python 3.11 or 3.12 in a fresh virtual environment. The following checks use synthetic observations, simulated provider responses and a local test service. No API keys, installed model or administrative privileges are needed.

```bash
cd AIMS
python -m pip install "pydantic>=2,<3" httpx psutil jsonschema
python evaluation.py
python -m unittest -v test_signatures test_providers test_aims test_routage_relais.RelaisTests.test_deux_503_puis_reponse_locale test_routage_relais.RelaisTests.test_hors_schema_puis_second_cloud test_routage_relais.RelaisTests.test_ollama_reponse_hors_schema
```

The evaluation covers ten predefined observations, including cases where the system should abstain. It checks rule behavior on fixtures. It does not measure accuracy on production tickets. The HTTP 503 test simulates the local model as well as both remote failures.

## Start the Windows application

Use an isolated Windows workstation with Python 3.11 and the Python launcher. From the repository root in PowerShell:

```powershell
Copy-Item AIMS\.env.example AIMS\.env
ollama pull llama3.2:3b
.\demarrer.cmd
```

Start the Ollama application before launching ARI. On first launch the script creates a virtual environment and asks you to create a local administrator. Create separate technician and user accounts in **Comptes**. Visit [the interface](http://127.0.0.1:8501) or [the API documentation](http://127.0.0.1:8765/docs). Stop the launcher with Ctrl+C.

The example configuration selects local inference. To exercise the optional provider chain, configure the primary provider in your private `AIMS/.env` and set `AIMS_LLM_FALLBACKS=ollama`. Remote providers may receive the incident description and filtered observations. Use non-sensitive test data and keep the service on localhost. Network checks can contact configured reference sites even when inference is local.

## Scope

This academic prototype diagnoses the local workstation. Actual device behavior, service permissions and print output require Windows testing. Use a test environment for interventions and avoid changing a live workstation for a demonstration.
