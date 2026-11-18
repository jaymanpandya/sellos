<template>
	<div class="max-w-3xl" data-testid="sellos-properties-page">
		<div class="flex items-center justify-between gap-3">
			<h1 class="text-2xl font-semibold text-ink">Properties</h1>
			<button
				type="button"
				class="btn"
				data-testid="sellos-properties-new"
				@click="toggleForm"
			>
				{{ formOpen ? "Cancel" : "New property" }}
			</button>
		</div>

		<form
			v-if="formOpen"
			class="mt-4 space-y-3 rounded-input border border-line bg-surface p-4"
			data-testid="sellos-property-form"
			@submit.prevent="save"
		>
			<input
				v-model="form.title"
				data-testid="sellos-property-form-title"
				required
				placeholder="Property"
				class="field"
			/>
			<select
				v-model="form.property_type"
				data-testid="sellos-property-form-type"
				class="field"
			>
				<option v-for="t in PROPERTY_TYPES" :key="t">{{ t }}</option>
			</select>
			<select
				v-model="form.configuration"
				data-testid="sellos-property-form-configuration"
				class="field"
			>
				<option value="">No configuration</option>
				<option v-for="c in UNIT_CONFIGURATIONS" :key="c">{{ c }}</option>
			</select>
			<input
				v-model.number="form.carpet_area"
				data-testid="sellos-property-form-area"
				type="number"
				step="0.01"
				min="0"
				required
				placeholder="Carpet area (sq ft)"
				class="field"
			/>
			<input
				v-model.number="form.floor"
				data-testid="sellos-property-form-floor"
				type="number"
				placeholder="Floor"
				class="field"
			/>
			<input
				v-model.number="form.parking"
				data-testid="sellos-property-form-parking"
				type="number"
				min="0"
				placeholder="Parking slots"
				class="field"
			/>
			<input
				v-model="form.city"
				data-testid="sellos-property-form-city"
				placeholder="City"
				class="field"
			/>
			<input
				v-model="form.locality"
				data-testid="sellos-property-form-locality"
				placeholder="Locality"
				class="field"
			/>
			<p
				v-if="error"
				data-testid="sellos-property-form-error"
				role="alert"
				class="text-accent"
			>
				{{ error }}
			</p>
			<button type="submit" class="btn" data-testid="sellos-property-form-save">
				{{ editingName ? "Save property" : "Add property" }}
			</button>
		</form>

		<p
			v-if="loadError"
			data-testid="sellos-properties-error"
			role="alert"
			class="mt-4 text-accent"
		>
			{{ loadError }}
		</p>
		<p v-else-if="loading" class="mt-4 text-ink-muted">Loading properties.</p>
		<p
			v-else-if="!properties.length"
			data-testid="sellos-properties-empty"
			class="mt-4 text-ink-muted"
		>
			No properties yet.
		</p>
		<ul class="mt-4 divide-y divide-line rounded-input border border-line bg-surface">
			<li
				v-for="p in properties"
				:key="p.name"
				class="px-4 py-3"
				data-testid="sellos-property-row"
			>
				<div class="flex flex-wrap items-center justify-between gap-3">
					<span>
						<span
							class="block font-medium text-ink"
							data-testid="sellos-property-title"
							>{{ p.title }}</span
						>
						<span
							class="block text-sm text-ink-muted"
							data-testid="sellos-property-detail"
						>
							{{ p.property_type }} · {{ p.configuration || "no configuration" }} ·
							{{ p.carpet_area }} sq ft · floor {{ p.floor }} ·
							{{ p.parking }} parking ·
							{{ p.locality }}
						</span>
					</span>
					<span class="flex items-center gap-2">
						<select
							:value="p.status"
							data-testid="sellos-property-status"
							class="field"
							@change="setStatus(p, $event.target.value)"
						>
							<option v-for="s in UNIT_STATUSES" :key="s">{{ s }}</option>
						</select>
						<button
							type="button"
							class="text-sm text-ink-muted"
							data-testid="sellos-property-edit"
							@click="startEdit(p)"
						>
							Edit
						</button>
						<button
							type="button"
							class="text-sm text-ink-muted"
							data-testid="sellos-property-archive"
							@click="archive(p)"
						>
							Archive
						</button>
					</span>
				</div>
				<ul class="mt-2 text-xs text-ink-muted" data-testid="sellos-property-log">
					<li
						v-for="(row, i) in p.status_log"
						:key="i"
						data-testid="sellos-property-log-line"
					>
						{{ formatLogLine(row) }}
					</li>
				</ul>
			</li>
		</ul>
	</div>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";

import { logRequestError } from "../api";
import { serverMessage } from "../crm/crmApi";
import {
	PROPERTY_TYPES,
	UNIT_CONFIGURATIONS,
	UNIT_STATUSES,
	formatLogLine,
	inventoryApi,
} from "../inventory/inventoryApi";

const properties = ref([]);
const formOpen = ref(false);
const editingName = ref("");
const loading = ref(true);
const loadError = ref("");
const error = ref("");
const emptyForm = () => ({
	title: "",
	property_type: "Apartment",
	configuration: "",
	carpet_area: null,
	floor: null,
	parking: 0,
	city: "",
	locality: "",
});
const form = reactive(emptyForm());

async function load() {
	loadError.value = "";
	try {
		properties.value = (await inventoryApi.listProperties()) || [];
	} catch (e) {
		properties.value = [];
		loadError.value = serverMessage(e, "The properties could not be loaded.");
		logRequestError("list_properties failed", e);
	} finally {
		loading.value = false;
	}
}

function toggleForm() {
	formOpen.value = !formOpen.value;
	editingName.value = "";
	Object.assign(form, emptyForm());
}

function startEdit(p) {
	formOpen.value = true;
	editingName.value = p.name;
	Object.assign(form, {
		title: p.title,
		property_type: p.property_type,
		configuration: p.configuration || "",
		carpet_area: p.carpet_area,
		floor: p.floor,
		parking: p.parking,
		city: p.city || "",
		locality: p.locality || "",
	});
}

async function save() {
	error.value = "";
	try {
		await inventoryApi.saveProperty({ ...form }, editingName.value || null);
		formOpen.value = false;
		editingName.value = "";
		Object.assign(form, emptyForm());
		await load();
	} catch (e) {
		error.value = serverMessage(e, "The property could not be saved.");
	}
}

async function setStatus(p, status) {
	error.value = "";
	try {
		await inventoryApi.saveProperty({ status }, p.name);
	} catch (e) {
		error.value = serverMessage(e, "The status could not be changed.");
	}
	await load();
}

async function archive(p) {
	try {
		await inventoryApi.setArchived("Property", p.name);
		await load();
	} catch (e) {
		loadError.value = serverMessage(e, "The property could not be archived.");
	}
}

onMounted(load);
</script>
