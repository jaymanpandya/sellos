<template>
	<PageTemplate shape="record" data-testid="sellos-flow-page">
		<template #header>
			<RecordHeader
				:title="flow ? flow.flow_name : 'Flow'"
				:line="statusLine"
				back-to="/crm/flows"
				back-label="All flows"
			/>
		</template>

		<div v-if="loadError" data-testid="sellos-flow-load-error">
			<LoadError :message="loadError" @retry="load" />
		</div>
		<LoadingSkeleton v-else-if="!graph" />

		<div v-else class="space-y-ui-md">
			<Notice v-if="readOnly" title="Read only" testid="sellos-flow-readonly">
				You can look at this flow and move around the canvas. Only a Company Admin changes
				it.
			</Notice>
			<Notice v-else title="Drafts never run" testid="sellos-flow-draft-note">
				Saving writes a draft. The flow keeps answering with its published version until a
				draft is published.
			</Notice>

			<div class="grid gap-ui-md lg:grid-cols-[minmax(0,1fr)_22rem]">
				<FlowCanvas
					:graph="graph"
					:schemas="schemas"
					:palette="palette"
					:issues="issues"
					:selected="selectedId"
					:read-only="readOnly"
					:highlight="highlight"
					@add="onAdd"
					@move="onMove"
					@connect="onConnect"
					@disconnect="onDisconnect"
					@select="selectedId = $event"
				/>
				<div>
					<StepPanel
						v-if="selectedStep"
						:key="selectedStep.id"
						:step="selectedStep"
						:graph="graph"
						:schemas="schemas"
						:pickers="pickers"
						:read-only="readOnly"
						@update="onUpdate"
						@delete="onDelete"
						@connect="(handle, target) => onConnect(selectedStep.id, handle, target)"
						@disconnect="(handle) => onDisconnect(selectedStep.id, handle)"
					/>
					<EmptyState
						v-else
						title="Pick a step"
						text="Click a step on the canvas to edit it."
						icon="lucide-mouse-pointer-click"
						data-testid="sellos-flow-panel-empty"
					/>
				</div>
			</div>

			<!-- Versions, publish, roll back and the kill switch (SOS-WA-7). -->
			<FlowVersionsPanel
				:flow="flow"
				:is-admin="isAdmin"
				:local-problems="problems"
				@changed="onVersionsChanged"
			/>

			<!-- The test panel (SOS-WA-6): a Company Admin and a Sales Manager both open it. -->
			<FlowTestPanel :flow="flow.name" :version="version" @highlight="onHighlight" />

			<!-- The server's verdict (SOS-WA-5): each problem sits on its step above; this is the count, the
				rules that always apply and what stops a publish. -->
			<Notice
				v-if="validation"
				:tone="counts.errors ? 'warning' : 'info'"
				:title="verdictTitle"
				testid="sellos-flow-verdict"
			>
				<p v-if="counts.errors">
					A flow with an error cannot be published. Each error is shown on its step with
					the way to fix it.
				</p>
				<p v-else-if="counts.warnings">
					This flow can be published. A warning is kept with the version and shown in the
					run log.
				</p>
				<p v-else>Nothing is wrong with this flow.</p>
				<ul>
					<li
						v-for="p in flowLevel"
						:key="p.text"
						data-testid="sellos-flow-verdict-problem"
					>
						{{ p.text }}
					</li>
				</ul>
			</Notice>
			<Notice
				v-if="validation && validation.notes.length"
				title="Rules that always apply to this flow"
				testid="sellos-flow-rules"
			>
				<ul>
					<li
						v-for="n in validation.notes"
						:key="n.kind"
						:data-testid="`sellos-flow-rule-${n.kind}`"
					>
						{{ n.text }}
					</li>
				</ul>
				<p class="ui-text-small">These cannot be switched off in a flow.</p>
			</Notice>
			<Notice
				v-if="problems.length"
				tone="warning"
				title="Fix these before saving"
				testid="sellos-flow-problems"
			>
				<ul>
					<li v-for="p in problems" :key="`${p.step}-${p.field}`">
						<AppButton variant="link" type="button" @click="selectedId = p.step">
							{{ p.label }}
						</AppButton>
						: {{ p.text }}
					</li>
				</ul>
			</Notice>
			<p v-if="error" role="alert" class="ui-text-error" data-testid="sellos-flow-error">
				{{ error }}
			</p>
			<p v-if="saved" role="status" class="ui-text-small" data-testid="sellos-flow-saved">
				Draft saved as version {{ version.number }}.
			</p>
			<div v-if="!readOnly" class="flex justify-end gap-ui-sm">
				<AppButton
					type="button"
					:disabled="checking"
					data-testid="sellos-flow-check"
					@click="check"
				>
					Check flow
				</AppButton>
				<AppButton
					type="button"
					variant="primary"
					:disabled="saving"
					data-testid="sellos-flow-save"
					@click="save"
				>
					Save draft
				</AppButton>
			</div>
		</div>
	</PageTemplate>
