<template>
	<PageTemplate data-testid="sellos-flow-starters-page">
		<template #header>
			<PageHeader
				title="Starter workflows"
				text="The ten SellOS bots. Use one to get your own copy as a draft, then change it. A starter is never run for you: nothing answers your customers until you publish your copy."
				icon="lucide-copy"
			>
				<AppButton
					type="button"
					data-testid="sellos-flow-starters-back"
					@click="router.push('/crm/flows')"
				>
					Your flows
				</AppButton>
			</PageHeader>
		</template>

		<div v-if="loadError" data-testid="sellos-flow-starters-load-error">
			<LoadError :message="loadError" @retry="load" />
		</div>
		<LoadingSkeleton v-else-if="!loaded" data-testid="sellos-flow-starters-loading" />
		<template v-else>
			<Notice
				v-if="!isAdmin"
				title="Only a Company Admin copies a starter"
				testid="sellos-flow-starters-readonly"
			>
				You can read what each starter does. Ask your Company Admin to copy one.
			</Notice>
			<p
				v-if="error"
				role="alert"
				class="ui-text-error"
				data-testid="sellos-flow-starters-error"
			>
				{{ error }}
			</p>
			<div class="grid gap-4 md:grid-cols-2" data-testid="sellos-flow-starters">
				<SectionCard
					v-for="starter in starters"
					:key="starter.key"
					:title="`${starter.number}. ${starter.name}`"
					:tag="starter.flows.length > 1 ? `${starter.flows.length} flows` : ''"
					data-testid="sellos-flow-starter"
					:data-starter="starter.key"
				>
					<p class="ui-text-body">{{ starter.description }}</p>
					<template v-if="isAdmin" #footer>
						<AppButton
							type="button"
							variant="primary"
							:disabled="busy !== ''"
							:data-testid="`sellos-flow-starter-use-${starter.key}`"
							@click="use(starter)"
						>
							Use this starter
						</AppButton>
					</template>
				</SectionCard>
			</div>
		</template>
	</PageTemplate>
</template>

<script setup>
// The starter workflows gallery (SOS-WA-8). Everyone who has the builder reads it; a Company Admin copies a
// starter, which makes the company's own Draft flows and opens the first in the canvas.
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";

import AppButton from "../components/AppButton.vue";
import LoadError from "../components/LoadError.vue";
import LoadingSkeleton from "../components/LoadingSkeleton.vue";
import Notice from "../components/Notice.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTemplate from "../components/PageTemplate.vue";
import SectionCard from "../components/SectionCard.vue";
import { serverMessage } from "../crm/crmApi";
import { session } from "../session";
import { flowsApi } from "../whatsapp/flowsApi";

const router = useRouter();
const isAdmin = computed(() => session.roles.includes("SellOS Company Admin"));
const starters = ref([]);
const loaded = ref(false);
const loadError = ref("");
const error = ref("");
const busy = ref("");

async function load() {
	loadError.value = "";
	try {
		starters.value = await flowsApi.starters();
	} catch (e) {
		loadError.value = serverMessage(e, "The starter workflows could not be loaded.");
	}
	loaded.value = true;
}

async function use(starter) {
	error.value = "";
	busy.value = starter.key;
	try {
		const made = await flowsApi.useStarter(starter.key);
		router.push(`/crm/flows/${made.flow}`);
	} catch (e) {
		error.value = serverMessage(e, "The starter could not be copied.");
	} finally {
		busy.value = "";
	}
}

onMounted(load);
</script>
