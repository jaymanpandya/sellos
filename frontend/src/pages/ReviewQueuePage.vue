<template>
	<PageTemplate data-testid="sellos-review-page">
		<template #header>
			<PageHeader
				title="Review market figures"
				text="Figures read from LegiScore's PDFs wait here. Nothing is used until you approve it."
				icon="lucide-clipboard-check"
			>
				<router-link to="/control/market-data" class="ui-link"
					>Market data source</router-link
				>
			</PageHeader>
		</template>

		<div v-if="loadError" data-testid="sellos-review-error">
			<LoadError :message="loadError" @retry="load" />
		</div>
		<div v-else class="space-y-ui-md">
			<Notice v-if="actionError" tone="danger" data-testid="sellos-review-action-error">{{
				actionError
			}}</Notice>

			<DataTable
				title="Waiting for review"
				:columns="columns"
				:rows="pending"
				:loading="!loaded"
				:row-attrs="(r) => ({ 'data-kind': r.figure_kind, 'data-subject': subject(r) })"
				:actions="rowActions"
				:row-clickable="true"
				:row-name="subject"
				empty-title="Nothing is waiting"
				empty-text="Figures appear here when they are read from a PDF."
				empty-icon="lucide-check-circle"
				testid="sellos-review-queue"
				@row-click="select"
				row-testid="sellos-review-row"
				empty-testid="sellos-review-empty"
			>
				<template #cell-subject="{ row: r }">{{ subject(r) }}</template>
				<template #cell-figures="{ row: r }">
					<span data-testid="sellos-review-figures">{{ summary(r) }}</span>
				</template>
				<template #cell-confidence="{ row: r }">
					<span data-testid="sellos-review-confidence">{{ r.confidence }}%</span>
				</template>
				<template #cell-extractor="{ row: r }">
					<span data-testid="sellos-review-extractor">{{ r.extractor }}</span>
				</template>
				<template #cell-source="{ row: r }">
					<span :data-testid="'sellos-review-pdf-name'">{{
						r.source_file_name || "No PDF"
					}}</span>
				</template>
			</DataTable>

			<SectionCard
				v-if="selected"
				title="Source PDF"
				data-testid="sellos-review-source"
				:data-figure="selected.name"
			>
				<p class="ui-text-secondary" data-testid="sellos-review-source-for">
					{{ subject(selected) }}: {{ summary(selected) }}
				</p>
				<p v-if="selected.source_file">
					<a
						:href="selected.source_file"
						target="_blank"
						rel="noopener"
						class="ui-link"
						data-testid="sellos-review-pdf"
						>Open {{ selected.source_file_name || "the source PDF" }}</a
					>
				</p>
				<p v-else class="ui-text-muted" data-testid="sellos-review-no-pdf">
					This figure has no source PDF.
				</p>
			</SectionCard>

			<DataTable
				title="Reviewed"
				:columns="reviewedColumns"
				:rows="reviewed"
				:loading="!loaded"
				:row-attrs="(r) => ({ 'data-status': r.status, 'data-subject': subject(r) })"
				empty-title="Nothing reviewed yet"
				empty-text="Approved, corrected and rejected figures are listed here with their log."
				empty-icon="lucide-history"
				testid="sellos-review-reviewed"
				row-testid="sellos-review-reviewed-row"
				empty-testid="sellos-review-reviewed-empty"
			>
				<template #cell-subject="{ row: r }">{{ subject(r) }}</template>
				<template #cell-figures="{ row: r }">{{ summary(r) }}</template>
				<template #cell-status="{ row: r }">
					<StatusBadge
						:tone="STATUS_TONE[r.status] || 'neutral'"
						:label="r.status"
						data-testid="sellos-review-status"
					/>
				</template>
				<template #cell-log="{ row: r }">
					<span data-testid="sellos-review-log">{{ logs[r.name] || "" }}</span>
				</template>
				<template #cell-source="{ row: r }">{{ r.source_file_name || "No PDF" }}</template>
			</DataTable>

			<DataTable
				title="Approved building figures"
				:columns="buildingColumns"
				:rows="buildingRows"
				:loading="!loaded"
				:row-attrs="(r) => ({ 'data-building': r.building })"
				empty-title="No approved transactions"
				empty-text="A building appears here once a figure for it is approved."
				empty-icon="lucide-building"
				row-key="building"
				testid="sellos-review-buildings"
				row-testid="sellos-review-building"
				empty-testid="sellos-review-buildings-empty"
			>
				<template #cell-total_consideration="{ row: r }">{{
					money(r.total_consideration)
				}}</template>
				<template #cell-average_consideration="{ row: r }">{{
					money(r.average_consideration)
				}}</template>
				<template #cell-average_stamp_duty="{ row: r }">{{
					money(r.average_stamp_duty)
				}}</template>
			</DataTable>

			<DataTable
				title="Approved project figures"
				:columns="projectColumns"
				:rows="projectRows"
				:loading="!loaded"
				empty-title="No approved inventory"
				empty-text="A project appears here once a sold and booked figure for it is approved."
				empty-icon="lucide-layers"
				row-key="project"
				testid="sellos-review-projects"
				row-testid="sellos-review-project"
				empty-testid="sellos-review-projects-empty"
			/>
		</div>

		<Dialog v-model="correcting" :options="{ title: 'Correct the figure', size: 'md' }">
			<template #body-content>
				<form
					v-if="target"
					class="space-y-ui-sm"
					data-testid="sellos-review-correct-form"
					@submit.prevent="saveCorrection"
				>
					<template v-if="target.figure_kind === 'Transaction'">
						<FormField
							v-model="form.consideration_amount"
							label="Consideration"
							data-testid="sellos-review-field-consideration"
						/>
						<FormField
							v-model="form.stamp_duty"
							label="Stamp duty"
							data-testid="sellos-review-field-stamp-duty"
						/>
						<FormField
							v-model="form.registration_date"
							label="Registration date"
							hint="Year-month-day"
							data-testid="sellos-review-field-registration-date"
						/>
					</template>
					<template v-else>
						<FormField
							v-model="form.sold_units"
							label="Sold units"
							data-testid="sellos-review-field-sold"
						/>
						<FormField
							v-model="form.booked_units"
							label="Booked units"
							data-testid="sellos-review-field-booked"
						/>
						<FormField
							v-model="form.total_units"
							label="Total units"
							data-testid="sellos-review-field-total"
						/>
						<FormField
							v-model="form.disclosed_on"
							label="Disclosed on"
							hint="Year-month-day"
							data-testid="sellos-review-field-disclosed"
						/>
					</template>
					<Notice
						v-if="correctError"
						tone="danger"
						data-testid="sellos-review-correct-error"
						>{{ correctError }}</Notice
					>
					<div class="flex justify-end gap-ui-sm">
						<AppButton
							data-testid="sellos-review-correct-cancel"
							@click="correcting = false"
							>Cancel</AppButton
						>
						<AppButton
							type="submit"
							variant="primary"
							:disabled="busy"
							data-testid="sellos-review-correct-save"
							>Save and approve</AppButton
						>
					</div>
				</form>
			</template>
		</Dialog>
	</PageTemplate>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { Dialog } from "frappe-ui";

