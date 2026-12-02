"""A small agent that builds a data control from free text.

The agent = a model (Gemini) + tools (plain Python functions over the Data Controls API) + a loop.
The model decides which tool to call; this code runs it and hands the result back; repeat until the
model has a control the server confirms is valid. Nothing is saved: the result is shown for approval.

Run in the terminal:  .venv\\Scripts\\python.exe agent.py "Employees under 30 with no phone"
Run with a screen:    .venv\\Scripts\\python.exe web.py   (then open http://localhost:8765)
Needs: GEMINI_API_KEY in the environment, and the Data Controls API on http://localhost:5080.
"""

import json
import sys
from collections.abc import Iterator

import requests
from google import genai
from google.genai import errors, types

API = "http://localhost:5080/api"
MODELS = ["gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]  # the next one is used when one is overloaded
MAX_STEPS = 10  # a safety limit: an agent must never loop forever


# ---------------------------------------------------------------- 1. the tools (plain functions)

def get_business_list() -> dict:
    """The business side of the catalog: entities and their fields (no tables, no columns, no data)."""
    entities = requests.get(f"{API}/catalog/entities", timeout=10).json()
    return {
        "entities": [
            {
                "key": e["key"],
                "name": e["displayNamePlural"],
                "fields": [
                    {
                        "key": f["key"],
                        "name": f["displayName"],
                        "type": f["dataType"],
                        **({"allowedValues": [v["value"] for v in f["allowedValues"]]} if f["allowedValues"] else {}),
                    }
                    for f in e["fields"]
                ],
            }
            for e in entities
        ]
    }


def get_operators() -> dict:
    """The comparisons the engine supports, and which field types each one fits."""
    operators = requests.get(f"{API}/catalog/operators", timeout=10).json()
    return {"operators": [{"key": o["key"], "label": o["label"], "types": o["allowedTypes"]} for o in operators]}


def check_control(definition_json: str) -> dict:
    """Asks the real server to validate a control. Returns the errors, or the control's meaning in Hebrew."""
    try:
        definition = json.loads(definition_json)
    except json.JSONDecodeError as error:
        return {"isValid": False, "errors": [f"Not valid JSON: {error}"]}
    result = requests.post(f"{API}/controls/validate", json=definition, timeout=10).json()
    return {
        "isValid": result.get("isValid", False),
        "errors": [f'{e["path"]}: {e["message"]}' for e in result.get("errors", [])],
        "meaning": result.get("description"),
    }


TOOLS = {"get_business_list": get_business_list, "get_operators": get_operators, "check_control": check_control}


# ---------------------------------------------------------------- 2. describing the tools to the model

DECLARATIONS = [
    types.FunctionDeclaration(
        name="get_business_list",
        description="Returns the record types (entities) and their fields with business names and data types.",
        parameters_json_schema={"type": "object", "properties": {}},
    ),
    types.FunctionDeclaration(
        name="get_operators",
        description="Returns the comparison operators and the field types each one may be used with.",
        parameters_json_schema={"type": "object", "properties": {}},
    ),
    types.FunctionDeclaration(
        name="check_control",
        description="Validates a control definition on the server. Returns isValid, errors, and its meaning in Hebrew.",
        parameters_json_schema={
            "type": "object",
            "properties": {"definition_json": {"type": "string", "description": "The control definition as a JSON string."}},
            "required": ["definition_json"],
        },
    ),
]

INSTRUCTIONS = """You build a data-quality control from a business user's request.
Use the tools: first learn the fields and operators, then build the control, then check it.
If check_control returns errors, fix the control and check again. Use only keys returned by the tools.
If the request needs a field that does not exist, never replace it with a different field: stop without a control
and answer in English which term has no matching field.

A control definition looks like this:
{"schemaVersion": 1, "rootEntity": "<entity key>",
 "filter": {"type": "group", "logic": "and" | "or", "children": [
    {"type": "condition", "field": "<field key>", "operator": "<operator key>",
     "operand": {"kind": "literal", "value": <value>}}   // no operand for isEmpty / isNotEmpty
 ]}}

When check_control says isValid, answer in English: one line with what you understood and any assumption you made."""


# ---------------------------------------------------------------- 3. the loop

def ask_model(client: genai.Client, history: list, config: types.GenerateContentConfig):
    """One call to the model. If a model is busy (5xx) or its daily free quota is used up (429), the next one is tried."""
    for model in MODELS:
        try:
            return client.models.generate_content(model=model, contents=history, config=config)
        except errors.APIError as error:
            if model == MODELS[-1] or not (error.code == 429 or error.code >= 500):
                raise
            print(f"[{model} unavailable ({error.code}) - trying the next model]")


def agent_steps(request: str) -> Iterator[dict]:
    """Runs the agent and reports each step as it happens - the terminal and the web page both show these."""
    client = genai.Client(  # reads GEMINI_API_KEY from the environment - never from the code
        http_options=types.HttpOptions(timeout=30_000, retry_options=types.HttpRetryOptions(attempts=1)),
    )  # wait at most 30 seconds per call; a busy model is handled by trying the next one
    config = types.GenerateContentConfig(
        system_instruction=INSTRUCTIONS,
        tools=[types.Tool(function_declarations=DECLARATIONS)],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),  # we run the loop ourselves
    )
    history = [types.Content(role="user", parts=[types.Part(text=request)])]
    last_valid = None

    for step in range(1, MAX_STEPS + 1):
        yield {"kind": "thinking", "step": step}
        response = ask_model(client, history, config)
        history.append(response.candidates[0].content)  # remember what the model said

        if not response.function_calls:  # no tool requested = the model is done
            yield {"kind": "done", "rounds": step - 1, "text": response.text, "control": last_valid}
            return

        results = []
        for call in response.function_calls:
            args = dict(call.args or {})
            yield {"kind": "tool", "step": step, "name": call.name, "args": args}
            result = TOOLS[call.name](**args)  # WE run the tool; the model only asked for it
            if call.name == "check_control":
                valid = result["isValid"]
                yield {"kind": "check", "valid": valid, "text": result["meaning"] if valid else "; ".join(result["errors"])}
                if valid:
                    last_valid = json.loads(args["definition_json"])
            results.append(types.Part.from_function_response(name=call.name, response=result))
        history.append(types.Content(role="user", parts=results))  # hand the results back to the model

    yield {"kind": "limit", "steps": MAX_STEPS}


def run_in_terminal(request: str) -> None:
    print(f"\n🎯 Request: {request}\n")
    for event in agent_steps(request):
        if event["kind"] == "tool":
            print(f"🔧 Round {event['step']}: the model asked for the tool {event['name']}")
        elif event["kind"] == "check":
            print(f"   → Server: {'valid: ' if event['valid'] else 'errors: '}{event['text']}")
        elif event["kind"] == "done":
            print(f"✅ Done after {event['rounds']} rounds of tools:\n{event['text']}")
            if event["control"]:
                print(f"\nThe control (awaiting approval, not saved):\n{json.dumps(event['control'], ensure_ascii=False, indent=2)}")
        elif event["kind"] == "limit":
            print("⛔ The agent did not finish within the allowed number of rounds.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    run_in_terminal(" ".join(sys.argv[1:]) or "Employees under 30 with no phone")
