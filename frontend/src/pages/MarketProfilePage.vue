<template>
	<PageTemplate shape="record" data-testid="sellos-market-page">
		<template #header>
			<RecordHeader
				:title="profile ? profile.subject.title : kindLabel"
				:line="`Market profile of this ${kindLabel.toLowerCase()}`"
				:back-to="backTo"
				:back-label="backLabel"
			/>
		</template>

		<template v-if="profile && profile.subject.linked" #kpis>
			<KpiStrip :items="kpis" data-testid="sellos-market-stats" />
		</template>

		<LoadError
			v-if="error"
			class="mb-ui-md"
			data-testid="sellos-market-error"
			:message="error"
			@retry="load"
		/>
		<Notice
			v-if="profile && !profile.subject.linked"
			tone="warning"
			title="No market data yet"
			testid="sellos-market-unlinked"
		>
			{{ unlinkedText }}
		</Notice>
		<Notice
			v-else-if="profile && !profile.sale_count"
			testid="sellos-market-empty"
			title="No registered sales yet"
		>
			No registered sale has been matched to this {{ kindLabel.toLowerCase() }}.
		</Notice>

		<template v-if="profile && profile.subject.linked">
			<SectionCard
				title="Five year trend and volume"
				help="Median rate per square foot of the registered sales, in five periods of twelve months. Select a period to see its sales."
				data-testid="sellos-market-trend"
			>
				<DataTable
					caption="Five year trend"
					:columns="trendColumns"
					:rows="profile.trend.periods"
					row-key="from_date"
					row-clickable
					row-testid="sellos-market-period"
					testid="sellos-market-trend-table"
					@row-click="
						(row) => row.sale_count && showRecords(row.link, `sales of ${row.label}`)
					"
				>
					<template #cell-label="{ row }"><CellText :value="row.label" /></template>
					<template #cell-median_rate="{ row }">
						<CellText :value="row.sale_count ? rate(row.median_rate) : 'No sales'" />
					</template>
					<template #cell-change_pct="{ row }">
						<CellText :value="row.has_change ? percent(row.change_pct) : ''" />
					</template>
					<template #cell-total_consideration="{ row }">
						<CellText :value="row.sale_count ? money(row.total_consideration) : ''" />
					</template>
				</DataTable>
				<p class="ui-text-small mt-ui-md" data-testid="sellos-market-trend-summary">
					<template v-if="profile.trend.has_five_year_change">
						Over the five years the median rate moved
						{{ percent(profile.trend.five_year_change_pct) }}.
					</template>
					<template v-else>Not enough sales to show a five year change.</template>
					<AppButton
						v-if="profile.trend.volume"
						variant="link"
						data-testid="sellos-market-volume"
						@click="showRecords(profile.trend.link, 'all sales in the five years')"
					>
						{{ profile.trend.volume }} sales in all
					</AppButton>
				</p>
			</SectionCard>

			<SectionCard
				title="Resale against primary"
				help="Agreements for sale are counted as primary sales and sale deeds as resale. Select a row to see its sales."
				data-testid="sellos-market-resale"
			>
				<DataTable
					caption="Resale against primary"
					:columns="kindColumns"
					:rows="kindRows"
					row-key="kind"
					row-clickable
					row-testid="sellos-market-kind"
					testid="sellos-market-kind-table"
					@row-click="
						(row) =>
							row.sale_count &&
							showRecords(row.link, `${row.kind.toLowerCase()} sales`)
					"
				>
					<template #cell-kind="{ row }"><CellText :value="row.kind" /></template>
					<template #cell-median_rate="{ row }">
						<CellText :value="row.sale_count ? rate(row.median_rate) : 'No sales'" />
					</template>
				</DataTable>
				<p class="ui-text-small mt-ui-md" data-testid="sellos-market-difference">
					<template v-if="profile.resale_against_primary.has_difference">
						Resale is
						{{ percent(profile.resale_against_primary.difference_pct) }} against
						primary.
					</template>
					<template v-else>Needs sales of both kinds to compare.</template>
				</p>
			</SectionCard>

			<SectionCard
				title="Price against the ready reckoner"
				help="The market rate against the government's guideline rate for the locality."
				data-testid="sellos-market-reckoner"
			>
				<dl>
					<FieldGrid>
						<ReadField label="Market rate">
							<AppButton
								v-if="reckoner.sale_count"
								variant="link"
								data-testid="sellos-market-rate-link"
								@click="showRecords(reckoner.link, 'sales behind the market rate')"
							>
								{{ rate(reckoner.market_rate) }}
							</AppButton>
							<span v-else class="ui-text-muted">No sales</span>
						</ReadField>
						<ReadField label="Based on" :value="reckoner.basis" />
						<ReadField label="Ready reckoner rate">
							<span
								v-if="reckoner.reckoner_records.length"
								class="ui-text-body"
								data-testid="sellos-market-reckoner-rate"
							>
								{{ rate(reckoner.reckoner_rate) }}
							</span>
							<span v-else class="ui-text-muted">Not in the file</span>
						</ReadField>
						<ReadField label="Market against reckoner">
							<span
								v-if="reckoner.has_premium"
								class="ui-text-strong"
								data-testid="sellos-market-premium"
							>
								{{ percent(reckoner.premium_pct) }}
							</span>
							<span v-else class="ui-text-muted">Not available</span>
						</ReadField>
					</FieldGrid>
				</dl>
				<ul class="mt-ui-md space-y-1" data-testid="sellos-market-reckoner-records">
					<li
						v-for="r in reckoner.reckoner_records"
						:key="r.record"
						class="ui-text-small"
						data-testid="sellos-market-reckoner-record"
					>
						{{ r.locality }}: {{ rate(r.rate_psf) }}, in force from
						{{ formatDate(r.effective_from)
						}}<template v-if="r.source_file">
							, from the file {{ r.source_file }}</template
						>.
					</li>
				</ul>
			</SectionCard>

			<SectionCard
				title="Valuation range"
				help="A low, middle and high price for a property of this carpet area, worked out from the registered sales near it."
				data-testid="sellos-market-valuation"
			>
				<div class="grid grid-cols-1 gap-ui-md md:grid-cols-3">
					<FormField
						v-model="valuationArea"
						type="number"
						label="Carpet area (sq ft)"
						data-testid="sellos-market-valuation-area"
					/>
					<FormField
						v-model="valuationKind"
						type="select"
						label="Type of sale"
						:options="kindOptions"
						data-testid="sellos-market-valuation-kind"
					/>
				</div>
				<div class="mt-ui-md">
					<AppButton
						variant="primary"
						:disabled="valuationLoading"
						data-testid="sellos-market-valuation-run"
						@click="runValuation"
					>
						Work out the range
					</AppButton>
				</div>
				<Notice
					v-if="valuationError"
					class="mt-ui-md"
					tone="warning"
					title="Enter the carpet area"
					testid="sellos-market-valuation-error"
				>
					{{ valuationError }}
				</Notice>
				<Notice
					v-if="valuation && valuation.refused"
					class="mt-ui-md"
					tone="warning"
					title="No range can be given"
					testid="sellos-market-valuation-refusal"
				>
					{{ valuation.reason }}
				</Notice>
				<template v-if="valuation && !valuation.refused">
					<dl class="mt-ui-md" data-testid="sellos-market-valuation-range">
						<FieldGrid>
							<ReadField label="Low">
								<span
									class="ui-text-strong"
									data-testid="sellos-market-valuation-low"
								>
									{{ money(valuation.low) }}
								</span>
							</ReadField>
							<ReadField label="Middle">
								<span
									class="ui-text-strong"
									data-testid="sellos-market-valuation-middle"
								>
									{{ money(valuation.middle) }}
								</span>
							</ReadField>
							<ReadField label="High">
								<span
									class="ui-text-strong"
									data-testid="sellos-market-valuation-high"
								>
									{{ money(valuation.high) }}
								</span>
							</ReadField>
							<ReadField label="Comparables used">
								<span
									data-testid="sellos-market-valuation-count"
									class="ui-text-body"
								>
									{{ valuation.comparable_count }}
								</span>
							</ReadField>
						</FieldGrid>
					</dl>
					<DataTable
						class="mt-ui-md"
						caption="Comparables used for the range"
						:columns="rowColumns"
						:rows="valuation.comparables"
						row-key="record"
						row-testid="sellos-market-valuation-row"
						testid="sellos-market-valuation-rows"
					>
						<template #cell-registration_date="{ row }">
							<CellText :value="formatDate(row.registration_date)" />
						</template>
						<template #cell-building_title="{ row }">
							<NameCell :name="row.building_title" :detail="row.description" />
						</template>
						<template #cell-document_type="{ row }">
							<CellText :value="row.document_type" />
							<CellText muted :value="row.sale_kind" />
						</template>
						<template #cell-carpet_area_sqft="{ row }">
							<CellText :value="`${row.carpet_area_sqft} sq ft`" />
						</template>
						<template #cell-floor="{ row }">
							<CellText :value="row.floor === null ? '' : String(row.floor)" />
						</template>
						<template #cell-rate_psf="{ row }"
							><CellText :value="rate(row.rate_psf)"
						/></template>
						<template #cell-consideration_amount="{ row }">
							<CellText :value="money(row.consideration_amount)" />
						</template>
					</DataTable>
				</template>
				<p
					v-if="valuation"
					class="ui-text-small mt-ui-md"
					data-testid="sellos-market-valuation-method"
				>
					Method: {{ valuation.method }}
				</p>
			</SectionCard>

			<SectionCard
				title="Comparables"
				:help="
					shown
						? `Showing ${shown}.`
						: 'Registered sales of this ' + kindLabel.toLowerCase() + ', newest first.'
				"
				data-testid="sellos-market-comparables"
			>
				<div
					class="grid grid-cols-1 gap-ui-md md:grid-cols-4"
					data-testid="sellos-market-filters"
				>
					<FormField
						v-model="filters.min_area"
						type="number"
						label="Smallest area (sq ft)"
						data-testid="sellos-market-min-area"
					/>
					<FormField
						v-model="filters.max_area"
						type="number"
						label="Largest area (sq ft)"
						data-testid="sellos-market-max-area"
					/>
					<FormField
						v-model="filters.min_floor"
						type="number"
						label="Lowest floor"
						data-testid="sellos-market-min-floor"
					/>
					<FormField
						v-model="filters.max_floor"
						type="number"
						label="Highest floor"
						data-testid="sellos-market-max-floor"
					/>
					<FormField
						v-model="filters.from_date"
						type="date"
						label="From date"
						data-testid="sellos-market-from"
					/>
					<FormField
						v-model="filters.to_date"
						type="date"
						label="To date"
						data-testid="sellos-market-to"
					/>
					<FormField
						v-model="filters.sale_kind"
						type="select"
						label="Type of sale"
						:options="kindOptions"
						data-testid="sellos-market-kind-filter"
					/>
				</div>
				<div class="mt-ui-md flex flex-wrap gap-ui-sm">
					<AppButton
						variant="primary"
						:disabled="loadingRows"
						data-testid="sellos-market-apply"
						@click="applyFilters"
					>
						Apply filters
					</AppButton>
					<AppButton data-testid="sellos-market-clear" @click="clearFilters">
						Clear
					</AppButton>
				</div>
				<p class="ui-text-small mt-ui-md" data-testid="sellos-market-total">
					{{ total }} {{ total === 1 ? "sale" : "sales" }}
				</p>
				<DataTable
					class="mt-ui-md"
					caption="Comparables"
					:columns="rowColumns"
					:rows="rows"
					:loading="loadingRows"
					loading-label="Loading comparables."
					empty-title="No sales match."
					empty-text="Change the filters to see more."
					empty-icon="lucide-search"
					row-testid="sellos-market-row"
					testid="sellos-market-rows"
				>
					<template #cell-registration_date="{ row }">
						<CellText :value="formatDate(row.registration_date)" />
					</template>
					<template #cell-building_title="{ row }">
						<NameCell :name="row.building_title" :detail="row.description" />
					</template>
					<template #cell-document_type="{ row }">
						<CellText :value="row.document_type" />
						<CellText muted :value="row.sale_kind" />
					</template>
					<template #cell-carpet_area_sqft="{ row }">
						<CellText :value="`${row.carpet_area_sqft} sq ft`" />
					</template>
					<template #cell-floor="{ row }">
						<CellText :value="row.floor === null ? '' : String(row.floor)" />
					</template>
					<template #cell-rate_psf="{ row }"
						><CellText :value="rate(row.rate_psf)"
					/></template>
					<template #cell-consideration_amount="{ row }">
						<CellText :value="money(row.consideration_amount)" />
					</template>
				</DataTable>
				<div v-if="hasMore" class="mt-ui-md">
					<AppButton
						:disabled="loadingRows"
						data-testid="sellos-market-more"
						@click="more"
					>
						Show more
					</AppButton>
				</div>
			</SectionCard>
		</template>

		<template #side>
			<SectionCard v-if="profile" title="About these figures">
				<p class="ui-text-small">
					Worked out from registered sales matched to
					{{ profile.buildings.length === 1 ? "this building" : "these buildings" }}, as
					of {{ formatDate(profile.as_of) }}. Sales flagged as outliers and records that
					are not sales are left out. No names are shown.
				</p>
				<ul v-if="profile.buildings.length > 1" class="mt-ui-md space-y-1">
					<li
						v-for="b in profile.buildings"
						:key="b.building"
						class="ui-text-small"
						data-testid="sellos-market-building"
					>
						{{ b.title
						}}<span v-if="!b.linked" class="ui-text-muted"> (no market data)</span>
					</li>
				</ul>
			</SectionCard>
		</template>
	</PageTemplate>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute } from "vue-router";

