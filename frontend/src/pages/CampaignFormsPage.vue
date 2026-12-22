<template>
	<PageTemplate data-testid="sellos-campaign-forms-page">
		<template #header>
			<PageHeader
				title="Campaign forms"
				text="Build a form for each campaign and copy it onto your website. Every lead it brings in is tagged with the campaign."
				icon="lucide-clipboard-list"
			>
				<AppButton
					type="button"
					variant="primary"
					data-testid="sellos-campaign-forms-new"
					@click="openAdd"
				>
					<template #prefix
						><span class="lucide-plus icon-inherit size-4" aria-hidden="true"
					/></template>
					New campaign form
				</AppButton>
			</PageHeader>
		</template>

		<LoadError
			v-if="error && !editing"
			class="mb-ui-md"
			data-testid="sellos-campaign-forms-error"
			:message="error"
			@retry="load"
		/>

		<SectionCard
			title="Lead intake key"
			help="Every form on your website sends its leads with this key. Only a Company Admin can make a new one."
			class="mb-ui-md"
		>
			<Notice
				tone="warning"
				title="A new key stops the old one"
				testid="sellos-campaign-forms-key-warning"
			>
				{{ rotateWarning }}
			</Notice>
			<div v-if="freshKey" class="mt-ui-md" data-testid="sellos-campaign-forms-key-block">
				<FormField
					:model-value="freshKey"
					label="Your new Lead intake key"
					hint="It is shown once. Copy it now: SellOS keeps only a scrambled copy, so it cannot be shown again."
					readonly
					data-testid="sellos-campaign-forms-key"
				/>
			</div>
			<template #footer>
				<AppButton
					v-if="!confirmingKey"
					type="button"
					data-testid="sellos-campaign-forms-rotate"
					@click="confirmingKey = true"
				>
					Make a new key
				</AppButton>
				<template v-else>
					<AppButton
						type="button"
						data-testid="sellos-campaign-forms-rotate-cancel"
						@click="confirmingKey = false"
					>
						Cancel
					</AppButton>
					<AppButton
						type="button"
						variant="danger"
						data-testid="sellos-campaign-forms-rotate-confirm"
						@click="rotate"
					>
						Stop the old key and make a new one
					</AppButton>
				</template>
			</template>
		</SectionCard>

		<SectionCard
			title="Enquiry page"
			help="A page of your own where a person leaves a name and a phone number. Share the link. Only a Company Admin can see it or make a new key."
			class="mb-ui-md"
			data-testid="sellos-enquiry-page-card"
		>
			<div v-if="enquiry" class="space-y-ui-sm">
				<FormField
					:model-value="enquiry.link"
					label="Enquiry page link"
					hint="The link carries the key."
					readonly
					data-testid="sellos-enquiry-page-link"
				/>
				<FormField
					:model-value="enquiry.key"
					label="Enquiry page key"
					readonly
					data-testid="sellos-enquiry-page-key"
				/>
				<Notice
					tone="warning"
					title="A new key stops the old one"
					testid="sellos-enquiry-page-warning"
				>
					A link shared before you make a new key stops working. Share the new link.
				</Notice>
			</div>
			<p v-else class="text-ui-sm" data-testid="sellos-enquiry-page-loading">
				Loading the link.
			</p>
			<template #footer>
				<AppButton
					type="button"
					data-testid="sellos-enquiry-page-copy-link"
					:disabled="!enquiry"
					@click="copy(enquiry.link)"
				>
					Copy link
				</AppButton>
				<AppButton
					type="button"
					data-testid="sellos-enquiry-page-copy-key"
					:disabled="!enquiry"
					@click="copy(enquiry.key)"
				>
					Copy key
				</AppButton>
				<AppButton
					v-if="!confirmingEnquiryKey"
					type="button"
					data-testid="sellos-enquiry-page-rotate"
					@click="confirmingEnquiryKey = true"
				>
					Make a new key
				</AppButton>
				<template v-else>
					<AppButton
						type="button"
						data-testid="sellos-enquiry-page-rotate-cancel"
						@click="confirmingEnquiryKey = false"
					>
						Cancel
					</AppButton>
					<AppButton
						type="button"
						variant="danger"
						data-testid="sellos-enquiry-page-rotate-confirm"
						@click="rotateEnquiry"
					>
						Stop the old key and make a new one
					</AppButton>
				</template>
			</template>
		</SectionCard>

		<div class="mb-ui-sm flex justify-end">
			<FormField
				v-model="showArchived"
				type="checkbox"
				label="Show archived forms"
				data-testid="sellos-campaign-forms-archived-toggle"
				@update:model-value="load"
			/>
		</div>

		<DataTable
			title="Forms"
			caption="Campaign forms"
			:columns="columns"
			:rows="forms"
			:actions="rowActions"
			:loading="loading"
			loading-label="Loading campaign forms."
			empty-title="No campaign forms yet."
			empty-text="Make a form for a campaign, then copy its snippet onto your website."
			empty-icon="lucide-clipboard-list"
			testid="sellos-campaign-forms"
			row-testid="sellos-campaign-form-row"
		>
			<template #cell-form_name="{ row }">
				<NameCell :name="row.form_name" :detail="row.campaign_tag" />
			</template>
			<template #cell-status="{ row }">
				<StatusBadge
					:tone="
						row.archived ? 'neutral' : row.status === 'Active' ? 'success' : 'neutral'
					"
					:label="row.archived ? 'Archived' : row.status"
					data-testid="sellos-campaign-form-status"
				/>
			</template>
			<template #cell-domains="{ row }">
				<CellText
					:value="row.allowed_domains.join(', ') || 'None yet'"
					data-testid="sellos-campaign-form-domains"
				/>
			</template>
			<template #cell-fields="{ row }">
				<CellText :value="row.fields.join(', ')" />
			</template>
		</DataTable>

		<FormDrawer
			:open="editing"
			:title="editingName ? 'Change the campaign form' : 'New campaign form'"
			text="Name and phone are always asked. The visitor sees the consent wording next to the form."
			:submit-label="editingName ? 'Save form' : 'Make form'"
			:busy="saving"
			testid="sellos-campaign-form-drawer"
			submit-testid="sellos-campaign-form-save"
			@close="closeForm"
			@submit="save"
		>
			<FormSection title="Form">
				<FormField
					v-model="form.form_name"
					label="Form name"
					required
					placeholder="For example Baner launch"
					class="md:col-span-2"
					data-testid="sellos-campaign-form-name"
				/>
				<FormField
					v-model="form.campaign_tag"
					label="Campaign tag"
					required
					placeholder="For example baner-launch"
					hint="Every lead from this form is tagged with it."
					data-testid="sellos-campaign-form-tag"
				/>
				<FormField
					v-model="form.status"
					type="select"
					label="Status"
					:options="statusOptions"
					hint="An Off form submits nothing."
					data-testid="sellos-campaign-form-state"
				/>
			</FormSection>
			<FormSection title="Fields">
				<FormField
					v-for="field in offered"
					:key="field"
					v-model="form.chosen[field]"
					type="checkbox"
					:label="fieldLabel(field)"
					:disabled="alwaysAsked.includes(field)"
					:data-testid="`sellos-campaign-form-field-${field}`"
				/>
			</FormSection>
			<FormSection title="Consent wording">
				<FormField
					v-model="form.consent_wording"
					type="textarea"
					label="Wording shown next to the form"
					:rows="4"
					class="md:col-span-2"
					hint="{company} is replaced with your company's name."
					data-testid="sellos-campaign-form-wording"
				/>
				<p
					class="ui-text-secondary md:col-span-2"
					data-testid="sellos-campaign-form-wording-preview"
				>
					{{ preview }}
				</p>
			</FormSection>
			<FormSection title="Where it may be used">
				<FormField
					v-model="form.allowed_domains"
					type="textarea"
					label="Allowed website domains"
					:rows="3"
					class="md:col-span-2"
					hint="One domain per line, for example www.example.com."
					data-testid="sellos-campaign-form-domains-input"
				/>
			</FormSection>
			<p
				v-if="error"
				role="alert"
				class="ui-text-error"
				data-testid="sellos-campaign-form-error"
			>
				{{ error }}
			</p>
		</FormDrawer>

		<FormDrawer
			:open="!!snippets"
			:title="`Copy ${snippetTitle} onto your website`"
			text="Paste the snippet where the form should appear. It draws the form in the page itself, with no styling of its own, so your site's design applies."
			submit-label="Done"
			testid="sellos-campaign-snippets"
			submit-testid="sellos-campaign-snippets-done"
			@close="snippets = null"
			@submit="snippets = null"
		>
			<Notice
				v-if="snippets && !snippets.has_key"
				tone="warning"
				title="Replace the key"
				testid="sellos-campaign-snippets-placeholder"
			>
				The snippets show {{ placeholder }} where your Lead intake key goes. The key is
				shown only when it is made. Paste your key there, or make a new key above.
			</Notice>
			<FormSection v-if="snippets" title="Embed snippet">
				<FormField
					:model-value="snippets.embed"
					type="textarea"
					label="Embed snippet"
					:rows="4"
					readonly
					class="md:col-span-2"
					data-testid="sellos-campaign-snippet-embed"
				/>
				<AppButton
					type="button"
					data-testid="sellos-campaign-snippet-embed-copy"
					@click="copy(snippets.embed)"
				>
					Copy the embed snippet
				</AppButton>
			</FormSection>
			<FormSection v-if="snippets" title="WordPress shortcode">
				<FormField
					:model-value="snippets.shortcode"
					label="Shortcode to put in a page"
					readonly
					class="md:col-span-2"
					data-testid="sellos-campaign-snippet-shortcode"
				/>
				<FormField
					:model-value="snippets.shortcode_code"
					type="textarea"
					label="Add this to your theme's functions.php once"
					:rows="6"
					readonly
					class="md:col-span-2"
					data-testid="sellos-campaign-snippet-shortcode-code"
				/>
				<AppButton
					type="button"
					data-testid="sellos-campaign-snippet-shortcode-copy"
					@click="copy(snippets.shortcode_code)"
				>
					Copy the theme code
				</AppButton>
			</FormSection>
			<p
				v-if="copied"
				class="ui-text-success"
				role="status"
				data-testid="sellos-campaign-copied"
			>
				Copied.
			</p>
		</FormDrawer>
		<ConfirmDialog v-model="ask" />
	</PageTemplate>
