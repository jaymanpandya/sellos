<template>
	<!-- SOS-P4-07: when the data licence does not allow comparables, nothing at all is drawn. -->
	<SectionCard
		v-if="loaded && data && data.licensed"
		title="Comparables and valuation"
		help="Registered sales near this property, and the price range worked out from them."
		data-testid="sellos-attached"
	>
		<Notice
			v-if="!data.found"
			tone="info"
			title="No market data for this place"
			testid="sellos-attached-none"
		>
			{{ data.reason }}
		</Notice>
		<template v-else>
			<p class="ui-text-small" data-testid="sellos-attached-subject">
				{{ data.subject.title
				}}<template v-if="data.area_sqft">
					, {{ data.area_sqft }} sq ft carpet area</template
				>.
				<router-link
					:to="profileLink"
					class="ui-link"
					data-testid="sellos-attached-profile"
				>
					Open the market profile
				</router-link>
			</p>
			<Notice
				v-if="data.valuation && data.valuation.refused"
				class="mt-ui-md"
				tone="warning"
				title="No range can be given"
				testid="sellos-attached-refusal"
			>
				{{ data.valuation.reason }}
			</Notice>
			<Notice
				v-else-if="data.area_missing"
				class="mt-ui-md"
				tone="info"
				title="No valuation range"
				testid="sellos-attached-no-area"
			>
				The carpet area is not recorded, so no range is worked out.
			</Notice>
			<dl v-if="data.valuation && !data.valuation.refused" class="mt-ui-md">
				<FieldGrid>
					<ReadField label="Low">
						<span class="ui-text-strong" data-testid="sellos-attached-low">
							{{ formatMoney(data.valuation.low) }}
						</span>
					</ReadField>
					<ReadField label="Middle">
						<span class="ui-text-strong" data-testid="sellos-attached-middle">
							{{ formatMoney(data.valuation.middle) }}
						</span>
					</ReadField>
					<ReadField label="High">
						<span class="ui-text-strong" data-testid="sellos-attached-high">
							{{ formatMoney(data.valuation.high) }}
						</span>
					</ReadField>
					<ReadField label="Comparables used">
						<span data-testid="sellos-attached-count">
							{{ data.valuation.comparable_count }}
						</span>
					</ReadField>
				</FieldGrid>
			</dl>
			<p
				v-if="data.valuation"
				class="ui-text-small mt-ui-md"
				data-testid="sellos-attached-method"
			>
				Method: {{ data.valuation.method }}
			</p>
			<DataTable
				class="mt-ui-md"
				caption="Comparable sales"
				:columns="columns"
				:rows="data.comparables"
				row-key="record"
				:row-to="rowTo"
				empty-title="No registered sales yet"
				empty-text="Sales appear here once they are registered near this property."
				empty-icon="lucide-search"
				row-testid="sellos-attached-row"
				testid="sellos-attached-rows"
			>
				<template #cell-registration_date="{ row }">
					<CellText :value="formatDate(row.registration_date)" />
				</template>
				<template #cell-building_title="{ row }">
					<NameCell :name="row.building_title" :detail="row.description" />
				</template>
				<template #cell-document_number="{ row }">
					<CellText :value="row.document_number" />
					<CellText muted :value="row.document_type" />
				</template>
				<template #cell-carpet_area_sqft="{ row }">
					<CellText :value="`${row.carpet_area_sqft} sq ft`" />
				</template>
				<template #cell-rate_psf="{ row }">
					<CellText :value="`${formatMoney(row.rate_psf)} a sq ft`" />
				</template>
				<template #cell-consideration_amount="{ row }">
					<CellText :value="formatMoney(row.consideration_amount)" />
				</template>
			</DataTable>
			<p v-if="data.total > data.comparables.length" class="ui-text-small mt-ui-md">
				Showing {{ data.comparables.length }} of {{ data.total }} sales. The market profile
				has them all.
			</p>
		</template>
	</SectionCard>
	<LoadError
		v-else-if="loadError"
		:message="loadError"
		data-testid="sellos-attached-load-error"
		@retry="load"
	/>
</template>

<script setup>
// The comparables and the valuation range on a listing or a mandate (SOS-P4-07). Each row opens the market
// profile of its building, where its figures link to the records behind them.
import { computed, onMounted, ref, watch } from "vue";

import CellText from "../components/CellText.vue";
import DataTable from "../components/DataTable.vue";
import FieldGrid from "../components/FieldGrid.vue";
import LoadError from "../components/LoadError.vue";
import NameCell from "../components/NameCell.vue";
import Notice from "../components/Notice.vue";
import ReadField from "../components/ReadField.vue";
import SectionCard from "../components/SectionCard.vue";
import { serverMessage } from "../crm/crmApi";
import { formatDate, formatMoney } from "../format";
import { marketApi } from "./marketApi";

const props = defineProps({
	doctype: { type: String, required: true }, // Listing | Mandate
	name: { type: String, required: true },
});

const data = ref(null);
const loaded = ref(false);
const loadError = ref("");

const columns = [
	{ key: "registration_date", label: "Date" },
	{ key: "building_title", label: "Building", primary: true },
	{ key: "document_number", label: "Record" },
	{ key: "carpet_area_sqft", label: "Area", align: "right" },
	{ key: "rate_psf", label: "Rate", align: "right" },
	{ key: "consideration_amount", label: "Price", align: "right" },
];

const profileLink = computed(() => {
	const s = data.value && data.value.subject;
	if (!s) return "";
	return s.kind === "project"
		? `/inventory/projects/${encodeURIComponent(s.name)}/market`
		: `/inventory/buildings/${encodeURIComponent(s.name)}/market`;
});
const rowTo = (row) => `/inventory/buildings/${encodeURIComponent(row.building_link)}/market`;

async function load() {
	loadError.value = "";
	try {
		data.value = await marketApi.attached(props.doctype, props.name);
	} catch (e) {
		loadError.value = serverMessage(e) || "The comparables could not be loaded.";
	}
	loaded.value = true;
}
onMounted(load);
watch(() => [props.doctype, props.name], load);
</script>
