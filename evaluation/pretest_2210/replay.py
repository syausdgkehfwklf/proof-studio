"""Local, scripted callbacks for 2.2.10. Never reads expected.json or a provider configuration."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent
ANSWERS = json.loads((ROOT / "answers.json").read_text("utf8"))
SCRIPT = json.loads((ROOT / "simulated.json").read_text("utf8"))
ORDER = ("1a", "1b", "2", "3a", "3b", "4", "5", "6")


def paper(case):
    settings = ANSWERS["conditions"].get(case, {})
    text = {**ANSWERS["base"], **ANSWERS["formal"][case]}
    return {item: text[item] for item in ORDER if item != settings.get("omit")}


class LocalDraft:
    """Record the material actually received. Return preset replies including deliberate errors."""

    def __init__(self, formal, probe=None):
        self.formal, self.probe = formal, probe
        self.calls = []

    def __call__(self, system, raw):
        packet = json.loads(raw)
        self.calls.append((system, packet))
        result = {"v": "pretest-draft/1"}
        if packet["kind"] == "probe_input":
            reply = SCRIPT["probe"][self.probe]
            result.update(kind="probe_draft", items=[dict(key="i1", **reply)])
        else:
            script = SCRIPT["formal"][self.formal]
            sent = [k for k, v in paper(self.formal).items() if v.strip()]
            items = []
            for i, key in enumerate(sent, 1):
                if key != script.get("omit"):
                    items.append(dict(key=f"i{i}", **script.get(key, SCRIPT["defaults"][key])))
            result.update(kind="formal_draft", items=items, focus=script["focus"])
        return json.dumps(result, ensure_ascii=False)
