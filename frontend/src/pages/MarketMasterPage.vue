<template>
	<div data-testid="sellos-master-page">
		<PageHeader
			title="Market master"
			text="The micro markets of the Bandra to Andheri corridor and the buildings and projects in them, with CTS and RERA numbers where known. Market transactions roll up through these. Nothing is deleted: switch a record off instead."
			icon="lucide-map"
		/>
		<div v-if="loadError" class="mb-ui-md" data-testid="sellos-master-load-error">
			<LoadError :message="loadError" @retry="start" />
		</div>
		<LoadingSkeleton v-else-if="loading" />
		<template v-else>
			<ListCard title="Micro markets" class="mb-ui-md" data-testid="sellos-master-markets">
				<EmptyState
					v-if="!markets.length"
					title="No micro market yet"
					text="Load a corridor file, or add one below."
					icon="lucide-map"
					data-testid="sellos-master-markets-empty"
				/>
				<ul class="space-y-ui-sm">
					<li
						v-for="m in markets"
						:key="m.name"
						data-testid="sellos-master-market-row"
						:data-market="m.name"
						class="flex flex-wrap items-center justify-between gap-3 rounded-input border border-line-soft p-ui-md"
					>
						<span>
							<span class="block font-medium text-ink">{{ m.market_name }}</span>
							<span class="block text-sm text-ink-muted">
								{{ m.city }} · {{ m.buildings }}
								{{ m.buildings === 1 ? "building" : "buildings" }}
							</span>
						</span>
						<span class="flex flex-wrap items-center gap-2">
							<StatusBadge
								:label="m.boundary ? 'Boundary set' : 'No boundary'"
								:tone="m.boundary ? 'success' : 'neutral'"
							/>
							<StatusBadge v-if="!m.active" label="Off" tone="warning" />
							<AppButton
								type="button"
								data-testid="sellos-master-market-edit"
								@click="editMarket(m)"
							>
								Edit
							</AppButton>
						</span>
					</li>
				</ul>
			</ListCard>

			<form
				class="ui-card mb-ui-md"
				data-testid="sellos-master-market-form"
				@submit.prevent="saveMarket"
			>
				<h2 class="ui-card-heading mb-ui-md">
					{{ marketForm.name ? "Edit micro market" : "Add a micro market" }}
				</h2>
				<div class="grid grid-cols-1 gap-x-ui-md gap-y-ui-md md:grid-cols-2">
					<FormField
						v-model="marketForm.market_name"
						label="Micro market"
						required
						:disabled="!!marketForm.name"
						data-testid="sellos-master-market-name"
					/>
					<FormField
						v-model="marketForm.city"
						label="City"
						data-testid="sellos-master-market-city"
					/>
					<FormField
						v-model="marketForm.sort_order"
						type="number"
						label="Order along the corridor"
						data-testid="sellos-master-market-order"
					/>
					<FormField
						v-model="marketForm.active"
						type="checkbox"
						label="Active"
						data-testid="sellos-master-market-active"
					/>
				</div>
				<div class="mt-ui-md">
					<FormField
						v-model="marketForm.boundary"
						type="textarea"
						label="Boundary"
						hint='A GeoJSON Polygon: {"type": "Polygon", "coordinates": [[[longitude, latitude], ...]]}. Leave empty when not yet known.'
						data-testid="sellos-master-market-boundary"
					/>
				</div>
				<p
					v-if="marketError"
					role="alert"
					class="mt-ui-md text-sm text-accent"
					data-testid="sellos-master-market-error"
				>
					{{ marketError }}
				</p>
				<div class="mt-ui-md flex flex-wrap gap-ui-sm">
					<AppButton
						type="submit"
						variant="primary"
						data-testid="sellos-master-market-save"
					>
						Save micro market
					</AppButton>
					<AppButton
						v-if="marketForm.name"
						type="button"
						data-testid="sellos-master-market-new"
						@click="resetMarket"
					>
						Add another instead
					</AppButton>
				</div>
			</form>

			<FilterBar
				apply-label="Show buildings"
				clear-label="Clear"
				@apply="loadBuildings"
				@clear="clearFilters"
			>
				<FormField
					v-model="filter.micro_market"
					type="select"
					label="Micro market"
					:options="marketOptions"
					data-testid="sellos-master-filter-market"
				/>
				<FormField
					v-model="filter.search"
					label="Name, CTS or RERA number"
					data-testid="sellos-master-filter-search"
				/>
			</FilterBar>

			<ListCard
				title="Buildings and projects"
				class="mb-ui-md"
				data-testid="sellos-master-buildings"
			>
				<EmptyState
					v-if="!buildings.length"
					title="No building here yet"
					text="Load a corridor file, or add one below."
					icon="lucide-building"
					data-testid="sellos-master-buildings-empty"
				/>
				<ul class="space-y-ui-sm">
					<li
						v-for="b in buildings"
						:key="b.name"
						data-testid="sellos-master-building-row"
						:data-building="b.name"
						class="flex flex-wrap items-center justify-between gap-3 rounded-input border border-line-soft p-ui-md"
					>
						<span>
							<span
								class="block font-medium text-ink"
								data-testid="sellos-master-building-name"
							>
								{{ b.building_name }}
							</span>
							<span class="block text-sm text-ink-muted">
								{{ b.kind }} · {{ b.micro_market }} ·
								<span data-testid="sellos-master-building-cts">{{
									b.cts_number || "CTS not known"
								}}</span>
								·
								<span data-testid="sellos-master-building-rera">{{
									b.rera_number || "RERA not known"
								}}</span>
							</span>
						</span>
						<span class="flex flex-wrap items-center gap-2">
							<StatusBadge v-if="!b.active" label="Off" tone="warning" />
							<AppButton
								type="button"
								data-testid="sellos-master-building-edit"
								@click="editBuilding(b)"
							>
								Edit
							</AppButton>
						</span>
					</li>
				</ul>
				<div v-if="hasMore" class="mt-ui-md">
					<AppButton
						type="button"
						data-testid="sellos-master-building-more"
						@click="more"
					>
						Show more
					</AppButton>
				</div>
			</ListCard>

			<form
				class="ui-card mb-ui-md"
				data-testid="sellos-master-building-form"
				@submit.prevent="saveBuilding"
			>
				<h2 class="ui-card-heading mb-ui-md">
					{{
						buildingForm.name
							? "Edit building or project"
							: "Add a building or project"
					}}
				</h2>
				<div class="grid grid-cols-1 gap-x-ui-md gap-y-ui-md md:grid-cols-2">
					<FormField
						v-model="buildingForm.building_name"
						label="Building or project"
						required
						data-testid="sellos-master-building-form-name"
					/>
					<FormField
						v-model="buildingForm.kind"
						type="select"
						label="Kind"
						:options="['Building', 'Project']"
						data-testid="sellos-master-building-form-kind"
					/>
					<FormField
						v-model="buildingForm.micro_market"
						type="select"
						label="Micro market"
						required
						:options="marketOptions.filter((o) => o.value)"
						data-testid="sellos-master-building-form-market"
					/>
					<FormField
						v-model="buildingForm.active"
						type="checkbox"
						label="Active"
						data-testid="sellos-master-building-form-active"
					/>
					<FormField
						v-model="buildingForm.cts_number"
						label="CTS number"
						hint="Leave empty when not known."
						data-testid="sellos-master-building-form-cts"
					/>
					<FormField
						v-model="buildingForm.rera_number"
						label="RERA number"
						hint="One letter and eleven digits, such as P51800000000. Leave empty when not known."
						data-testid="sellos-master-building-form-rera"
					/>
					<FormField
						v-model="buildingForm.address"
						type="textarea"
						label="Address"
						data-testid="sellos-master-building-form-address"
					/>
					<FormField
						v-model="buildingForm.aliases"
						type="textarea"
						label="Other names"
						hint="One name per line."
						data-testid="sellos-master-building-form-aliases"
					/>
				</div>
				<p
					v-if="buildingError"
					role="alert"
					class="mt-ui-md text-sm text-accent"
					data-testid="sellos-master-building-error"
				>
					{{ buildingError }}
				</p>
				<p
					v-if="buildingSaved"
					role="status"
					class="mt-ui-md text-sm text-ink-muted"
					data-testid="sellos-master-building-saved"
				>
					{{ buildingSaved }}
				</p>
				<div class="mt-ui-md flex flex-wrap gap-ui-sm">
					<AppButton
						type="submit"
						variant="primary"
						data-testid="sellos-master-building-save"
					>
						Save building
					</AppButton>
					<AppButton
						v-if="buildingForm.name"
						type="button"
						data-testid="sellos-master-building-new"
						@click="resetBuilding"
					>
						Add another instead
					</AppButton>
				</div>
			</form>

			<form class="ui-card" data-testid="sellos-master-load-form" @submit.prevent="loadFile">
				<h2 class="ui-card-heading mb-ui-md">Load a corridor file</h2>
				<FormField
					v-model="fileName"
					label="File name"
					hint="A JSON file in the private files folder of this site. Loading again updates and never duplicates."
					required
					data-testid="sellos-master-load-file"
				/>
				<p
					v-if="loadMessage"
					role="status"
					class="mt-ui-md text-sm text-ink-muted"
					data-testid="sellos-master-load-result"
				>
					{{ loadMessage }}
				</p>
				<p
					v-if="loadFailure"
					role="alert"
					class="mt-ui-md whitespace-pre-line text-sm text-accent"
					data-testid="sellos-master-load-failure"
				>
					{{ loadFailure }}
				</p>
				<div class="mt-ui-md">
					<AppButton
						type="submit"
						variant="primary"
						data-testid="sellos-master-load-submit"
					>
						Load file
					</AppButton>
				</div>
			</form>
		</template>
	</div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";