</template>

<script setup>
import ConfirmDialog from "../components/ConfirmDialog.vue";
import { computed, onMounted, reactive, ref } from "vue";

import AppButton from "../components/AppButton.vue";
import CellText from "../components/CellText.vue";
import DataTable from "../components/DataTable.vue";
import FormDrawer from "../components/FormDrawer.vue";
import FormField from "../components/FormField.vue";
import FormSection from "../components/FormSection.vue";
import LoadError from "../components/LoadError.vue";
import NameCell from "../components/NameCell.vue";
import Notice from "../components/Notice.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTemplate from "../components/PageTemplate.vue";
import SectionCard from "../components/SectionCard.vue";
import StatusBadge from "../components/StatusBadge.vue";
import { campaignFormsApi, enquiryPageApi, serverMessage } from "../crm/crmApi";

// The Company Admin's campaign forms (SOS-P4-11). Every change is saved on the server and the list read
// back. The Lead intake key is shown once, when it is made, and is kept here only until the page is left.
const PLACEHOLDER = "PASTE_YOUR_LEAD_INTAKE_KEY";
const placeholder = PLACEHOLDER;
const forms = ref([]);
const offered = ref([]);
const alwaysAsked = ref([]);
const statuses = ref(["Active", "Off"]);
const defaultWording = ref("");
const companyName = ref("");
const rotateWarning = ref("");
const error = ref("");
const loading = ref(true);
const saving = ref(false);
const showArchived = ref(false);
const editing = ref(false);
const editingName = ref("");
const snippets = ref(null);
const snippetTitle = ref("the form");
const copied = ref(false);
const confirmingKey = ref(false);
const freshKey = ref("");
const ask = ref(null);
const enquiry = ref(null);
const confirmingEnquiryKey = ref(false);

