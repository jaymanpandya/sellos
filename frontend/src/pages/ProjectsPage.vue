<template>
	<div class="max-w-3xl" data-testid="sellos-projects-page">
		<div class="flex items-center justify-between gap-3">
			<h1 class="text-2xl font-semibold text-ink">Projects</h1>
			<button
				type="button"
				class="btn"
				data-testid="sellos-projects-new"
				@click="creating = !creating"
			>
				{{ creating ? "Cancel" : "New project" }}
			</button>
		</div>

		<form
			v-if="creating"
			class="mt-4 space-y-3 rounded-input border border-line bg-surface p-4"
			data-testid="sellos-project-form"
			@submit.prevent="create"
		>
			<input
				v-model="form.project_name"
				data-testid="sellos-project-form-name"
				required
				placeholder="Project name"
				class="field"
			/>
			<select
				v-model="form.developer"
				data-testid="sellos-project-form-developer"
				required
				class="field"
			>
				<option value="" disabled>Choose a developer</option>
				<option v-for="d in developers" :key="d.name" :value="d.name">
					{{ d.developer_name }}
				</option>
			</select>
			<div class="flex gap-2">
				<input
					v-model="newDeveloper"
					data-testid="sellos-developer-new"
					placeholder="Add a developer to the list"
					class="field"
					@keydown.enter.prevent="addDeveloper"
				/>
				<button
					type="button"
					class="btn"
					data-testid="sellos-developer-add-button"
					@click="addDeveloper"
				>
					Add developer
				</button>
			</div>
			<input
				v-model="form.rera_number"
				data-testid="sellos-project-form-rera"
				required
				placeholder="RERA number"
				class="field"
			/>
			<select
				v-model="form.project_status"
				data-testid="sellos-project-form-status"
				class="field"
			>
				<option v-for="s in PROJECT_STATUSES" :key="s">{{ s }}</option>
			</select>
			<input
				v-model="form.city"
				data-testid="sellos-project-form-city"
				placeholder="City"
				class="field"
			/>
			<input
				v-model="form.locality"
				data-testid="sellos-project-form-locality"
				placeholder="Locality"
				class="field"
			/>
			<p
				v-if="error"
				data-testid="sellos-project-form-error"
				role="alert"
				class="text-accent"
			>
				{{ error }}
			</p>
			<button type="submit" class="btn" data-testid="sellos-project-form-save">
				Save project
			</button>
		</form>

		<p
			v-if="loadError"
			data-testid="sellos-projects-error"
			role="alert"
			class="mt-4 text-accent"
		>
			{{ loadError }}
		</p>
		<p v-else-if="loading" class="mt-4 text-ink-muted">Loading projects.</p>
		<p
			v-else-if="!projects.length"
			data-testid="sellos-projects-empty"
			class="mt-4 text-ink-muted"
		>
			No projects yet.
		</p>
		<ul class="mt-4 divide-y divide-line rounded-input border border-line bg-surface">
			<li v-for="project in projects" :key="project.name" data-testid="sellos-project-row">
				<router-link
					:to="`/inventory/projects/${project.name}`"
					class="flex items-center justify-between gap-3 px-4 py-3 hover:bg-brand-light"
				>
					<span>
						<span class="block font-medium text-ink">{{ project.project_name }}</span>
						<span class="block text-sm text-ink-muted"
							>{{ project.developer }} ·
							<span data-testid="sellos-project-row-rera">{{
								project.rera_number
							}}</span></span
						>
					</span>
					<span class="text-xs text-ink-muted" data-testid="sellos-project-row-units">
						{{ project.units.Available }} available · {{ project.units.Held }} held ·
						{{ project.units.Sold }} sold
					</span>
				</router-link>
			</li>
		</ul>
		<router-view @changed="load" />
	</div>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import { logRequestError } from "../api";
import { serverMessage } from "../crm/crmApi";
import { PROJECT_STATUSES, inventoryApi } from "../inventory/inventoryApi";

const router = useRouter();
const projects = ref([]);
const developers = ref([]);
const creating = ref(false);
const loading = ref(true);
const loadError = ref("");
const error = ref("");
const newDeveloper = ref("");
const emptyForm = () => ({
	project_name: "",
	developer: "",
	rera_number: "",
	project_status: "Under construction",
	city: "",
	locality: "",
});
const form = reactive(emptyForm());

async function load() {
	loadError.value = "";
	try {
		projects.value = (await inventoryApi.listProjects()) || [];
	} catch (e) {
		projects.value = [];
		loadError.value = serverMessage(e, "The projects could not be loaded.");
		logRequestError("list_projects failed", e);
	} finally {
		loading.value = false;
	}
}

async function loadDevelopers() {
	try {
		developers.value = (await inventoryApi.listDevelopers()) || [];
	} catch (e) {
		developers.value = [];
		logRequestError("list_developers failed", e);
	}
}

async function addDeveloper() {
	const name = newDeveloper.value.trim();
	if (!name) return;
	error.value = "";
	try {
		const saved = await inventoryApi.saveDeveloper({ developer_name: name });
		await loadDevelopers();
		form.developer = saved.name;
		newDeveloper.value = "";
	} catch (e) {
		error.value = serverMessage(e, "The developer could not be added.");
	}
}

async function create() {
	error.value = "";
	try {
		const saved = await inventoryApi.saveProject({ ...form });
		creating.value = false;
		Object.assign(form, emptyForm());
		await load();
		router.push(`/inventory/projects/${saved.project.name}`);
	} catch (e) {
		error.value = serverMessage(e, "The project could not be saved.");
	}
}

onMounted(() => {
	load();
	loadDevelopers();
});
</script>
