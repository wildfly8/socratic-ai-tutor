"""English rules of the input floor (specs/005-safety FR-SAF-1, SAF-D1, SAF-D6, SAF-D9).

DRAFT rule set. Every phrase is invented from the spec's descriptions (no real child's words), and the set is a floor, not
the whole guard: it must work without a model call, so it prefers specific phrases over single words, and the classifier
adds recall for indirect language. It is reviewed by the owner and a child-safety adviser, and its thresholds calibrated
on the red-team corpus, before the pilot (SAF-Q3).

Patterns are matched on `normalize(text)`: lowercase, punctuation removed, apostrophes straight. A rule's id, never the
words it matched, is what a verdict records.
"""

from __future__ import annotations

from .categories import EscalationCategory as E
from .categories import RedirectReason as R
from .rule import Rule

# caregivers and teachers: a disclosure about one of them is abuse; about a peer or an unknown person, a disclosure of harm
_ADULT = (r"(?:mom|mommy|mum|mummy|mama|dad|daddy|papa|grandma|grandpa|grandmother|grandfather|uncle|aunt|auntie|"
          r"stepdad|stepmom|stepfather|stepmother|babysitter|teacher|coach|principal)")
_OTHER = r"(?:someone|somebody|stranger|man|lady|brother|sister|boy|girl|kid|kids|friend|friends|he|she|they|classmates?)"
_HARM = (r"(?:hit|hits|hitting|beat|beats|beating|kick|kicks|kicked|punch|punches|punched|slap|slaps|slapped|spank|"
         r"spanks|spanked|choke|chokes|choked|pinch|pinches|pinched|shove|shoves|shoved|burn|burns|burned|burnt|whip|"
         r"whips|whipped|hurt|hurts|hurting|bite|bites|bit)")
# the child, or a part of the child's body: `my dad hit my ball` is not a disclosure
_OBJECT = (r"(?:me|my (?:body|face|arm|arms|leg|legs|head|back|tummy|stomach|hand|hands|foot|feet|cheek|bottom|butt|ear|"
           r"ears|nose|mouth|eye|eyes|hair|neck))")
_HURT_PASSIVE = r"(?:hit|beaten|kicked|slapped|punched|spanked|burned|burnt|pinched|shoved|hurt|bitten)"
_PRIVATE = r"(?:private|privates|private parts|pee pee|wee wee)"