async function loadEnquiry() {
	try {
		enquiry.value = await enquiryPageApi.get();
	} catch (e) {
		error.value = serverMessage(e, "The Enquiry page link could not be read.");
	}
}

async function rotateEnquiry() {
	confirmingEnquiryKey.value = false;
	error.value = "";
	try {
		enquiry.value = await enquiryPageApi.rotate();
	} catch (e) {
		error.value = serverMessage(e, "The key could not be made.");
	}
}

const columns = [
	{ key: "form_name", label: "Form", primary: true, sortable: true },
	{ key: "status", label: "Status" },
	{ key: "domains", label: "Allowed domains" },
	{ key: "fields", label: "Fields" },
];
const statusOptions = computed(() => statuses.value.map((s) => ({ label: s, value: s })));
const blank = () => ({
	form_name: "",
	campaign_tag: "",
	status: "Active",
	consent_wording: defaultWording.value,
	allowed_domains: "",
	chosen: Object.fromEntries(offered.value.map((f) => [f, alwaysAsked.value.includes(f)])),
});
const form = reactive({ ...blank() });
const preview = computed(() => form.consent_wording.split("{company}").join(companyName.value));
const fieldLabel = (f) => f.charAt(0).toUpperCase() + f.slice(1);

async function load() {
	try {
		const data = await campaignFormsApi.list(showArchived.value ? 1 : 0);
		forms.value = data.forms;
		offered.value = data.offered_fields;
		alwaysAsked.value = data.always_asked;
		statuses.value = data.statuses;
		defaultWording.value = data.default_wording;
		companyName.value = data.company_name || "the company";
		rotateWarning.value = data.rotate_warning;
	} catch (e) {
		error.value = serverMessage(e, "The campaign forms could not be loaded.");
	} finally {
		loading.value = false;
	}
}

