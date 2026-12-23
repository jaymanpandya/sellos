<template>
	<SectionCard
		title="Alert email intake"
		help="Housing.com, 99acres and MagicBricks email saved search alerts. SellOS reads those emails from one mailbox and puts the listings under To review. It never opens a portal page or a link."
		class="mt-ui-md"
		data-testid="sellos-alerts"
	>
		<LoadError v-if="loadError" :message="loadError" @retry="load" />
		<template v-else-if="intake">
			<Notice :tone="intake.connected ? 'info' : 'warning'" testid="sellos-alerts-state">
				{{ intake.state_line }}
			</Notice>
			<p
				v-if="intake.last_checked"
				class="ui-text-muted mt-ui-sm"
				data-testid="sellos-alerts-last"
			>
				Last read {{ formatWhen(intake.last_checked) }}. {{ intake.last_result }}
			</p>
			<Notice v-if="notice" class="mt-ui-sm" testid="sellos-alerts-notice">{{
				notice
			}}</Notice>
			<p
				v-if="error"
				role="alert"
				class="ui-text-error mt-ui-sm"
				data-testid="sellos-alerts-error"
			>
				{{ error }}
			</p>
			<div class="mt-ui-md grid gap-ui-md md:grid-cols-2">
				<FormField
					v-model="form.host"
					label="Mail server (IMAP)"
					data-testid="sellos-alerts-host"
				/>
				<FormField
					v-model="form.port"
					type="number"
					label="Port"
					data-testid="sellos-alerts-port"
				/>
				<FormField
					v-model="form.user"
					label="Mailbox name"
					data-testid="sellos-alerts-user"
				/>
				<FormField
					v-model="form.password"
					type="password"
					label="Mailbox password"
					:hint="
						intake.password_saved
							? 'A password is saved. Leave this empty to keep it.'
							: ''
					"
					data-testid="sellos-alerts-password"
				/>
				<FormField
					v-model="form.folder"
					label="Folder"
					data-testid="sellos-alerts-folder"
				/>
				<FormField
					v-model="form.enabled"
					type="checkbox"
					label="Read alert emails every hour"
					data-testid="sellos-alerts-enabled"
				/>
			</div>
			<p class="ui-text-strong mt-ui-lg">Which emails are alerts</p>
			<div
				v-for="(rule, index) in form.rules"
				:key="index"
				class="mt-ui-sm grid gap-ui-md md:grid-cols-3"
				data-testid="sellos-alerts-rule"
			>
				<FormField
					v-model="rule.portal"
					type="select"
					label="Portal"
					:options="intake.portals"
				/>
				<FormField v-model="rule.sender_domain" label="Sender domain" />
				<FormField
					v-model="rule.subject_words"
					label="Subject contains any of"
					hint="Words or phrases with commas between them."
				/>
			</div>
			<div class="mt-ui-sm flex flex-wrap gap-ui-sm">
				<AppButton type="button" data-testid="sellos-alerts-add-rule" @click="addRule">
					Add a rule
				</AppButton>
				<AppButton
					v-if="form.rules.length > 1"
					type="button"
					data-testid="sellos-alerts-remove-rule"
					@click="form.rules.pop()"
				>
					Remove the last rule
				</AppButton>
			</div>
		</template>
		<template v-if="intake && !loadError" #footer>
			<AppButton
				type="button"
				:disabled="busy"
				data-testid="sellos-alerts-check"
				@click="checkNow"
			>
				Read now
			</AppButton>
			<AppButton
				type="button"
				:disabled="busy"
				data-testid="sellos-alerts-test"
				@click="test"
			>
				Test connection
			</AppButton>
			<AppButton
				type="button"
				variant="primary"
				:disabled="busy"
				data-testid="sellos-alerts-save"
				@click="save"
			>
				Save mailbox
			</AppButton>
		</template>
	</SectionCard>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";

import AppButton from "../components/AppButton.vue";
import FormField from "../components/FormField.vue";
import LoadError from "../components/LoadError.vue";
import Notice from "../components/Notice.vue";
import SectionCard from "../components/SectionCard.vue";
import { serverMessage } from "../crm/crmApi";
import { formatWhen } from "../format";
import { alertsApi } from "./alertsApi";

const intake = ref(null);
const loadError = ref("");
const error = ref("");
const notice = ref("");
const busy = ref(false);
const form = reactive({
	host: "",
	port: 993,
	user: "",
	password: "",
	folder: "INBOX",
	enabled: false,
	rules: [],
});

function show(data) {
	intake.value = data;
	Object.assign(form, {
		host: data.host,
		port: data.port,
		user: data.user,
		password: "",
		folder: data.folder,
		enabled: Boolean(data.enabled),
		rules: data.rules.map((r) => ({ ...r })),
	});
}
async function load() {
	loadError.value = "";
	try {
		show(await alertsApi.get());
	} catch (e) {
		loadError.value = serverMessage(e, "The alert email intake could not be loaded.");
	}
}
function addRule() {
	form.rules.push({ portal: intake.value.portals[0], sender_domain: "", subject_words: "" });
}
async function run(action, fallback) {
	busy.value = true;
	error.value = "";
	notice.value = "";
	try {
		await action();
	} catch (e) {
		error.value = serverMessage(e, fallback);
	} finally {
		busy.value = false;
	}
}
const save = () =>
	run(async () => {
		show(await alertsApi.save({ ...form, enabled: form.enabled ? 1 : 0 }));
		notice.value = "Mailbox saved.";
	}, "The mailbox could not be saved.");
const test = () =>
	run(async () => {
		const done = await alertsApi.test();
		show(done.intake);
		if (done.ok) notice.value = done.message;
		else error.value = done.message;
	}, "The connection could not be tested.");
const checkNow = () =>
	run(async () => {
		notice.value = (await alertsApi.checkNow()).message;
	}, "The mailbox could not be read.");

onMounted(load);
</script>
