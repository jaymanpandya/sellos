// Support file for the walkthroughs. The guard comes first: nothing else loads on a host it refuses.
import { cleanScreen } from "./clean_screen";
import { installGuard } from "./guard";

installGuard();
cleanScreen();

// The app's own console noise must not stop a film. A walkthrough asserts the screen on every beat,
// so a page that is really broken still fails at the beat that needs it.
Cypress.on("uncaught:exception", (error) => {
	return !/ResizeObserver loop/.test(String(error && error.message));
});
