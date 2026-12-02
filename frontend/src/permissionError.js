// A permission error is a final answer, not a fault to retry. The server (or serverMessage) words it as
// one of these, and LoadError shows a plain no access message for it, with no Try again link. Only a
// network or server error offers a retry.
export const PERMISSION_MESSAGE = "You do not have permission to do this.";

const PERMISSION_WORDS =
	/(do not|don't|does not) have (permission|access)|not permitted|no permission|permission denied|not allowed to/i;

export function isPermissionMessage(text) {
	return PERMISSION_WORDS.test(String(text || ""));
}
