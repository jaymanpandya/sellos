"""Text normalisation for scoring (SOS-N21A).

Both the reference and a provider's transcript go through normalise() before they are compared:
case and punctuation are dropped and spoken Hindi or English numbers become digits, so "teen crore"
and "3 crore", "do crore pachaas lakh" and "2.5 crore", and "nau aath saat" and "987" match.

An amount that uses a scale word (hundred, hazaar, lakh, crore) becomes one token, its value in rupees:
"3 crore" and "teen crore" are both 30000000. Three or more single digits in a row, spoken or written,
are joined into one token (a phone number said digit by digit). Other numbers stay as they are.
"""

import re
from fractions import Fraction

_UNITS = {
	"zero": 0, "shunya": 0, "sunya": 0, "one": 1, "ek": 1, "two": 2, "do": 2, "three": 3, "teen": 3,
	"four": 4, "char": 4, "chaar": 4, "five": 5, "panch": 5, "paanch": 5, "paanc": 5,
	"six": 6, "chhe": 6, "chhah": 6, "chah": 6, "cheh": 6, "chhey": 6, "chhay": 6,
	"seven": 7, "saat": 7, "eight": 8, "aath": 8, "nine": 9, "nau": 9,
}  # fmt: skip

_HINDI_TO_99 = (
	"zero ek do teen char paanch chhe saat aath nau das gyarah barah terah chaudah pandrah solah satrah "
	"atharah unnis bees ikkis baais teis chaubis pachchis chhabbis sattais atthais untis tees "
	"ikattis battis taintis chauntis paintis chhattis saintis adtis untalis chalis iktalis bayalis "
	"taintalis chauvalis paintalis chhiyalis saintalis adtalis unchas pachaas ikyavan baavan tirepan "
	"chauvan pachpan chhappan sattavan atthavan unsath saath iksath baasath tirsath chausath paisath "
	"chhiyasath sadsath adsath unhattar sattar ikhattar bahattar tihattar chauhattar pachhattar "
	"chhihattar satattar athattar unasi assi ikyaasi bayaasi tiraasi chauraasi pachaasi chhiyaasi "
	"sattaasi atthaasi navaasi nabbe ikyaanave baanave tiranave chauraanave pachaanave chhiyaanave "
	"sattaanave atthaanave ninyaanave"
).split()

_NUMBER_WORDS = {}
_NUMBER_WORDS.update(_UNITS)
_NUMBER_WORDS.update({word: index for index, word in enumerate(_HINDI_TO_99)})
_NUMBER_WORDS.update(
	{
		"ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
		"sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
		"forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
		"pachas": 50, "pachaash": 50, "panchas": 50, "dhai": Fraction(5, 2), "dedh": Fraction(3, 2),
	}
)  # fmt: skip
# "do" is the Hindi two and "ek" is one: both are read as numbers wherever they stand, on both sides.

_SCALES = {
	"hundred": 100, "sau": 100, "thousand": 1000, "hazaar": 1000, "hazar": 1000, "hajar": 1000,
	"hazaarr": 1000, "lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "lacs": 100_000,
	"lak": 100_000, "million": 1_000_000, "crore": 10_000_000, "crores": 10_000_000,
	"karod": 10_000_000, "cr": 10_000_000,
}  # fmt: skip

_DIGITS = re.compile(r"^\d+(\.\d+)?$")
_SPELLED_DIGIT_RUN = 3


def _tokens(text):
	text = text.lower()
	text = re.sub(r"(?<=\d),(?=\d)", "", text)  # 30,00,000 -> 3000000
	text = re.sub(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)", " ", text)  # 3cr -> 3 cr, bhk2 -> bhk 2
	text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)  # a full stop that is not a decimal point
	text = re.sub(r"[^a-z0-9.ऀ-ॿ]+", " ", text)  # punctuation; Devanagari is kept
	return text.split()


def _plain_value(token):
	"""The value of a number token (a digit string or a number word), or None."""
	if _DIGITS.match(token):
		return Fraction(token)
	return _NUMBER_WORDS.get(token)


def _is_single_digit(token):
	value = _plain_value(token)
	return value is not None and value == int(value) and 0 <= value <= 9 and "." not in token


def _join_digit_runs(tokens):
	"""Three or more single digits in a row become one token: "nau aath saat" -> "987"."""
	out = []
	index = 0
	while index < len(tokens):
		end = index
		while end < len(tokens) and _is_single_digit(tokens[end]):
			end += 1
		if end - index >= _SPELLED_DIGIT_RUN:
			out.append("".join(str(int(_plain_value(t))) for t in tokens[index:end]))
			index = end
		else:
			out.append(tokens[index])
			index += 1
	return out


def _format(value):
	if value == int(value):
		return str(int(value))
	return format(float(value), "g")


def _amount_at(tokens, index):
	"""(value, end, kept): the amount that starts at tokens[index], where it ends, and the token to keep
	when it is one plain digit string. Adjacent plain numbers are not added ("ek 2" is 1 and 2), except
	after "hundred" ("ek sau pachaas" is 150)."""
	total = Fraction(0)
	current = None  # the plain number waiting for its scale word
	end = index
	while end < len(tokens):
		part = tokens[end]
		if part in _SCALES:
			if current is None:
				break
			if _SCALES[part] == 100:
				current *= 100
			else:
				total += current * _SCALES[part]
				current = None
		else:
			value = _plain_value(part)
			if value is None:
				break
			if current is None:
				current = value
			elif _SCALES.get(tokens[end - 1]) == 100:
				current += value
			else:
				break
		end += 1
	if current is not None:
		total += current
	kept = tokens[index] if end == index + 1 and _DIGITS.match(tokens[index]) else None
	return total, end, kept


def _amounts(tokens):
	"""Fold number words and scale words into digits, "do crore pachaas lakh" -> "25000000"."""
	out = []
	index = 0
	while index < len(tokens):
		if _plain_value(tokens[index]) is None:
			out.append(tokens[index])
			index += 1
			continue
		total, end, kept = _amount_at(tokens, index)
		out.append(kept or _format(total))
		index = end
	return out


def normalise(text):
	"""The list of normalised tokens in `text`."""
	return _amounts(_join_digit_runs(_tokens(text)))