import { reviewApi } from "../control/reviewApi";
import { serverMessage } from "../crm/crmApi";
import { formatMoney } from "../format";
import AppButton from "../components/AppButton.vue";
import DataTable from "../components/DataTable.vue";
import FormField from "../components/FormField.vue";
import LoadError from "../components/LoadError.vue";
import Notice from "../components/Notice.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTemplate from "../components/PageTemplate.vue";
import SectionCard from "../components/SectionCard.vue";
import StatusBadge from "../components/StatusBadge.vue";

const STATUS_TONE = { Approved: "success", Rejected: "danger", Superseded: "neutral" };
const columns = [
	{ key: "figure_kind", label: "Kind" },
	{ key: "subject", label: "Building or project", primary: true },
	{ key: "figures", label: "Figures" },
	{ key: "confidence", label: "Confidence" },
	{ key: "extractor", label: "Extractor" },
	{ key: "source", label: "Source PDF" },
];
const reviewedColumns = [
	{ key: "subject", label: "Building or project", primary: true },
	{ key: "figures", label: "Figures" },
	{ key: "status", label: "Status" },
	{ key: "reviewed_by", label: "By" },
	{ key: "log", label: "Log" },
	{ key: "source", label: "Source PDF" },
];
const buildingColumns = [
	{ key: "building", label: "Building", primary: true },
	{ key: "transactions", label: "Transactions" },
	{ key: "total_consideration", label: "Total consideration" },
	{ key: "average_consideration", label: "Average consideration" },
	{ key: "average_stamp_duty", label: "Average stamp duty" },
];
const projectColumns = [
	{ key: "project_name", label: "Project", primary: true },
	{ key: "sold", label: "Sold" },
	{ key: "booked", label: "Booked" },
	{ key: "snapshots", label: "Dated figures" },
];

