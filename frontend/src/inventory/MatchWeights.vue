<template>
	<SectionCard
		v-if="weights"
		title="Match score weights"
		help="How much each part counts when SellOS scores a home for a buyer (25 each by default), and how far outside a buyer's budget a home may be and still be suggested (10 percent by default)."
		data-testid="sellos-match-weights"
	>
		<div class="flex flex-wrap items-end gap-ui-sm">
			<FormField
				v-for="p in parts"
				:key="p.key"
				v-model="weights[p.key]"
				type="number"
				:label="p.label"
				class="w-40"
				:data-testid="`sellos-match-weight-${p.key}`"
			/>
			<FormField
				v-model="band"
				type="number"
				label="Budget band (percent)"
				class="w-48"
				data-testid="sellos-match-band"
			/>
			<AppButton type="button" data-testid="sellos-match-weights-save" @click="save">
				Save weights
			</AppButton>
		</div>
		<p
			v-if="error"
			role="alert"
			data-testid="sellos-match-weights-error"
			class="mt-ui-sm ui-text-error"
		>
			{{ error }}
		</p>
		<p
			v-if="notice"
			role="status"
			data-testid="sellos-match-weights-notice"
			class="mt-ui-sm ui-text-small"
		>
			{{ notice }}
		</p>
	</SectionCard>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";

import AppButton from "../components/AppButton.vue";
import FormField from "../components/FormField.vue";
import SectionCard from "../components/SectionCard.vue";
import { serverMessage } from "../crm/crmApi";
import { session } from "../session";
import { matchApi } from "./inventoryApi";

// The four weights of the match score. Only a Company Admin sees and saves them (SOS-P7-08).
const parts = [
	{ key: "budget", label: "Budget" },
	{ key: "configuration", label: "Configuration" },
	{ key: "locality", label: "Locality" },
	{ key: "property_type", label: "Property type" },
];
const weights = ref(null);
const band = ref(10); // percent above the buyer's budget to or below their budget from, 0 to 25 (SOS-AGENT-1)
const error = ref("");
const notice = ref("");

onMounted(async () => {
	if (!session.roles.includes("SellOS Company Admin")) return;
	try {
		const settings = await matchApi.settings();
		weights.value = reactive({ ...settings.weights });
		band.value = settings.budget_band;
	} catch (e) {
		error.value = serverMessage(e, "The weights could not be loaded.");
	}
});

async function save() {
	error.value = "";
	notice.value = "";
	try {
		const saved = await matchApi.saveSettings({
			...weights.value,
			budget_band_percent: band.value,
		});
		weights.value = reactive({ ...saved.weights });
		band.value = saved.budget_band;
		notice.value = "The weights are saved.";
	} catch (e) {
		error.value = serverMessage(e, "The weights could not be saved.");
	}
}
</script>
