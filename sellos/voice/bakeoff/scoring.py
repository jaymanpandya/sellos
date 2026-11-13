"""Word error rate and entity accuracy (SOS-N21A).

Both sides are normalised first (normalise.py). Word error rate is the word level edit distance
between the reference and the transcript divided by the number of reference words. An entity counts
as found when its normalised words appear, in order and next to each other, in the normalised
transcript. Numbers, prices and localities are scored separately.
"""

from .normalize import normalise

ENTITY_KINDS = ("numbers", "prices", "localities")


def edit_distance(a, b):
	previous = list(range(len(b) + 1))
	for i, left in enumerate(a, start=1):
		row = [i]
		for j, right in enumerate(b, start=1):
			row.append(min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + (left != right)))
		previous = row
	return previous[-1]


def word_error_rate(reference, hypothesis):
	"""Edits needed to turn the transcript into the reference, over the reference's word count."""
	ref = normalise(reference)
	hyp = normalise(hypothesis)
	if not ref:
		return float(len(hyp))
	return edit_distance(ref, hyp) / len(ref)


def _contains(tokens, wanted):
	if not wanted:
		return False
	size = len(wanted)
	return any(tokens[i : i + size] == wanted for i in range(len(tokens) - size + 1))


def entity_found(entity, hypothesis):
	return _contains(normalise(hypothesis), normalise(entity))


def entity_scores(entities, hypothesis):
	"""{kind: (found, total)} for a dict {kind: [entity, ...]}."""
	tokens = normalise(hypothesis)
	scores = {}
	for kind in ENTITY_KINDS:
		wanted = [normalise(entity) for entity in entities.get(kind, [])]
		wanted = [w for w in wanted if w]
		scores[kind] = (sum(_contains(tokens, w) for w in wanted), len(wanted))
	return scores


def split_entities(cell):
	"""The entities in a `;` separated TSV cell. An empty cell has none."""
	return [part.strip() for part in (cell or "").split(";") if part.strip()]
