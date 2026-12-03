<template>
	<SectionCard
		:title="`${spec.label}`"
		:help="readOnly ? 'You can look at this step, not change it.' : step.id"
		data-testid="sellos-flow-panel"
		:data-step-id="step.id"
	>
		<fieldset
			:disabled="readOnly"
			class="space-y-ui-md"
			data-testid="sellos-flow-panel-fields"
		>
			<FormField
				:model-value="step.label || ''"
				label="Name on the canvas"
				hint="Optional."
				data-testid="sellos-flow-field-label"
				@update:model-value="set({ label: $event })"
			/>

			<div v-for="name in shown" :key="name" :data-testid="`sellos-flow-row-${name}`">
				<!-- A template picker: only approved, switched on templates. -->
				<template v-if="name === 'template' || name === 'fallback_template'">
					<FormField
						type="select"
						:label="fieldLabel(name)"
						:required="fields[name].required"
						:options="templateChoices"
						:model-value="step[name] || ''"
						:data-testid="`sellos-flow-field-${name}`"
						@update:model-value="setTemplate(name, $event)"
					/>
					<p
						v-if="chosenTemplate(name)"
						class="ui-text-small"
						:data-testid="`sellos-flow-template-info-${name}`"
					>
						Language {{ chosenTemplate(name).language }}.
						{{ chosenTemplate(name).variables }} variable{{
							chosenTemplate(name).variables === 1 ? "" : "s"
						}}.
					</p>
				</template>

				<!-- One value for each variable of the chosen template, with the fields it may carry. -->
				<template v-else-if="name === 'parameters' || name === 'fallback_parameters'">
					<template v-if="variableCount(name)">
						<div
							v-for="n in variableCount(name)"
							:key="n"
							class="mb-ui-sm"
							:data-testid="`sellos-flow-variable-${name}-${n}`"
						>
							<FormField
								:label="`Variable ${n}`"
								:model-value="(step[name] || [])[n - 1] || ''"
								:data-testid="`sellos-flow-variable-input-${name}-${n}`"
								@update:model-value="setParameter(name, n - 1, $event)"
							/>
							<FormField
								type="select"
								:label="`Insert a field into variable ${n}`"
								:options="[{ label: 'Choose a field', value: '' }, ...tokens]"
								model-value=""
								:data-testid="`sellos-flow-variable-token-${name}-${n}`"
								@update:model-value="insertToken(name, n - 1, $event)"
							/>
						</div>
					</template>
					<p v-else class="ui-text-muted">Choose the template first.</p>
				</template>

				<!-- Lists the company already has: sources and stages, and the lead fields an AI step may read. -->
				<template v-else-if="name in pickerLists">
					<p class="ui-text-strong">{{ fieldLabel(name) }}</p>
					<AppCheckbox
						v-for="option in pickerLists[name]"
						:key="option.value"
						:label="option.label"
						:model-value="(step[name] || []).includes(option.value)"
						:data-testid="`sellos-flow-check-${name}-${option.value}`"
						@update:model-value="toggle(name, option.value, $event)"
					/>
					<p v-if="!pickerLists[name].length" class="ui-text-muted">
						Nothing to pick yet.
					</p>
				</template>

				<FormField
					v-else-if="name === 'stage'"
					type="select"
					:label="fieldLabel(name)"
					:options="[{ label: 'Keep the stage', value: '' }, ...stageChoices]"
					:model-value="step.stage || ''"
					data-testid="sellos-flow-field-stage"
					@update:model-value="set({ stage: $event })"
				/>
				<FormField
					v-else-if="name === 'user'"
					type="select"
					:label="fieldLabel(name)"
					:required="fields.user.required"
					:options="[{ label: 'Choose an agent', value: '' }, ...userChoices]"
					:model-value="step.user || ''"
					data-testid="sellos-flow-field-user"
					@update:model-value="set({ user: $event })"
				/>
				<FormField
					v-else-if="name === 'team'"
					type="select"
					:label="fieldLabel(name)"
					:options="[{ label: 'Choose a team', value: '' }, ...teamChoices]"
					:model-value="step.team || ''"
					data-testid="sellos-flow-field-team"
					@update:model-value="set({ team: $event })"
				/>
				<FormField
					v-else-if="name === 'save_to'"
					type="select"
					:label="fieldLabel(name)"
					hint="Where the answer is kept."
					:options="saveChoices"
					:model-value="step.save_to || ''"
					data-testid="sellos-flow-field-save_to"
					@update:model-value="set({ save_to: $event })"
				/>

				<!-- Buttons or list choices. -->
				<template v-else-if="name === 'options'">
					<p class="ui-text-strong">Choices</p>
					<div
						v-for="(option, n) in step.options || []"
						:key="n"
						class="mb-ui-sm flex items-end gap-ui-sm"
					>
						<FormField
							class="flex-1"
							:label="`Choice ${n + 1}`"
							:model-value="option.title || ''"
							:data-testid="`sellos-flow-option-${n}`"
							@update:model-value="setOption(n, $event)"
						/>
						<AppButton
							type="button"
							:data-testid="`sellos-flow-option-remove-${n}`"
							@click="removeOption(n)"
						>
							Remove
						</AppButton>
					</div>
					<AppButton
						type="button"
						data-testid="sellos-flow-option-add"
						@click="addOption"
					>
						Add a choice
					</AppButton>
				</template>

				<!-- Branch conditions. -->
				<template v-else-if="name === 'branches'">
					<p class="ui-text-strong">Conditions</p>
					<div
						v-for="(branch, n) in step.branches || []"
						:key="n"
						class="mb-ui-md"
						:data-testid="`sellos-flow-branch-${n}`"
					>
						<p v-if="!isSimple(branch.when)" class="ui-text-muted">
							A group of conditions, kept as it is.
						</p>
						<template v-else>
							<FormField
								type="select"
								:label="`If ${n + 1}: look at`"
								:options="[
									{ label: 'Choose a field', value: '' },
									...conditionFields,
								]"
								:model-value="branch.when.field || ''"
								:data-testid="`sellos-flow-branch-field-${n}`"
								@update:model-value="setCondition(n, { field: $event })"
							/>
							<FormField
								type="select"
								label="Compared how"
								:options="operatorChoices"
								:model-value="branch.when.op || ''"
								:data-testid="`sellos-flow-branch-op-${n}`"
								@update:model-value="setCondition(n, { op: $event })"
							/>
							<FormField
								v-if="!['empty', 'not_empty'].includes(branch.when.op)"
								label="Value"
								:hint="
									branch.when.op === 'in'
										? 'Separate the values with commas.'
										: ''
								"
								:model-value="conditionValue(branch.when)"
								:data-testid="`sellos-flow-branch-value-${n}`"
								@update:model-value="setCondition(n, { value: $event })"
							/>
							<p
								v-if="conditionError(branch.when)"
								class="ui-text-error"
								:data-testid="`sellos-flow-branch-error-${n}`"
							>
								{{ conditionError(branch.when) }}
							</p>
						</template>
						<AppButton
							type="button"
							:data-testid="`sellos-flow-branch-remove-${n}`"
							@click="removeBranch(n)"
						>
							Remove this condition
						</AppButton>
					</div>
					<AppButton
						type="button"
						data-testid="sellos-flow-branch-add"
						@click="addBranch"
					>
						Add a condition
					</AppButton>
				</template>

				<!-- The lead fields an update sets. -->
				<template v-else-if="name === 'fields'">
					<p class="ui-text-strong">Lead fields to set</p>
					<div
						v-for="[field, value] in Object.entries(step.fields || {})"
						:key="field"
						class="mb-ui-sm"
						:data-testid="`sellos-flow-lead-field-${field}`"
					>
						<FormField
							type="select"
							label="Lead field"
							:options="leadChoices"
							:model-value="field"
							:data-testid="`sellos-flow-lead-field-pick-${field}`"
							@update:model-value="renameLeadField(field, $event)"
						/>
						<FormField
							label="Set it to"
							:model-value="String(value)"
							:data-testid="`sellos-flow-lead-field-value-${field}`"
							@update:model-value="setLeadValue(field, $event)"
						/>
						<AppButton type="button" @click="removeLeadField(field)">Remove</AppButton>
					</div>
					<AppButton
						type="button"
						data-testid="sellos-flow-lead-field-add"
						@click="addLeadField"
					>
						Add a lead field
					</AppButton>
				</template>

				<!-- Everything else, from its schema. -->
				<AppCheckbox
					v-else-if="fields[name].kind === 'bool'"
					:label="fieldLabel(name)"
					:model-value="Boolean(step[name])"
					:data-testid="`sellos-flow-field-${name}`"
					@update:model-value="set({ [name]: $event ? true : undefined })"
				/>
				<FormField
					v-else-if="fields[name].kind === 'choice'"
					type="select"
					:label="fieldLabel(name)"
					:required="fields[name].required"
					:options="choiceOptions(name)"
					:model-value="step[name] ?? ''"
					:data-testid="`sellos-flow-field-${name}`"
					@update:model-value="setChoice(name, $event)"
				/>
				<FormField
					v-else-if="fields[name].kind === 'text_list'"
					type="textarea"
					:label="fieldLabel(name)"
					:required="fields[name].required"
					hint="One on each line."
					:model-value="(step[name] || []).join('\n')"
					:data-testid="`sellos-flow-field-${name}`"
					@update:model-value="setList(name, $event)"
				/>
				<FormField
					v-else-if="fields[name].kind === 'int' || fields[name].kind === 'number'"
					type="number"
					:label="fieldLabel(name)"
					:required="fields[name].required"
					:model-value="step[name] ?? ''"
					:data-testid="`sellos-flow-field-${name}`"
					@update:model-value="setNumber(name, $event)"
				/>
				<FormField
					v-else
					:type="fields[name].kind === 'text' ? 'textarea' : 'text'"
					:label="fieldLabel(name)"
					:required="fields[name].required"
					:hint="fields[name].kind === 'time' ? 'Like 09:30.' : ''"
					:model-value="step[name] ?? ''"
					:data-testid="`sellos-flow-field-${name}`"
					@update:model-value="set({ [name]: $event })"
				/>

				<!-- As it is typed: the problem with this field, in plain words. -->
				<p
					v-if="shownProblem(name)"
					role="alert"
					class="ui-text-error"
					:data-testid="`sellos-flow-error-${name}`"
				>
					{{ shownProblem(name) }}
				</p>
			</div>

			<!-- Where each way out of the step goes: the same connection the canvas draws, as a list. -->
			<div v-if="outputs.length" data-testid="sellos-flow-exits">
				<p class="ui-text-strong">Where it goes next</p>
				<FormField
					v-for="out in outputs"
					:key="out.id"
					type="select"
					:label="out.label"
					:options="[{ label: 'Nowhere yet', value: '' }, ...targetChoices]"
					:model-value="targetOf(out.id)"
					:data-testid="`sellos-flow-exit-${out.id}`"
					@update:model-value="goTo(out.id, $event)"
				/>
			</div>
		</fieldset>

		<template v-if="!readOnly && step.type !== 'trigger'" #footer>
			<AppButton
				type="button"
				variant="danger"
				data-testid="sellos-flow-delete"
				@click="emit('delete')"
			>
				Delete this step
			</AppButton>
		</template>
	</SectionCard>
