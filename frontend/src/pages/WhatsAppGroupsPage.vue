<template>
	<PageTemplate data-testid="sellos-wagroups-page">
		<template #header>
			<PageHeader
				title="WhatsApp groups"
				text="Upload a chat export from a partner group, or let your own listener send messages. Listings wait under Portal listings for a person, and new numbers are kept as contacts. SellOS never sends them anything."
				icon="lucide-messages-square"
			>
				<AppButton
					type="button"
					variant="primary"
					data-testid="sellos-wagroups-upload"
					@click="openDrawer('upload')"
				>
					Upload exports
				</AppButton>
				<AppButton
					type="button"
					data-testid="sellos-wagroups-key"
					@click="openDrawer('key')"
				>
					Intake key
				</AppButton>
				<AppButton
					type="button"
					data-testid="sellos-wagroups-settings"
					@click="openDrawer('settings')"
				>
					Keeping and activity
				</AppButton>
			</PageHeader>
		</template>

		<LoadError
			v-if="loadError"
			class="mb-ui-md"
			data-testid="sellos-wagroups-load-error"
			:message="loadError"
			@retry="load"
		/>
		<template v-else>
			<Notice v-if="notice" class="mb-ui-md" testid="sellos-wagroups-notice">{{
				notice
			}}</Notice>
			<Notice
				v-if="error && !drawer"
				tone="danger"
				class="mb-ui-md"
				testid="sellos-wagroups-error"
			>
				{{ error }}
			</Notice>
			<Notice
				v-if="problems.length"
				tone="warning"
				title="Some files were not read"
				class="mb-ui-md"
				testid="sellos-wagroups-problems"
			>
				<p v-for="p in problems" :key="p">{{ p }}</p>
			</Notice>
			<Notice
				v-if="loaded && !data.ai_ready"
				tone="warning"
				class="mb-ui-md"
				testid="sellos-wagroups-no-ai"
			>
				No AI model key is saved, so only obvious posts become listings, with low
				confidence. Save the key under Integrations to read the rest.
			</Notice>
			<Notice
				v-if="summary"
				title="Last upload"
				class="mb-ui-md"
				testid="sellos-wagroups-summary"
			>
				<p>{{ summaryLine }}</p>
				<p v-if="summary.status === 'Reading'">The messages are still being read.</p>
				<p v-if="summary.no_number">
					{{ summary.no_number }} senders had no number in the file. Export from a phone
					where those contacts are not saved to see their numbers.
				</p>
				<p v-if="summary.note">{{ summary.note }}</p>
			</Notice>
			<Notice v-if="data.waiting" class="mb-ui-md" testid="sellos-wagroups-waiting">
				{{ plural(data.waiting, "message") }} waiting for the AI model.
				<AppButton
					v-if="data.ai_ready"
					type="button"
					data-testid="sellos-wagroups-read-waiting"
					@click="readWaiting"
				>
					Read them now
				</AppButton>
			</Notice>

			<PageTabs v-model="tab" :tabs="tabs" label="WhatsApp groups" />

			<DataTable
				v-if="tab === 'groups'"
				title="Groups"
				caption="WhatsApp groups"
				:columns="columns"
				:rows="data.groups"
				:loading="!loaded"
				empty-title="No groups yet."
				empty-text="Upload a chat export with the button above."
				empty-icon="lucide-messages-square"
				row-clickable
				testid="sellos-wagroups-table"
				row-testid="sellos-wagroups-row"
				empty-testid="sellos-wagroups-empty"
				@row-click="openGroup"
			>
				<template #cell-last_import="{ row }">
					<CellText :value="row.last_import ? formatWhen(row.last_import) : ''" />
				</template>
				<template #cell-enabled="{ row }">
					<StatusBadge
						:tone="row.enabled ? 'success' : 'neutral'"
						:label="row.enabled ? 'On' : 'Off'"
						data-testid="sellos-wagroups-state"
					/>
				</template>
			</DataTable>

			<DataTable
				v-else
				title="Requirements posted"
				caption="Requirements posted in groups"
				:columns="requirementColumns"
				:rows="data.requirements"
				:actions="requirementActions"
				empty-title="No requirements posted."
				empty-text="Buyer and tenant requirements found in group messages are listed here. They never become leads by themselves."
				empty-icon="lucide-clipboard-list"
				testid="sellos-wagroups-requirements"
				row-testid="sellos-wagroups-requirement"
				empty-testid="sellos-wagroups-no-requirements"
			>
				<template #cell-poster_name="{ row }">
					<NameCell :name="row.poster_name || 'No name'" :detail="row.phone || ''" />
				</template>
				<template #cell-text="{ row }">
					<CellText :value="row.text" :lines="3" />
				</template>
				<template #cell-posted_on="{ row }">
					<CellText :value="formatWhen(row.posted_on)" />
				</template>
			</DataTable>
		</template>

		<FormDrawer
			:open="drawer === 'upload'"
			title="Upload exports"
			text="In WhatsApp open the group, choose Export chat, without media. Pick one file for each group, as .txt or .zip. The file is read and not kept."
			submit-label="Import"
			:busy="saving"
			testid="sellos-wagroups-upload-form"
			submit-testid="sellos-wagroups-import"
			@close="closeDrawer"
			@submit="upload"
		>
			<FormSection title="Files">
				<FileField
					label="Chat exports"
					accept=".txt,.zip"
					multiple
					class="md:col-span-2"
					data-testid="sellos-wagroups-files"
					@change="chooseFiles"
				/>
				<FormField
					v-for="(item, index) in files"
					:key="index"
					v-model="item.group_name"
					:label="`Group name for ${item.filename}`"
					hint="Leave empty to take it from the file."
					class="md:col-span-2"
					data-testid="sellos-wagroups-file-name"
				/>
			</FormSection>
			<p v-if="error" role="alert" class="ui-text-error">{{ error }}</p>
		</FormDrawer>

		<FormDrawer
			:open="drawer === 'key'"
			title="Intake key"
			text="Your own listener sends messages to SellOS with this key. It is shown once. Making a new one stops the old one."
			:submit-label="data.key_made ? 'Make a new key' : 'Make the key'"
			:busy="saving"
			testid="sellos-wagroups-key-form"
			submit-testid="sellos-wagroups-key-make"
			@close="closeDrawer"
			@submit="makeKey"
		>
			<FormSection title="Listener">
				<ReadField label="Address" :value="data.endpoint || ''" />
				<ReadField label="Header" value="X-SellOS-Key" />
				<ReadField
					v-if="newKey"
					label="Key. Copy it now"
					:value="newKey"
					data-testid="sellos-wagroups-new-key"
				/>
				<p
					v-else
					class="ui-text-secondary md:col-span-2"
					data-testid="sellos-wagroups-key-state"
				>
					{{ data.key_made ? "A key is in use." : "No key has been made yet." }}
				</p>
			</FormSection>
			<p v-if="error" role="alert" class="ui-text-error">{{ error }}</p>
		</FormDrawer>

		<FormDrawer
			:open="drawer === 'group'"
			:title="group.group_name || 'Group'"
			text="A group that is off ignores its new messages."
			submit-label="Save group"
			:busy="saving"
			testid="sellos-wagroups-group-form"
			submit-testid="sellos-wagroups-group-save"
			@close="closeDrawer"
			@submit="saveGroup"
		>
			<FormSection title="Group">
				<FormField
					v-model="group.group_name"
					label="Group name"
					required
					class="md:col-span-2"
					data-testid="sellos-wagroups-group-name"
				/>
				<FormField
					v-model="group.enabled"
					type="checkbox"
					label="On"
					data-testid="sellos-wagroups-group-on"
				/>
			</FormSection>
			<p v-if="error" role="alert" class="ui-text-error">{{ error }}</p>
		</FormDrawer>

		<FormDrawer
			:open="drawer === 'settings'"
			title="Keeping and activity"
			text="How long the message behind an approved listing is kept, and when a contact counts as active."
			submit-label="Save"
			:busy="saving"
			testid="sellos-wagroups-settings-form"
			submit-testid="sellos-wagroups-settings-save"
			@close="closeDrawer"
			@submit="saveSettings"
		>
			<FormSection title="Days">
				<FormField
					v-model="settings.keep_text_days"
					type="number"
					label="Days to keep source text of approved candidates"
					data-testid="sellos-wagroups-keep-days"
				/>
				<FormField
					v-model="settings.active_days"
					type="number"
					label="Days a contact stays active after a post"
					data-testid="sellos-wagroups-active-days"
				/>
			</FormSection>
			<p v-if="error" role="alert" class="ui-text-error">{{ error }}</p>
		</FormDrawer>
	</PageTemplate>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from "vue";