function openAdd() {
	error.value = "";
	editingName.value = "";
	Object.assign(form, blank());
	editing.value = true;
}

function openEdit(row) {
	error.value = "";
	editingName.value = row.name;
	Object.assign(form, blank(), {
		form_name: row.form_name,
		campaign_tag: row.campaign_tag,
		status: row.status,
		consent_wording: row.consent_wording,
		allowed_domains: row.allowed_domains.join("\n"),
		chosen: Object.fromEntries(offered.value.map((f) => [f, row.fields.includes(f)])),
	});
	editing.value = true;
}

const closeForm = () => {
	editing.value = false;
	error.value = "";
};

async function save() {
	if (!form.form_name.trim() || !form.campaign_tag.trim()) {
		error.value = "Fill in the form name and the campaign tag.";
		return;
	}
	saving.value = true;
	error.value = "";
	const values = {
		form_name: form.form_name,
		campaign_tag: form.campaign_tag,
		status: form.status,
		fields: offered.value.filter((f) => form.chosen[f]),
		consent_wording: form.consent_wording,
		allowed_domains: form.allowed_domains,
	};
	try {
		await campaignFormsApi.save(values, editingName.value || null);
		editing.value = false;
		await load();
	} catch (e) {
		error.value = serverMessage(e, "The form could not be saved.");
	} finally {
		saving.value = false;
	}
}

async function run(action, fallback) {
	error.value = "";
	try {
		await action();
	} catch (e) {
		error.value = serverMessage(e, fallback);
	}
	await load();
}

async function showSnippets(row) {
	copied.value = false;
	try {
		snippets.value = await campaignFormsApi.snippets(row.name, freshKey.value || null);
		snippetTitle.value = row.form_name;
	} catch (e) {
		error.value = serverMessage(e, "The snippets could not be made.");
	}
}

// The test page (SOS-P4-12) is a plain page of this address that puts the form's snippet in a page the way a
// website would. It gets the snippet in the address fragment, which is never sent to a server.
async function openTestPage(row) {
	error.value = "";
	try {
		const made = await campaignFormsApi.snippets(row.name, freshKey.value || null);
		window.open(
			`/assets/sellos/campaign-form-test.html#${encodeURIComponent(made.embed)}`,
			"_blank",
			"noopener"
		);
	} catch (e) {
		error.value = serverMessage(e, "The test page could not be opened.");
	}
}

async function rotate() {
	confirmingKey.value = false;
	error.value = "";
	try {
		const result = await campaignFormsApi.rotateKey();
		freshKey.value = result.key;
		rotateWarning.value = result.warning;
	} catch (e) {
		error.value = serverMessage(e, "The key could not be made.");
	}
}

async function copy(text) {
	try {
		await navigator.clipboard.writeText(text);
		copied.value = true;
	} catch {
		copied.value = false;
	}
}

// Every row action is in the row menu (docs/DESIGN_SYSTEM.md, "Lists", rule c).
const rowActions = (r) =>
	r.archived
		? [
				{
					label: "Restore",
					onClick: () =>
						run(
							() => campaignFormsApi.restore(r.name),
							"The form could not be restored."
						),
				},
			]
		: [
				{ label: "Copy snippet", onClick: () => showSnippets(r) },
				{ label: "Open test page", onClick: () => openTestPage(r) },
				{ label: "Change", onClick: () => openEdit(r) },
				{
					label: r.status === "Active" ? "Turn off" : "Turn on",
					onClick: () =>
						run(
							() =>
								campaignFormsApi.save(
									{ status: r.status === "Active" ? "Off" : "Active" },
									r.name
								),
							"The form could not be changed."
						),
				},
				{
					label: "Archive",
					onClick: () =>
						(ask.value = {
							title: `Archive ${r.form_name}?`,
							text: "The form stops taking leads on your website. Leads it already brought in stay, and you can restore the form later.",
							confirmLabel: "Archive form",
							run: () =>
								run(
									() => campaignFormsApi.archive(r.name),
									"The form could not be archived."
								),
						}),
				},
			];

onMounted(() => {
	load();
	loadEnquiry();
});
</script>
