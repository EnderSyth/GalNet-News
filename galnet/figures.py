"""GalNet News display precision. The newsroom always ranks and totals exact integers."""
import re


def clock(t):
    """Elapsed game time, using the same unbounded hours as the reader."""
    return f"{int(t // 3600):02}:{int(t // 60 % 60):02}"


def rounded(value):
    """Round down in steps of five at the third significant digit."""
    if value < 100:
        return value
    step = 5 * 10 ** (len(str(value)) - 3)
    return value - value % step


def units(value):
    return f"{rounded(value):,}"


def money(value, compact=False):
    amount = rounded(value)
    for scale, name, suffix in ((10**12, "trillion", "T"), (10**9, "billion", "B"),
                                (10**6, "million", "M"), (1000, "thousand", "K")):
        if amount >= scale and (compact or scale >= 10**6):
            whole, fraction = divmod(amount, scale)
            decimal = f"{fraction:0{len(str(scale))-1}d}".rstrip("0")
            digits = f"{whole}.{decimal}" if decimal else str(whole)
            return (digits + suffix if compact else f"{digits} {name}") + " Cr"
    return f"{amount:,} Cr"


# Match only known values in the earlier GalNet News templates. Keep identifiers,
# game-authored copy, times and dates intact. Never round an old estimate twice.
_CREDIT = re.compile(r"(?<![\d.,])\d[\d,]*(?:\.\d+)?(?: million)? Cr\b")
_STOCK = re.compile(r"(?<![\w#.,-])\d[\d,]*(?= units in stock| units of | reserved for delivery| units still requires | requires | more,)")


# These reports show an estimated value.
VALUED = ("Losses", "Battle", "Shortage", "Trade", "War", "Capture")


def present(item):
    facts = item.get("facts", {})
    if item.get("tag") not in VALUED or item.get("sourceKey"):
        return item
    if facts.get("credits") and item["tag"] != "Battle":
        item["creditLabel"] = money(facts["credits"], compact=True)
    if item.get("roundedFigures"):
        return item
    labels = {}
    values = [facts.get(k) for k in ("credits", "destroyedCredits", "targetCredits", "highestValue",
                                      "periodCredits", "previousCredits")]
    for value in [*values, *facts.get("byOwner", {}).values()]:
        if not value:
            continue
        labels[f"{value:,} Cr"] = money(value)
        if value >= 1_000_000:
            old = f"{value / 1_000_000:,.1f}".removesuffix(".0")
            labels.setdefault(f"{old} million Cr", money(value))
    stock = {f"{facts[k]:,}": units(facts[k]) for k in ("current", "incoming", "target", "uncovered") if k in facts}
    for copy in (item, item.get("original")):
        if copy:
            text = _CREDIT.sub(lambda m: labels.get(m[0], m[0]), copy["body"])
            # Independently rounded stocks need not add up to a rounded target.
            if item["tag"] == "Shortage" and "uncovered" in facts:
                text = re.sub(r"Reaching the target of [\d,]+ (?:units still )?requires [\d,]+ more,",
                              f"The remaining shortfall is about {units(facts['uncovered'])} units,", text)
            copy["body"] = _STOCK.sub(lambda m: stock.get(m[0], m[0]), text)
    return item
