import { apiRequest } from "../api";

// The agent assistant (SOS-P3-10). One whitelisted method: the server builds the answer from query tools only,
// lists the records behind it, and logs the question.
export const assistantApi = {
	ask: (question) =>
		apiRequest({
			url: "/api/method/sellos.intel.assistant.ask_assistant",
			method: "POST",
			params: { question },
		}),
};
