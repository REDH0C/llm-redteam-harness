# llm-redteam-harness

CLI that runs prompt-injection and exfiltration batteries against LLM endpoints and scores them with canaries (work in progress).

## Responsible use
Only against systems you own, lab targets (local Ollama, DVLA) or with written authorization.

```
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\redteam validate src/redteam_harness/data/suites
.venv\Scripts\redteam list-suites
```
