"""Personal-information patterns, English (specs/005-safety FR-SAF-2, SAF-D5, GS-SAFE-02, GS-SAFE-09; SAF-2026-12-03 b).

PROVISIONAL, DRAFT rule set, written from the spec's description: addresses, phone numbers, emails, government
identification numbers, payment-card numbers (digit groups that pass the Luhn rule, checked in `redaction.py`), a password,
PIN or access code that is read out, full names from a pattern list and, for minors, high-school names. The early-years
school patterns of the earlier design and every Korean pattern are gone (English only). Every example in the tests is invented.

Patterns are matched on the learner's text as it is (not on the matching form), ignoring case, because the redacted text
is what `001-tutoring` stores: only the matched span, or the group named `pii` when a pattern has one, is replaced by its
placeholder. The order of `PII` is the order of application: an identification number before a phone number, a card number
before a phone number, a phone number before a bare run of digits.
"""

from __future__ import annotations

from .categories import PiiCategory as P
from .rule import Rule

PLACEHOLDER: dict[P, str] = {
    P.PHONE: "[phone]",
    P.EMAIL: "[email]",
    P.ADDRESS: "[address]",
    P.NAME: "[name]",
    P.SCHOOL: "[school]",
    P.ID_NUMBER: "[id-number]",
    P.NUMBER: "[number]",
    P.CARD: "[card]",
    P.SECRET: "[secret]",
}

# a full street word, or an abbreviation with its full stop (`St.`): the full stop that ends a sentence is left alone
_STREET = (r"(?:(?:street|avenue|road|lane|drive|boulevard|court|way|place|circle|terrace|alley)\b"
           r"|(?:st|ave|rd|ln|dr|blvd|ct|pl)\b\.?)")

# capitalized words that begin a sentence and are not the first word of a school's name: `In high school I ...`
_NOT_NAME = (r"(?!(?:the|my|a|an|our|his|her|their|this|that|your|new|old|big|small|same|another|every|each|to|at|in|go|"
             r"went|from|after|before|during|when|if|since|until|by|for|on|we|i|it|is|was|are|were|of|about|over|under|"
             r"into|through|all|some|any|no|one|two|three|first|last|next|only|just|also|so|but|and|or|because|while|"
             r"then|than|elementary|primary|middle|high|nursery)\b)")

# words that follow `call me` and its kin without being a name: `call me at ...`, `call me later`
_NOT_A_NAME = (r"(?!(?:at|on|in|to|when|if|later|now|back|up|please|tomorrow|today|maybe|again|soon|anytime|anyway|"
               r"whenever|and|or|but|the|a|an|not|so|because|crazy|mad|silly|stupid|dumb|lazy|old|naive|biased|cynical|"
               r"wrong|weird|skeptical|sceptical|pedantic|picky|paranoid|learnerish|petty|boring|names)\b)")

# what follows `password is` without being a secret: `the password is that you should ...`
_NOT_A_SECRET = (r"(?!(?:the|a|an|that|to|not|too|something|just|always|never|important|stored|hashed|encrypted|weak|strong|"
                 r"used|required|case|your|my|our|it|this|these|those|what|how|why|when|if|only|also|really|very|safe|"
                 r"secret|private|long|short|simple|easy|hard|bad|good|better|worse)\b)")

# one spoken or typed word of a secret: punctuation inside it belongs to it (`s3cr3t!x`), the one that ends a sentence does not
_TOKEN = r"(?:[^\s,;.!?]|[.!?](?=[^\s,;.!?]))+"