import AppButton from "../components/AppButton.vue";
import CellText from "../components/CellText.vue";
import DataTable from "../components/DataTable.vue";
import FieldGrid from "../components/FieldGrid.vue";
import FormField from "../components/FormField.vue";
import KpiStrip from "../components/KpiStrip.vue";
import LoadError from "../components/LoadError.vue";
import NameCell from "../components/NameCell.vue";
import Notice from "../components/Notice.vue";
import PageTemplate from "../components/PageTemplate.vue";
import ReadField from "../components/ReadField.vue";
import RecordHeader from "../components/RecordHeader.vue";
import SectionCard from "../components/SectionCard.vue";
import { serverMessage } from "../crm/crmApi";
import { formatDate, formatMoney } from "../format";
import { marketApi } from "../intel/marketApi";

// The building and project market profile (SOS-P3-08): five year trend and volume, resale against primary and
// price against the ready reckoner, each figure opening the registered sales behind it, and the comparables with
// filters on area, floor, date and type. Every number is read from the server; nothing is worked out here but
// the way it is written.
const route = useRoute();
const kind = route.meta.kind;
const name = route.params.name;
const kindLabel = kind === "project" ? "Project" : "Building";
const backTo = kind === "project" ? { name: "project", params: { name } } : { name: "buildings" };
const backLabel = kind === "project" ? "Back to the project" : "Back to buildings";

