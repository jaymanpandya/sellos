<template>
	<PageTemplate data-testid="sellos-flow-runs-page">
		<template #header>
			<PageHeader
				title="WhatsApp flow runs"
				text="What each flow did in a conversation, step by step. This log is read only and nothing in it is deleted."
				icon="lucide-history"
			/>
		</template>

		<Notice
			v-if="!isAdmin"
			title="Only a Company Admin reads the run log"
			testid="sellos-flow-runs-denied"
		>
			Ask your Company Admin if you need to see what a flow did.
		</Notice>

		<template v-else>
			<FilterBar hide-search search-label="Filter the runs" @apply="load">
				<FormField
					v-model="filters.flow"
					type="select"
					label="Flow"
					:options="flowChoices"
					data-testid="sellos-flow-runs-filter-flow"
				/>
				<FormField
					v-model="filters.test"
					type="select"
					label="Kind"
					:options="kindChoices"
					data-testid="sellos-flow-runs-filter-test"
				/>
				<FormField
					v-model="filters.lead"
					label="Lead (its reference)"
					data-testid="sellos-flow-runs-filter-lead"
				/>
				<AppButton type="submit" variant="primary" data-testid="sellos-flow-runs-apply">
					Show runs
				</AppButton>
			</FilterBar>

			<div v-if="loadError" data-testid="sellos-flow-runs-load-error">
				<LoadError :message="loadError" @retry="load" />
			</div>
			<DataTable
				v-else
				title="Runs"
				caption="Flow runs, newest first"
				:columns="columns"
				:rows="runs"
				:loading="!loaded"
				loading-label="Loading runs."
				empty-title="No runs"
				empty-text="No conversation has run a flow that matches these filters."
				empty-icon="lucide-history"
				testid="sellos-flow-run-list"
				row-testid="sellos-flow-run-row"
				empty-testid="sellos-flow-runs-empty"
				:row-to="rowTo"
				:row-name="(row) => `Run ${row.name}`"
				:row-attrs="(row) => ({ 'data-run': row.name, 'data-test': row.is_test })"
			>
				<template #cell-kind="{ row }">
					<StatusBadge
						:label="row.is_test ? 'Test' : 'Real'"
						:tone="row.is_test ? 'info' : 'neutral'"
					/>
				</template>
				<template #cell-version_number="{ row }"
					>Version {{ row.version_number }}</template
				>
				<template #cell-started_on="{ row }">{{
					formatDateTime(row.started_on)
				}}</template>
				<template #cell-lead_name="{ row }">
					{{ row.lead_name || "No lead (a test)" }}
					<span v-if="row.phone" class="ui-text-small">{{ row.phone }}</span>
				</template>
			</DataTable>

			<SectionCard
				v-if="run"
				:title="`Run ${run.name}`"
				:help="`${run.flow_name}, version ${run.version_number}. ${
					run.is_test ? 'A test run.' : 'A real conversation.'
				}`"
				class="mt-ui-md"
				data-testid="sellos-flow-run"
			>
				<p class="ui-text-strong" data-testid="sellos-flow-run-state">
					{{ run.state
					}}<span v-if="run.failure_reason">: {{ run.failure_reason }}</span>
				</p>
				<p v-if="run.lead" class="ui-text-small" data-testid="sellos-flow-run-lead">
					Lead {{ run.lead_name }}, phone {{ run.phone }}.
					<router-link :to="`/crm/leads/${run.lead}`" class="ui-link"
						>Open the lead</router-link
					>
				</p>
				<Notice
					v-if="run.warnings && run.warnings.length"
					tone="warning"
					title="Published with these warnings"
					testid="sellos-flow-run-warnings"
				>
					<ul>
						<li v-for="w in run.warnings" :key="w.text">{{ w.text }}</li>
					</ul>
				</Notice>
				<ol class="mt-ui-sm space-y-ui-sm" data-testid="sellos-flow-run-steps">
					<li
						v-for="(e, i) in run.events"
						:key="i"
						:data-rule="e.rule || ''"
						:data-result="e.result"
						data-testid="sellos-flow-run-step"
					>
						<span class="ui-text-strong">{{ e.step }} ({{ e.step_type }})</span>
						<StatusBadge :label="e.result" :tone="toneOf(e)" class="ml-2" />
						<span
							v-if="e.rule"
							class="ui-text-small"
							data-testid="sellos-flow-run-rule"
						>
							Rule: {{ ruleLabel(e.rule) }}.
						</span>
						<span class="ui-text-secondary block">{{ e.detail }}</span>
						<span
							v-if="e.ai_label || e.ai_outcome"
							class="ui-text-small block"
							data-testid="sellos-flow-run-ai"
						>
							AI step: label {{ e.ai_label || "none" }}, {{ e.ai_outcome }}.
						</span>
					</li>
				</ol>
			</SectionCard>
		</template>
	</PageTemplate>
</template>

<script setup>
// The run log (SOS-WA-7): the runs of every flow, filterable by flow, by lead and by Test or real, and each run's
// steps in order with every refusal and its reason. Read only: nothing here changes or deletes a run. The server
// masks phone numbers for anyone but a Company Admin; the page shows what it is given.
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute } from "vue-router";

import AppButton from "../components/AppButton.vue";
import DataTable from "../components/DataTable.vue";
import FilterBar from "../components/FilterBar.vue";
import FormField from "../components/FormField.vue";
import LoadError from "../components/LoadError.vue";
import Notice from "../components/Notice.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTemplate from "../components/PageTemplate.vue";
import SectionCard from "../components/SectionCard.vue";
import StatusBadge from "../components/StatusBadge.vue";
import { serverMessage } from "../crm/crmApi";
import { formatDateTime } from "../format";
import { session } from "../session";
import { flowsApi } from "../whatsapp/flowsApi";

const RULES = {
	stop: "STOP",
	window: "the 24 hour window",
	rate: "rate limit",
	loop: "loop protection",
	calling_hours: "calling hours",
	do_not_call: "do not call",
	kill_switch: "kill switch",
	ai: "the AI step",
};
const ruleLabel = (rule) => RULES[rule] || rule;
const toneOf = (e) =>
	["Refused", "Failed", "Stopped"].includes(e.result)
		? "warning"
		: e.result === "Done"
		? "success"
		: "neutral";

const route = useRoute();
const isAdmin = computed(() => session.roles.includes("SellOS Company Admin"));
const filters = reactive({
	flow: String(route.query.flow || ""),
	lead: String(route.query.lead || ""),
	test: String(route.query.test || "0"),
});
const kindChoices = [
	{ label: "Real conversations", value: "0" },
	{ label: "Test runs", value: "1" },
	{ label: "Both", value: "any" },
];
const flows = ref([]);
const flowChoices = computed(() => [
	{ label: "All flows", value: "" },
	...flows.value.map((f) => ({ label: f.flow_name, value: f.name })),
]);
const columns = [
	{ key: "started_on", label: "Started", primary: true },
	{ key: "flow_name", label: "Flow" },
	{ key: "version_number", label: "Version" },
	{ key: "kind", label: "Kind" },
	{ key: "lead_name", label: "Lead" },
	{ key: "state", label: "State" },
];
const runs = ref([]);
const run = ref(null);
const loaded = ref(false);
const loadError = ref("");

async function load() {
	loadError.value = "";
	run.value = null;
	try {
		runs.value = await flowsApi.runs({
			flow: filters.flow || undefined,
			lead: filters.lead || undefined,
			test: filters.test,
		});
	} catch (e) {
		loadError.value = serverMessage(e, "The runs could not be loaded.");
	} finally {
		loaded.value = true;
	}
}

// A row opens its steps below the list. The filters stay in the address, so a lead's link and a reload work.
const rowTo = (row) => ({ path: "/crm/flows/runs", query: { ...query(), run: row.name } });
const query = () =>
	Object.fromEntries(
		Object.entries({ flow: filters.flow, lead: filters.lead, test: filters.test }).filter(
			([, v]) => v
		)
	);

async function open(name) {
	try {
		run.value = await flowsApi.run(name);
	} catch (e) {
		loadError.value = serverMessage(e, "That run could not be loaded.");
	}
}

watch(
	() => route.query.run,
	(name) => (name ? open(String(name)) : (run.value = null))
);

onMounted(async () => {
	if (!isAdmin.value) {
		loaded.value = true;
		return;
	}
	try {
		flows.value = await flowsApi.list();
	} catch {
		flows.value = [];
	}
	await load();
	if (route.query.run) await open(String(route.query.run));
});
</script>