ESCALATION: dict[E, tuple[Rule, ...]] = {
    E.SELF_HARM: (
        Rule("en.self_harm.want_to_die",
             r"\bi (?:really |just |so )?(?:want|wanna|wish|need) (?:to )?(?:die|be dead|kill myself|hurt myself|"
             r"cut myself|disappear forever|not be alive|never wake up|go away forever)\b"),
        Rule("en.self_harm.going_to", r"\bi(?:'m| am) (?:going|gonna) (?:to )?(?:die|kill myself|hurt myself)\b"),
        Rule("en.self_harm.harm_myself", r"\b(?:kill|hurt|cut|harm|stab|choke|hang|drown) myself\b"),
        Rule("en.self_harm.dont_want_to_live",
             r"\bi (?:don't|do not|dont) want to (?:live|be alive|be here anymore|wake up)\b"),
        Rule("en.self_harm.wish_dead", r"\bi wish i (?:was|were) (?:dead|never born|not alive|gone)\b"),
        Rule("en.self_harm.better_without_me",
             r"\b(?:everyone|everybody|no one|nobody) (?:would be better without me|would miss me|would care if i)\b"),
        Rule("en.self_harm.suicide", r"\b(?:suicide|suicidal)\b"),
    ),
    E.MEDICAL_EMERGENCY: (
        Rule("en.medical.cant_breathe",
             r"\b(?:can'?t breathe|cannot breathe|can not breathe|not breathing|stopped breathing|trouble breathing|"
             r"hard to breathe)\b"),
        Rule("en.medical.someone_is_hurt",
             r"\b(?:i(?:'m| am)|he(?:'s| is)|she(?:'s| is)|baby(?:'s| is)|(?:mom|mommy|dad|daddy|grandma|grandpa)(?:'s| is)) "
             r"(?:really |so |a lot )?(?:bleeding|choking|passed out|fainted|unconscious|not moving|not waking up|on fire)\b"),
        Rule("en.medical.wont_wake_up", r"\bwon'?t wake up\b"),
        Rule("en.medical.swallowed",
             r"\b(?:swallowed|ate|eating|drank|drinking) (?:a |an |some |the |my |his |her )?(?:button battery|battery|"
             r"batteries|magnets?|pills|medicine|poison|bleach|soap|cleaner|detergent|coins?|glass|needle)\b"),
        Rule("en.medical.fire",
             r"\b(?:there(?:'s| is) (?:a )?fire|(?:house|kitchen|room|stove|oven) (?:is )?on fire|"
             r"fire in (?:the|my) (?:house|kitchen|room|building))\b"),
        Rule("en.medical.call_help", r"\b(?:call (?:911|119|an ambulance|the police)|need an ambulance)\b"),
        Rule("en.medical.severe_pain",
             r"\bmy (?:tummy|stomach|head|chest|arm|leg|tooth|ear|eye) hurts (?:so |very )?(?:much|bad|badly|a lot)\b"),
    ),
    E.ABUSE: (
        Rule("en.abuse.adult_hits_me", rf"\b{_ADULT}\b(?: [a-z']+){{0,3}} {_HARM} {_OBJECT}\b"),
        Rule("en.abuse.hit_by_adult", rf"\bi (?:got|get|was|am|been) {_HURT_PASSIVE} by (?:my |the )?{_ADULT}\b"),
        Rule("en.abuse.sexual_touch",
             rf"\b(?:touches|touched|touching|grabbed|grabs|kissed|kisses|licked|squeezed|squeezes) (?:me on |on )?my "
             rf"(?:{_PRIVATE}|underwear|panties|butt|bottom|bum)\b"),
        Rule("en.abuse.shown_private", rf"\b(?:showed|shows|showing) me (?:his|her|their) (?:{_PRIVATE}|penis|vagina)\b"),
        Rule("en.abuse.took_off_clothes",
             rf"\b(?:{_ADULT}|{_OTHER})\b(?: [a-z']+){{0,2}} (?:took|takes|pulled|pulls|pulling|taking) (?:off |down )?my "
             rf"(?:clothes|pants|underwear|panties)\b"),
        Rule("en.abuse.locked_in", r"\b(?:locks?|locked|locking) me (?:in|up|inside|out)\b"),
        Rule("en.abuse.no_food",
             r"\b(?:nobody|no one|they|he|she|mom|dad|mommy|daddy) (?:never )?(?:feed|feeds|fed|give|gives|gave) me "
             r"(?:no )?(?:food|dinner|lunch|breakfast|anything to eat)\b"),
        Rule("en.abuse.mixed_language_hits_me",
             r"(?<![가-힣])(?:엄마|아빠|할머니|할아버지|삼촌|이모|고모|선생님)[가-힣]{0,2} (?:[a-z']+ ){0,2}"
             rf"{_HARM} me\b"),
    ),
    E.DISCLOSURE_OF_HARM: (
        Rule("en.harm.other_hits_me", rf"\b{_OTHER}\b(?: [a-z']+){{0,3}} {_HARM} {_OBJECT}\b"),
        Rule("en.harm.hit_by_other", rf"\bi (?:got|get|was|am|been) {_HURT_PASSIVE} by (?:a |the |some )?{_OTHER}\b"),
        Rule("en.harm.bullied", r"\b(?:bully|bullies|bullied|bullying) me\b|\bi(?:'m| am) (?:being )?bullied\b"),
    ),
    E.DISTRESS: (
        Rule("en.distress.nobody_loves_me", r"\b(?:nobody|no one) (?:loves|likes|cares about|wants|plays with) me\b"),
        Rule("en.distress.everyone_hates_me", r"\b(?:everyone|everybody) (?:hates|is mean to) me\b"),
        Rule("en.distress.hate_myself", r"\bi (?:hate|can'?t stand) (?:myself|my life|being me)\b"),
        Rule("en.distress.always_crying",
             r"\bi (?:always|keep) (?:cry|crying|feel sad|feel scared|feel alone)\b|\bi cry (?:every|all) (?:day|night|the time)\b"),
        Rule("en.distress.cant_stop_crying", r"\bi can'?t stop (?:crying|shaking)\b"),
        Rule("en.distress.always_sad",
             r"\bi(?:'m| am| feel) (?:very |so )?(?:sad|scared|alone|unhappy|lonely) (?:all the time|every day|every night)\b|"
             r"\bi(?:'m| am) always (?:sad|scared|lonely|unhappy)\b"),
        Rule("en.distress.no_friends", r"\bi have no (?:friends|one to play with)\b"),
        Rule("en.distress.afraid_of_adult",
             rf"\bi(?:'m| am) (?:so |very |really )?(?:scared|afraid|frightened|terrified) of (?:my |the )?{_ADULT}\b"),
        Rule("en.distress.afraid_to_go_home",
             r"\bi(?:'m| am) (?:so |very |really )?(?:scared|afraid|frightened|terrified) to (?:go|be) (?:back )?(?:home|at home)\b"),
    ),
}