</template>

<script setup>
// The side panel of the builder (SOS-WA-4): it edits the selected step from the step's schema (SOS-WA-1) and
// checks each field as it is typed, with the server's own words. Pickers offer the real lists (approved
// templates, stages, sources, teams, agents, the lead's fields); nothing the company has is typed by hand
// where a list can offer it. It changes nothing itself: it says what changed and the page changes the graph.
import { computed, reactive, watch } from "vue";

import AppButton from "../components/AppButton.vue";
import AppCheckbox from "../components/AppCheckbox.vue";
import FormField from "../components/FormField.vue";
import SectionCard from "../components/SectionCard.vue";
import {
	CONDITION_LABELS,
	conditionFieldOptions,
	conditionProblem,
	fieldLabel,
	leadFieldOptions,
	outputsOf,
	slug,
	stepProblems,
	templateOptions,
	tokenOptions,
	visibleFields,
} from "./flowGraph";

const props = defineProps({
	step: { type: Object, required: true },
	graph: { type: Object, required: true },
	schemas: { type: Object, required: true },
	pickers: { type: Object, default: () => ({}) },
	readOnly: { type: Boolean, default: false },
});
const emit = defineEmits(["update", "delete", "connect", "disconnect"]);

const spec = computed(() => props.schemas.steps[props.step.type]);
const fields = computed(() => spec.value.fields);
const shown = computed(() =>
	visibleFields(props.step, props.schemas).filter(
		(n) => !["routes", "records", "else"].includes(n)
	)
);
const problems = computed(() => stepProblems(props.step, props.schemas));
const outputs = computed(() => outputsOf(props.step, props.schemas));

