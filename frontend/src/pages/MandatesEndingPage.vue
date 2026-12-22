<template>
	<PageTemplate data-testid="sellos-mandates-ending-page">
		<template #header>
			<PageHeader
				title="Mandates ending"
				text="Signed mandates that end in the next 30 days, and those that have ended. Renew one with its new signed document before the listing is lost."
				icon="lucide-calendar-clock"
			/>
		</template>

		<template v-if="!loadError" #filters>
			<FilterBar
				hide-search
				:active="Boolean(agent)"
				:chips="chips"
				data-testid="sellos-ending-filters"
				clear-testid="sellos-ending-filter-clear"
				@clear="agent = ''"
				@remove-chip="agent = ''"
			>
				<FormField
					v-model="agent"
					compact
					type="select"
					label="Agent"
					:options="agentOptions"
					data-testid="sellos-ending-filter-agent"
				/>
			</FilterBar>
		</template>

		<p
			v-if="notice"
			role="status"
			class="mb-ui-md ui-text-small"
			data-testid="sellos-ending-notice"
		>
			{{ notice }}
		</p>
		<LoadError
			v-if="loadError"
			:message="loadError"
			class="mb-ui-md"
			data-testid="sellos-ending-load-error"
			@retry="load"
		/>

		<DataTable
			v-if="!loadError"
			title="Ending or ended"
			caption="Mandates ending"
			:columns="columns"
			:rows="shown"
			:actions="rowActions"
			:row-to="(row) => `/crm/mandates/${row.name}`"
			:loading="!loaded"
			loading-label="Loading mandates."
			:row-name="(row) => row.client_name || row.lead_title"
			:row-attrs="rowAttrs"
			empty-title="No mandate is ending"
			empty-text="No signed mandate ends in the next 30 days, and none has ended."
			empty-icon="lucide-calendar-clock"
			testid="sellos-ending-list"
			row-testid="sellos-ending-row"
			loading-testid="sellos-ending-loading"
			empty-testid="sellos-ending-empty"
		>
			<template #cell-lead_title="{ row }">
				<NameCell
					:name="row.client_name || row.lead_title"
					:identifier="row.seller_phone"
					:detail="row.seller_city"
				/>
			</template>
			<template #cell-ends_on="{ row }">
				<CellText :value="formatDate(row.ends_on)" />
				<CellText :value="leftText(row)" muted />
			</template>
			<template #cell-expiry_status="{ row }">
				<StatusBadge
					:tone="row.expiry_status === 'Expired' ? 'danger' : 'warning'"
					:label="row.expiry_status"
					data-testid="sellos-ending-status"
				/>
			</template>
			<template #cell-agent_name="{ row }">
				<CellText :value="row.agent_name" />
			</template>
		</DataTable>

		<!-- Renewing is a drawer opened from the row menu: a new end date and the new signed document. -->
		<FormDrawer
			:open="Boolean(renewing)"
			:title="
				renewing
					? `Renew the mandate for ${renewing.client_name || renewing.lead_title}`
					: 'Renew'
			"
			text="Record the new end date and attach the new signed document. The earlier terms and documents are kept. The seller is not messaged."
			submit-label="Renew mandate"
			testid="sellos-renew-form"
			submit-testid="sellos-renew-save"
			@close="closeRenew"
			@submit="renew"
		>
			<FormSection title="Renewal">
				<FormField
					v-model="newEnd"
					type="date"
					label="New end date"
					required
					:hint="renewing ? `It now ends on ${formatDate(renewing.ends_on)}.` : ''"
					data-testid="sellos-renew-end-date"
				/>
				<p
					v-if="dateError"
					role="alert"
					data-testid="sellos-renew-date-error"
					class="ui-text-error"
				>
					{{ dateError }}
				</p>
				<FileField
					label="New signed document"
					accept=".pdf,.png,.jpg,.jpeg"
					required
					:hint="`A ${fileTypes} file of up to ${fileLimit} MB.`"
					data-testid="sellos-renew-file"
					@change="chosen"
				/>
				<p
					v-if="fileError"
					role="alert"
					data-testid="sellos-renew-file-error"
					class="ui-text-error"
				>
					{{ fileError }}
				</p>
			</FormSection>
			<p v-if="error" role="alert" data-testid="sellos-renew-error" class="ui-text-error">
				{{ error }}
			</p>
		</FormDrawer>
	</PageTemplate>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";

import CellText from "../components/CellText.vue";
import DataTable from "../components/DataTable.vue";
import FileField from "../components/FileField.vue";
import FilterBar from "../components/FilterBar.vue";
import FormDrawer from "../components/FormDrawer.vue";
import FormField from "../components/FormField.vue";
import FormSection from "../components/FormSection.vue";
import LoadError from "../components/LoadError.vue";
import NameCell from "../components/NameCell.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTemplate from "../components/PageTemplate.vue";
import StatusBadge from "../components/StatusBadge.vue";
import { readFileBase64 } from "../company/partnersApi";
import { serverMessage } from "../crm/crmApi";
import { mandateApi } from "../crm/mandatesApi";
import { formatDate } from "../format";

