"""Conservative checks for explicitly qualified production experience."""

import re


PRODUCTION = re.compile(r"\b(?:production|live (?:services?|systems?|environments?|workloads?))\b", re.I)
PRODUCTION_REQUIREMENT = re.compile(
    r"\b(?:production (?:services?|systems?|environments?|workloads?|infrastructure|"
    r"deployments?|applications?|APIs?|servers?|operations?|experience)|"
    r"(?:in|to|into) production|live (?:services?|systems?|environments?|workloads?))\b", re.I,
)
PRACTICE_CONTEXT = re.compile(
    r"\b(?:class(?:room)? projects?|coursework|courses?|academic|university|school projects?|"
    r"capstones?|personal projects?|side projects?|toy projects?|sandbox(?:es)?|staging|"
    r"local(?:ly)?|simulat\w*|pre[- ]production|production[- ](?:like|grade|ready)|tutorials?|labs?)\b",
    re.I,
)
PRODUCTION_OPERATION = re.compile(
    r"\b(?:operat(?:e|ed|ing)|deploy(?:ed|ing)|monitor(?:ed|ing)|maintain(?:ed|ing)|"
    r"manag(?:e|ed|ing)|administer(?:ed|ing)|support(?:ed|ing)|ran|run(?:ning)?|"
    r"us(?:e|ed|ing)|on[- ]call|incident response)\b", re.I,
)
NEGATED_OR_PLANNED = re.compile(
    r"\b(?:no|not|never|without|didn.t|haven.t|aspir\w*|want|plan(?:s|ned)?|"
    r"would|will|learning to|interested in)\b", re.I,
)
CONTEXT_HEADING = re.compile(
    r"^[ \t]*(?:#+[ \t]*)?(?P<heading>(?:(?:professional|work|employment|project|"
    r"personal project|academic project|internship)[ \t]+)?experience|employment|"
    r"(?:(?:personal|academic|class|university|side|school)[ \t]+)?projects|"
    r"coursework|education|skills)[ \t]*:?[ \t]*$", re.I | re.M,
)


def supports_production(excerpt: str, resume: str) -> bool:
    if not PRODUCTION_REQUIREMENT.search(excerpt) or not PRODUCTION_OPERATION.search(excerpt):
        return False
    for match in re.finditer(re.escape(excerpt), resume):
        before, after = resume[:match.start()], resume[match.end():]
        line_prefix = before.rsplit("\n", 1)[-1]
        context = line_prefix + excerpt + after.split("\n", 1)[0]
        previous = before[:len(before) - len(line_prefix)].rstrip("\n").rsplit("\n", 1)[-1].strip()
        if previous and len(previous) <= 100 and previous[-1] not in ".!?":
            context = previous + "\n" + context
        heading = next(reversed(list(CONTEXT_HEADING.finditer(before))), None)
        if heading and PRACTICE_CONTEXT.search(heading["heading"]):
            continue
        if not PRACTICE_CONTEXT.search(context) and not NEGATED_OR_PLANNED.search(context):
            return True
    return False