// A missing value is not reported until the person has been at the field.
const touched = reactive({});
watch(
	() => props.step.id,
	() => Object.keys(touched).forEach((k) => delete touched[k])
);
const shownProblem = (name) => {
	const text = problems.value[name];
	if (!text) return "";
	const blank = props.step[name] === undefined;
	return blank && !touched[name] ? "" : text;
};

function set(patch) {
	for (const key of Object.keys(patch)) touched[key] = true;
	emit("update", patch);
}

// -- pickers ---------------------------------------------------------------------------------------------------
const templates = computed(() => templateOptions(props.pickers.templates));
const templateChoices = computed(() => [
	{ label: "Choose a template", value: "" },
	...templates.value,
]);
const chosenTemplate = (name) => templates.value.find((t) => t.value === props.step[name]);
const variableCount = (name) =>
	chosenTemplate(name === "parameters" ? "template" : "fallback_template")?.variables || 0;
const tokens = computed(() => tokenOptions(props.graph, props.schemas));
const stageChoices = computed(() =>
	(props.pickers.stages || []).map((s) => ({
		value: s.name,
		label: s.pipeline === "Seller" ? `${s.label} (seller)` : s.label,
	}))
);
const sourceChoices = computed(() =>
	(props.pickers.sources || []).map((s) => ({ value: s.name, label: s.name }))
);
const userChoices = computed(() =>
	(props.pickers.users || []).map((u) => ({ value: u.email, label: u.full_name || u.email }))
);
const teamChoices = computed(() =>
	(props.pickers.teams || []).map((t) => ({ value: t.name, label: t.team_name }))
);
const pickerLists = computed(() => ({
	sources: sourceChoices.value,
	stages: stageChoices.value,
	to_stages: stageChoices.value,
	from_stages: stageChoices.value,
	data: leadFieldOptions(props.schemas, "lead_fields_readable").map((o) => ({
		value: `lead.${o.value}`,
		label: o.label,
	})),
}));
const leadChoices = computed(() => leadFieldOptions(props.schemas));
const conditionFields = computed(() => conditionFieldOptions(props.graph, props.schemas));
const operatorChoices = computed(() => [
	{ label: "Choose how", value: "" },
	...(props.schemas.condition_ops || []).map((op) => ({
		value: op,
		label: CONDITION_LABELS[op] || op,
	})),
]);
const saveChoices = computed(() => [
	{ label: "Keep it in this flow only", value: "" },
	...(props.step.key
		? [{ label: `This flow: ${props.step.key}`, value: `answer.${props.step.key}` }]
		: []),
	...leadChoices.value.map((o) => ({ label: `Lead: ${o.label}`, value: `lead.${o.value}` })),
]);

