"""Score the output of run.py: ``python benchmark/score.py output.txt [minimum]``.

It fails if less than the minimum, e.g. 0.97, is hidden.

A value counts as leaked if any of its significant words is still readable.
"""

import json
import pathlib
import re
import sys
from collections import Counter

TOKEN_RE = re.compile(r"\[[A-Z][A-Z_]*_\d+(?:_[A-Z]+)?\]|\[REDACTED\]")
WORD_RE = re.compile(r"\w+")
NAMES = ("PERSON", "ADDRESS", "HEALTH", "EMAIL", "USERNAME")


def hidden_positions(text, outbound):
    """Return the positions of the text that were replaced."""
    parts = TOKEN_RE.split(outbound)
    pattern = "(.+?)".join(map(re.escape, parts))
    match = re.fullmatch(pattern, text, re.DOTALL)
    assert match, outbound
    spans = [match.span(group) for group in range(1, len(parts))]
    return {position for span in spans for position in range(*span)}


def is_leaked(text, start, end, kind, hidden):
    words = [match.span() for match in WORD_RE.finditer(text, start, end)]
    if kind in NAMES:
        words = [span for span in words if span[1] - span[0] >= 3]
    return any(not hidden.issuperset(range(*w)) for w in words or [(start, end)])


def main():
    here = pathlib.Path(__file__).parent
    corpus = json.loads((here / "corpus.json").read_text(encoding="utf-8"))
    output = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
    result = json.loads(re.search("@@(.*)@@", output, re.DOTALL)[1])
    total, leaked, altered, words, exact = Counter(), Counter(), 0, 0, 0
    for item, row in zip(corpus, result, strict=True):
        text = item["text"]
        hidden = hidden_positions(text, row["outbound"])
        exact += row["restored"] == text
        personal = set()
        for start, end, kind in item["spans"]:
            personal.update(range(start, end))
            total[kind] += 1
            if is_leaked(text, start, end, kind, hidden):
                leaked[kind] += 1
                print(f"missed {kind}: {text[start:end]!r} in {row['outbound']!r}")
        for match in re.finditer(r"\w{3,}", text):
            positions = set(range(*match.span()))
            if not positions & personal:
                words += 1
                altered += bool(positions & hidden)
    for kind, count in sorted(total.items()):
        print(f"{kind:12}{count - leaked[kind]:4} / {count}")
    count = total.total()
    hidden_rate = (count - leaked.total()) / count
    print(f"hidden: {hidden_rate:.1%} of {count}")
    print(f"ordinary words altered: {altered / words:.1%}")
    print(f"exact round trips: {exact} / {len(corpus)}")
    if len(sys.argv) > 2 and hidden_rate < float(sys.argv[2]):
        sys.exit("Below the minimum")


if __name__ == "__main__":
    main()