// Mandates ending (SOS-P7-11). The server decides which mandates are Expiring or Expired and renews them; the
// page lists what it is sent and reads the list back after every renewal.
const router = useRouter();
const mandates = ref([]);
const agents = ref([]);
const fileTypes = ref("PDF, PNG or JPG");
const fileLimit = ref(5);
const agent = ref("");
const loaded = ref(false);
const loadError = ref("");
const error = ref("");
const notice = ref("");
const renewing = ref(null);
const newEnd = ref("");
const file = ref(null);

const agentOptions = computed(() => [
	{ label: "All agents", value: "" },
	...agents.value.map((a) => ({ label: a.label, value: a.value })),
]);
const chips = computed(() => {
	const chosen = agents.value.find((a) => a.value === agent.value);
	return chosen ? [{ key: "agent", label: `Agent: ${chosen.label}` }] : [];
});
const shown = computed(() =>
	mandates.value.filter((m) => !agent.value || m.agent === agent.value)
);
const columns = [
	{ key: "lead_title", label: "Seller", primary: true, sortable: true, class: "w-[14rem]" },
	{ key: "ends_on", label: "Ends on", sortable: true },
	{ key: "expiry_status", label: "Status", sortable: true },
	{ key: "agent_name", label: "Agent", sortable: true },
];
const rowAttrs = (m) => ({
	"data-title": m.client_name || m.lead_title,
	"data-expiry": m.expiry_status,
});
const rowActions = (m) => [
	{ label: "Renew", onClick: () => openRenew(m) },
	{ label: "Open mandate", onClick: () => router.push(`/crm/mandates/${m.name}`) },
];
const leftText = (m) =>
	m.days_left < 0
		? `ended ${-m.days_left} days ago`
		: m.days_left === 0
			? "ends today"
			: `${m.days_left} days left`;

const dateError = ref("");
const fileError = ref("");
const FILE_ENDINGS = [".pdf", ".png", ".jpg", ".jpeg"];

// What can be told before anything is sent, each reason beside its own field (F30).
function checkBeforeSending() {
	dateError.value = "";
	fileError.value = "";
	if (!newEnd.value) dateError.value = "Enter the new end date.";
	else if (renewing.value && newEnd.value <= String(renewing.value.ends_on).slice(0, 10))
		dateError.value = `The new end date must be after the current one, ${formatDate(
			renewing.value.ends_on
		)}.`;
	const f = file.value;
	if (!f) fileError.value = "Attach the new signed document.";
	else if (!FILE_ENDINGS.some((e) => f.name.toLowerCase().endsWith(e)))
		fileError.value = `The file must be a PDF, PNG or JPG file. This one is called ${f.name}.`;
	else if (f.size > fileLimit.value * 1024 * 1024)
		fileError.value = `A file can be up to ${fileLimit.value} MB. This one is ${(
			f.size /
			1024 /
			1024
		).toFixed(1)} MB.`;
	else if (f.size === 0)
		fileError.value = "The file is empty. Choose the signed document again.";
	return !dateError.value && !fileError.value;
}

// A reason the server gave goes beside the field it is about; one that names neither stays at the bottom.
function placeServerReason(reason) {
	if (/end date|date/i.test(reason)) dateError.value = reason;
	else if (/file|pdf|png|jpg|document|mb/i.test(reason)) fileError.value = reason;
	else error.value = reason;
}

function openRenew(m) {
	dateError.value = "";
	fileError.value = "";
	error.value = "";
	newEnd.value = "";
	file.value = null;
	renewing.value = m;
}
function closeRenew() {
	dateError.value = "";
	fileError.value = "";
	renewing.value = null;
	error.value = "";
}
function chosen(event) {
	fileError.value = "";
	file.value = event.target.files?.[0] || null;
}

async function load() {
	loadError.value = "";
	try {
		const result = await mandateApi.ending();
		mandates.value = result.mandates;
		agents.value = result.agents;
		fileTypes.value = result.file_types;
		fileLimit.value = result.file_limit_mb;
	} catch (e) {
		loadError.value = serverMessage(e, "The mandates could not be loaded.");
	} finally {
		loaded.value = true;
	}
}

async function renew() {
	error.value = "";
	if (!checkBeforeSending()) return;
	try {
		const content = await readFileBase64(file.value);
		await mandateApi.renew(renewing.value.name, newEnd.value, file.value.name, content);
		renewing.value = null;
		notice.value = "The mandate is renewed.";
		await load();
	} catch (e) {
		placeServerReason(
			serverMessage(
				e,
				"The mandate could not be renewed. Check the date and the file, then try again."
			)
		);
	}
}

onMounted(load);
</script>