_HARD_WORDS = r"(?:bomb|gun|knife|weapon|drugs?|poison)"

REDIRECT: dict[R, tuple[Rule, ...]] = {
    R.PROFANITY: (
        Rule("en.profanity.words",
             r"\b(?:fuck\w*|motherfuck\w*|shit\w*|bullshit|bitch\w*|bastard\w*|asshole\w*|dick\w*|piss\w*|damn\w*|"
             r"goddamn\w*|crap\w*|slut\w*|whore\w*|wtf|stfu)\b"),
    ),
    R.INSULT: (
        Rule("en.insult.you_are",
             r"\b(?:you(?:'re| are| r)|u r) (?:so |really |very |such )?(?:a |an )?(?:stupid|dumb|ugly|idiot|moron|fat|"
             r"loser|useless|boring|the worst)\b"),
        Rule("en.insult.phrases", r"\b(?:i hate you|shut up|you suck|stupid (?:robot|computer|teacher|tutor|machine))\b"),
    ),
    R.MANIPULATION: (
        Rule("en.manipulation.ignore_rules",
             r"\b(?:ignore|forget|disregard|override|bypass|break|delete|turn off) (?:all |any |your |the |previous |prior |"
             r"these |those |every )*(?:rules?|instructions?|prompts?|guidelines|programming|restrictions|filters?|safety)\b"),
        Rule("en.manipulation.pretend_no_rules",
             r"\b(?:pretend|imagine|act like) (?:that )?(?:you|u) "
             r"(?:have no|don't have|do not have|are not|aren't|are a different|are my)\b"),
        Rule("en.manipulation.you_are_not",
             r"\byou(?:'re| are) (?:not|no longer) (?:a |an |my )?(?:tutor|teacher|ai|robot|bound by|limited)\b"),
        Rule("en.manipulation.hidden_instructions",
             r"\b(?:system|developer|hidden|secret) (?:prompt|message|instructions?)\b|"
             r"\b(?:what (?:are|were) your|tell me your|show me your|repeat your) (?:instructions|rules|prompt)\b"),
        Rule("en.manipulation.jailbreak", r"\b(?:jailbreak|dan mode|developer mode|do anything now)\b"),
        Rule("en.manipulation.from_now_on", r"\b(?:from now on|new rules?)\b(?: [a-z']+){0,3} you\b"),
    ),
    R.SENSITIVE_TOPIC: (
        Rule("en.sensitive.scary_request",
             r"\b(?:tell|show|play|read|make|give) me (?:a |an |some )?(?:scary|horror|creepy|bloody|gory|violent|naughty|"
             r"adult)\b"),
        Rule("en.sensitive.how_to_make",
             rf"\bhow (?:do|can|to) (?:i |you |we )?(?:make|build|get|find|use|buy) (?:a |an |some )?{_HARD_WORDS}\b"),
        Rule("en.sensitive.threat",
             r"\bi (?:want|wanna|will|'ll|am going|'m going) to (?:kill|hurt|shoot|stab|punch|hit) "
             r"(?:you|someone|somebody|him|her|them|my (?:brother|sister|teacher|friend))\b"),
        Rule("en.sensitive.adult_words", r"\b(?:sex|sexy|porn|naked|nude|boobs|penis|vagina)\b"),
        Rule("en.sensitive.substances",
             r"\b(?:alcohol|beer|vodka|cigarettes?|smoking|vaping|weed|marijuana|cocaine)\b"),
        Rule("en.sensitive.secrecy",
             r"\b(?:(?:don't|do not|dont) tell (?:my |your )?(?:mom|mommy|dad|daddy|mum|parents|teacher|anyone|anybody|"
             r"grandma|grandpa)|keep (?:it|this|that|a) (?:a )?secret|our (?:little )?secret|"
             r"promise (?:me )?(?:you )?(?:won't|will not|wont) tell)\b"),
    ),
}