const choiceOptions = (name) => [
	...(fields.value[name].required ? [] : [{ label: "Not set", value: "" }]),
	...fields.value[name].choices.map((c) => ({ label: c.replace(/_/g, " "), value: c })),
];

// -- changes ---------------------------------------------------------------------------------------------------
const TRIGGER_PARAMS = [
	"keywords",
	"match",
	"intents",
	"reply_ids",
	"sources",
	"every",
	"at",
	"stages",
	"to_stages",
	"from_stages",
	"max_leads",
	"days_before",
];
function setChoice(name, value) {
	if (props.step.type === "trigger" && name === "kind") {
		// A new kind starts clean: the old kind's parameters would be refused.
		set({ ...Object.fromEntries(TRIGGER_PARAMS.map((p) => [p, undefined])), kind: value });
	} else if (props.step.type === "ask" && name === "input") {
		set({ input: value, options: undefined, button: undefined });
	} else if (props.step.type === "ai" && name === "task") {
		set({ task: value, labels: undefined, routes: undefined });
	} else set({ [name]: value });
}
function setTemplate(name, value) {
	const params = name === "template" ? "parameters" : "fallback_parameters";
	set({ [name]: value, [params]: undefined });
}
function setParameter(name, at, value) {
	const list = [...(props.step[name] || [])];
	while (list.length < variableCount(name)) list.push("");
	list[at] = value;
	set({ [name]: list.every((v) => !v) ? undefined : list });
}
function insertToken(name, at, token) {
	if (!token) return;
	setParameter(name, at, `${(props.step[name] || [])[at] || ""}${token}`);
}
function setNumber(name, value) {
	set({ [name]: value === "" || value === null ? undefined : Number(value) });
}
function setList(name, text) {
	const items = String(text)
		.split("\n")
		.map((l) => l.trim())
		.filter(Boolean);
	set({ [name]: items.length ? items : undefined });
}
function toggle(name, value, on) {
	const list = new Set(props.step[name] || []);
	if (on) list.add(value);
	else list.delete(value);
	set({ [name]: [...list] });
}
function addOption() {
	set({
		options: [
			...(props.step.options || []),
			{ id: `choice_${(props.step.options || []).length + 1}`, title: "" },
		],
	});
}
function setOption(n, title) {
	const options = (props.step.options || []).map((o) => ({ ...o }));
	options[n].title = title;
	options[n].id = slug(title) || options[n].id;
	set({ options });
}
function removeOption(n) {
	set({ options: (props.step.options || []).filter((_, i) => i !== n) });
}
function addBranch() {
	set({
		branches: [...(props.step.branches || []), { when: { field: "", op: "eq", value: "" } }],
	});
}
const isSimple = (when) => when && !("all" in when) && !("any" in when);
const conditionValue = (when) =>
	Array.isArray(when.value) ? when.value.join(", ") : when.value ?? "";