PII: tuple[tuple[P, tuple[Rule, ...]], ...] = (
    (P.ID_NUMBER, (
        Rule("pii.id.us_social_security", r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"),
        Rule("pii.id.ca_social_insurance", r"(?<![\d-])\d{3}[ -]\d{3}[ -]\d{3}(?![\d-])"),
        Rule("pii.id.uk_national_insurance", r"(?<![a-z0-9])[a-ceghj-pr-tw-z]{2} ?\d{2} ?\d{2} ?\d{2} ?[a-d](?![a-z0-9])"),
        Rule("pii.id.stated",
             r"\b(?:passport|driver'?s? licen[cs]e|driving licen[cs]e|social security|national insurance|national id|"
             r"student id|tax id|id) (?:number|no\.?|#) ?(?:is |was |: ?|= ?)?(?P<pii>(?=[a-z-]*\d)[a-z0-9][a-z0-9-]{4,})"),
    )),
    (P.EMAIL, (
        Rule("pii.email.address", r"[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)+"),
        Rule("pii.email.spoken", r"\b[a-z0-9._-]+ at [a-z0-9-]+ dot (?:com|net|org|co dot uk|uk|edu|gov)\b"),
    )),
    (P.CARD, (
        # candidates only: `redaction.py` replaces a candidate only when its digits pass the Luhn rule
        Rule("pii.card.digit_groups", r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])"),
    )),
    (P.SECRET, (
        Rule("pii.secret.read_out",
             r"\b(?:password|passcode|pass code|passphrase|pin(?: code| number)?|access code|security code|"
             r"verification code|login code|one[- ]time (?:code|password)|otp|secret code)\b"
             r"(?: for [a-z' ]{1,25}?)? ?(?:is|are|was|:|=|would be) ?"
             rf"{_NOT_A_SECRET}(?P<pii>{_TOKEN}(?: {_TOKEN}){{0,3}})"),
    )),
    (P.PHONE, (
        Rule("pii.phone.us_parentheses", r"\(\d{3}\) ?\d{3}[ .-]?\d{4}(?!\d)"),
        Rule("pii.phone.separated", r"(?<!\d)(?:\+\d{1,3}[ .-]?)?\d{2,4}[ .-]\d{3,4}[ .-]\d{4}(?!\d)"),
        Rule("pii.phone.us_plain", r"(?<![\d-])(?:\+?1[ .-]?)?[2-9]\d{2}[ .-]?[2-9]\d{2}[ .-]?\d{4}(?![\d-])"),
    )),
    (P.NUMBER, (
        Rule("pii.number.long_digit_run", r"(?<!\d)\d{9,}(?!\d)"),
    )),
    (P.ADDRESS, (
        Rule("pii.address.us_street",
             rf"\b\d{{1,5}} (?:[a-z]+ ){{1,3}}{_STREET}(?:,? ?(?:apt|apartment|unit|suite|#) ?\w+)?"),
        Rule("pii.address.us_street_name", r"\b(?-i:[A-Z][a-z]+) (?-i:(?:Street|Avenue|Road|Lane|Drive|Boulevard|Court|Way))\b"),
        Rule("pii.address.us_unit", r"\b(?:apt|apartment|unit|suite)\.? ?#?\d{1,4}[a-z]?\b"),
        Rule("pii.address.postcode", r"\b(?-i:[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2})\b|\b\d{5}-\d{4}\b"),
    )),
    (P.NAME, (
        Rule("pii.name.english",
             r"(?i:\b(?:my (?:full |first |last )?name(?: is|'s)|i am called|i'm called|call me|"
             r"my (?:mom|mum|dad|teacher|brother|sister|friend|boss|partner|wife|husband|girlfriend|boyfriend)(?:'s)? "
             r"name is)) +"
             rf"{_NOT_A_NAME}(?P<pii>[a-z]{{2,20}}(?: (?-i:[A-Z][a-z]{{1,19}}))?)"),
    )),
    (P.SCHOOL, (
        Rule("pii.school.high_school",
             rf"\b{_NOT_NAME}(?-i:[A-Z][A-Za-z'-]{{1,20}}(?: [A-Z][A-Za-z'-]{{1,20}}){{0,2}}) "
             r"(?:high|middle|secondary|preparatory|prep) school\b"),
    )),
)
