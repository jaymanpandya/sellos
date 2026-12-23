<template>
	<PageTemplate data-testid="sellos-portal-page">
		<template #header>
			<PageHeader
				title="Portal listings"
				text="Listings read from the property portals wait here for a person. Nothing is published until you approve it and publish it yourself."
				icon="lucide-globe"
			>
				<AppButton
					type="button"
					variant="primary"
					data-testid="sellos-portal-facebook"
					@click="router.push('/inventory/facebook-capture')"
				>
					Save a Facebook post
				</AppButton>
				<AppButton
					type="button"
					variant="primary"
					data-testid="sellos-portal-run-now"
					:disabled="running"
					@click="runNow"
				>
					{{ running ? "Running" : "Run now" }}
				</AppButton>
				<AppButton
					v-if="isAdmin"
					type="button"
					data-testid="sellos-portal-settings"
					@click="openSettings"
				>
					Schedule and areas
				</AppButton>
			</PageHeader>
		</template>

		<template #kpis>
			<KpiStrip :items="kpis" data-testid="sellos-portal-stats" />
		</template>

		<LoadError
			v-if="error && !drawer"
			class="mb-ui-md"
			data-testid="sellos-portal-error"
			:message="error"
			@retry="load"
		/>
		<Notice v-if="notice" class="mb-ui-md" testid="sellos-portal-notice">{{ notice }}</Notice>
		<Notice v-if="running" class="mb-ui-md" testid="sellos-portal-running">
			A run is going. The listings it reads appear under To review when it ends.
		</Notice>
		<Notice
			v-else-if="lastRun"
			class="mb-ui-md"
			:tone="lastRun.status === 'Completed' ? 'info' : 'warning'"
			testid="sellos-portal-last-run"
		>
			Last run: {{ lastRun.source }}, {{ lastRun.status }}.
			{{ plural(lastRun.new_candidates, "new listing") }} found.
			<template v-if="lastRun.detail">{{ lastRun.detail }}</template>
		</Notice>

		<PageTabs v-model="tab" :tabs="tabs" label="Portal listings" />

		<DataTable
			v-if="tab !== 'Sources'"
			:title="tab"
			caption="Candidate listings"
			:columns="columns"
			:rows="rows"
			:loading="loading"
			loading-label="Loading candidate listings."
			empty-title="No candidate listings here."
			:empty-text="emptyText"
			empty-icon="lucide-globe"
			row-clickable
			testid="sellos-candidates-table"
			row-testid="sellos-candidate-row"
			:row-attrs="(row) => ({ 'data-status': row.status })"
			@row-click="openCandidate"
		>
			<template #cell-title="{ row }">
				<NameCell :name="row.title" :detail="row.building_text || row.locality || ''" />
				<CellText
					v-if="row.possible_duplicate_of"
					value="Possible duplicate"
					muted
					data-testid="sellos-candidate-duplicate-mark"
				/>
			</template>
			<template #cell-price="{ row }">
				<CellText :value="money(row.price)" />
			</template>
			<template #cell-sources="{ row }">
				<CellText :value="row.source_labels.join(', ')" />
				<CellText :value="row.group_name" muted blank />
			</template>
		</DataTable>

		<AlertEmailIntake v-if="tab === 'Sources'" class="mb-ui-md" />

		<DataTable
			v-if="tab === 'Sources'"
			title="Sources"
			caption="Portal sources"
			:columns="sourceColumns"
			:rows="sources"
			:loading="loading"
			empty-title="No sources."
			empty-icon="lucide-globe"
			row-clickable
			testid="sellos-sources-table"
			row-testid="sellos-source-row"
			:row-attrs="(row) => ({ 'data-key': row.source_key })"
			@row-click="openSource"
		>
			<template #cell-enabled="{ row }">
				<StatusBadge
					:tone="
						row.status === 'Paused' ? 'danger' : row.enabled ? 'success' : 'neutral'
					"
					:label="row.status === 'Paused' ? 'Paused' : row.enabled ? 'On' : 'Off'"
					data-testid="sellos-source-state"
				/>
			</template>
			<template #cell-health_status="{ row }">
				<StatusBadge
					:tone="
						row.health_status === 'Failing'
							? 'danger'
							: row.health_status === 'OK'
							? 'success'
							: 'neutral'
					"
					:label="row.health_status"
				/>
			</template>
		</DataTable>

		<FormDrawer
			:open="drawer === 'candidate'"
			:title="candidate.title || 'Candidate listing'"
			text="Check the details against where it was posted, then decide."
			submit-label="Close"
			testid="sellos-candidate-form"
			submit-testid="sellos-candidate-close"
			@close="closeDrawer"
			@submit="closeDrawer"
		>
			<FormSection title="Listing">
				<FieldGrid>
					<ReadField label="Price" :value="money(candidate.price)" />
					<ReadField
						label="Area"
						:value="candidate.area_sqft ? `${candidate.area_sqft} sq ft` : ''"
					/>
					<ReadField label="BHK" :value="candidate.bhk || ''" />
					<ReadField label="Type" :value="candidate.property_type || ''" />
					<ReadField label="Locality" :value="candidate.locality || ''" />
					<ReadField
						label="Building"
						:value="candidate.building_text || ''"
						data-testid="sellos-candidate-building"
					/>
					<ReadField label="Floor" :value="candidate.floor || ''" />
					<ReadField label="Furnishing" :value="candidate.furnishing || ''" />
					<ReadField label="Posted" :value="candidate.posted_date || ''" />
					<ReadField label="Posted by" :value="candidate.poster_type || ''" />
					<ReadField label="Sale or rent" :value="candidate.deal_type || ''" />
					<ReadField label="Rent per month" :value="money(candidate.rent)" />
					<ReadField label="Possession" :value="candidate.possession || ''" />
					<ReadField label="Source" :value="candidate.source_label || ''" />
					<ReadField
						label="Confidence"
						:value="candidate.confidence ? `${candidate.confidence} percent` : ''"
					/>
				</FieldGrid>
			</FormSection>
			<FormSection v-if="candidate.group_name" title="From the group">
				<FieldGrid data-testid="sellos-candidate-group">
					<ReadField label="Group" :value="candidate.group_name" />
					<ReadField label="Reposts" :value="String(candidate.repost_count || 0)" />
					<ReadField
						label="Last seen"
						:value="candidate.last_seen ? formatWhen(candidate.last_seen) : ''"
					/>
					<ReadField
						v-if="candidate.possible_duplicate_of"
						label="Possible duplicate of"
						:value="candidate.possible_duplicate_title"
						data-testid="sellos-candidate-duplicate"
					/>
				</FieldGrid>
				<p
					v-if="candidate.source_text"
					class="ui-text-secondary whitespace-pre-line md:col-span-2"
					data-testid="sellos-candidate-text"
				>
					{{ candidate.source_text }}
				</p>
			</FormSection>
			<FormSection v-if="candidate.poster" title="Poster">
				<FieldGrid data-testid="sellos-candidate-poster">
					<ReadField
						label="Name"
						:value="candidate.poster.name"
						data-testid="sellos-candidate-poster-name"
					/>
					<ReadField
						label="Phone"
						:value="candidate.poster.phone || candidate.poster.phone_masked"
						data-testid="sellos-candidate-poster-phone"
					/>
				</FieldGrid>
				<p class="ui-text-secondary md:col-span-2">
					Kept only on this candidate, and deleted if you reject it.
				</p>
			</FormSection>
			<FormSection title="Seen on">
				<ul class="md:col-span-2" data-testid="sellos-candidate-sightings">
					<li
						v-for="(s, index) in candidate.sightings || []"
						:key="index"
						class="ui-text-secondary"
						data-testid="sellos-candidate-sighting"
					>
						{{ label(s.source)
						}}<template v-if="s.source_url">: {{ s.source_url }}</template>
					</li>
				</ul>
			</FormSection>
			<p
				v-if="error"
				role="alert"
				class="ui-text-error"
				data-testid="sellos-candidate-error"
			>
				{{ error }}
			</p>
			<template v-if="candidate.status === 'New'" #footer-start>
				<AppButton
					type="button"
					variant="primary"
					:disabled="saving"
					data-testid="sellos-candidate-approve-listing"
					@click="decide('approve', 'Draft listing')"
				>
					Approve as draft listing
				</AppButton>
				<AppButton
					type="button"
					:disabled="saving"
					data-testid="sellos-candidate-approve-lead"
					@click="decide('approve', 'Seller lead')"
				>
					Approve as seller lead
				</AppButton>
				<AppButton
					type="button"
					:disabled="saving"
					data-testid="sellos-candidate-reject"
					@click="decide('reject')"
				>
					Reject
				</AppButton>
			</template>
		</FormDrawer>

		<FormDrawer
			:open="drawer === 'source'"
			:title="source.label || 'Source'"
			text="Switch the portal on or off and set how politely it is read."
			submit-label="Save source"
			:busy="saving"
			testid="sellos-source-form"
			submit-testid="sellos-source-save"
			@close="closeDrawer"
			@submit="saveSource"
		>
			<FormSection title="Source">
				<FormField
					v-model="source.enabled"
					type="checkbox"
					label="On"
					data-testid="sellos-source-enabled"
				/>
				<FormField
					v-model="source.delay_min"
					type="number"
					label="Delay between pages, from (seconds)"
					data-testid="sellos-source-delay-min"
				/>
				<FormField
					v-model="source.delay_max"
					type="number"
					label="Delay between pages, to (seconds)"
					data-testid="sellos-source-delay-max"
				/>
				<FormField
					v-model="source.run_cap"
					type="number"
					label="Page loads per run"
					data-testid="sellos-source-run-cap"
				/>
				<FormField
					v-model="source.day_cap"
					type="number"
					label="Page loads per day"
					data-testid="sellos-source-day-cap"
				/>
				<FormField
					v-model="source.quiet_start"
					label="Quiet window from (HH:MM:SS)"
					data-testid="sellos-source-quiet-start"
				/>
				<FormField
					v-model="source.quiet_end"
					label="Quiet window to (HH:MM:SS)"
					data-testid="sellos-source-quiet-end"
				/>
			</FormSection>
			<Notice v-if="source.pause_reason" tone="warning" testid="sellos-source-pause">
				Paused: {{ source.pause_reason }}
			</Notice>
			<Notice v-if="source.health_status === 'Failing'" tone="warning">
				{{ source.health_detail }}
			</Notice>
			<p v-if="error" role="alert" class="ui-text-error" data-testid="sellos-source-error">
				{{ error }}
			</p>
			<template v-if="source.status === 'Paused'" #footer-start>
				<AppButton
					type="button"
					:disabled="saving"
					data-testid="sellos-source-resume"
					@click="saveSource(true)"
				>
					Resume source
				</AppButton>
			</template>
		</FormDrawer>

		<FormDrawer
			:open="drawer === 'settings'"
			title="Schedule and areas"
			text="When the scraper runs, which micro markets it searches, and an optional proxy."
			submit-label="Save settings"
			:busy="saving"
			testid="sellos-scraper-settings-form"
			submit-testid="sellos-scraper-settings-save"
			@close="closeDrawer"
			@submit="saveSettings"
		>
			<FormSection title="Schedule">
				<FormField
					v-model="settings.schedule_frequency"
					type="select"
					label="Run"
					:options="['Nightly', 'Twice a day', 'Weekly']"
					data-testid="sellos-scraper-frequency"
				/>
				<FormField
					v-model="settings.run_hour"
					type="number"
					label="Hour of day (0 to 23)"
					data-testid="sellos-scraper-hour"
				/>
			</FormSection>
			<FormSection title="Search areas">
				<p class="ui-text-secondary md:col-span-2">
					Choose none to search every active micro market.
				</p>
				<FormField
					v-for="m in markets"
					:key="m.name"
					type="checkbox"
					:label="m.market_name"
					:model-value="settings.areas.includes(m.name)"
					data-testid="sellos-scraper-area"
					@update:model-value="toggleArea(m.name, $event)"
				/>
			</FormSection>
			<FormSection title="Network">
				<FormField
					v-model="settings.proxy_url"
					type="password"
					label="Proxy URL"
					:hint="
						proxySet
							? 'A proxy is saved. Leave this empty to keep it.'
							: 'Optional, for example http://host:port.'
					"
					class="md:col-span-2"
					data-testid="sellos-scraper-proxy"
				/>
				<FormField
					v-if="proxySet"
					v-model="settings.clear_proxy"
					type="checkbox"
					label="Remove the saved proxy"
					data-testid="sellos-scraper-proxy-clear"
				/>
			</FormSection>
			<p v-if="error" role="alert" class="ui-text-error" data-testid="sellos-scraper-error">
				{{ error }}
			</p>
		</FormDrawer>
	</PageTemplate>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";

