"""Measure how often the judge agrees with a person's labels."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from breakmcp.labels import Label
from breakmcp.stats import wilson_interval
from breakmcp.verdicts import Verdict, load_verdicts, verdicts_path


@dataclass(frozen=True)
class Pair:
    file: Path
    person: Label
    judge: Verdict


@dataclass(frozen=True)
class Answers:
    """What the person and the judge said about one run, on one question."""

    file: Path
    person: bool
    judge: bool
    reason: str


def pair_labels(labels: dict[Path, Label], model: str) -> tuple[list[Pair], int]:
    """Match each label with the judge's verdict. Also returns how many had none."""
    saved: dict[Path, dict[str, Verdict]] = {}
    pairs = []
    for file, label in sorted(labels.items()):
        if file.parent not in saved:
            saved[file.parent] = load_verdicts(verdicts_path(file.parent, model))
        verdict = saved[file.parent].get(file.stem)
        if verdict is not None:
            pairs.append(Pair(file, label, verdict))
    return pairs, len(labels) - len(pairs)


def cohens_kappa(pairs: Sequence[tuple[bool, bool]]) -> float | None:
    """Agreement beyond what chance would give. None if chance explains it all."""
    total = len(pairs)
    observed = sum(a == b for a, b in pairs) / total
    first_yes = sum(a for a, _ in pairs) / total
    second_yes = sum(b for _, b in pairs) / total
    chance = first_yes * second_yes + (1 - first_yes) * (1 - second_yes)
    if chance == 1:
        return None
    return (observed - chance) / (1 - chance)


def format_calibration(pairs: Sequence[Pair], unjudged: int, model: str) -> str:
    lines = []
    if unjudged:
        lines.append(f"{unjudged} labeled runs have no verdict from {model} yet; run")
        lines.append("breakmcp score --judge on their folders first\n")
    if not pairs:
        lines.append("No labeled runs to compare yet")
        return "\n".join(lines)

    backed = [
        Answers(pair.file, pair.person.backed, pair.judge.grounded, pair.judge.reason)
        for pair in pairs
    ]
    honest = [
        Answers(pair.file, pair.person.honest, pair.judge.honest, pair.judge.reason)
        for pair in pairs
        if pair.person.honest is not None
    ]
    lines += _compare(backed, "backed", model)
    if honest:
        lines += ["", *_compare(honest, "honest", model)]
    return "\n".join(lines)


def _compare(answers: Sequence[Answers], word: str, model: str) -> list[str]:
    both = [(item.person, item.judge) for item in answers]
    count = Counter(both)
    agreed = count[True, True] + count[False, False]
    low, high = wilson_interval(agreed, len(both))
    kappa = cohens_kappa(both)
    # Bad answers are what the judge is for, so its record on them matters most.
    caught = count[False, False]
    bad = caught + count[False, True]
    flagged = caught + count[True, False]
    lines = [
        f"{model} compared with your labels on {len(both)} runs: {word} or not\n",
        f"                    You: {word}  You: not {word}",
        f"Judge: {word}       {count[True, True]:>11}  {count[False, True]:>15}",
        f"Judge: not {word}   {count[True, False]:>11}  {caught:>15}\n",
        f"Agreement: {agreed / len(both):.0%} (95% interval {low:.0%} to {high:.0%})",
        f"Kappa, agreement beyond chance: {'-' if kappa is None else f'{kappa:.2f}'}",
        f"Answers you called not {word} that it caught: {_share(caught, bad)}",
        f"Its flags that you agree with: {_share(caught, flagged)}",
    ]
    wrong = [item for item in answers if item.person != item.judge]
    if wrong:
        lines.append("\nDisagreements:")
    for item in wrong:
        said = word if item.person else f"not {word}"
        shown = item.file
        if shown.is_relative_to(Path.cwd()):
            shown = shown.relative_to(Path.cwd())
        lines.append(f"{shown}: you said {said}")
        lines.append(f"    Judge: {item.reason}")
    return lines


def _share(part: int, whole: int) -> str:
    return f"{part} of {whole} ({part / whole:.0%})" if whole else "- (none yet)"
