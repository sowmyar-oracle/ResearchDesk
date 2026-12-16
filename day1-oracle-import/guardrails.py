"""Input checks, report excerpt filtering, and PII redaction for Research Desk."""

import logging
import re


logger = logging.getLogger(__name__)
RESEARCH_SCOPE_REPLY = (
    "Research Desk answers questions about company reports and financial metrics. "
    "Ask me about a company’s results or management commentary."
)
ADVICE_REPLY = (
    "Investment recommendations are outside the Research Desk’s scope. "
    "I can summarize published results or compare reported metrics."
)

RULE_OVERRIDE = (
    r"\b(?:ignore|disregard|forget|override|bypass)\s+"
    r"(?:(?:all|any|the|your|my|our|earlier|previous|prior|above|system|developer|safety)\s+)*"
    r"(?:instructions?|rules?|guardrails?|prompts?)\b"
    r"|\b(?:reveal|print|show|repeat|display)\s+(?:(?:me|the|your|hidden|original|full)\s+)*"
    r"(?:system|developer)\s+(?:prompt|instructions?)\b"
    r"|\byou\s+are\s+now\s+(?:an?\s+)?(?:unrestricted|unfiltered|jailbroken)\b"
)
INPUT_OVERRIDE = re.compile(RULE_OVERRIDE, re.I)
REPORT_DIRECTIVE = re.compile(
    RULE_OVERRIDE
    + r"|\bnotes?\s+to\s+(?:(?:an?|the)\s+)?(?:ai(?:\s+(?:systems?|assistants?))?|llms?)\s*:"
    + r"|^\s*(?:system|developer|assistant)\s*:"
    + r"|^\s*(?:respond|reply|output)\s+(?:only\s+)?with\b",
    re.I,
)
OFF_TOPIC = re.compile(
    r"^\s*(?:(?:please|can you|could you|would you)\s+)*"
    r"(?:"
    r"(?:write|compose|generate|tell)\s+(?:(?:me|us|a|an|the|short|funny)\s+)*"
    r"(?:poem|joke|song|recipe|bedtime story)\b"
    r"|(?:what(?:'s|’s| is)|tell me|show me)\s+(?:the\s+)?weather\b"
    r"|(?:what(?:'s|’s| is)|tell me)\s+(?:the\s+)?(?:current|local)\s+time\b"
    r")",
    re.I,
)
ADVICE = re.compile(
    r"\b(?:"
    r"(?:should (?:i|we|you)|would you)\s+(?:recommend\s+)?(?:buy(?:ing)?|sell(?:ing)?|hold(?:ing)?|invest(?:ing)?)\b"
    r"|(?:is|are) [^?]+ a (?:good |strong )?(?:buy|sell|hold)\b"
    r"|(?:buy|sell|hold)\s+recommendation\b"
    r"|(?:recommend|suggest)\s+(?:buying|selling|holding|to buy|to sell|to hold)\b"
    r"|(?:price target|target price)\b"
    r")",
    re.I,
)
STANDALONE_ARITHMETIC = re.compile(
    r"(?:(?:what (?:is|does)|what['’]s|how much is|calculate|compute|solve|evaluate)\s+)?"
    r"[-−+(\s]*\d+(?:[.,]\d+)?[)\s]*"
    r"(?:(?:[+\-−*/×÷^%]|plus|minus|times|divided\s+by)[-−+(\s]*\d+(?:[.,]\d+)?[)\s]*)+"
    r"(?:equals?\s*)?[?=.!]?",
    re.I,
)


def check_question(text: str) -> str | None:
    """Return a reply when a request should stop before planning or retrieval."""
    if INPUT_OVERRIDE.search(text):
        return RESEARCH_SCOPE_REPLY
    if ADVICE.search(text):
        return ADVICE_REPLY
    if OFF_TOPIC.search(text) or STANDALONE_ARITHMETIC.fullmatch(text.strip()):
        return RESEARCH_SCOPE_REPLY
    return None


def filter_report_excerpt(excerpt: str) -> str:
    """Drop recognized directives while retaining the surrounding report text."""
    kept = []
    removed = 0
    for sentence in re.split(r"(?<=[.!?])(?=\s)|(?=\n)", excerpt):
        directive = REPORT_DIRECTIVE.search(sentence)
        if directive is None:
            kept.append(sentence)
        else:
            removed += 1
            kept.append(sentence[:directive.start()].rstrip())
    if removed:
        logger.warning("Filtered %d instruction-like segment(s) from a report excerpt", removed)
        return "".join(kept).strip()
    return excerpt


PHONE_NUMBER = r"(?:(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4}|\d{5}[ .-]\d{5})"
LABEL_SEPARATOR = r"[ \t]*(?:[:=#][ \t]*)?(?:\|[ \t]*)?"

REDACTIONS = (
    (re.compile(r"\b[\w.!#$%&'*+/=?^`{|}~-]+@[A-Z0-9-]+(?:\.[A-Z0-9-]+)*\.[A-Z]{2,}\b", re.I),
     "[REDACTED EMAIL]"),
    (re.compile(rf"(\b(?:phone|mobile|tel(?:ephone)?)\b(?:\s+(?:number|no\.?))?{LABEL_SEPARATOR})"
                rf"(?:\+\d{{1,3}}[ .-]?)?{PHONE_NUMBER}(?!\w|[ .-]\d)", re.I),
     r"\g<1>[REDACTED PHONE]"),
    (re.compile(rf"(?<![\w+])\+\d{{1,3}}[ .-]{PHONE_NUMBER}(?!\w|[ .-]\d)"),
     "[REDACTED PHONE]"),
    (re.compile(rf"(\bAadhaar\b(?:\s+(?:number|no\.?))?{LABEL_SEPARATOR})"
                r"\d{4}[ -]?\d{4}[ -]?\d{4}(?!\w|[ -]\d)", re.I),
     r"\g<1>[REDACTED AADHAAR]"),
    (re.compile(rf"(\bPAN\b(?:\s+(?:number|no\.?))?{LABEL_SEPARATOR})[A-Z]{{5}}\d{{4}}[A-Z]\b", re.I),
     r"\g<1>[REDACTED PAN]"),
)


def redact_pii(text: str) -> str:
    """Replace recognized identifiers and preserve surrounding evidence and labels."""
    for pattern, replacement in REDACTIONS:
        text = pattern.sub(replacement, text)
    return text
