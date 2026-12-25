"""Faction names and grammar shared by every kind of report."""
import re

# These owners appear in combat even when they have no dedicated channel.
OTHER_NAMES = {
    "scaleplate": "Scale Plate Pact", "loanshark": "Vigor Syndicate", "hatikvah": "Hatikvah Free League",
    "khaak": "Kha'ak", "ministry": "Ministry of Finance", "freesplit": "Free Families",
    "fallensplit": "Fallen Families", "scavenger": "Riptide Rakers", "kaori": "Quettanauts",
    "alliance": "Alliance of the Word", "pioneers": "Segaris Pioneers", "yaki": "Yaki",
    "buccaneers": "Duke's Buccaneers", "player": "Independent operator", "ownerless": "Unclaimed vessels"
}
# After a full first mention, running text uses these.
SHORT = {"terran": "Protectorate", "argon": "Federation", "antigone": "Republic", "teladi": "Company",
         "paranid": "Godrealm", "holyorder": "Order", "split": "Patriarchy", "boron": "Queendom",
         "hatikvah": "League", "scaleplate": "Pact", "loanshark": "Syndicate", "ministry": "Ministry"}
PLURAL = {"freesplit", "fallensplit", "scavenger", "kaori", "pioneers", "buccaneers", "ownerless", "khaak"}


def faction_name(key, names):
    return names.get(key) or OTHER_NAMES.get(key) or key.replace("_", " ").title()


def prose_name(key, names):
    """Use articles in running text while keeping faction labels and headlines short."""
    name = faction_name(key, names)
    if key == "player":
        return names.get(key) or "an independent operator"
    if key in ("unknown", "ownerless", "kaori") or name.lower().startswith(("the ", "duke's ")):
        return name
    return "the " + name


def shorten(text, names):
    """Give each faction its full name once, then the short one."""
    for key, short in SHORT.items():
        full = faction_name(key, names)
        first = re.search(r"\b[Tt]he " + re.escape(full), text)
        if first:
            text = text[:first.end()] + re.sub(r"\b([Tt]he) " + re.escape(full), r"\1 " + short, text[first.end():])
    first = text.find("Duke's Buccaneers") + 1
    if first:
        rest = re.sub(r"(^|[.!?]\s+)Duke's Buccaneers", r"\1The Buccaneers", text[first + 16:])
        text = text[:first + 16] + rest.replace("Duke's Buccaneers", "the Buccaneers")
    return text


def sentence(text):
    return text[:1].upper() + text[1:]


def _verb(faction, singular, plural):
    return plural if faction in PLURAL else singular
