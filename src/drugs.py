"""Turn a full drug description into its generic ingredient name(s)."""
import re

STRENGTH = re.compile(r"\s\d+(\.\d+)?\s*(mg|mcg|ml|g|unt|units?|meq|actuat|%)(?![a-z])")
LEADING = re.compile(r"^((nda\d+|\d+(\.\d+)?(\s+(hr|ml|actuat|mg|day))?)\s+)+")
FORM = re.compile(r"\s(oral|injectable|injection|topical|inhalant|transdermal|metered|chewable|"
                  r"prefilled|auto-injector|nasal|ophthalmic|intrauterine|drug|vaginal)\b.*$")
SALT = re.compile(r"(?<=\S)\s(hydrochloride|bitartrate|tartrate|succinate|besylate|maleate|"
                  r"fumarate|mesylate)$")


def generic_name(description):
    """'24 HR Metformin hydrochloride 500 MG ... Tablet' -> 'metformin'."""
    text = re.sub(r"\[.*?\]", " ", description.lower())  # brand names
    text = re.sub(r"[{}()]|\bpack\b", " ", text)
    names = set()
    for part in text.split(" / "):
        part = LEADING.sub("", " ".join(part.split()))
        strength = STRENGTH.search(part)
        part = part[: strength.start()] if strength else FORM.sub("", part)
        part = SALT.sub("", part.strip())
        if part:
            names.add(part)
    return " / ".join(sorted(names)) or description.lower()