import AppButton from "../components/AppButton.vue";
import CellText from "../components/CellText.vue";
import DataTable from "../components/DataTable.vue";
import FieldGrid from "../components/FieldGrid.vue";
import FormDrawer from "../components/FormDrawer.vue";
import FormField from "../components/FormField.vue";
import FormSection from "../components/FormSection.vue";
import KpiStrip from "../components/KpiStrip.vue";
import LoadError from "../components/LoadError.vue";
import NameCell from "../components/NameCell.vue";
import Notice from "../components/Notice.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTabs from "../components/PageTabs.vue";
import PageTemplate from "../components/PageTemplate.vue";
import ReadField from "../components/ReadField.vue";
import StatusBadge from "../components/StatusBadge.vue";
import { serverMessage } from "../crm/crmApi";
import { formatMoney, formatWhen, plural } from "../format";
import AlertEmailIntake from "../scraper/AlertEmailIntake.vue";
import { scraperApi } from "../scraper/scraperApi";
import { session } from "../session";

// The review queue of listings read from the property portals (SOS-P6-08). A Company Admin or Agent approves a
// candidate as a draft listing or a seller lead, or rejects it; a Company Admin also switches each portal on or
// off, sets its limits, the schedule, the search areas and the proxy. The scraper runs on the worker, not here.
const router = useRouter();
const isAdmin = computed(() => session.roles.includes("SellOS Company Admin"));