const pending = ref([]);
const reviewed = ref([]);
const logs = reactive({});
const buildingRows = ref([]);
const projectRows = ref([]);
const loaded = ref(false);
const loadError = ref("");
const actionError = ref("");
const busy = ref(false);
const correcting = ref(false);
const target = ref(null);
const picked = ref("");
// The figure whose PDF is shown beside the queue: the one chosen, else the first waiting.
const selected = computed(
	() => pending.value.find((r) => r.name === picked.value) || pending.value[0]
);
const select = (r) => {
	picked.value = r.name;
};
const rowActions = (r) => [
	{ label: "Approve", icon: "lucide-check", onClick: () => approve(r) },
	{ label: "Correct", icon: "lucide-pencil", onClick: () => startCorrect(r) },
	{ label: "Reject", icon: "lucide-x", onClick: () => reject(r) },
];
const correctError = ref("");
const form = reactive({});

const subject = (r) => r.building || r.project_name || r.project || "";
const money = (n) => formatMoney(n) || "none";
const summary = (r) =>
	r.figure_kind === "Transaction"
		? `Consideration ${money(r.consideration_amount)}, stamp duty ${money(
				r.stamp_duty
		  )}, registered ${r.registration_date || "unknown"}`
		: `Sold ${r.sold_units}, booked ${r.booked_units}${
				r.total_units === null || r.total_units === undefined
					? ""
					: `, total ${r.total_units}`
		  }`;

async function load() {
	loadError.value = "";
	try {
		pending.value = (await reviewApi.queue("Pending")).figures;
		const all = (await reviewApi.queue("all")).figures;
		reviewed.value = all.filter((r) => r.status !== "Pending").reverse();
		await Promise.all(
			reviewed.value.map(async (r) => {
				const rows = await reviewApi.log(r.name);
				logs[r.name] = rows.map((x) => x.action).join(", ");
			})
		);
		buildingRows.value = await reviewApi.buildings();
		projectRows.value = (await reviewApi.projects()).map((p) => ({
			...p,
			sold: p.latest.sold_units,
			booked: p.latest.booked_units,
			snapshots: p.series.length,
		}));
	} catch (error) {
		loadError.value = serverMessage(error, "The review queue could not be loaded.");
	}
	loaded.value = true;
}

async function act(fn) {
	actionError.value = "";
	busy.value = true;
	try {
		await fn();
		await load();
		return true;
	} catch (error) {
		actionError.value = serverMessage(error, "That did not save.");
		return false;
	} finally {
		busy.value = false;
	}
}

const approve = (r) => act(() => reviewApi.approve(r.name));
const reject = (r) => act(() => reviewApi.reject(r.name, "Rejected in review"));

function startCorrect(r) {
	target.value = r;
	correctError.value = "";
	for (const key of Object.keys(form)) delete form[key];
	const keys =
		r.figure_kind === "Transaction"
			? ["consideration_amount", "stamp_duty", "registration_date"]
			: ["sold_units", "booked_units", "total_units", "disclosed_on"];
	for (const key of keys)
		form[key] = r[key] === null || r[key] === undefined ? "" : String(r[key]);
	correcting.value = true;
}

async function saveCorrection() {
	correctError.value = "";
	busy.value = true;
	try {
		await reviewApi.correct(target.value.name, { ...form });
		correcting.value = false;
		await load();
	} catch (error) {
		correctError.value = serverMessage(error, "The figures could not be saved.");
	} finally {
		busy.value = false;
	}
}

onMounted(load);
</script>
