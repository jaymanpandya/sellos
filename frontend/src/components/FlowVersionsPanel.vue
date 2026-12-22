<template>
	<SectionCard
		title="Versions and publishing"
		help="Publishing makes a draft the version every new conversation runs. A conversation already running finishes on the version it started on."
		data-testid="sellos-flow-versions"
	>
		<div class="space-y-ui-md">
			<div
				class="flex flex-wrap items-center justify-between gap-ui-sm"
				data-testid="sellos-flow-killswitch"
				:data-state="flow.kill_switch ? 'on' : 'off'"
			>
				<div>
					<p class="ui-text-strong" data-testid="sellos-flow-killswitch-state">
						{{
							flow.kill_switch
								? "Kill switch is on: this flow starts and resumes nothing."
								: "Kill switch is off: this flow runs."
						}}
					</p>
					<p class="ui-text-small" data-testid="sellos-flow-killswitch-who">
						{{ killLine }}
					</p>
				</div>
				<AppCheckbox
					:model-value="!!flow.kill_switch"
					:disabled="!isAdmin || busy"
					label="Kill switch"
					data-testid="sellos-flow-killswitch-toggle"
					@update:model-value="toggleKill"
				/>
			</div>

			<DataTable
				caption="Versions of this flow"
				:columns="columns"
				:rows="flow.versions"
				empty-title="No versions yet"
				empty-text="Save a draft to make the first version."
				testid="sellos-flow-version-list"
				row-testid="sellos-flow-version-row"
				empty-testid="sellos-flow-version-empty"
				:row-attrs="(row) => ({ 'data-version': row.number, 'data-status': row.status })"
			>
				<template #cell-number="{ row }">
					Version {{ row.number }}
					<span v-if="row.name === flow.published_version" class="ui-text-small"
						>(live)</span
					>
				</template>
				<template #cell-status="{ row }">
					<StatusBadge
						:label="row.status"
						:tone="
							row.status === 'Published'
								? 'success'
								: row.status === 'Draft'
									? 'info'
									: 'neutral'
						"
					/>
				</template>
				<template #cell-who="{ row }">{{ who(row) }}</template>
				<template #cell-when="{ row }">{{ formatDateTime(when(row)) }}</template>
				<template #cell-actions="{ row }">
					<div v-if="isAdmin" class="flex flex-wrap gap-ui-sm">
						<AppButton
							v-if="row.status === 'Draft'"
							type="button"
							variant="primary"
							:disabled="busy"
							:data-testid="`sellos-flow-publish-${row.number}`"
							@click="askPublish(row, 'publish')"
						>
							Publish
						</AppButton>
						<AppButton
							v-if="row.status === 'Retired'"
							type="button"
							:disabled="busy"
							:data-testid="`sellos-flow-rollback-${row.number}`"
							@click="askPublish(row, 'rollback')"
						>
							Roll back to this
						</AppButton>
					</div>
				</template>
			</DataTable>

			<p
				v-if="notice"
				role="status"
				class="ui-text-small"
				data-testid="sellos-flow-versions-note"
			>
				{{ notice }}
			</p>
			<p
				v-if="error"
				role="alert"
				class="ui-text-error"
				data-testid="sellos-flow-versions-error"
			>
				{{ error }}
			</p>
			<p v-if="isAdmin" class="ui-text-small">
				<router-link
					:to="`/crm/flows/runs?flow=${flow.name}`"
					class="ui-link"
					data-testid="sellos-flow-runs-link"
					>Open the run log for this flow</router-link
				>
			</p>
		</div>

		<Dialog v-model="confirming" :options="{ title: confirmTitle, size: 'md' }">
			<template #body-content>
				<div class="space-y-ui-sm" data-testid="sellos-flow-publish-confirm">
					<p v-if="checking" class="ui-text-secondary">Checking the flow.</p>
					<template v-else-if="verdict">
						<p
							class="ui-text-strong"
							data-testid="sellos-flow-publish-verdict"
							:data-errors="verdict.errors.length"
						>
							{{ verdictLine }}
						</p>
						<ul class="ui-text-secondary" data-testid="sellos-flow-publish-problems">
							<li v-for="p in verdict.errors" :key="`e-${p.step}-${p.text}`">
								Error: {{ p.label ? `${p.label}: ` : "" }}{{ p.text }} {{ p.fix }}
							</li>
							<li v-for="p in verdict.warnings" :key="`w-${p.step}-${p.text}`">
								Warning: {{ p.label ? `${p.label}: ` : "" }}{{ p.text }}
							</li>
						</ul>
					</template>
					<p v-if="confirmError" role="alert" class="ui-text-error">
						{{ confirmError }}
					</p>
					<div class="flex justify-end gap-ui-sm">
						<AppButton
							type="button"
							data-testid="sellos-flow-publish-cancel"
							@click="confirming = false"
						>
							Cancel
						</AppButton>
						<AppButton
							type="button"
							variant="primary"
							:disabled="busy || checking || !verdict || verdict.errors.length > 0"
							data-testid="sellos-flow-publish-confirm-go"
							@click="confirm"
						>
							{{ target && target.action === "rollback" ? "Roll back" : "Publish" }}
						</AppButton>
					</div>
				</div>
			</template>
		</Dialog>
	</SectionCard>
