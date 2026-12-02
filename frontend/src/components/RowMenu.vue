<template>
	<Dropdown :options="menuOptions" placement="left" data-testid="sellos-row-menu">
		<template #default>
			<button
				type="button"
				class="inline-flex min-h-touch min-w-touch items-center justify-center rounded-control text-ink-muted hover:bg-brand-soft"
				:aria-label="label"
				aria-haspopup="menu"
				data-testid="sellos-row-menu-button"
			>
				<span class="lucide-ellipsis-vertical icon-inherit size-4" aria-hidden="true" />
			</button>
		</template>
	</Dropdown>
</template>

<script setup>
// The row action menu of a DataTable: a kebab button that opens frappe-ui's Dropdown (one radius, the
// shared shadow). `options` is [{ label, icon, onClick, onSelect }]. `onSelect` is optional and runs at once,
// when the item is chosen, for state that must change before the deferred `onClick` runs (a page clears the
// records it showed for another row, so nothing stale is on screen, or clickable, while the next load starts).
import { computed } from "vue";
import { Dropdown } from "frappe-ui";

const props = defineProps({
	options: { type: Array, default: () => [] },
	label: { type: String, default: "Row actions" },
});

// An action runs once the menu has closed (the SOS-P7-01 partner firms spec flake). frappe-ui calls onClick
// inside the menu's select event, while the menu still holds `pointer-events: none` on the body. A drawer
// opened from there can be left under that lock, and nothing in it can be clicked. So wait for the real
// condition, the body released, and give up after a second so an action can never be lost.
const BODY_RELEASE_LIMIT_MS = 1000;
function afterMenuCloses(option, ...args) {
	if (typeof option.onSelect === "function") option.onSelect(...args);
	const action = option.onClick;
	const started = performance.now();
	const tick = () => {
		const locked = document.body.style.pointerEvents === "none";
		if (locked && performance.now() - started < BODY_RELEASE_LIMIT_MS) {
			requestAnimationFrame(tick);
			return;
		}
		action(...args);
	};
	requestAnimationFrame(tick);
}
const menuOptions = computed(() =>
	props.options.map((option) =>
		typeof option.onClick === "function"
			? { ...option, onClick: (...args) => afterMenuCloses(option, ...args) }
			: option
	)
);
</script>