const profile = ref(null);
const error = ref("");
const rows = ref([]);
const total = ref(0);
const hasMore = ref(false);
const loadingRows = ref(false);
const shown = ref("");
const blank = () => ({
	min_area: "",
	max_area: "",
	min_floor: "",
	max_floor: "",
	from_date: "",
	to_date: "",
	sale_kind: "",
});
const filters = reactive(blank());
const kindOptions = [
	{ label: "Any type", value: "" },
	{ label: "Primary", value: "Primary" },
	{ label: "Resale", value: "Resale" },
];

const valuationArea = ref("");
const valuationKind = ref("");
const valuation = ref(null);
const valuationError = ref("");
const valuationLoading = ref(false);
async function runValuation() {
	valuationError.value = "";
	valuation.value = null;
	if (!(Number(valuationArea.value) > 0)) {
		valuationError.value = "Enter the carpet area of the property in square feet.";
		return;
	}
	valuationLoading.value = true;
	try {
		valuation.value = await marketApi.valuation(
			kind,
			name,
			valuationArea.value,
			valuationKind.value
		);
	} catch (e) {
		valuationError.value = serverMessage(e, "The range could not be worked out.");
	} finally {
		valuationLoading.value = false;
	}
}

const reckoner = computed(() => profile.value.reckoner);
const unlinkedText = computed(() =>
	kind === "project"
		? "None of this project's buildings is linked to market data yet. A Company Admin links each building on the Buildings screen."
		: "This building is not linked to market data yet. A Company Admin links it on the Buildings screen."
);

