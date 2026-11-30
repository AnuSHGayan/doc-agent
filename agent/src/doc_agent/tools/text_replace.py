"""Find-and-replace across the formatted "runs" of a Word or PowerPoint paragraph."""

import re
from collections.abc import Callable, Sequence
from typing import Protocol


class TextRun(Protocol):
    """A span of uniformly formatted text (python-docx and python-pptx runs both fit)."""

    text: str


def compile_pattern(find: str, match_case: bool) -> re.Pattern[str]:
    """Literal (non-regex) pattern for ``find``."""
    if not find:
        raise ValueError("text to find must not be empty")
    return re.compile(re.escape(find), 0 if match_case else re.IGNORECASE)


def literal(replacement: str) -> Callable[[re.Match[str]], str]:
    """Replacement function that inserts ``replacement`` verbatim (no backslash escapes)."""
    return lambda _match: replacement


def replace_in_runs(runs: Sequence[TextRun], pattern: re.Pattern[str], replacement: str) -> int:
    """Replace every match in a paragraph's runs and return how many were replaced.

    Matches inside a single run are replaced in place, keeping that run's formatting. A match
    that spans several runs (e.g. a word partly in bold) is replaced by rewriting the paragraph
    text into its first run, which keeps the first run's formatting for the whole paragraph.
    """
    replaced = 0
    for run in runs:
        new_text, count = pattern.subn(literal(replacement), run.text)
        if count:
            run.text = new_text
            replaced += count
    joined = "".join(run.text for run in runs)
    remaining = len(pattern.findall(joined))
    if remaining and runs:
        runs[0].text = pattern.sub(literal(replacement), joined)
        for run in runs[1:]:
            run.text = ""
        replaced += remaining
    return replaced