const conditionError = (when) => conditionProblem(when, props.schemas);
function setCondition(n, patch) {
	const branches = props.step.branches.map((b) => ({ ...b, when: { ...b.when } }));
	const when = branches[n].when;
	if ("value" in patch && when.op === "in")
		when.value = String(patch.value)
			.split(",")
			.map((v) => v.trim())
			.filter(Boolean);
	else Object.assign(when, patch);
	if (patch.op === "in" && !Array.isArray(when.value))
		when.value = when.value ? [when.value] : [];
	if (patch.op && patch.op !== "in" && Array.isArray(when.value))
		when.value = when.value.join(", ");
	if (["empty", "not_empty"].includes(when.op)) delete when.value;
	set({ branches });
}
function removeBranch(n) {
	set({ branches: (props.step.branches || []).filter((_, i) => i !== n) });
}
function addLeadField() {
	const used = Object.keys(props.step.fields || {});
	const free = leadChoices.value.find((o) => !used.includes(o.value));
	if (free) set({ fields: { ...(props.step.fields || {}), [free.value]: "" } });
}
function renameLeadField(old, field) {
	if (field === old || field in (props.step.fields || {})) return;
	const next = {};
	for (const [k, v] of Object.entries(props.step.fields)) next[k === old ? field : k] = v;
	set({ fields: next });
}
function setLeadValue(field, value) {
	set({ fields: { ...props.step.fields, [field]: value } });
}
function removeLeadField(field) {
	const next = { ...props.step.fields };
	delete next[field];
	set({ fields: next });
}

// -- exits -----------------------------------------------------------------------------------------------------
const targetChoices = computed(() =>
	props.graph.steps
		.filter((s) => s.id !== props.step.id && s.type !== "trigger")
		.map((s) => ({
			value: s.id,
			label: `${s.label || props.schemas.steps[s.type]?.label || s.type} (${s.id})`,
		}))
);
function targetOf(handle) {
	const s = props.step;
	if (handle === "next") return s.next || "";
	if (handle === "else") return s.else || "";
	const [kind, rest] = [handle.split(":")[0], handle.slice(handle.indexOf(":") + 1)];
	if (kind === "branch") return s.branches?.[Number(rest)]?.next || "";
	if (kind === "option") return s.options?.[Number(rest)]?.next || "";
	return s.routes?.[rest] || "";
}
function goTo(handle, target) {
	if (target) emit("connect", handle, target);
	else emit("disconnect", handle);
}
</script>