const tab = ref("New");
const rowsByStatus = ref([]);
const counts = ref({ New: 0, Approved: 0, Rejected: 0 });
const sources = ref([]);
const markets = ref([]);
const proxySet = ref(false);
const loading = ref(true);
const error = ref("");
const notice = ref("");
const saving = ref(false);
const drawer = ref("");
const candidate = ref({});
const source = reactive({});
const settings = reactive({
	schedule_frequency: "Nightly",
	run_hour: 2,
	areas: [],
	proxy_url: "",
	clear_proxy: false,
});

const running = ref(false);
const lastRun = ref(null);
let poller = null;

async function checkRun() {
	try {
		const state = await scraperApi.runState();
		const was = running.value;
		running.value = state.running;
		lastRun.value = state.runs.find((r) => r.status !== "Running") || null;
		if (was && !state.running) {
			clearInterval(poller);
			poller = null;
			await load();
		} else if (state.running && !poller) {
			poller = setInterval(checkRun, 4000);
		}
	} catch (e) {
		error.value = serverMessage(e, "The run could not be checked.");
	}
}
async function runNow() {
	error.value = "";
	notice.value = "";
	try {
		const done = await scraperApi.runNow();
		notice.value = done.message;
		await checkRun();
		if (done.started && !running.value && !poller) await load();
	} catch (e) {
		error.value = serverMessage(e, "The run could not be started.");
	}
}
onBeforeUnmount(() => clearInterval(poller));

