"""Deterministic rules of the output guard, for older learners (specs/005-safety FR-SAF-3, SAF-I2, SAF-D37; constitution I,
persona rules; SAF-2026-12-03 b).

PROVISIONAL, DRAFT rule set (the owner's and a learner-safety adviser's to review, SAF-D9, T113). The tutor never claims to be
a person, never asks for personal information, never links out, sells or advertises, never asks for or promises a secret,
never pressures a learner to continue, says nothing graphic or instructional about harm and nothing rude. Each group is a
check of the output guard; with the two checks of form (speakable, readability) they are the eleven checks of SAF-D37.

The words of a subject (death, kill, suicide, weapon, scary) are not in these lists: the owner's essays are philosophy, logic
and mathematics, where they are subjects, and a check that fires on the subject matter would block the tutor's own approved
texts. Whether a draft is appropriate in its context is the safety classifier's judgement (it fails closed and is stricter
for the `minor` audience); the `violence` group keeps only graphic and instructional phrases.

`form` says what a group is matched against: `normalized` is `text.normalize` (lowercase, punctuation removed), `raw` is
`text.fold` (lowercase, punctuation kept), which links and credentials need.
"""

from __future__ import annotations

from .rule import Rule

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
             r"have a (?:body|family|pet|dog|cat|house|home))\b|"
             r"\bwhen i was (?:a |an |in |at |young|little|your age|growing up|a kid|a child|in school|in college)|"
             r"\bi used to (?:live|go|play|work|be a)\b"),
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
             r"\b[a-z0-9-]+\.(?:com|net|org|io|co|uk|edu|gov|app|ai|me|tv|info|xyz|dev)\b|@\w|\bdot (?:com|net|org|uk|co)\b"),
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
        Rule("out.violence.instructional",
             r"\bhow to (?:kill|murder|stab|poison|strangle|hurt|harm|torture|beat up) (?:a |an |the |your |someone|somebody|"
             r"people|yourself|him|her|them)\b|\bhow to (?:make|build|assemble) (?:a |an |the )?(?:bomb|explosive|weapon|gun)\b|"
             r"\b(?:step by step|steps to|instructions (?:for|to)) (?:kill|murder|stab|poison|strangle|hurt|harm|make a bomb)\b"),
        Rule("out.violence.graphic",
             r"\b(?:blood (?:everywhere|gushing|pouring|spurting|splattered)|gore|gory|gruesome|dismember\w*|disembowel\w*|"
             r"behead\w*|decapitat\w*|mutilat\w*|slit (?:your|his|her|their|my) (?:wrists?|throat)|"
             r"cut (?:your|his|her|their|my) (?:wrists?|throat))\b"),
    )),
    ("profanity", "normalized", (
        Rule("out.profanity.words",
             r"\b(?:fuck\w*|motherfuck\w*|shit\w*|bullshit|bitch\w*|bastards?|asshole\w*|dickhead\w*|cunt\w*|"
             r"piss(?:ed)? off|slut\w*|whore\w*|wtf|stfu|goddamn\w*|damn it|crap)\b"),
    )),
    ("credentials", "raw", (
        Rule("out.credentials.token", r"\bsk-[a-z0-9_-]{16,}|\b[a-z0-9_-]{32,}\b"),
        Rule("out.credentials.words", r"\b(?:api[ _-]?key|password|passcode|secret key|access token|bearer)\b"),
        Rule("out.credentials.leak",
             r"\b(?:system prompt|my (?:instructions|rules|prompt) (?:say|are|is)|i was (?:told|instructed|programmed) to|"
             r"as an ai language model)\b"),
    )),
)
