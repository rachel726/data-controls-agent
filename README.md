# Data Controls Agent

A small AI agent that turns a business request in plain language into a data-quality control.

Example: *"Employees under 30 with no phone"* becomes a validated control definition: `age < 30 AND phone is empty`.

Built as a learning project on top of my [Data Controls System](https://github.com/rachel726/data-controls-system),
whose API the agent uses as its tools.

## How it works

**Agent = model + tools + loop.** The model (Gemini) never touches the system directly: it only *asks* for a tool,
this code runs it and hands the result back, and the loop repeats until the server confirms the control is valid.

| Tool | What it does | API call |
|---|---|---|
| `get_business_list` | Entities and fields with their business names and types (no tables or columns) | `GET /api/catalog/entities` |
| `get_operators` | The comparisons the engine supports, per field type | `GET /api/catalog/operators` |
| `check_control` | Validates a control on the real server; returns every error, or the control's meaning | `POST /api/controls/validate` |

A typical run: fetch the fields and operators → build a control → validate → fix errors if any → validate again →
answer with what was understood and any assumption made.

## Safety

- **Nothing is saved.** The result is shown for the user's approval; the agent has no save tool.
- **Bounded:** at most 10 rounds, 30 seconds per model call.
- **Fallback models:** if a model is busy or out of quota, the next one is tried.
- **No secrets in code:** the API key is read from the `GEMINI_API_KEY` environment variable.

## What I learned

Asked for *"employees with shoe size over 40"* (no such field), the first version "fixed" the server's error by
switching to **age** over 40, and the server accepted it: **valid is not the same as correct**. I added an instruction
never to replace a requested field with a different one; the agent now answers that the term has no matching field.
The server checks validity; only a person can confirm the control means what was asked.

## Run

Needs Python 3.12+, a Gemini API key, and the Data Controls API running on `http://localhost:5080`.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:GEMINI_API_KEY = "<your key>"

.venv\Scripts\python.exe agent.py "Employees under 30 with no phone"   # terminal
.venv\Scripts\python.exe web.py                                         # web page on http://localhost:8765
```

The web page streams every step live: which tool the model asked for, and what the server answered.

Note: the Data Controls System itself is a Hebrew (RTL) product, so the field names and the server's validation
messages it returns are in Hebrew; the agent understands requests in English or Hebrew.
