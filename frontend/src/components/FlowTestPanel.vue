<template>
	<SectionCard
		title="Test panel"
		tag="Nothing is sent"
		help="Try the saved flow against a pretend conversation. No message goes out and no lead, task, visit or consent record is written."
		data-testid="sellos-flow-test"
	>
		<Notice v-if="!version" title="Nothing to test yet" testid="sellos-flow-test-none">
			Save a draft first. The panel runs a saved version.
		</Notice>

		<div v-else class="space-y-ui-md">
			<p class="ui-text-small" data-testid="sellos-flow-test-version">
				Testing version {{ version.number }} ({{ version.status }}). Save the draft first
				to test later changes.
			</p>

			<fieldset
				:disabled="started"
				class="space-y-ui-sm"
				data-testid="sellos-flow-test-setup"
			>
				<FormField
					v-model="window"
					type="select"
					label="Time"
					:options="windowChoices"
					data-testid="sellos-flow-test-window"
				/>
				<FormField
					v-model="consent"
					type="select"
					label="The lead's consent status"
					:options="consentChoices"
					hint="A warning only. It never stops a message."
					data-testid="sellos-flow-test-consent"
				/>
				<Disclosure title="The lead's fields" testid="sellos-flow-test-lead-box">
					<FormField
						v-for="f in leadFields"
						:key="f.fieldname"
						v-model="lead[f.fieldname]"
						:type="f.options.length ? 'select' : 'text'"
						:options="
							f.options.length
								? [
										{ label: 'Not set', value: '' },
										...f.options.map((o) => ({ label: o, value: o })),
								  ]
								: []
						"
						:label="f.label"
						:data-testid="`sellos-flow-test-lead-${f.fieldname}`"
					/>
				</Disclosure>
			</fieldset>

			<div class="flex flex-wrap gap-ui-sm">
				<AppButton
					v-if="!started"
					variant="primary"
					type="button"
					:disabled="busy"
					data-testid="sellos-flow-test-start"
					@click="start"
				>
					Start the test
				</AppButton>
				<AppButton
					v-else
					type="button"
					:disabled="busy"
					data-testid="sellos-flow-test-reset"
					@click="reset"
				>
					Start again
				</AppButton>
			</div>

			<p
				v-if="error"
				role="alert"
				class="ui-text-error"
				data-testid="sellos-flow-test-error"
			>
				{{ error }}
			</p>

			<template v-if="result">
				<ul class="space-y-ui-sm" data-testid="sellos-flow-test-transcript">
					<li
						v-for="(entry, n) in result.transcript"
						:key="n"
						:data-testid="`sellos-flow-test-entry-${entry.from}`"
					>
						<span class="ui-text-strong">{{ who(entry) }}:</span>
						<span class="ui-text-body"> {{ said(entry) }}</span>
						<span
							v-if="entry.content && entry.content.options"
							class="flex flex-wrap gap-ui-xs"
						>
							<AppButton
								v-for="o in entry.content.options"
								:key="o.id"
								type="button"
								:disabled="busy || !isLastBot(n)"
								:data-testid="`sellos-flow-test-choice-${o.id}`"
								@click="tap(entry.content.kind, o)"
							>
								{{ o.title }}
							</AppButton>
						</span>
					</li>
				</ul>

				<p class="ui-text-small" data-testid="sellos-flow-test-state">
					{{ stateLine }}
				</p>

				<Notice
					v-if="result.warnings.length"
					tone="warning"
					title="Warning"
					testid="sellos-flow-test-warning"
				>
					<ul>
						<li v-for="w in result.warnings" :key="w">{{ w }}</li>
					</ul>
				</Notice>

				<div class="space-y-ui-sm">
					<FormField
						v-model="typed"
						label="Type as the customer"
						data-testid="sellos-flow-test-input"
						@keyup.enter="sendTyped"
					/>
					<div class="flex flex-wrap gap-ui-sm">
						<AppButton
							variant="primary"
							type="button"
							:disabled="busy || !typed"
							data-testid="sellos-flow-test-send"
							@click="sendTyped"
						>
							Send
						</AppButton>
						<AppButton
							type="button"
							:disabled="busy"
							data-testid="sellos-flow-test-stop"
							@click="send({ kind: 'stop' })"
						>
							Send STOP
						</AppButton>
						<AppButton
							type="button"
							:disabled="busy"
							data-testid="sellos-flow-test-image"
							@click="send({ kind: 'image' })"
						>
							Send an image
						</AppButton>
					</div>
					<FormField
						v-model="pass"
						type="select"
						label="Let time pass"
						:options="PASS_CHOICES"
						data-testid="sellos-flow-test-pass"
					/>
					<div class="flex flex-wrap gap-ui-sm">
						<AppButton
							type="button"
							:disabled="busy"
							data-testid="sellos-flow-test-pass-go"
							@click="send({ kind: 'time', hours: Number(pass) })"
						>
							Let time pass
						</AppButton>
						<AppButton
							v-if="result.waiting_for === 'time'"
							type="button"
							:disabled="busy"
							data-testid="sellos-flow-test-skip"
							@click="send({ kind: 'time', skip_wait: true })"
						>
							Skip the wait
						</AppButton>
					</div>
				</div>

				<div data-testid="sellos-flow-test-answers">
					<p class="ui-text-strong">Answers saved</p>
					<p v-if="!answerRows.length" class="ui-text-muted">None yet.</p>
					<ul v-else>
						<li
							v-for="[key, value] in answerRows"
							:key="key"
							data-testid="sellos-flow-test-answer"
						>
							{{ key }}: {{ value }}
						</li>
					</ul>
				</div>

				<div data-testid="sellos-flow-test-records">
					<p class="ui-text-strong">Records that would be created</p>
					<p v-if="!result.records.length" class="ui-text-muted">None yet.</p>
					<ul v-else>
						<li
							v-for="(r, n) in result.records"
							:key="n"
							data-testid="sellos-flow-test-record"
							:data-kind="r.kind"
						>
							<span class="ui-text-strong">{{ r.kind }}:</span> {{ r.summary }}
						</li>
					</ul>
				</div>

				<ul data-testid="sellos-flow-test-events">
					<li
						v-for="(e, n) in result.events"
						:key="n"
						class="ui-text-small"
						data-testid="sellos-flow-test-event"
						:data-step="e.step"
						:data-result="e.result"
						:data-rule="e.rule || ''"
					>
						{{ e.step }}: {{ e.result
						}}<template v-if="e.detail"> ({{ e.detail }})</template>
					</li>
				</ul>
			</template>
		</div>
	</SectionCard>
