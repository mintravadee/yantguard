"""Provider-reported token counts, in the range supported by the request log."""


def _count(value):
    if type(value) is int and 0 <= value < 2**63:
        return value
    return None


def normalize_usage(prompt, completion, total) -> dict[str, int | None]:
    return {
        "prompt_tokens": _count(prompt),
        "completion_tokens": _count(completion),
        "total_tokens": _count(total),
    }
