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
					:selected="selectedId"
					:read-only="readOnly"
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
			<div v-if="!readOnly" class="flex justify-end">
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
// engine runs. A Company Admin edits and saves a Draft; a Sales Manager sees it read only. Publishing, the test
// panel and the version list are SOS-WA-5 to SOS-WA-7.
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";

import AppButton from "../components/AppButton.vue";
import EmptyState from "../components/EmptyState.vue";
import FlowCanvas from "../components/FlowCanvas.vue";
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

const palette = computed(() => paletteFrom(schemas.value));
const selectedStep = computed(() =>
	graph.value && selectedId.value ? stepById(graph.value, selectedId.value) : null
);
const problems = computed(() => (graph.value ? graphProblems(graph.value, schemas.value) : []));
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
	} catch (e) {
		error.value = serverMessage(e, "The draft could not be saved.");
	} finally {
		saving.value = false;
	}
}

onMounted(load);
</script>
