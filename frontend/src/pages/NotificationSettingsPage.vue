<template>
	<PageTemplate shape="form" data-testid="sellos-notification-settings">
		<template #header>
			<PageHeader
				title="Notification settings"
				text="Choose which alerts reach you in the app, by email, both or not at all."
				icon="lucide-bell"
			/>
		</template>

		<p v-if="notice" role="status" class="ui-text-small" data-testid="sellos-prefs-notice">
			{{ notice }}
		</p>
		<p v-if="error" role="alert" class="ui-text-error" data-testid="sellos-prefs-error">
			{{ error }}
		</p>
		<LoadingSkeleton v-if="!loaded && !error" />

		<template v-if="loaded">
			<SectionCard
				title="Your alerts"
				help="With no choice made, an alert is in the app only. Your choice overrides the company's."
				data-testid="sellos-prefs-mine"
			>
				<FieldGrid>
					<FormField
						v-for="row in mine"
						:key="row.event"
						v-model="row.own"
						type="select"
						:label="row.event"
						:options="ownOptions(row)"
						:data-testid="`sellos-pref-${slug(row.event)}`"
					/>
				</FieldGrid>
			</SectionCard>

			<SectionCard
				title="Quiet hours"
				help="No email is sent during quiet hours, in India time. An email due then is sent when they end. Leave both empty for none."
				data-testid="sellos-prefs-quiet"
			>
				<FieldGrid>
					<FormField
						v-model="quietFrom"
						type="time"
						label="No email from"
						data-testid="sellos-pref-quiet-from"
					/>
					<FormField
						v-model="quietTo"
						type="time"
						label="No email until"
						data-testid="sellos-pref-quiet-to"
					/>
				</FieldGrid>
				<template #footer>
					<AppButton variant="primary" data-testid="sellos-prefs-save" @click="saveMine">
						Save my settings
					</AppButton>
				</template>
			</SectionCard>

			<SectionCard
				v-if="isAdmin"
				title="Company defaults"
				help="What each alert does for people who have not chosen. A person's own choice overrides it."
				data-testid="sellos-prefs-company"
			>
				<FieldGrid>
					<FormField
						v-for="row in company"
						:key="row.event"
						v-model="row.channel"
						type="select"
						:label="row.event"
						:options="channels"
						:data-testid="`sellos-default-${slug(row.event)}`"
					/>
				</FieldGrid>
				<template #footer>
					<AppButton
						variant="primary"
						data-testid="sellos-defaults-save"
						@click="saveCompany"
					>
						Save company defaults
					</AppButton>
				</template>
			</SectionCard>
		</template>
	</PageTemplate>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";

import AppButton from "../components/AppButton.vue";
import FieldGrid from "../components/FieldGrid.vue";
import FormField from "../components/FormField.vue";
import LoadingSkeleton from "../components/LoadingSkeleton.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTemplate from "../components/PageTemplate.vue";
import SectionCard from "../components/SectionCard.vue";
import { serverMessage } from "../crm/crmApi";
import { preferencesApi } from "../notifications/preferencesApi";
import { session } from "../session";

// Notification settings (SOS-P7-12): each person's channel for every alert type and quiet hours, and, for a
// Company Admin, the company's defaults.
const mine = ref([]);
const company = ref([]);
const channels = ref([]);
const quietFrom = ref("");
const quietTo = ref("");
const loaded = ref(false);
const error = ref("");
const notice = ref("");

const isAdmin = computed(() => session.roles.includes("SellOS Company Admin"));
const slug = (event) => event.toLowerCase().replace(/[^a-z0-9]+/g, "-");
// A person's list opens with "Company default" (no choice of their own) and says what that is today.
const ownOptions = (row) => [
	{ label: `Company default (${row.company_default})`, value: "" },
	...channels.value.map((channel) => ({ label: channel, value: channel })),
];

function applyMine(result) {
	mine.value = result.alerts.map((row) => ({ ...row }));
	channels.value = result.channels;
	quietFrom.value = result.quiet_from;
	quietTo.value = result.quiet_to;
}

async function load() {
	try {
		applyMine(await preferencesApi.mine());
		if (isAdmin.value) company.value = (await preferencesApi.defaults()).alerts;
	} catch (e) {
		error.value = serverMessage(e, "The notification settings could not be loaded.");
	} finally {
		loaded.value = true;
	}
}

async function saveMine() {
	error.value = "";
	notice.value = "";
	try {
		const alerts = Object.fromEntries(mine.value.map((row) => [row.event, row.own]));
		applyMine(await preferencesApi.saveMine(alerts, quietFrom.value, quietTo.value));
		notice.value = "Your notification settings are saved.";
	} catch (e) {
		error.value = serverMessage(e, "Your notification settings could not be saved.");
	}
}

async function saveCompany() {
	error.value = "";
	notice.value = "";
	try {
		const defaults = Object.fromEntries(company.value.map((row) => [row.event, row.channel]));
		company.value = (await preferencesApi.saveDefaults(defaults)).alerts;
		applyMine(await preferencesApi.mine());
		notice.value = "The company defaults are saved.";
	} catch (e) {
		error.value = serverMessage(e, "The company defaults could not be saved.");
	}
}

onMounted(load);
</script>
