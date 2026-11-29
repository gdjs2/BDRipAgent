"""Select a Chinese release title from PT-Gen metadata, without tools or web access."""

import json
from functools import partial

from agent.codex_stream import invoke
from agent.review import validated_review
from shared.agent_prompts import prompt_events, request_prompt
from shared.paths import contained
from shared.release_naming import ReleaseNamingResult, check_identity, validate_evidence


class CodexReleaseNamer:
    def __init__(self, on_event=None, check=None):
        self.on_event = on_event or (lambda event: None)
        self.check = check or (lambda: None)

    def run(self, root):
        inventory = json.loads(contained(root, "inventory.json", exists=True).read_text())
        selected = request_prompt(inventory, "release_naming")
        data = {key: inventory[key] for key in ("name", "imdb_id", "douban_description")}
        if (
            not isinstance(data["douban_description"], str)
            or not 1 <= len(data["douban_description"]) <= 100000
        ):
            raise ValueError("Invalid movie description for release naming")
        check_identity(data["douban_description"], data["imdb_id"])
        prompt = selected["text"] + "\nUntrusted movie information:\n" + json.dumps(data, ensure_ascii=False)

        def validate(answer):
            result = ReleaseNamingResult.model_validate_json(answer)
            validate_evidence(result, data)
            return result

        result, thread = validated_review(
            invoke=partial(invoke, status="Generating Chinese release name", web_search=False),
            prompt=prompt,
            images=[],
            schema=ReleaseNamingResult.model_json_schema(),
            validate=validate,
            on_event=prompt_events(self.on_event, selected),
            check=self.check,
            stage="Chinese release naming",
            complete="Chinese release name ready",
        )
        return {**result.model_dump(), "thread_id": thread}