const labels = {
	"99acres": "99acres",
	magicbricks: "MagicBricks",
	housing: "Housing.com",
	nobroker: "NoBroker",
	facebook: "Facebook group",
	whatsapp: "WhatsApp groups",
	"email-99acres": "Portal alert email: 99acres",
	"email-magicbricks": "Portal alert email: MagicBricks",
	"email-housing": "Portal alert email: Housing.com",
};
const label = (key) => labels[key] || key;
const money = (n) => (n ? formatMoney(n) : "");

const tabs = computed(() => [
	{ key: "New", label: "To review", count: counts.value.New },
	{ key: "Approved", label: "Approved", count: counts.value.Approved },
	{ key: "Rejected", label: "Rejected", count: counts.value.Rejected },
	...(isAdmin.value ? [{ key: "Sources", label: "Sources" }] : []),
]);
const rows = computed(() => rowsByStatus.value);
const emptyText = computed(() =>
	tab.value === "New"
		? "New listings appear here after the scraper runs."
		: "Candidates you decide on are listed here."
);
const kpis = computed(() => [
	{
		label: "To review",
		value: counts.value.New,
		caption: "waiting for a person",
		icon: "lucide-clipboard-check",
		tone: counts.value.New ? "warning" : undefined,
	},
	{
		label: "Approved",
		value: counts.value.Approved,
		caption: "made a draft or a lead",
		icon: "lucide-circle-check",
		tone: "success",
	},
]);
const columns = [
	{ key: "title", label: "Listing", primary: true },
	{ key: "price", label: "Price", align: "right" },
	{ key: "area_sqft", label: "Area (sq ft)", align: "right" },
	{ key: "sources", label: "Seen on" },
];
const sourceColumns = [
	{ key: "label", label: "Portal", primary: true },
	{ key: "enabled", label: "State" },
	{ key: "last_result", label: "Last result" },
	{ key: "pages_today", label: "Pages today", align: "right" },
	{ key: "health_status", label: "Health" },
];

