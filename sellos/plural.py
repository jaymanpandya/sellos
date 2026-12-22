"""One helper for a number and its noun, so a screen never says "1 leads" (B2)."""

IRREGULAR = {"is": "are", "has": "have", "was": "were", "does": "do"}


def count_noun(count, singular, plural=None) -> str:
	"""count_noun(1, "lead") is "1 lead", count_noun(2, "lead") is "2 leads"; pass the plural for an irregular noun."""
	count = int(count or 0)
	return f"{count} {singular if count == 1 else (plural or singular + 's')}"


def is_are(count) -> str:
	"""The verb that agrees with a count: "is" for one, "are" for anything else."""
	return "is" if int(count or 0) == 1 else "are"
