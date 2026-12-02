<template>
	<PageTemplate data-testid="sellos-whats-new-page">
		<template #header>
			<PageHeader
				title="What's new"
				text="Every finished task, newest first, with the date and the screen where you can see it."
				icon="lucide-sparkles"
			/>
		</template>

		<LoadError
			v-if="loadError"
			:message="loadError"
			class="mb-ui-md"
			data-testid="sellos-whats-new-error"
			@retry="load"
		/>

		<DataTable
			v-else
			title="Finished tasks"
			caption="What's new"
			:columns="columns"
			:rows="rows"
			:actions="rowActions"
			:loading="!loaded"
			loading-label="Loading what is new."
			:row-name="(row) => row.title"
			empty-title="Nothing to show yet"
			empty-text="The list is built when the demo is refreshed."
			empty-icon="lucide-sparkles"
			testid="sellos-whats-new-list"
			row-testid="sellos-whats-new-row"
			loading-testid="sellos-whats-new-loading"
			empty-testid="sellos-whats-new-empty"
		>
			<template #cell-title="{ row }">
				<NameCell :name="row.title" :identifier="row.task" />
			</template>
			<template #cell-date="{ row }">
				<CellText :value="row.date" />
			</template>
			<template #cell-where="{ row }">
				<CellText
					v-if="row.screens.length"
					:value="row.screens.map((screen) => screen.label).join(', ')"
					data-testid="sellos-whats-new-screen"
				/>
				<CellText v-else :value="row.note" muted data-testid="sellos-whats-new-backend" />
			</template>
		</DataTable>
	</PageTemplate>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";

import CellText from "../components/CellText.vue";
import DataTable from "../components/DataTable.vue";
import LoadError from "../components/LoadError.vue";
import NameCell from "../components/NameCell.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTemplate from "../components/PageTemplate.vue";
import { serverMessage, whatsNewApi } from "../crm/crmApi";

// SOS-LOOP: the finished tasks for the Company Admin, with the screen where each can be seen.
const router = useRouter();
const tasks = ref([]);
const loaded = ref(false);
const loadError = ref("");

const columns = [
	{ key: "title", label: "Task", primary: true },
	{ key: "date", label: "Date" },
	{ key: "where", label: "Where to see it" },
];
const rows = computed(() => tasks.value.map((t) => ({ ...t, name: t.task })));

// Every row action is in the row menu: one Open item for each screen that shows the task.
const rowActions = (row) =>
	row.screens.map((screen) => ({
		label: `Open ${screen.label}`,
		onClick: () => router.push(screen.path),
	}));

async function load() {
	loadError.value = "";
	try {
		tasks.value = (await whatsNewApi.list()).tasks;
	} catch (e) {
		loadError.value = serverMessage(e, "The list could not be loaded.");
	} finally {
		loaded.value = true;
	}
}
onMounted(load);
</script>
