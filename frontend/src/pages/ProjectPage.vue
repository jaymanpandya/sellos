<template>
	<section class="mt-6 space-y-4" data-testid="sellos-project-page">
		<p v-if="loadError" data-testid="sellos-project-error" role="alert" class="text-accent">
			{{ loadError }}
		</p>
		<template v-else-if="project">
			<div class="rounded-input border border-line bg-surface p-4">
				<h2 class="text-xl font-semibold text-ink" data-testid="sellos-project-title">
					{{ project.project_name }}
				</h2>
				<p class="text-sm text-ink-muted">
					{{ project.developer }} · RERA
					<span data-testid="sellos-project-rera">{{ project.rera_number }}</span> ·
					{{ project.project_status }}
				</p>
				<button
					type="button"
					class="btn mt-3"
					data-testid="sellos-project-edit"
					@click="editing = !editing"
				>
					{{ editing ? "Cancel" : "Edit project" }}
				</button>
				<form
					v-if="editing"
					class="mt-3 space-y-3"
					data-testid="sellos-project-edit-form"
					@submit.prevent="saveProject"
				>
					<input
						v-model="edit.project_name"
						data-testid="sellos-project-edit-name"
						required
						class="field"
					/>
					<input
						v-model="edit.rera_number"
						data-testid="sellos-project-edit-rera"
						required
						class="field"
					/>
					<select
						v-model="edit.project_status"
						data-testid="sellos-project-edit-status"
						class="field"
					>
						<option v-for="s in PROJECT_STATUSES" :key="s">{{ s }}</option>
					</select>
					<button type="submit" class="btn" data-testid="sellos-project-edit-save">
						Save changes
					</button>
				</form>
			</div>

			<form
				class="space-y-3 rounded-input border border-line bg-surface p-4"
				data-testid="sellos-unit-form"
				@submit.prevent="saveUnit"
			>
				<h3 class="font-medium text-ink">
					{{ editingUnit ? "Edit unit" : "Add a unit" }}
				</h3>
				<input
					v-model="unit.unit_number"
					data-testid="sellos-unit-form-number"
					required
					placeholder="Unit number"
					class="field"
				/>
				<select
					v-model="unit.configuration"
					data-testid="sellos-unit-form-configuration"
					class="field"
				>
					<option v-for="c in UNIT_CONFIGURATIONS" :key="c">{{ c }}</option>
				</select>
				<input
					v-model.number="unit.carpet_area"
					data-testid="sellos-unit-form-area"
					type="number"
					step="0.01"
					min="0"
					required
					placeholder="Carpet area (sq ft)"
					class="field"
				/>
				<input
					v-model.number="unit.floor"
					data-testid="sellos-unit-form-floor"
					type="number"
					placeholder="Floor"
					class="field"
				/>
				<input
					v-model.number="unit.parking"
					data-testid="sellos-unit-form-parking"
					type="number"
					min="0"
					placeholder="Parking slots"
					class="field"
				/>
				<p
					v-if="error"
					data-testid="sellos-unit-form-error"
					role="alert"
					class="text-accent"
				>
					{{ error }}
				</p>
				<button type="submit" class="btn" data-testid="sellos-unit-form-save">
					{{ editingUnit ? "Save unit" : "Add unit" }}
				</button>
			</form>

			<p v-if="!units.length" data-testid="sellos-units-empty" class="text-ink-muted">
				No units yet.
			</p>
			<ul class="divide-y divide-line rounded-input border border-line bg-surface">
				<li
					v-for="u in units"
					:key="u.name"
					class="px-4 py-3"
					data-testid="sellos-unit-row"
				>
					<div class="flex flex-wrap items-center justify-between gap-3">
						<span>
							<span
								class="block font-medium text-ink"
								data-testid="sellos-unit-number"
								>{{ u.unit_number }}</span
							>
							<span
								class="block text-sm text-ink-muted"
								data-testid="sellos-unit-detail"
							>
								{{ u.configuration }} · {{ u.carpet_area }} sq ft · floor
								{{ u.floor }} · {{ u.parking }} parking
							</span>
						</span>
						<span class="flex items-center gap-2">
							<select
								:value="u.status"
								data-testid="sellos-unit-status"
								class="field"
								@change="setStatus(u, $event.target.value)"
							>
								<option v-for="s in UNIT_STATUSES" :key="s">{{ s }}</option>
							</select>
							<button
								type="button"
								class="text-sm text-ink-muted"
								data-testid="sellos-unit-edit"
								@click="startEdit(u)"
							>
								Edit
							</button>
							<button
								type="button"
								class="text-sm text-ink-muted"
								data-testid="sellos-unit-archive"
								@click="archive(u)"
							>
								Archive
							</button>
						</span>
					</div>
					<ul class="mt-2 text-xs text-ink-muted" data-testid="sellos-unit-log">
						<li
							v-for="(row, i) in u.status_log"
							:key="i"
							data-testid="sellos-unit-log-line"
						>
							{{ formatLogLine(row) }}
						</li>
					</ul>
				</li>
			</ul>
		</template>
	</section>