</template>

<script setup>
// The flow test panel (SOS-WA-6). It is the customer's side of a pretend conversation: type, tap a button, send
// a STOP or an image, let time pass. The server runs the engine's own dry run and sends back the whole
// transcript, the step the run is at, the answers and the records that would be made; the panel only displays
// them and tells the canvas which step to light. Nothing is sent and no lead is written; the one thing kept is
// the run, marked Test, in the run log. The whole conversation is sent on every turn, so the page holds no
// state the server does not know.
import { computed, onMounted, reactive, ref, watch } from "vue";

import { serverMessage } from "../crm/crmApi";
import { flowsApi } from "../whatsapp/flowsApi";
import AppButton from "./AppButton.vue";
import Disclosure from "./Disclosure.vue";
import FormField from "./FormField.vue";
import Notice from "./Notice.vue";
import SectionCard from "./SectionCard.vue";

const props = defineProps({
	flow: { type: String, required: true },
	version: { type: Object, default: null },
});
const emit = defineEmits(["highlight"]);

const PASS_CHOICES = [
	{ label: "1 hour", value: "1" },
	{ label: "6 hours", value: "6" },
	{ label: "1 day", value: "24" },
	{ label: "25 hours", value: "25" },
	{ label: "2 days", value: "48" },
];

const options = ref(null);
const window = ref("inside");
const consent = ref("Unknown");
const lead = reactive({});
const events = ref([]);
const result = ref(null);
const testRun = ref("");
const startedAt = ref("");
const typed = ref("");
const pass = ref("1");
const busy = ref(false);
const error = ref("");

const started = computed(() => result.value !== null);
const windowChoices = computed(() =>
	(options.value?.windows || []).map((w) => ({ label: w.label, value: w.value }))
);
const consentChoices = computed(() =>
	(options.value?.consent_statuses || []).map((s) => ({ label: s, value: s }))
);
const leadFields = computed(() => options.value?.lead_fields || []);
const answerRows = computed(() => Object.entries(result.value?.answers || {}));
const stateLine = computed(() => {
	const r = result.value;
	if (!r) return "";
	const waiting =
		r.state === "Waiting"
			? r.waiting_for === "time"
				? ` for a time (until ${r.wait_until})`
				: " for a reply"
			: "";
	const reason = r.failure_reason ? ` ${r.failure_reason}` : "";
	return `${r.state}${waiting}. The 24 hour window is ${
		r.window_open ? "open" : "closed"
	}. Consent: ${r.consent_status}.${reason}`;
});

const who = (entry) =>
	({ customer: "Customer", bot: "Bot", system: "Note" }[entry.from] || entry.from);
function said(entry) {
	if (entry.from === "customer") {
		if (entry.kind === "image") return entry.text ? `[image] ${entry.text}` : "[an image]";
		return entry.text;
	}
	if (entry.template) return `[template ${entry.template}]`;
	if (entry.content && entry.content.kind && !entry.content.options)
		return `[${entry.content.kind}] ${entry.text || ""}`.trim();
	return entry.text;
}
// Only the newest bot message can be tapped: a button of an old question is no longer on offer.
const isLastBot = (n) => {
	const rows = result.value.transcript;
	const last = rows.map((e) => e.from).lastIndexOf("bot");
	return n === last;
};

function lightUp() {
	emit(
		"highlight",
		result.value ? { current: result.value.current_step, path: result.value.path } : null
	);
}

async function run(list) {
	busy.value = true;
	error.value = "";
	try {
		const answer = await flowsApi.runTest(
			props.flow,
			props.version.name,
			list,
			{
				window: window.value,
				consent_status: consent.value,
				lead: Object.fromEntries(Object.entries(lead).filter(([, v]) => v)),
				started_at: startedAt.value || undefined,
			},
			testRun.value
		);
		result.value = answer;
		events.value = list;
		testRun.value = answer.test_run;
		startedAt.value = answer.started_at;
		lightUp();
		return true;
	} catch (e) {
		error.value = serverMessage(e, "The test could not be run.");
		return false;
	} finally {
		busy.value = false;
	}
}

const start = () => run([]);
async function send(event) {
	if (await run([...events.value, event])) typed.value = "";
}
const sendTyped = () => typed.value && send({ kind: "text", text: typed.value });
const tap = (kind, option) =>
	send({ kind: kind === "Buttons" ? "button" : "list", id: option.id, title: option.title });
function reset() {
	result.value = null;
	events.value = [];
	testRun.value = "";
	startedAt.value = "";
	error.value = "";
	lightUp();
}

// A different version is a different test: start from nothing.
watch(() => props.version?.name, reset);
onMounted(async () => {
	try {
		options.value = await flowsApi.testOptions();
		consent.value = options.value.consent_statuses[0];
	} catch (e) {
		error.value = serverMessage(e, "The test options could not be loaded.");
	}
});
</script>
