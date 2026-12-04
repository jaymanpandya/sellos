<template>
	<Badge
		:theme="BADGE_THEME[tone] || 'gray'"
		variant="subtle"
		size="lg"
		:class="['!rounded-round', tone === 'danger' ? 'ui-pill-flash' : '']"
		v-bind="$attrs"
	>
		<template v-if="icon" #prefix>
			<span
				:class="toneIcon(tone)"
				class="icon-inherit size-3.5 shrink-0"
				aria-hidden="true"
			/>
		</template>
		<slot>{{ label }}</slot>
	</Badge>
</template>

<script setup>
// PAMAA's StatusPill on a frappe-ui Badge: the word and an icon, never colour alone (SOS-UI-2B).
import { Badge } from "frappe-ui";

import { BADGE_THEME, toneIcon } from "../toneIcons";

defineOptions({ inheritAttrs: false });
defineProps({
	label: { type: String, default: "" },
	// success, warning, danger, info or neutral
	tone: { type: String, default: "neutral" },
	// The tone's icon. A pill whose word says it all (Yes, No) may leave it out (SOS-FIX-LISTS).
	icon: { type: Boolean, default: true },
});
</script>