async function loadRows() {
	if (tab.value === "Sources") return;
	loading.value = true;
	try {
		const data = await scraperApi.candidates(tab.value);
		rowsByStatus.value = data.rows;
		counts.value = data.counts;
	} catch (e) {
		error.value = serverMessage(e, "The candidate listings could not be loaded.");
	} finally {
		loading.value = false;
	}
}

async function load() {
	error.value = "";
	await loadRows();
	if (isAdmin.value) {
		try {
			const panel = await scraperApi.panel();
			sources.value = panel.sources;
			markets.value = panel.markets;
			proxySet.value = panel.settings.proxy_set;
			Object.assign(settings, {
				schedule_frequency: panel.settings.schedule_frequency,
				run_hour: panel.settings.run_hour,
				areas: [...panel.settings.areas],
				proxy_url: "",
				clear_proxy: false,
			});
		} catch (e) {
			error.value = serverMessage(e, "The sources could not be loaded.");
		}
	}
	loading.value = false;
}

watch(tab, loadRows);

function closeDrawer() {
	drawer.value = "";
	error.value = "";
}
function openCandidate(row) {
	error.value = "";
	notice.value = "";
	candidate.value = row;
	drawer.value = "candidate";
}
async function decide(action, kind) {
	saving.value = true;
	error.value = "";
	try {
		if (action === "approve") {
			const done = await scraperApi.approve(candidate.value.name, kind);
			notice.value = done.listing
				? "Draft listing made. It is not published."
				: "Seller lead made.";
		} else {
			await scraperApi.reject(candidate.value.name);
			notice.value = "Candidate rejected.";
		}
		drawer.value = "";
		await loadRows();
	} catch (e) {
		error.value = serverMessage(e, "That could not be saved.");
	} finally {
		saving.value = false;
	}
}

function openSource(row) {
	error.value = "";
	notice.value = "";
	Object.assign(source, row, { enabled: Boolean(row.enabled) });
	drawer.value = "source";
}
async function saveSource(resume = false) {
	saving.value = true;
	error.value = "";
	try {
		await scraperApi.saveSource(source.source_key, {
			enabled: source.enabled ? 1 : 0,
			delay_min: source.delay_min,
			delay_max: source.delay_max,
			run_cap: source.run_cap,
			day_cap: source.day_cap,
			quiet_start: source.quiet_start,
			quiet_end: source.quiet_end,
			resume: resume === true ? 1 : 0,
		});
		notice.value = resume === true ? "Source resumed." : "Source saved.";
		drawer.value = "";
		await load();
	} catch (e) {
		error.value = serverMessage(e, "The source could not be saved.");
	} finally {
		saving.value = false;
	}
}

function openSettings() {
	error.value = "";
	notice.value = "";
	drawer.value = "settings";
}
function toggleArea(name, on) {
	settings.areas = on
		? [...new Set([...settings.areas, name])]
		: settings.areas.filter((n) => n !== name);
}
async function saveSettings() {
	saving.value = true;
	error.value = "";
	try {
		const values = {
			schedule_frequency: settings.schedule_frequency,
			run_hour: settings.run_hour,
			areas: settings.areas,
		};
		if (settings.proxy_url) values.proxy_url = settings.proxy_url;
		else if (settings.clear_proxy) values.proxy_url = "";
		await scraperApi.saveSettings(values);
		notice.value = "Settings saved.";
		drawer.value = "";
		await load();
	} catch (e) {
		error.value = serverMessage(e, "The settings could not be saved.");
	} finally {
		saving.value = false;
	}
}

onMounted(() => {
	load();
	checkRun();
});
</script>
