<template>
	<PageTemplate data-testid="sellos-market-data-page">
		<template #header>
			<PageHeader
				title="Market data source"
				text="The LegiScore key, the credits it may spend and a run of searches. Nothing is spent without your confirmation."
				icon="lucide-database"
			/>
		</template>

		<div v-if="loadError" data-testid="sellos-market-data-error">
			<LoadError :message="loadError" @retry="load" />
		</div>
		<LoadingSkeleton v-else-if="!panel" />
		<div v-else class="space-y-ui-md">
			<SectionCard title="API key" data-testid="sellos-market-data-key-card">
				<p class="ui-text-secondary" data-testid="sellos-market-data-key-state">
					<template v-if="panel.key_set">
						Saved key:
						<span class="ui-text-strong" data-testid="sellos-market-data-key-masked">{{
							panel.key_masked
						}}</span>
					</template>
					<template v-else>No key is saved.</template>
				</p>
				<form class="mt-ui-sm space-y-ui-sm" @submit.prevent="saveKey">
					<FormField
						v-model="keyInput"
						type="password"
						label="New API key"
						hint="Leave blank to keep the saved key. The key is stored encrypted and is never shown again."
						autocomplete="off"
						data-testid="sellos-market-data-key-input"
					/>
					<AppButton
						type="submit"
						variant="primary"
						:disabled="!keyInput.trim()"
						data-testid="sellos-market-data-key-save"
						>Save key</AppButton
					>
				</form>
			</SectionCard>

			<SectionCard title="Credits" data-testid="sellos-market-data-credits-card">
				<FieldGrid>
					<ReadField
						label="Balance"
						:value="panel.balance === null ? 'Not read yet' : String(panel.balance)"
						data-testid="sellos-market-data-balance"
					/>
					<ReadField
						label="Spendable"
						:value="panel.spendable === null ? '' : String(panel.spendable)"
						data-testid="sellos-market-data-spendable"
					/>
					<ReadField
						label="Read at"
						:value="panel.balance_read_at || ''"
						data-testid="sellos-market-data-read-at"
					/>
					<ReadField
						label="Spent this month"
						:value="String(panel.month_spend)"
						data-testid="sellos-market-data-month-spend"
					/>
				</FieldGrid>
				<div class="mt-ui-sm">
					<AppButton
						:disabled="!panel.key_set || busy"
						data-testid="sellos-market-data-refresh"
						@click="refresh"
						>Read balance</AppButton
					>
				</div>
			</SectionCard>

			<SectionCard title="Spending limits" data-testid="sellos-market-data-limits-card">
				<form class="space-y-ui-sm" @submit.prevent="saveLimits">
					<FieldGrid>
						<FormField
							v-model="limits.monthly_budget"
							type="number"
							label="Monthly credit budget"
							data-testid="sellos-market-data-budget"
						/>
						<FormField
							v-model="limits.per_run_cap"
							type="number"
							label="Per run cap"
							data-testid="sellos-market-data-cap"
						/>
						<FormField
							v-model="limits.credits_per_search"
							type="number"
							label="Credits per search"
							hint="Used for the estimate before a run."
							data-testid="sellos-market-data-per-search"
						/>
					</FieldGrid>
					<AppButton
						type="submit"
						variant="primary"
						data-testid="sellos-market-data-limits-save"
						>Save limits</AppButton
					>
				</form>
			</SectionCard>

			<SectionCard title="Run searches" data-testid="sellos-market-data-run-card">
				<form class="space-y-ui-sm" @submit.prevent="askEstimate">
					<FieldGrid>
						<FormField
							v-model="search.district"
							label="District"
							data-testid="sellos-market-data-district"
						/>
						<FormField
							v-model="search.village"
							label="Village"
							data-testid="sellos-market-data-village"
						/>
						<FormField
							v-model="search.survey_number"
							label="Survey number"
							data-testid="sellos-market-data-survey"
						/>
						<FormField
							v-model="copies"
							type="number"
							label="Searches in this run"
							hint="The same search is run with survey numbers counted up from the one above."
							data-testid="sellos-market-data-count"
						/>
					</FieldGrid>
					<AppButton
						type="submit"
						variant="primary"
						:disabled="busy"
						data-testid="sellos-market-data-estimate"
						>Estimate run</AppButton
					>
				</form>
				<Notice
					v-if="refusal"
					class="mt-ui-sm"
					tone="danger"
					title="This run is refused"
					testid="sellos-market-data-refusal"
					>{{ refusal }}</Notice
				>
				<Notice
					v-if="doneText"
					class="mt-ui-sm"
					title="Run submitted"
					testid="sellos-market-data-done"
					>{{ doneText }}</Notice
				>
			</SectionCard>

			<DataTable
				title="Index II searches"
				:columns="index2Columns"
				:rows="index2Rows"
				:loading="!index2Loaded"
				:row-attrs="(r) => ({ 'data-coverage': r.coverage })"
				empty-title="No Index II searches yet"
				empty-text="Searches appear here once a run has been confirmed."
				empty-icon="lucide-file-search"
				testid="sellos-index2-list"
				row-testid="sellos-index2-row"
				empty-testid="sellos-index2-empty"
			>
				<template #cell-coverage="{ row: r }">
					<StatusBadge
						:tone="COVERAGE_TONE[r.coverage] || 'neutral'"
						:label="r.coverage || r.status"
						data-testid="sellos-index2-coverage"
					/>
				</template>
				<template #cell-follow_up="{ row: r }">
					<span class="ui-text-muted">{{ r.follow_up || "None" }}</span>
				</template>
			</DataTable>
		</div>

		<Dialog v-model="confirming" :options="{ title: 'Confirm the spend', size: 'md' }">
			<template #body-content>
				<div data-testid="sellos-market-data-confirm">
					<p class="ui-text-strong" data-testid="sellos-market-data-confirm-credits">
						This run is estimated at {{ estimated.credits }} credits.
					</p>
					<p class="ui-text-secondary">
						{{ estimated.new_searches }} new search(es);
						{{ estimated.already_made }} already made and not paid for again.
					</p>
					<div class="mt-ui-md flex justify-end gap-ui-sm">
						<AppButton
							data-testid="sellos-market-data-cancel"
							@click="confirming = false"
							>Cancel</AppButton
						>
						<AppButton
							variant="primary"
							:disabled="busy"
							data-testid="sellos-market-data-confirm-run"
							@click="confirmRun"
							>Spend {{ estimated.credits }} credits</AppButton
						>
					</div>
				</div>
			</template>
		</Dialog>
	</PageTemplate>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";
