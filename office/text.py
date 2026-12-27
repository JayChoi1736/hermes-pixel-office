"""Text from cards and chats, made safe and short for display."""
from __future__ import annotations

import hashlib
import re

MASK = "••••••"
KEY = re.compile(       # shapes that are a key wherever they appear
    r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|\Z)"
    r"|\b(?:gh[pousr]_|github[_]pat[_]|glpat-|sk-|[prs]k_(?:live|test)_|whsec_|xox[a-z]-|xapp-|hf_|npm_|GOCSPX-|shp[a-z]{2}_"
    r"|dop_v1_|ya29\.|ATATT|SG\.|AGE-SECRET-KEY-)[\w.=-]{8,}"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{12,}|\bAIza[\w-]{20,}"
    r"|(?<![\w-])eyJ[\w-]{8,}\.[\w-]+(?:\.[\w-]*)?"
    r"|\b[\w-]{23,28}\.[\w-]{6,7}\.[\w-]{27,}|\b\d{8,10}:[\w-]{30,}"
    r"|(?<=hooks\.slack\.com/services/)[\w/]+|(?<=/api/webhooks/)[\w/-]+"
    r"|\b(?:0x)?[0-9a-fA-F]{64,}\b"
    r"|(?<!\w)(?=\w*[a-z])(?=\w*[A-Z])(?=\w*\d)\w{32,}"
    r"|(?<![\w+/])[A-Za-z0-9+/]{40,}={1,2}", re.S)
NAMED = re.compile(     # whatever follows a word that announces a secret
    r"(?i)((?:password|passwd|passphrase|pwd|secret|token|credential|(?:api|access|private)[ _-]?key|authorization|비밀번호|암호)"
    r"[\w-]{0,30}[\"']?\s*[:=]\s*(?:(?:bearer|basic|token)\s+)?|\bbearer\s+|--[\w-]{0,30}(?:password|token|secret|key)\s+)"
    r"(?:\"[^\"\n]{3,}\"|'[^'\n]{3,}'|[^\s\"';]{5,}[^\s\"',;])")
LOGIN = re.compile(r"(://[^\s/:@]{0,99}:)[^\s/@]{1,200}(?=@)")       # https://name:password@host


def masked(text):
    """All of `text`, with a mask for anything that looks like a key."""
    return LOGIN.sub(rf"\1{MASK}", NAMED.sub(rf"\1{MASK}", KEY.sub(MASK, text))).strip()


def clean(text, limit):
    """Card text for display: anything that looks like a key is masked, then the text is cut to `limit`."""
    return cut(masked((text or "")[:limit + 4000]), limit)      # a very long comment must not cost seconds


def cut(text, limit):
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


CHAT_ID = r"(?<!\d)\d{17,20}(?!\d)"       # Discord numbers its servers, channels, threads and people like this
GIST = 80
FENCE = re.compile(r"(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[^\n]*$|\Z)")
NOT_A_SENTENCE = re.compile(r"\s*(?:#{1,6}\s|\||(?:[-*_=]\s*){3,}$)")       # a heading, a table or a rule
TITLE = re.compile(r"\s*(\*\*|__)[^*_]*[^*_.!?。…]\1\s*$")                    # a line in bold that is no sentence
BLOCK = re.compile(r"\s*(?:[-*+•]|-#|\d{1,2}[.)])\s")                         # a line that begins a list item
QUOTE = re.compile(r"\s*(?:>\s?)+")
PREFIX = re.compile(r"^(?:\s|>|(?:[-*+•]|-#|#{1,6}|\d{1,2}[.)])\s+|\[[ xX]\]\s)*")
DECORATED = tuple(map(re.compile, (
    r"!?\[([^\]]*)\]\([^)]*\)", r"`{1,3}([^`]+)`{1,3}", r"\*{2,3}(?=\S)([^*]+)\*{2,3}", r"(?<![\w*])\*(?=\S)([^*]+)\*(?!\w)",
    r"(?<!\w)_{1,3}(?=\S)([^_]+)_{1,3}(?!\w)", r"~~([^~]+)~~", r"\|\|([^|]+)\|\|")))


def id_filter(names, hidden=()):
    """A function for texts. Mentions become names where `names` has one. Other ids of chats and people are masked, and
    so is all of `hidden`."""
    known = sorted({*names, *hidden} - {""}, key=lambda place: (-len(place), place))
    either = "|".join(map(re.escape, known)) or "(?!)"
    pattern = re.compile(rf"<([@#])[!&]?([\w-]+)>|(?<![0-9A-Za-z])({either})(?![0-9A-Za-z])|{CHAT_ID}")

    def replace(found):
        if found[1]:
            return found[1] + names.get(found[2], "…")
        return names.get(found[3], MASK)

    return lambda text: pattern.sub(replace, text)


