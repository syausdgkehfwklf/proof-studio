"""Frozen inputs. No model names, target grades, case IDs or reference replies in the prompt."""
import json
from pathlib import Path

from .pretest_2204 import samples, digest, require

HERE = Path(__file__).resolve().parent
NEW = "fc0bec0e181ab2bb10273cbceca9ff4c356ac04e688d49e6b39d83e397a16111"
PROMPT = "924310e1fc56c8c96a8ad35268b936a08b4274f8d76e672ba4c70e53a90546c6"


def frozen(filename, expected):
    content = (HERE / filename).read_text("utf8")
    require(digest(content) == expected, "Frozen inputs changed")
    return content.strip()


def revised(stage):
    sys = frozen("pretest_prompt_2205a.txt",PROMPT)
    old = samples()
    if stage == "revised":
        return {k:(sys,p[1]) for k,p in old.items()}
    require(stage=="unseen","Unknown input")
    source = json.loads(frozen("pretest_unseen_2205a.json", NEW))
    qs = source["questions"]
    results = {}
    for n in range(1,17):
        key = str(n)
        if key in source["singles"]:
            k, state, answer = source["singles"][key]
            user = "｜".join([k,qs[k],state,answer])
        else:
            letters = source["independent"] | source["replace"][key]
            user = "\n".join("｜".join([k,q,"独立",letters[k]]) for k,q in qs.items())
        results[n] = (sys,user)
    results[17],results[18]=results[1],results[5]
    return results