</template>

<script setup>
import { reactive, ref, watch } from "vue";
import { useRoute } from "vue-router";

import { logRequestError } from "../api";
import { serverMessage } from "../crm/crmApi";
import {
	PROJECT_STATUSES,
	UNIT_CONFIGURATIONS,
	UNIT_STATUSES,
	formatLogLine,
	inventoryApi,
} from "../inventory/inventoryApi";

const emit = defineEmits(["changed"]);
const route = useRoute();
const project = ref(null);
const units = ref([]);
const loadError = ref("");
const error = ref("");
const editing = ref(false);
const editingUnit = ref("");
const edit = reactive({ project_name: "", rera_number: "", project_status: "" });
const emptyUnit = () => ({
	unit_number: "",
	configuration: "2 BHK",
	carpet_area: null,
	floor: null,
	parking: 0,
});
const unit = reactive(emptyUnit());

async function load() {
	loadError.value = "";
	try {
		const view = await inventoryApi.getProject(route.params.name);
		project.value = view.project;
		units.value = view.units;
		Object.assign(edit, {
			project_name: view.project.project_name,
			rera_number: view.project.rera_number,
			project_status: view.project.project_status,
		});
	} catch (e) {
		project.value = null;
		loadError.value = serverMessage(e, "The project could not be loaded.");
		logRequestError("get_project failed", e);
	}
}

async function saveProject() {
	error.value = "";
	try {
		await inventoryApi.saveProject({ ...edit }, project.value.name);
		editing.value = false;
		await load();
		emit("changed");
	} catch (e) {
		error.value = serverMessage(e, "The project could not be saved.");
	}
}

function startEdit(u) {
	editingUnit.value = u.name;
	Object.assign(unit, {
		unit_number: u.unit_number,
		configuration: u.configuration || "2 BHK",
		carpet_area: u.carpet_area,
		floor: u.floor,
		parking: u.parking,
	});
}

async function saveUnit() {
	error.value = "";
	try {
		const values = { ...unit, project: project.value.name };
		await inventoryApi.saveUnit(values, editingUnit.value || null);
		editingUnit.value = "";
		Object.assign(unit, emptyUnit());
		await load();
		emit("changed");
	} catch (e) {
		error.value = serverMessage(e, "The unit could not be saved.");
	}
}

async function setStatus(u, status) {
	error.value = "";
	try {
		await inventoryApi.saveUnit({ status }, u.name);
	} catch (e) {
		error.value = serverMessage(e, "The status could not be changed.");
	}
	await load();
	emit("changed");
}

async function archive(u) {
	error.value = "";
	try {
		await inventoryApi.setArchived("Unit", u.name);
		await load();
		emit("changed");
	} catch (e) {
		error.value = serverMessage(e, "The unit could not be archived.");
	}
}

watch(() => route.params.name, load, { immediate: true });
</script>