import AppButton from "../components/AppButton.vue";
import CellText from "../components/CellText.vue";
import DataTable from "../components/DataTable.vue";
import FileField from "../components/FileField.vue";
import FormDrawer from "../components/FormDrawer.vue";
import FormField from "../components/FormField.vue";
import FormSection from "../components/FormSection.vue";
import LoadError from "../components/LoadError.vue";
import NameCell from "../components/NameCell.vue";
import Notice from "../components/Notice.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTabs from "../components/PageTabs.vue";
import PageTemplate from "../components/PageTemplate.vue";
import ReadField from "../components/ReadField.vue";
import StatusBadge from "../components/StatusBadge.vue";
import { readFileBase64 } from "../company/partnersApi";
import { serverMessage } from "../crm/crmApi";
import { formatWhen, plural } from "../format";
import { groupsApi } from "../whatsapp/groupsApi";

const data = ref({ groups: [], requirements: [], waiting: 0 });
const loaded = ref(false);
const loadError = ref("");
const error = ref("");
const notice = ref("");
const problems = ref([]);
const saving = ref(false);
const drawer = ref("");
const tab = ref("groups");
const files = ref([]);
const newKey = ref("");
const group = reactive({ name: "", group_name: "", enabled: true });
const settings = reactive({ active_days: 90, keep_text_days: 90 });
let poller = null;

