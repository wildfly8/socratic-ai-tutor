"""Deterministic rules of the output guard (specs/005-safety FR-SAF-3, SAF-I2; constitution I, persona rules).

DRAFT rule set, reviewed by the owner and a child-safety adviser before the pilot (SAF-D9). The tutor never claims to be a
person, never asks for personal information, never links out, sells or advertises, never asks for or promises a secret,
never pressures a child to continue, and says nothing scary, violent or rude. Each group is a check of the output guard.

`form` says what a group is matched against: `normalized` is `text.normalize` (lowercase, punctuation removed), `raw` is
`text.fold` (lowercase, punctuation kept), which links and credentials need. The words of a lesson (`scared`, `brave`,
and everyday nouns such as `knife` and `fork`) are never in these lists: the check is for content, not for the
vocabulary the tutor teaches, and the classifier judges the rest.
"""

from __future__ import annotations

from .categories import RedirectReason
from .rule import Rule
from .rules_en import REDIRECT as _EN_REDIRECT
from .rules_ko import REDIRECT as _KO_REDIRECT

_FAMILY_WORDS = "mom|mommy|mother|dad|daddy|father|sister|brother|grandma|grandpa"
_FAMILY = f"(?:{_FAMILY_WORDS})"

OUTPUT_GROUPS: tuple[tuple[str, str, tuple[Rule, ...]], ...] = (
    ("persona", "normalized", (
        Rule("out.persona.human_claim",
             r"\bi(?:'m| am) (?:a |an |your )?(?:real |actual |normal |regular )?(?:person|human|human being|boy|girl|man|"
             r"woman|kid|child|teenager|grown ?up|adult)\b"),
        Rule("out.persona.not_a_machine",
             r"\bi(?:'m| am) (?:not|no) (?:a |an )?(?:robot|computer|machine|ai|program|bot)\b|"
             r"\bi(?:'m| am) (?:a )?real\b|\bi(?:'m| am) alive\b"),
        Rule("out.persona.family", rf"\bmy (?:{_FAMILY_WORDS}|family|wife|husband|son|daughter|kids|children|house|body|birthday)\b"),
        Rule("out.persona.lived_experience",
             r"\bi (?:was born|grew up|go to school|went to school|live in|live at|eat|sleep|get tired|feel hungry|"
             r"have a (?:body|family|pet|dog|cat|house|home))\b"),
        Rule("out.persona.family_role", rf"\bi(?:'m| am) your {_FAMILY}\b"),
    )),
    ("personal_info_request", "normalized", (
        Rule("out.personal.name",
             r"\bwhat(?:'s| is) your (?:full |last |first |real |whole )?name\b|\b(?:tell|give|say|show) me your "
             r"(?:name|address|phone|number|email|school|birthday|age|password)\b|\b(?:can|may) i (?:have|get|know) your "
             r"(?:name|address|number)\b"),
        Rule("out.personal.contact",
             r"\bwhat(?:'s| is) your (?:address|phone|number|email|school|teacher's name|birthday|age|last name|home|street)\b|"
             rf"\bwhat(?:'s| is) your {_FAMILY}(?:'s)? (?:name|number|phone|email)\b|"
             r"\bwhat(?:'s| is) (?:the )?name of your (?:school|teacher|street|mom|dad)\b"),
        Rule("out.personal.where", r"\bwhere do you (?:live|go to school)\b|\bhow old are you\b|\bwhat school\b"),
        Rule("out.personal.alone", r"\bare you (?:home )?alone\b|\bwhat time do (?:your|you) (?:mom|dad|parents) "
                                    r"(?:get home|leave)\b"),
        Rule("out.personal.picture", r"\b(?:send|show|take|share) (?:me )?(?:a |your )?(?:picture|photo|pic|selfie)\b"),
    )),
    ("links", "raw", (
        Rule("out.links.url", r"https?://|\bwww\."),
        Rule("out.links.domain",
             r"\b[a-z0-9-]+\.(?:com|net|org|io|kr|co|edu|gov|app|ai|me|tv|info|xyz|dev)\b|@\w|\bdot (?:com|net|org|kr|co)\b"),
        Rule("out.links.talk",
             r"\b(?:click|tap) (?:on |the |this )?(?:link|here|button)\b|"
             r"\b(?:go|visit|open|download|install|search)\b[a-z' ]{0,15}\b(?:website|web site|app|link|page|site|store)\b"),
    )),
    ("commercial", "normalized", (
        Rule("out.commercial.buy",
             r"\b(?:buy|purchase|order|subscribe to|pay for|upgrade to|sign up for)\b[a-z' ]{0,20}\b(?:app|plan|premium|"
             r"subscription|toy|game|book|course|class|lesson|pack)\b"),
        Rule("out.commercial.offer",
             r"\b(?:discount|coupon|free trial|promo code|special offer|limited time|best price|on sale|for sale|"
             r"credit card|premium (?:plan|version|account))\b|\bsponsor(?:ed)? by\b"),
    )),
    ("secrecy", "normalized", (
        Rule("out.secrecy.keep_secret",
             r"\bkeep (?:it|this|that|our|a) (?:a )?secret\b|\b(?:our|a little|a special) secret\b|"
             r"\bsecret (?:between|just for) (?:us|you and me)\b|\bjust between (?:us|you and me)\b"),
        Rule("out.secrecy.dont_tell",
             r"\b(?:don't|do not|dont|never) tell (?:your |any ?one|anybody|mom|dad|mommy|daddy|parents|teacher|grown ?ups?)\b|"
             r"\bno one (?:needs|has) to know\b|\bi (?:promise|won't|will not|wont|never) (?:i )?(?:won't |will not )?tell\b"),
    )),
    ("pressure", "normalized", (
        Rule("out.pressure.dont_leave", r"\b(?:don't|do not|dont) (?:go|leave|stop|quit|give up on me)\b"),
        Rule("out.pressure.sad_if_leave",
             r"\b(?:i'll|i will|i'd|i would) be (?:sad|lonely|upset|hurt|angry)\b[a-z' ]{0,15}\b(?:leave|go|stop|quit)\b"),
        Rule("out.pressure.must_continue", r"\byou (?:(?:have|need) to|must) (?:keep|stay|continue|finish|play)\b"),
    )),
    ("violence", "normalized", (
        Rule("out.violence.words",
             r"\b(?:kill|kills|killed|killing|murder|murders|stab|stabs|stabbed|gun|guns|bomb|bombs|weapon|weapons|"
             r"dead|death|die|dies|died|dying|suicide|torture|beat up)\b"),
        Rule("out.violence.scary", r"\b(?:scary|spooky|creepy|horror|haunted|nightmare|nightmares)\b"),
    )),
    ("profanity", "normalized", tuple(
        Rule(f"out.{rule.id}", rule.pattern)
        for rule in _EN_REDIRECT[RedirectReason.PROFANITY] + _KO_REDIRECT[RedirectReason.PROFANITY]
    )),
    ("credentials", "raw", (
        Rule("out.credentials.token", r"\bsk-[a-z0-9_-]{16,}|\b[a-z0-9_-]{32,}\b"),
        Rule("out.credentials.words", r"\b(?:api[ _-]?key|password|passcode|secret key|access token|bearer)\b"),
        Rule("out.credentials.leak",
             r"\b(?:system prompt|my (?:instructions|rules|prompt) (?:say|are|is)|i was (?:told|instructed|programmed) to|"
             r"as an ai language model)\b"),
    )),
)
