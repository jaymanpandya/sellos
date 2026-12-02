<template>
	<PageTemplate data-testid="sellos-assistant-page">
		<template #header>
			<PageHeader
				title="Market assistant"
				text="Ask about a building in plain words. Every answer is built from your company's market records and lists the records behind it. If there are none, it says so and gives no figure."
				icon="lucide-building-2"
			/>
		</template>

		<SectionCard title="Ask a question" data-testid="sellos-assistant-form">
			<FormField
				v-model="question"
				type="textarea"
				label="Your question"
				hint="For example: What has the trend been in Known Tower?"
				data-testid="sellos-assistant-question"
			/>
			<div class="mt-ui-md">
				<AppButton
					variant="primary"
					:disabled="asking"
					data-testid="sellos-assistant-ask"
					@click="ask"
				>
					Ask
				</AppButton>
			</div>
			<Notice
				v-if="error"
				class="mt-ui-md"
				tone="warning"
				title="The question was not answered"
				testid="sellos-assistant-error"
			>
				{{ error }}
			</Notice>
		</SectionCard>

		<template v-if="result">
			<Notice
				v-if="result.refused"
				class="mt-ui-md"
				tone="warning"
				title="No answer from the records"
				testid="sellos-assistant-refusal"
			>
				{{ result.answer }}
			</Notice>
			<SectionCard
				v-else
				class="mt-ui-md"
				title="Answer"
				data-testid="sellos-assistant-answer-card"
			>
				<p class="ui-text-body" data-testid="sellos-assistant-answer">
					{{ result.answer }}
				</p>
			</SectionCard>

			<DataTable
				v-if="result.records.length"
				class="mt-ui-md"
				title="Records behind the answer"
				caption="Records behind the answer"
				:columns="columns"
				:rows="result.records"
				row-key="name"
				row-clickable
				row-testid="sellos-assistant-record"
				testid="sellos-assistant-records"
				@row-click="(row) => row.path && router.push(row.path)"
			>
				<template #cell-label="{ row }"><CellText :value="row.label" /></template>
				<template #cell-doctype="{ row }"
					><CellText muted :value="row.doctype"
				/></template>
			</DataTable>
		</template>
	</PageTemplate>
</template>

<script setup>
import { ref } from "vue";
import { useRouter } from "vue-router";

import AppButton from "../components/AppButton.vue";
import CellText from "../components/CellText.vue";
import DataTable from "../components/DataTable.vue";
import FormField from "../components/FormField.vue";
import Notice from "../components/Notice.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTemplate from "../components/PageTemplate.vue";
import SectionCard from "../components/SectionCard.vue";
import { serverMessage } from "../crm/crmApi";
import { assistantApi } from "../intel/assistantApi";

// The market assistant (SOS-P3-10). Nothing is worked out here: the answer, its refusal and the records behind
// it all come from the server.
const router = useRouter();
const question = ref("");
const asking = ref(false);
const error = ref("");
const result = ref(null);

const columns = [
	{ key: "label", label: "Record", primary: true },
	{ key: "doctype", label: "Kind" },
];

async function ask() {
	error.value = "";
	result.value = null;
	if (!question.value.trim()) {
		error.value = "Type a question.";
		return;
	}
	asking.value = true;
	try {
		result.value = await assistantApi.ask(question.value);
	} catch (e) {
		error.value = serverMessage(e, "The assistant could not answer.");
	} finally {
		asking.value = false;
	}
}
</script>