</template>

<script setup>
// The flow page (SOS-WA-4): the canvas, the side panel and the pickers on the same Flow Version data the
// engine runs. A Company Admin edits and saves a Draft; a Sales Manager sees it read only. The server's validator (SOS-WA-5) judges the flow on
// every save and on a check, and the page only displays its verdict. The test panel (SOS-WA-6) runs the saved version. Versions, publishing and the kill switch
// are SOS-WA-7's panel.
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";

import AppButton from "../components/AppButton.vue";
import EmptyState from "../components/EmptyState.vue";
import FlowCanvas from "../components/FlowCanvas.vue";
import FlowTestPanel from "../components/FlowTestPanel.vue";
import FlowVersionsPanel from "../components/FlowVersionsPanel.vue";
import LoadError from "../components/LoadError.vue";
import LoadingSkeleton from "../components/LoadingSkeleton.vue";
import Notice from "../components/Notice.vue";
import PageTemplate from "../components/PageTemplate.vue";
import RecordHeader from "../components/RecordHeader.vue";
import { serverMessage } from "../crm/crmApi";
import { session } from "../session";
import {
	addStep,
	connect,
	deleteStep,
	disconnect,
	emptyGraph,
	graphProblems,
	issueCounts,
	issuesByStep,
	moveStep,
	paletteFrom,
	stepById,
	updateStep,
} from "../whatsapp/flowGraph";
import { flowsApi, pickerApi } from "../whatsapp/flowsApi";
import StepPanel from "../whatsapp/StepPanel.vue";

const route = useRoute();
const isAdmin = computed(() => session.roles.includes("SellOS Company Admin"));
const readOnly = computed(() => !isAdmin.value);

const flow = ref(null);
const schemas = ref(null);
const graph = ref(null);
const version = ref(null);
const pickers = ref({});
const selectedId = ref(null);
const loadError = ref("");
const error = ref("");
const saved = ref(false);
const saving = ref(false);
const checking = ref(false);
// The server's verdict on the flow (SOS-WA-5): { errors, warnings, notes, ok }. Shown on every load, every
// save and every check; a change made after it makes it stale, so it is cleared until the next check.
const validation = ref(null);

// The step the test panel's conversation is at, lit on the canvas (SOS-WA-6).
const highlight = ref({ current: null, path: [] });
const onHighlight = (value) => {
	highlight.value = value || { current: null, path: [] };
};

const palette = computed(() => paletteFrom(schemas.value));
const selectedStep = computed(() =>
	graph.value && selectedId.value ? stepById(graph.value, selectedId.value) : null
);
const problems = computed(() => (graph.value ? graphProblems(graph.value, schemas.value) : []));
const issues = computed(() => issuesByStep(validation.value));
// The check counts the canvas problems ("1 to fix") as errors too, so Check flow and Publish agree.
const counts = computed(() => {
	const c = issueCounts(validation.value);
	return { ...c, errors: c.errors + problems.value.length };
});
const flowLevel = computed(() => issues.value[""] || []);
const verdictTitle = computed(() => {
	const { errors, warnings } = counts.value;
	if (!errors && !warnings) return "Checked: no problems";
	const part = (n, word) => (n ? `${n} ${word}${n === 1 ? "" : "s"}` : "");
	return `Checked: ${[part(errors, "error"), part(warnings, "warning")]
		.filter(Boolean)
		.join(" and ")}`;
});
const statusLine = computed(() => {
	if (!flow.value) return "";
	const shown = version.value
		? `Showing version ${version.value.number} (${version.value.status})`
		: "No version saved yet";
	return `${flow.value.status}. ${shown}.`;
});