import { Dialog } from "frappe-ui";

import { marketDataApi } from "../control/marketDataApi";
import { serverMessage } from "../crm/crmApi";
import AppButton from "../components/AppButton.vue";
import DataTable from "../components/DataTable.vue";
import FieldGrid from "../components/FieldGrid.vue";
import FormField from "../components/FormField.vue";
import LoadError from "../components/LoadError.vue";
import LoadingSkeleton from "../components/LoadingSkeleton.vue";
import Notice from "../components/Notice.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTemplate from "../components/PageTemplate.vue";
import ReadField from "../components/ReadField.vue";
import SectionCard from "../components/SectionCard.vue";
import StatusBadge from "../components/StatusBadge.vue";

const panel = ref(null);
const loadError = ref("");
const busy = ref(false);
const keyInput = ref("");
const limits = reactive({ monthly_budget: "", per_run_cap: "", credits_per_search: "" });
const search = reactive({ district: "", village: "", survey_number: "" });
const copies = ref("1");
const refusal = ref("");
const doneText = ref("");
const confirming = ref(false);
const estimated = ref({ credits: 0, new_searches: 0, already_made: 0 });

function show(state) {
	panel.value = state;
	limits.monthly_budget = String(state.monthly_budget);
	limits.per_run_cap = String(state.per_run_cap);
	limits.credits_per_search = String(state.credits_per_search);
}

// SOS-P3-15: how far each Index II search got. A year that timed out says Not searched, never zero, and a
// search at the document cap says Truncated, never complete.
const COVERAGE_TONE = {
	Complete: "success",
	"No documents": "neutral",
	"Not searched": "warning",
	Truncated: "warning",
	"Awaiting OTP": "warning",
	Failed: "danger",
};
const index2Columns = [
	{ key: "building", label: "Building", primary: true, sortable: true },
	{ key: "cts_number", label: "CTS number" },
	{ key: "year", label: "Year", sortable: true },
	{ key: "coverage", label: "Coverage", sortable: true },
	{ key: "documents_found", label: "Documents" },
	{ key: "follow_up", label: "Next step" },
];
const index2Rows = ref([]);
const index2Loaded = ref(false);

async function loadIndex2() {
	try {
		index2Rows.value = await marketDataApi.index2();
	} catch (error) {
		index2Rows.value = [];
	}
	index2Loaded.value = true;
}

async function load() {
	loadError.value = "";
	try {
		show(await marketDataApi.panel());
	} catch (error) {
		loadError.value = serverMessage(error, "The market data panel could not be loaded.");
	}
	await loadIndex2();
}

// Run an action, showing the server's reason in the refusal notice when it fails.
async function act(fn) {
	busy.value = true;
	refusal.value = "";
	doneText.value = "";
	try {
		return await fn();
	} catch (error) {
		refusal.value = serverMessage(error, "That did not work. Try again.");
		return null;
	} finally {
		busy.value = false;
	}
}

async function saveKey() {
	const state = await act(() => marketDataApi.save({ api_key: keyInput.value.trim() }));
	if (state) {
		keyInput.value = "";
		show(state);
	}
}
const saveLimits = async () => {
	const state = await act(() => marketDataApi.save({ ...limits }));
	if (state) show(state);
};
const refresh = async () => {
	const state = await act(() => marketDataApi.refresh());
	if (state) show(state);
};

function searches() {
	const count = Math.min(Math.max(parseInt(copies.value, 10) || 1, 1), 50);
	const first = parseInt(search.survey_number, 10);
	return Array.from({ length: count }, (_, i) => ({
		district: search.district,
		village: search.village,
		survey_number: Number.isNaN(first) ? search.survey_number : String(first + i),
	}));
}

async function askEstimate() {
	const got = await act(() => marketDataApi.estimate(searches()));
	if (!got) return;
	if (got.refused) {
		refusal.value = got.reason;
		return;
	}
	estimated.value = got;
	confirming.value = true;
}

async function confirmRun() {
	const done = await act(() => marketDataApi.run(searches(), estimated.value.credits));
	confirming.value = false;
	if (done) {
		show(done.state);
		doneText.value = `${done.submitted} search(es) submitted, ${done.credits} credits.`;
	}
}

onMounted(load);
</script>