const rate = (n) => `${formatMoney(n)} a sq ft`;
const money = formatMoney;
const percent = (n) => `${n > 0 ? "+" : ""}${Number(n).toFixed(2)} percent`;

const kpis = computed(() => {
	const p = profile.value;
	const latest = p.trend.periods[0];
	return [
		{
			label: "Sales in five years",
			value: p.trend.volume,
			caption: "registered and matched",
			icon: "lucide-receipt-text",
		},
		{
			label: "Latest median rate",
			value: latest.sale_count ? formatMoney(latest.median_rate) : "None",
			caption: latest.sale_count ? "a sq ft, last 12 months" : "no sale in 12 months",
			icon: "lucide-indian-rupee",
		},
		{
			label: "Five year change",
			value: p.trend.has_five_year_change ? percent(p.trend.five_year_change_pct) : "None",
			caption: "in the median rate",
			icon: "lucide-trending-up",
		},
		{
			label: "Against ready reckoner",
			value: p.reckoner.has_premium ? percent(p.reckoner.premium_pct) : "None",
			caption: p.reckoner.has_premium ? p.reckoner.basis.toLowerCase() : "no reckoner rate",
			icon: "lucide-scale",
		},
	];
});

const trendColumns = [
	{ key: "label", label: "Period", primary: true },
	{ key: "sale_count", label: "Sales", align: "right" },
	{ key: "median_rate", label: "Median rate", align: "right" },
	{ key: "change_pct", label: "Change", align: "right" },
	{ key: "total_consideration", label: "Total value", align: "right" },
];
const kindColumns = [
	{ key: "kind", label: "Kind", primary: true },
	{ key: "sale_count", label: "Sales", align: "right" },
	{ key: "median_rate", label: "Median rate", align: "right" },
];
const kindRows = computed(() => [
	{ kind: "Primary", ...profile.value.resale_against_primary.primary },
	{ kind: "Resale", ...profile.value.resale_against_primary.resale },
]);
const rowColumns = [
	{ key: "registration_date", label: "Date", sortable: true },
	{ key: "building_title", label: "Building", primary: true },
	{ key: "document_type", label: "Document" },
	{ key: "carpet_area_sqft", label: "Area", align: "right" },
	{ key: "floor", label: "Floor", align: "right" },
	{ key: "rate_psf", label: "Rate", align: "right" },
	{ key: "consideration_amount", label: "Price", align: "right" },
];

const asFilters = () =>
	Object.fromEntries(
		Object.entries(filters).filter(([, value]) => value !== "" && value !== null)
	);

async function loadRows(start = 0) {
	loadingRows.value = true;
	try {
		const got = await marketApi.comparables(kind, name, asFilters(), start);
		rows.value = start ? [...rows.value, ...got.rows] : got.rows;
		total.value = got.total;
		hasMore.value = got.has_more;
	} catch (e) {
		error.value = serverMessage(e, "The sales could not be loaded.");
	} finally {
		loadingRows.value = false;
	}
}

// A figure's link is the exact filters that give back the sales behind it.
async function showRecords(link, what) {
	Object.assign(filters, blank(), link);
	shown.value = what;
	await loadRows();
}
function applyFilters() {
	shown.value = "";
	loadRows();
}
function clearFilters() {
	Object.assign(filters, blank());
	shown.value = "";
	loadRows();
}
const more = () => loadRows(rows.value.length);

async function load() {
	error.value = "";
	try {
		profile.value = await marketApi.profile(kind, name);
		if (profile.value.subject.linked) await loadRows();
	} catch (e) {
		error.value = serverMessage(e, "The market profile could not be loaded.");
	}
}
onMounted(load);
</script>
