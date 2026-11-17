// PAMAA look for SellOS (SOS-UI-1). Values are read from ~/iespl-bench/apps/pamaa_erp/frontend/src/tokens.js
// and its index.css. docs/UI_STYLE.md explains each one. Nothing imports this file yet:
// SOS-UI-2 wires it into tailwind.config.js and the global CSS, and replaces theme/tokens.js.

export const fontFamily = {
	sans: ["Inter", "InterVar", "system-ui", '"Segoe UI"', "sans-serif"],
};

// The brand is indigo. A company brand colour may replace `brand` and `brand2` at run time.
export const colors = {
	page: "#F4F5F7", // page background
	ink: "#1D222B", // text and strong borders
	body: "#3F4A5C", // secondary text, field labels
	muted: "#525F78", // small print, table headings, breadcrumb
	line: "#DDE2EC", // card and top bar borders
	lineSoft: "#EBEEF4", // table row lines
	field: "#8A96AD", // input borders
	subtle: "#EEF1F6", // locked or switched off areas
	faint: "#F8F9FB", // quiet boxes
	card: "#FFFFFF",
	brand: "#323CE9", // buttons, links, active menu item, top accent bar
	brand2: "#5962ED", // second stop of the brand gradient
	brandSoft: "#F0F1FE", // hover and selected backgrounds
	danger: "#B42318", // required mark, error text
};

// Status colours. Each has ink (text), bg (fill) and line (border), and always a word and an icon.
export const status = {
	success: { ink: "#08724E", bg: "#ECFAF5", line: "#9FE5CD" },
	warn: { ink: "#8A4B00", bg: "#FEF8ED", line: "#F5D48A" },
	danger: { ink: "#BE3910", bg: "#FEF0EC", line: "#F8B5A1" },
	neutral: { ink: "#3F4A5C", bg: "#F0F3F9", line: "#D5DBE6" },
	info: { ink: "#1E248B", bg: "#F3F4FF", line: "#ABB1F6" },
};

export const gradients = {
	brand: "linear-gradient(135deg, #323CE9 0%, #4650EC 100%)",
	empty: "linear-gradient(135deg, #FAFBFD 0%, #EEF1F8 100%)",
};

// PAMAA sets the root size to 17px, so its rem values are a little larger than the Tailwind defaults.
// SellOS keeps pixels here so the numbers match the sign in page and the guide.
export const typography = {
	title: ["24px", { lineHeight: "1.25", fontWeight: "600" }],
	heading: ["13px", { lineHeight: "1.4", letterSpacing: "0.06em", fontWeight: "600" }], // uppercase section heading
	body: ["14px", { lineHeight: "1.5" }], // inputs, buttons, table cells
	small: ["13px", { lineHeight: "1.25rem" }], // labels, small print
	brand: ["16px", { lineHeight: "1.5", letterSpacing: "0.08em", fontWeight: "600" }], // PAMAA word mark
};

// Spacing in px, on a 4px grid. `control` is the height of an input.
export const spacing = {
	"ui-1": "4px",
	"ui-2": "8px",
	"ui-3": "12px",
	"ui-4": "16px",
	"ui-5": "20px",
	"ui-6": "24px",
	"ui-8": "32px",
	"ui-control": "34px", // inputs on the sign in page
	"ui-touch": "44px", // buttons and menu rows inside the app, so they are easy to tap
	"ui-sidebar": "240px", // sidebar width
	"ui-topbar": "61px", // top bar height
};

export const radius = {
	card: "14px",
	control: "8px", // inputs on the sign in page (PAMAA buttons and menu rows inside the app use 10px)
	button: "10px",
	pill: "9999px",
	tile: "10px", // the brand tile in the sidebar; 12px on the sign in page
};

export const shadows = {
	card: "0 1px 2px rgba(17, 24, 39, 0.04), 0 6px 20px -8px rgba(17, 24, 39, 0.10)",
	lift: "0 2px 4px rgba(17, 24, 39, 0.05), 0 14px 32px -12px rgba(17, 24, 39, 0.18)",
	button: "0 1px 2px rgba(30, 36, 139, 0.25), 0 4px 12px -4px rgba(50, 60, 233, 0.4)",
};

export const motion = {
	fast: "120ms",
	base: "180ms",
	slow: "250ms",
	ease: "cubic-bezier(0.16, 1, 0.3, 1)",
};

// CSS variables for :root, for the same values.
export function cssVariables() {
	const vars = {};
	for (const [k, v] of Object.entries(colors)) vars[`--ui-${k}`] = v;
	for (const [tone, v] of Object.entries(status)) {
		for (const [part, value] of Object.entries(v)) vars[`--ui-${tone}-${part}`] = value;
	}
	for (const [k, v] of Object.entries(shadows)) vars[`--ui-shadow-${k}`] = v;
	for (const [k, v] of Object.entries(radius)) vars[`--ui-radius-${k}`] = v;
	return vars;
}
