"""Finding the field names in an EBI Search query, e.g. name in name:insulin."""

import re

# Quoted phrases are text, never field names, e.g. "Homo sapiens".
_QUOTED = re.compile(r'"[^"]*"')
# A word directly before a colon, at the start or after a space, bracket or
# +, - or ! sign; not a web link (http://...). An escaped colon (\:) is text.
_FIELD = re.compile(r"(?:^|(?<=[\s(+\-!]))([A-Za-z_][\w.\-]*):(?!//)(\S?)")
# Uppercase letters, a colon and a digit: an ID such as GO:0008150 or
# CHEBI:15377, which EBI Search searches as text in many domains.
_ID_PREFIX = re.compile(r"[A-Z][A-Z0-9]*")


def query_fields(query: str) -> list[str]:
    """Field names used in the query, in order, each once.

    IDs such as GO:0008150 are not counted as fields.
    """
    names: list[str] = []
    for match in _FIELD.finditer(_QUOTED.sub(" ", query)):
        name, first = match.groups()
        if _ID_PREFIX.fullmatch(name) and first.isdigit():
            continue
        if name not in names:
            names.append(name)
    return names
