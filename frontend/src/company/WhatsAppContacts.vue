<template>
	<div data-testid="sellos-wacontacts">
		<LoadError v-if="loadError" class="mb-ui-md" :message="loadError" @retry="load" />
		<template v-else>
			<Notice v-if="notice" class="mb-ui-md" testid="sellos-wacontacts-notice">{{
				notice
			}}</Notice>
			<Notice v-if="error" tone="danger" class="mb-ui-md" testid="sellos-wacontacts-error">
				{{ error }}
			</Notice>
			<FilterBar
				v-model:search="search"
				search-label="Search contacts"
				search-placeholder="Search name, number or group"
				search-testid="sellos-wacontacts-search"
				clear-testid="sellos-wacontacts-clear"
				class="mb-ui-md"
				:active="Boolean(search || status !== 'Unverified')"
				:chips="[]"
				@clear="clearFilters"
			>
				<FormField
					v-model="status"
					compact
					type="select"
					label="Contact status"
					:options="['Unverified', 'Verified', 'Partner firm', 'All']"
					data-testid="sellos-wacontacts-status"
				/>
			</FilterBar>
			<BulkBar :count="selected.length" @clear="selected = []">
				<AppButton type="button" data-testid="sellos-wacontacts-verify" @click="verify">
					Verify
				</AppButton>
				<AppButton
					type="button"
					variant="danger"
					data-testid="sellos-wacontacts-remove"
					@click="askRemove"
				>
					Remove
				</AppButton>
			</BulkBar>
			<DataTable
				v-model:selected="selected"
				title="Contacts from WhatsApp groups"
				:columns="columns"
				:rows="shown"
				:actions="rowActions"
				:loading="!loaded"
				selectable
				empty-title="No contacts to show."
				empty-text="New numbers found in your group exports appear here. They are never contacted by themselves."
				empty-icon="lucide-messages-square"
				testid="sellos-wacontacts-table"
				row-testid="sellos-wacontacts-row"
				empty-testid="sellos-wacontacts-empty"
			>
				<template #cell-display_name="{ row }">
					<NameCell :name="row.display_name || 'No name'" :detail="row.phone" />
				</template>
				<template #cell-status="{ row }">
					<StatusBadge
						:tone="row.status === 'Unverified' ? 'warning' : 'success'"
						:label="row.status"
					/>
					<StatusBadge v-if="row.do_not_call" tone="danger" label="Do not call" />
				</template>
				<template #cell-active="{ row }">
					<CellText :value="row.active ? 'Active' : 'Inactive'" />
					<CellText
						:value="row.last_message_on ? formatWhen(row.last_message_on) : ''"
						muted
					/>
				</template>
				<template #cell-groups="{ row }">
					<CellText :value="row.groups" :lines="2" />
					<CellText
						:value="[row.localities, row.property_types].filter(Boolean).join('. ')"
						:lines="2"
						muted
					/>
				</template>
				<template #cell-dates="{ row }">
					<CellText
						:value="row.joined_on ? `Joined ${formatWhen(row.joined_on)}` : ''"
						blank
					/>
					<CellText
						:value="row.left_on ? `Left ${formatWhen(row.left_on)}` : ''"
						blank
					/>
				</template>
			</DataTable>
		</template>
		<ConfirmDialog v-model="confirm" />
	</div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from "vue";

import AppButton from "../components/AppButton.vue";
import BulkBar from "../components/BulkBar.vue";
import CellText from "../components/CellText.vue";
import ConfirmDialog from "../components/ConfirmDialog.vue";
import DataTable from "../components/DataTable.vue";
import FilterBar from "../components/FilterBar.vue";
import FormField from "../components/FormField.vue";
import LoadError from "../components/LoadError.vue";
import NameCell from "../components/NameCell.vue";
import Notice from "../components/Notice.vue";
import StatusBadge from "../components/StatusBadge.vue";
import { serverMessage } from "../crm/crmApi";
import { formatWhen, plural } from "../format";
import { groupsApi } from "../whatsapp/groupsApi";

// The channel partner contacts known only from WhatsApp groups. Verify marks a contact as checked; it becomes a
// partner firm only through the usual invitation and approval, which needs an email.
const emit = defineEmits(["invite"]);

const contacts = ref([]);
const selected = ref([]);
const loaded = ref(false);
const loadError = ref("");
const error = ref("");
const notice = ref("");
const search = ref("");
const status = ref("Unverified");
const confirm = ref(null);

const shown = computed(() => {
	const q = search.value.trim().toLowerCase();
	return contacts.value.filter(
		(c) =>
			(status.value === "All" || c.status === status.value) &&
			(!q || `${c.display_name} ${c.phone} ${c.groups}`.toLowerCase().includes(q))
	);
});
watch([search, status], () => (selected.value = []));
function clearFilters() {
	search.value = "";
	status.value = "Unverified";
}

const columns = [
	{ key: "display_name", label: "Contact", primary: true },
	{ key: "status", label: "Status" },
	{ key: "active", label: "Activity" },
	{ key: "message_count", label: "Messages", align: "right" },
	{ key: "groups", label: "Groups and places", wrap: true },
	{ key: "dates", label: "Joined and left" },
];
const rowActions = (row) =>
	row.status === "Partner firm"
		? []
		: [{ label: "Invite as partner firm", onClick: () => emit("invite", row) }];

async function load() {
	loadError.value = "";
	try {
		contacts.value = (await groupsApi.contacts()).contacts;
	} catch (e) {
		loadError.value = serverMessage(e, "The contacts could not be loaded.");
	} finally {
		loaded.value = true;
	}
}
async function act(action, message) {
	error.value = "";
	notice.value = "";
	try {
		const done = await action();
		contacts.value = done.contacts;
		notice.value = message(done);
		selected.value = [];
	} catch (e) {
		error.value = serverMessage(e, "The change could not be made.");
	}
}
const verify = () =>
	act(
		() => groupsApi.verify([...selected.value]),
		(done) => `${plural(done.verified, "contact")} verified.`
	);
function askRemove() {
	const names = [...selected.value];
	confirm.value = {
		title: "Remove contacts",
		text: `This deletes ${plural(
			names.length,
			"contact"
		)} and what was counted about them. A partner firm is never removed here.`,
		confirmLabel: "Remove",
		run: () =>
			act(
				() => groupsApi.remove(names),
				(done) => `${plural(done.removed, "contact")} removed.`
			),
	};
}
onMounted(load);
</script>