async function load() {
	loadError.value = "";
	try {
		const [loadedSchemas, loadedFlow] = await Promise.all([
			flowsApi.schemas(),
			flowsApi.get(route.params.flow),
		]);
		schemas.value = loadedSchemas;
		flow.value = loadedFlow;
		version.value = loadedFlow.versions.find((v) => v.name === loadedFlow.version) || null;
		graph.value = loadedFlow.graph || emptyGraph();
		validation.value = loadedFlow.validation || null;
		selectedId.value = graph.value.start;
		loadPickers();
	} catch (e) {
		loadError.value = serverMessage(e, "The flow could not be loaded.");
	}
}

// The real lists. A list that cannot be read leaves its picker empty, and never blocks the canvas.
async function loadPickers() {
	const [templates, buyer, seller, sources, teams, users] = await Promise.allSettled([
		pickerApi.templates(),
		pickerApi.stages("Buyer"),
		pickerApi.stages("Seller"),
		pickerApi.sources(),
		pickerApi.teams(),
		isAdmin.value ? pickerApi.users() : Promise.resolve({ users: [] }),
	]);
	const got = (r, fallback) => (r.status === "fulfilled" ? r.value : fallback);
	pickers.value = {
		templates: got(templates, []),
		stages: [...got(buyer, []), ...got(seller, [])],
		sources: got(sources, { sources: [] }).sources,
		teams: got(teams, { teams: [] }).teams,
		users: (got(users, { users: [] }).users || []).filter(
			(u) =>
				u.enabled &&
				["SellOS Agent", "SellOS Sales Manager", "SellOS Company Admin"].includes(u.role)
		),
	};
}

// Each change is made on a copy of the graph and then shown; a refused change (a step that cannot go to
// itself) says why and leaves the graph as it was.
function change(fn) {
	if (readOnly.value) return;
	error.value = "";
	saved.value = false;
	try {
		graph.value = fn(graph.value);
		validation.value = null;
	} catch (e) {
		error.value = e.message;
	}
}
function onAdd(type, position) {
	change((g) => {
		const next = addStep(g, type, position, schemas.value);
		selectedId.value = next.steps[next.steps.length - 1].id;
		return next;
	});
}
const onMove = (id, position) => change((g) => moveStep(g, id, position));
const onConnect = (source, handle, target) =>
	change((g) => connect(g, source, handle, target, schemas.value));
const onDisconnect = (source, handle) => change((g) => disconnect(g, source, handle));
const onUpdate = (patch) => change((g) => updateStep(g, selectedId.value, patch));
function onDelete() {
	const id = selectedId.value;
	change((g) => deleteStep(g, id));
	if (!stepById(graph.value, id)) selectedId.value = null;
}

async function save() {
	error.value = "";
	saved.value = false;
	if (problems.value.length) {
		error.value = "Some steps need fixing before the draft can be saved.";
		return;
	}
	saving.value = true;
	try {
		const draft = version.value?.status === "Draft" ? version.value.name : undefined;
		const row = await flowsApi.saveDraft(flow.value.name, graph.value, draft);
		version.value = { name: row.name, number: row.number, status: row.status };
		saved.value = true;
		validation.value = row.validation || null;
		// The version list shows the draft just saved (SOS-WA-7).
		const fresh = await flowsApi.get(flow.value.name, row.name);
		flow.value = { ...flow.value, versions: fresh.versions };
	} catch (e) {
		error.value = serverMessage(e, "The draft could not be saved.");
	} finally {
		saving.value = false;
	}
}

// A publish, a roll back or the kill switch changed the flow: read it again, so the canvas shows the live version.
async function onVersionsChanged() {
	saved.value = false;
	await load();
}

// Ask the server what is wrong with the canvas as it is now, saved or not.
async function check() {
	error.value = "";
	checking.value = true;
	try {
		validation.value = await flowsApi.validate(graph.value);
	} catch (e) {
		error.value = serverMessage(e, "The flow could not be checked.");
	} finally {
		checking.value = false;
	}
}

onMounted(load);
</script>
