from apps.generators import kk_computed, kk_facts

TEMPLATES = {
    "math": kk_computed.MATH,
    "physics": kk_computed.PHYSICS,
    "chemistry": kk_computed.CHEMISTRY,
    "informatics": kk_computed.INFORMATICS,
    "math_literacy": kk_computed.MATH_LITERACY,
    **kk_facts.TEMPLATES,
}