import AppButton from "../components/AppButton.vue";
import EmptyState from "../components/EmptyState.vue";
import FilterBar from "../components/FilterBar.vue";
import FormField from "../components/FormField.vue";
import ListCard from "../components/ListCard.vue";
import LoadError from "../components/LoadError.vue";
import LoadingSkeleton from "../components/LoadingSkeleton.vue";
import PageHeader from "../components/PageHeader.vue";
import StatusBadge from "../components/StatusBadge.vue";

import { logRequestError } from "../api";
import { marketMasterApi } from "../control/marketMasterApi";
import { serverMessage } from "../crm/crmApi";

const PAGE = 50;
const markets = ref([]);
const buildings = ref([]);
const hasMore = ref(false);
const loading = ref(true);
const loadError = ref("");
const filter = reactive({ micro_market: "", search: "" });
const marketError = ref("");
const buildingError = ref("");
const buildingSaved = ref("");
const fileName = ref("");
const loadMessage = ref("");
const loadFailure = ref("");

const blankMarket = () => ({
	name: "",
	market_name: "",
	city: "Mumbai",
	sort_order: 0,
	boundary: "",
	active: true,
});
const blankBuilding = () => ({
	name: "",
	building_name: "",
	kind: "Building",
	micro_market: "",
	cts_number: "",
	rera_number: "",
	address: "",
	aliases: "",
	active: true,
});
const marketForm = reactive(blankMarket());
const buildingForm = reactive(blankBuilding());

