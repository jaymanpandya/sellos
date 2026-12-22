// The browser's own form messages ("Please match the requested format.", "Please fill out this field.") are
// replaced by the product's words, in every form of the web app (B3). A message is set when a field is found
// invalid and cleared as soon as the person types, so the field can be checked again.
export function plainMessage(field) {
	const v = field.validity;
	const label = (field.getAttribute("aria-label") || field.name || "").trim();
	if (v.valueMissing) return "Fill in this field.";
	if (v.typeMismatch && field.type === "email")
		return "Enter a valid email address, like name@example.com.";
	if (v.typeMismatch && field.type === "url")
		return "Enter a full web address, starting with https://.";
	if (v.patternMismatch)
		return field.title || "Check what you typed. It is not in the format this field needs.";
	if (v.tooShort) return `Use at least ${field.minLength} characters.`;
	if (v.tooLong) return `Use at most ${field.maxLength} characters.`;
	if (v.rangeUnderflow) return `Enter ${field.min} or more.`;
	if (v.rangeOverflow) return `Enter ${field.max} or less.`;
	if (v.badInput) return label ? `Enter a valid value for ${label}.` : "Enter a valid value.";
	return "Check this field.";
}

export function installPlainMessages(doc = document) {
	doc.addEventListener(
		"invalid",
		(event) => {
			const field = event.target;
			if (!field?.setCustomValidity) return;
			field.setCustomValidity("");
			field.setCustomValidity(plainMessage(field));
		},
		true
	);
	doc.addEventListener(
		"input",
		(event) => event.target?.setCustomValidity && event.target.setCustomValidity(""),
		true
	);
}
