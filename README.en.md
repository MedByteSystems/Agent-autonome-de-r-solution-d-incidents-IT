# ARI · Windows incident diagnosis with human approval

[Français](README.md) · [Technician guide in French](AIMS/README.md)

## A print job is stuck. What should support check first?

An employee has sent the same document to the printer three times. Nothing comes out. A previous ticket with the same symptoms was resolved by starting a Windows service. Is it appropriate to repeat that intervention on this computer?

The technician needs evidence about the current workstation. Starting a service that is already running would leave the actual cause unexplained. An unavailable measurement also needs a different response from a confirmed failure.

## Who makes each decision?

The user describes the problem and confirms whether normal work has resumed. The technician examines evidence and approves, rejects or handles a proposed intervention manually. The administrator manages accounts and reviews the history of decisions.

ARI runs on the affected Windows workstation. Specialized agents gather observations. The coordinator compares them with previous incidents and a language model can request additional checks from a bounded catalogue.

## Follow one ticket from report to closure

1. **Record the symptom.** A similar resolved ticket suggests a hypothesis for the current case.
2. **Collect evidence.** The system agent inspects the print spooler, the Windows service that manages print jobs.
3. **Choose an intervention.** The technician reviews the observations and decides whether to authorize a predefined action.
4. **Recheck eligibility.** The [Windows handler](AIMS/windows_actions.py) checks the service state, startup mode and permissions again before attempting a start.
5. **Verify recovery.** ARI reads the service state again. A successful print confirms that the original task works.
6. **Record the outcome.** The case retains the decision and result. Failed verification allows another diagnostic cycle and escalation after two unsuccessful attempts.

| Observation | Interpretation |
| --- | --- |
| Spooler stopped | A service start may be appropriate if authorized and permitted. |
| Spooler running | Investigate another cause. |
| Observation unavailable | Service status remains unknown. Obtain a fresh reading. |

## When a language model is unavailable

A network incident may also interrupt the AI provider. The [provider chain](AIMS/providers.py) can try an alternative, including a configured local Ollama model. The [failover test](AIMS/test_routage_relais.py) simulates two HTTP 503 responses followed by a valid local response.

Models can request observations but cannot supply arbitrary commands. The [decision graph](AIMS/workflow.py) pauses for a technician and binds the decision to the incident, revision and attempt.

## What the tests establish

The [ten synthetic cases](AIMS/evaluation.py) cover printing, audio, networking and disk usage. They include situations where the application should withhold a diagnosis. For example, an address that resolves to the local computer does not establish that a matching hosts file entry caused it.

**Python · FastAPI · LangGraph · Streamlit · Ollama · SQLite**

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