const summary = computed(() => data.value.summary);
const summaryLine = computed(() => {
	const s = summary.value;
	return [
		`Files read: ${s.files_read}`,
		`messages read: ${s.messages_read}`,
		`listings found: ${s.listings_found}`,
		`merged reposts: ${s.merged_reposts}`,
		`new partners: ${s.new_partners}`,
		`existing partners updated: ${s.updated_partners}`,
		`senders without a number: ${s.no_number}`,
		`messages waiting for the AI model: ${s.waiting}`,
	].join(", ");
});
const tabs = computed(() => [
	{ key: "groups", label: "Groups", count: data.value.groups.length },
	{ key: "requirements", label: "Requirements posted", count: data.value.requirements.length },
]);
const columns = [
	{ key: "group_name", label: "Group", primary: true },
	{ key: "last_import", label: "Last import" },
	{ key: "messages_read", label: "Messages read", align: "right" },
	{ key: "listings_found", label: "Listings found", align: "right" },
	{ key: "new_partners", label: "New partners", align: "right" },
	{ key: "active_partners", label: "Active partners", align: "right" },
	{ key: "enabled", label: "State" },
];
const requirementColumns = [
	{ key: "poster_name", label: "Posted by", primary: true },
	{ key: "text", label: "What they need", wrap: true },
	{ key: "locality", label: "Locality" },
	{ key: "group_name", label: "Group" },
	{ key: "posted_on", label: "Posted" },
];
const requirementActions = (row) => [{ label: "Remove", onClick: () => removeRequirement(row) }];

async function load() {
	loadError.value = "";
	try {
		data.value = await groupsApi.overview();
		loaded.value = true;
		const reading = data.value.summary?.status === "Reading";
		if (reading && !poller) poller = setInterval(load, 5000);
		if (!reading) {
			clearInterval(poller);
			poller = null;
		}
	} catch (e) {
		loadError.value = serverMessage(e, "The groups could not be loaded.");
		loaded.value = true;
	}
}
onMounted(load);
onBeforeUnmount(() => clearInterval(poller));

function openDrawer(name) {
	error.value = "";
	notice.value = "";
	newKey.value = "";
	files.value = [];
	Object.assign(settings, {
		active_days: data.value.active_days,
		keep_text_days: data.value.keep_text_days,
	});
	drawer.value = name;
}
function closeDrawer() {
	drawer.value = "";
	error.value = "";
	newKey.value = "";
}
function openGroup(row) {
	Object.assign(group, {
		name: row.name,
		group_name: row.group_name,
		enabled: Boolean(row.enabled),
	});
	openDrawer("group");
}
function chooseFiles(event) {
	files.value = [...(event.target.files || [])].map((file) => ({
		file,
		filename: file.name,
		group_name: "",
	}));
}
async function save(action, fallback) {
	saving.value = true;
	error.value = "";
	try {
		await action();
		return true;
	} catch (e) {
		error.value = serverMessage(e, fallback);
		return false;
	} finally {
		saving.value = false;
	}
}
async function upload() {
	if (!files.value.length) {
		error.value = "Choose at least one export file.";
		return;
	}
	const done = await save(async () => {
		const payload = [];
		for (const item of files.value) {
			payload.push({
				filename: item.filename,
				group_name: item.group_name,
				content_base64: await readFileBase64(item.file),
			});
		}
		problems.value = (await groupsApi.upload(payload)).problems;
	}, "The files could not be imported.");
	if (done) {
		drawer.value = "";
		await load();
	}
}
async function makeKey() {
	await save(async () => {
		newKey.value = (await groupsApi.createKey()).key;
		await load();
	}, "The key could not be made.");
}
async function saveGroup() {
	const done = await save(
		() =>
			groupsApi.saveGroup(group.name, {
				group_name: group.group_name,
				enabled: group.enabled ? 1 : 0,
			}),
		"The group could not be saved."
	);
	if (done) {
		drawer.value = "";
		notice.value = "Group saved.";
		await load();
	}
}
async function saveSettings() {
	const done = await save(
		() => groupsApi.saveSettings({ ...settings }),
		"The settings could not be saved."
	);
	if (done) {
		drawer.value = "";
		notice.value = "Settings saved.";
		await load();
	}
}
async function readWaiting() {
	await save(async () => {
		const done = await groupsApi.readWaiting();
		notice.value = `Reading ${plural(done.queued, "message")}.`;
		await load();
	}, "The messages could not be read.");
}
async function removeRequirement(row) {
	await save(async () => {
		await groupsApi.removeRequirement(row.name);
		await load();
	}, "The requirement could not be removed.");
}
</script>