</template>

<script setup>
// Versions, publish, roll back and the kill switch of a flow (SOS-WA-7). Publishing asks first and shows the
// server's verdict on that version (SOS-WA-5); the confirm button is off while the verdict has an error, and the
// server refuses it too. The page only displays what the server says.
import { computed, ref } from "vue";
import { Dialog } from "frappe-ui";

import { serverMessage } from "../crm/crmApi";
import { formatDateTime } from "../format";
import { flowsApi } from "../whatsapp/flowsApi";
import AppButton from "./AppButton.vue";
import AppCheckbox from "./AppCheckbox.vue";
import DataTable from "./DataTable.vue";
import SectionCard from "./SectionCard.vue";
import StatusBadge from "./StatusBadge.vue";

const props = defineProps({
	flow: { type: Object, required: true },
	isAdmin: { type: Boolean, default: false },
	// The problems the canvas shows on the steps being edited ("1 to fix"): the Publish check counts them too.
	localProblems: { type: Array, default: () => [] },
});
const emit = defineEmits(["changed"]);

const columns = [
	{ key: "number", label: "Version", primary: true },
	{ key: "status", label: "Status" },
	{ key: "who", label: "Who" },
	{ key: "when", label: "When" },
	{ key: "note", label: "Note" },
	{ key: "actions", label: "" },
];

const busy = ref(false);
const error = ref("");
const notice = ref("");
const confirming = ref(false);
const checking = ref(false);
const confirmError = ref("");
const verdict = ref(null);
const target = ref(null);

const who = (row) => row.who_name || row.published_by || row.owner || "";
const when = (row) => row.published_on || row.creation;
const killLine = computed(() =>
	props.flow.kill_switch_by
		? `Last changed by ${props.flow.kill_switch_by_name || props.flow.kill_switch_by} on ${formatDateTime(
				props.flow.kill_switch_on
			)}.`
		: "Never changed."
);
const confirmTitle = computed(() =>
	target.value?.action === "rollback"
		? `Roll back to version ${target.value.number}?`
		: `Publish version ${target.value?.number}?`
);
const verdictLine = computed(() => {
	const v = verdict.value;
	if (!v) return "";
	if (v.errors.length) return "Error: this flow has errors and cannot be published.";
	if (v.warnings.length)
		return "Checked: no errors. The warnings below are kept with the version.";
	return "Checked: no problems.";
});

async function askPublish(row, action) {
	error.value = "";
	notice.value = "";
	confirmError.value = "";
	target.value = { ...row, action };
	verdict.value = null;
	confirming.value = true;
	checking.value = true;
	try {
		const server = await flowsApi.validateVersion(props.flow.name, row.name);
		// The same problems the canvas shows are errors here too (SOS-WA-7-4), each with the way to fix it.
		const local = props.localProblems.map((p) => ({
			step: p.step,
			label: p.label,
			text: p.text,
			fix: "Fix it on the canvas, save the draft, then publish.",
		}));
		verdict.value = { ...server, errors: [...local, ...(server.errors || [])] };
	} catch (e) {
		confirmError.value = serverMessage(e, "The flow could not be checked.");
	} finally {
		checking.value = false;
	}
}

async function confirm() {
	busy.value = true;
	confirmError.value = "";
	try {
		const { action, name, number } = target.value;
		const done =
			action === "rollback"
				? await flowsApi.rollBack(props.flow.name, name)
				: await flowsApi.publish(props.flow.name, name);
		notice.value =
			action === "rollback"
				? `Rolled back: version ${done.number} is live and has the steps of version ${number}.`
				: `Published: version ${done.number} is live.`;
		confirming.value = false;
		emit("changed");
	} catch (e) {
		confirmError.value = serverMessage(e, "That could not be published.");
	} finally {
		busy.value = false;
	}
}

async function toggleKill(on) {
	busy.value = true;
	error.value = "";
	try {
		await flowsApi.setKillSwitch(props.flow.name, on);
		emit("changed");
	} catch (e) {
		error.value = serverMessage(e, "The kill switch could not be changed.");
	} finally {
		busy.value = false;
	}
}
</script>