def every_text(data, change):
    """`data` for the page with `change` applied to every text in it."""
    done = {}

    def walk(value):
        if isinstance(value, str):
            if value not in done:
                done[value] = change(value)
            return done[value]
        if isinstance(value, dict):
            return {key: walk(entry) for key, entry in value.items()}
        return [walk(entry) for entry in value] if isinstance(value, list) else value

    return walk(data)


def reference(profile, session):
    """What the page gets instead of the id of a session. Such an id can hold the id of the chat."""
    return hashlib.sha256(f"{profile}\n{session}".encode()).hexdigest()[:16]


# Where a sentence ends: before a space, or right before the next sentence if its writer forgot the space. A number
# ("1.2"), a file ("notes.txt") and a quotation that goes on ("Why?"라고) have no end in them.
CLOSERS = r"[\"')\]”’」』]*"
GOES_ON = r"(?!(?:이?라[는고며면]?|이?란|하[고며는]|[는은이가를을로와과도에])\s)"
SENTENCE_END = re.compile(
    r"(?<=[.!?。！？…])[\"')\]]*\s"
    rf"|(?:(?<=[^\W\d][.])|(?<=[)\]\"'%][.])|(?<=[!?])){CLOSERS}(?=[가-힣ぁ-ヿ一-鿿]){GOES_ON}"
    rf"|(?:(?<=[^\W\dA-Z][.])|(?<=[!?])){CLOSERS}(?=[A-Z](?:[a-z]|['’\s]))"
    rf"|(?:(?<=[。！？])|(?<=[다요죠까][.!?])){CLOSERS}(?=\w){GOES_ON}")
LITERAL = re.compile(r"`[^`\n]+`|\b\w+://[^\s)]*[^\s.!?。！？…)\]\"']")        # code and addresses hold no end of a sentence
MARKS = ".!?。！？…"
HELD = {ord(mark): 0xE000 + place for place, mark in enumerate(MARKS)}
FREED = {held: mark for mark, held in HELD.items()}


def first_sentence(text):
    held = LITERAL.sub(lambda found: found[0].translate(HELD), text)
    return SENTENCE_END.split(plain(held), maxsplit=1)[0].translate(FREED)


def plain(line):
    """One line without its Markdown."""
    line = PREFIX.sub("", line[:1000])
    for mark in DECORATED:
        line = mark.sub(r"\1", line)
    return " ".join(line.split())


def paragraphs(text, conclusion):
    """(whether it can hold a sentence, its text) for each paragraph, list item, heading and so on. As in Markdown, a
    line goes on with the one before it. A label, a title in bold and the conclusion are paragraphs of their own."""
    found, goes_on, quoted = [], False, False
    for line in FENCE.sub("", text).splitlines():
        inner = QUOTE.sub("", line, count=1) if QUOTE.match(line) else line
        words = plain(inner)
        concludes = bool(conclusion) and words.startswith(conclusion)
        apart = concludes or bool(NOT_A_SENTENCE.match(inner))
        goes_on = goes_on and not apart and not BLOCK.match(inner) and (quoted or inner is line)
        if not words:
            goes_on = False
            continue
        if goes_on:
            found[-1][1] += " " + inner.strip()
        else:
            apart = apart or bool(TITLE.match(inner))
            found.append([not apart, inner])
        quoted = inner is not line
        goes_on = not apart and not words.endswith((":", "：")) and not line.endswith(("  ", "\\"))
    return found


def gist(text, conclusion=""):
    """The first plain sentence, in at most 80 characters. Headings, labels such as "Reasons:", tables, code and the
    line with the conclusion count only if there is nothing else."""
    firsts = [(fits, first_sentence(part)) for fits, part in paragraphs(text, conclusion)]
    firsts = [(fits, words) for fits, words in firsts if any(letter.isalnum() for letter in words)]
    first = next((words for fits, words in firsts if fits and not words.endswith((":", "："))), firsts[0][1] if firsts else "")
    return first if len(first) <= GIST else cut(first, GIST - 1)


def conclusion_of(text, mark):
    """What follows `mark` at the start of a line, up to a comma, a dash or a full stop. The last such line counts."""
    found = [plain(line)[len(mark):] for line in text.splitlines() if mark and plain(line).startswith(mark)]
    return re.split(r"[.,;(]|\s[-–—]", found[-1].strip(" *_`"), maxsplit=1)[0].strip()[:40] if found else ""