const marketOptions = computed(() => [
	{ label: "All micro markets", value: "" },
	...markets.value.map((m) => ({ label: m.market_name, value: m.name })),
]);

const listParams = (start) => ({
	start,
	page_length: PAGE,
	...(filter.micro_market ? { micro_market: filter.micro_market } : {}),
	...(filter.search ? { search: filter.search } : {}),
});

async function loadBuildings() {
	const page = await marketMasterApi.buildings(listParams(0));
	buildings.value = page.rows;
	hasMore.value = page.has_more;
}

async function more() {
	const page = await marketMasterApi.buildings(listParams(buildings.value.length));
	buildings.value = [...buildings.value, ...page.rows];
	hasMore.value = page.has_more;
}

async function start() {
	loadError.value = "";
	try {
		markets.value = await marketMasterApi.markets();
		await loadBuildings();
	} catch (e) {
		loadError.value = serverMessage(e, "The market master could not be loaded.");
		logRequestError("market master failed", e);
	} finally {
		loading.value = false;
	}
}

function clearFilters() {
	filter.micro_market = "";
	filter.search = "";
	loadBuildings();
}

function resetMarket() {
	Object.assign(marketForm, blankMarket());
	marketError.value = "";
}

function resetBuilding() {
	Object.assign(buildingForm, blankBuilding());
	buildingError.value = "";
	buildingSaved.value = "";
}

function editMarket(m) {
	Object.assign(marketForm, {
		name: m.name,
		market_name: m.market_name,
		city: m.city || "",
		sort_order: m.sort_order || 0,
		boundary: m.boundary || "",
		active: !!m.active,
	});
	marketError.value = "";
}

function editBuilding(b) {
	Object.assign(buildingForm, {
		name: b.name,
		building_name: b.building_name,
		kind: b.kind,
		micro_market: b.micro_market,
		cts_number: b.cts_number || "",
		rera_number: b.rera_number || "",
		address: b.address || "",
		aliases: b.aliases || "",
		active: !!b.active,
	});
	buildingError.value = "";
	buildingSaved.value = "";
}

async function saveMarket() {
	marketError.value = "";
	const { name, ...rest } = marketForm;
	const values = {
		...rest,
		sort_order: Number(rest.sort_order) || 0,
		active: rest.active ? 1 : 0,
	};
	try {
		await marketMasterApi.saveMarket(values, name || undefined);
		resetMarket();
		markets.value = await marketMasterApi.markets();
	} catch (e) {
		marketError.value = serverMessage(e, "The micro market could not be saved.");
	}
}

async function saveBuilding() {
	buildingError.value = "";
	buildingSaved.value = "";
	const { name, ...rest } = buildingForm;
	const label = rest.building_name;
	try {
		await marketMasterApi.saveBuilding(
			{ ...rest, active: rest.active ? 1 : 0 },
			name || undefined
		);
		resetBuilding();
		buildingSaved.value = `${label} is saved.`;
		markets.value = await marketMasterApi.markets();
		await loadBuildings();
	} catch (e) {
		buildingError.value = serverMessage(e, "The building could not be saved.");
	}
}

async function loadFile() {
	loadMessage.value = "";
	loadFailure.value = "";
	try {
		const done = await marketMasterApi.loadFile(fileName.value);
		loadMessage.value =
			`Micro markets: ${done.micro_markets_created} new, ${done.micro_markets_updated} updated. ` +
			`Buildings: ${done.buildings_created} new, ${done.buildings_updated} updated.`;
		markets.value = await marketMasterApi.markets();
		await loadBuildings();
	} catch (e) {
		loadFailure.value = serverMessage(e, "The file could not be loaded.");
	}
}

onMounted(start);
</script>
