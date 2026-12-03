<template>
	<PageTemplate data-testid="sellos-flows-page">
		<template #header>
			<PageHeader
				title="WhatsApp flows"
				text="Each flow is a conversation your WhatsApp number can have. Draw it step by step. Saving writes a draft, and a draft never runs."
				icon="lucide-workflow"
			>
				<AppButton
					type="button"
					data-testid="sellos-flow-starters-open"
					@click="router.push('/crm/flows/starters')"
				>
					Starter workflows
				</AppButton>
				<AppButton
					v-if="isAdmin"
					type="button"
					data-testid="sellos-flow-runs-open"
					@click="router.push('/crm/flows/runs')"
				>
					Run log
				</AppButton>
				<AppButton
					v-if="isAdmin"
					type="button"
					variant="primary"
					data-testid="sellos-flow-new"
					@click="creating = true"
				>
					<template #prefix
						><span class="lucide-plus icon-inherit size-4" aria-hidden="true"
					/></template>
					New flow
				</AppButton>
			</PageHeader>
		</template>

		<div v-if="loadError" data-testid="sellos-flows-load-error">
			<LoadError :message="loadError" @retry="load" />
		</div>
		<DataTable
			v-else
			title="All flows"
			caption="WhatsApp flows"
			:columns="columns"
			:rows="rows"
			:loading="!loaded"
			loading-label="Loading flows."
			:row-to="(row) => `/crm/flows/${row.name}`"
			:row-name="(row) => row.flow_name"
			:row-attrs="(row) => ({ 'data-flow-name': row.flow_name })"
			empty-title="No flows yet"
			:empty-text="
				isAdmin
					? 'Make the first flow to draw it.'
					: 'Your company has not made a flow yet.'
			"
			empty-icon="lucide-workflow"
			testid="sellos-flow-list"
			row-testid="sellos-flow-row"
			loading-testid="sellos-flow-loading"
			empty-testid="sellos-flow-empty"
		>
			<template #cell-status="{ row }">
				<StatusBadge
					:label="row.archived ? 'Archived' : row.status"
					:tone="row.status === 'Published' && !row.archived ? 'success' : 'neutral'"
				/>
			</template>
			<template #cell-published_number="{ row }">
				{{ row.published_number ? `Version ${row.published_number}` : "None yet" }}
			</template>
		</DataTable>

		<FormDrawer
			:open="creating"
			title="New flow"
			text="Give it a name. It starts with its trigger, and you draw the rest."
			submit-label="Make the flow"
			:busy="saving"
			testid="sellos-flow-form"
			submit-testid="sellos-flow-create"
			@close="creating = false"
			@submit="create"
		>
			<FormSection title="Flow">
				<FormField
					v-model="form.name"
					label="Name"
					required
					data-testid="sellos-flow-name"
				/>
				<FormField
					v-model="form.description"
					type="textarea"
					label="What it is for"
					data-testid="sellos-flow-description"
				/>
				<p
					v-if="error"
					role="alert"
					class="ui-text-error"
					data-testid="sellos-flow-form-error"
				>
					{{ error }}
				</p>
			</FormSection>
		</FormDrawer>
	</PageTemplate>
</template>

<script setup>
// The Flows list (SOS-WA-4). A Company Admin makes flows and opens them to edit; a Sales Manager sees the list
// and opens a flow read only. An Agent never reaches this page (no menu entry, and the methods refuse).
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import AppButton from "../components/AppButton.vue";
import DataTable from "../components/DataTable.vue";
import FormDrawer from "../components/FormDrawer.vue";
import FormField from "../components/FormField.vue";
import FormSection from "../components/FormSection.vue";
import LoadError from "../components/LoadError.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTemplate from "../components/PageTemplate.vue";
import StatusBadge from "../components/StatusBadge.vue";
import { serverMessage } from "../crm/crmApi";
import { session } from "../session";
import { flowsApi } from "../whatsapp/flowsApi";

const router = useRouter();
const isAdmin = computed(() => session.roles.includes("SellOS Company Admin"));
const rows = ref([]);
const loaded = ref(false);
const loadError = ref("");
const creating = ref(false);
const saving = ref(false);
const error = ref("");
const form = reactive({ name: "", description: "" });

const columns = [
	{ key: "flow_name", label: "Flow", primary: true, sortable: true },
	{ key: "description", label: "What it is for" },
	{ key: "status", label: "Status", sortable: true },
	{
		key: "published_number",
		label: "Published version",
		sortValue: (f) => f.published_number || 0,
	},
];

async function load() {
	loadError.value = "";
	try {
		rows.value = await flowsApi.list();
	} catch (e) {
		loadError.value = serverMessage(e, "The flows could not be loaded.");
	}
	loaded.value = true;
}

async function create() {
	error.value = "";
	if (!form.name.trim()) {
		error.value = "A flow needs a name.";
		return;
	}
	saving.value = true;
	try {
		const flow = await flowsApi.create(form.name.trim(), form.description.trim());
		creating.value = false;
		form.name = "";
		form.description = "";
		router.push(`/crm/flows/${flow.name}`);
	} catch (e) {
		error.value = serverMessage(e, "The flow could not be made.");
	} finally {
		saving.value = false;
	}
}

onMounted(load);
</script>
