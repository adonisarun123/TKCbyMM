"""Tokenizing and phrase extraction shared by the keyword clouds and the findings."""
import re
from collections import Counter

STOPWORDS = frozenset("""
a about above after again against all almost also although always am among an and another any anyone anything
are aren't around as at back be became because become been before being below between both but by can can't
cannot could couldn't did didn't do does doesn't doing don't done down during each either else enough etc even
ever every few for from further get gets getting give given go goes going got had hadn't has hasn't have haven't
having he her here hers herself him himself his how however i if in into is isn't it it's its itself just keep
least less let like long made make makes many may me might more most much must my myself near need never no nor not
now of off often on once one only onto or other others our ours ourselves out over own per perhaps please put
quite rather really same see seen several shall she should shouldn't since so some something sometimes still
such than that the their theirs them themselves then there these they thing things this those though through
thus to too toward towards under until up upon us use used using very via was wasn't way we well were weren't
what when where whether which while who whom whose why will with within without won't would wouldn't yes yet you
your yours yourself yourselves
click read more home menu skip toggle navigation cookie cookies privacy policy terms conditions rights reserved
copyright login sign subscribe newsletter share facebook twitter instagram linkedin youtube pinterest tiktok
email mail phone call tel fax next previous prev page pages view learn find search submit loading
""".split())

# Small words allowed inside a phrase ("cost of implants"); others make fragments like "long do dental".
CONNECTORS = frozenset({"of", "and", "for", "in", "on", "to", "with", "at", "or", "the", "a", "an"})

TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")
SEGMENT_RE = re.compile(r"[\n\r.!?;:|•·,()\[\]{}\"“”/]+")
NGRAM_BOOST = {1: 1.0, 2: 1.6, 3: 2.0}


def tokenize_segments(text: str) -> list[list[str]]:
    """Split text into phrase segments (at punctuation) of lowercase tokens."""
    text = (text or "").lower().replace("’", "'")
    segments = []
    for segment in SEGMENT_RE.split(text):
        tokens = [t[:-2] if t.endswith("'s") else t for t in TOKEN_RE.findall(segment)]
        if tokens:
            segments.append(tokens)
    return segments


def ngrams(tokens: list[str], max_n: int = 3):
    for n in range(1, max_n + 1):
        for i in range(len(tokens) - n + 1):
            gram = tokens[i:i + n]
            if gram[0] in STOPWORDS or gram[-1] in STOPWORDS:
                continue
            if any(t in STOPWORDS and t not in CONNECTORS for t in gram[1:-1]):
                continue
            if any(t.isdigit() for t in gram):
                continue
            if n == 1 and len(gram[0]) < 3:
                continue
            if n > 1 and len(set(gram)) == 1:
                continue
            yield " ".join(gram)


def term_counts(text: str, max_n: int = 3) -> Counter:
    counts: Counter = Counter()
    for segment in tokenize_segments(text):
        counts.update(ngrams(segment, max_n))
    return counts


def singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def content_tokens(text: str) -> set[str]:
    """Singular forms of the meaningful words in a text, for coverage checks.
    Hyphenated words are split, so "implant-supported" covers "implant supported"."""
    return {
        singular(part)
        for segment in tokenize_segments(text)
        for t in segment
        for part in t.split("-")
        if part and part not in STOPWORDS and not part.isdigit()
    }


def merge_plurals(counts: Counter) -> Counter:
    """Fold 'implants' into 'implant' (keeping whichever form is more common)."""
    merged = Counter(counts)
    for term in list(counts):
        if term not in merged or not term.endswith("s") or term.endswith("ss"):
            continue
        bases = []
        if term.endswith("ies"):
            bases.append(term[:-3] + "y")
        if term.endswith("es"):
            bases.append(term[:-2])
        bases.append(term[:-1])
        for base in bases:
            if base in merged and base != term:
                keep, drop = (term, base) if merged[term] > merged[base] else (base, term)
                merged[keep] += merged.pop(drop)
                break
    return merged


def matches_any(text: str, terms: list[str]) -> bool:
    text = text.lower()
    return any(term and term in text for term in terms)
