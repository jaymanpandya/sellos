<template>
	<PageTemplate data-testid="sellos-facebook-page">
		<template #header>
			<PageHeader
				title="Save a Facebook post"
				text="Share a property post from a Facebook group to SellOS, or paste its link and text here. It joins the review queue as a candidate listing. Nothing is read from Facebook for you."
				icon="lucide-share-2"
			/>
		</template>

		<Notice v-if="notice" class="mb-ui-md" testid="sellos-facebook-notice">{{
			notice
		}}</Notice>
		<Notice v-if="error" tone="danger" class="mb-ui-md" testid="sellos-facebook-error">
			{{ error }}
		</Notice>

		<SectionCard
			title="The post"
			help="In the Facebook app, press Share on the post, then SellOS. On a computer, copy the post's link and its text."
		>
			<div class="flex flex-col gap-ui-md" data-testid="sellos-facebook-form">
				<FormField
					v-model="url"
					type="url"
					label="Link to the post"
					required
					data-testid="sellos-facebook-url"
				/>
				<FormField
					v-model="text"
					type="textarea"
					label="Text of the post"
					required
					hint="Paste the whole post. Only the property details are kept; the poster's phone number is masked."
					data-testid="sellos-facebook-text"
				/>
			</div>
			<template #footer>
				<AppButton
					type="button"
					variant="primary"
					:disabled="saving"
					data-testid="sellos-facebook-save"
					@click="save"
				>
					Save to review queue
				</AppButton>
			</template>
		</SectionCard>

		<SectionCard v-if="saved" title="Saved" class="mt-ui-md">
			<FieldGrid data-testid="sellos-facebook-saved">
				<ReadField label="Listing" :value="saved.title" />
				<ReadField label="Price" :value="saved.price ? formatMoney(saved.price) : ''" />
				<ReadField
					label="Area"
					:value="saved.area_sqft ? `${saved.area_sqft} sq ft` : ''"
				/>
				<ReadField label="Poster phone" :value="saved.poster?.phone_masked || ''" />
			</FieldGrid>
			<template #footer>
				<AppButton
					type="button"
					data-testid="sellos-facebook-queue"
					@click="router.push('/inventory/portal-listings')"
				>
					Open the review queue
				</AppButton>
			</template>
		</SectionCard>
	</PageTemplate>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";

import AppButton from "../components/AppButton.vue";
import FieldGrid from "../components/FieldGrid.vue";
import FormField from "../components/FormField.vue";
import Notice from "../components/Notice.vue";
import PageHeader from "../components/PageHeader.vue";
import PageTemplate from "../components/PageTemplate.vue";
import ReadField from "../components/ReadField.vue";
import SectionCard from "../components/SectionCard.vue";
import { serverMessage } from "../crm/crmApi";
import { formatMoney } from "../format";
import { scraperApi } from "../scraper/scraperApi";

// SOS-P6-10: the Facebook capture assist. The phone's share sheet opens this page with the shared link and text in
// the address (the share target in manifest.webmanifest); on a computer the agent pastes both. One press saves
// the post to the review queue. Nothing here, or on the server, reads Facebook.
const route = useRoute();
const router = useRouter();
const url = ref("");
const text = ref("");
const saving = ref(false);
const error = ref("");
const notice = ref("");
const saved = ref(null);

const messages = {
	new: "Saved to the review queue.",
	merged: "This property was already in the review queue. This link was added to it.",
	seen: "This post was already in the review queue.",
};

onMounted(() => {
	const q = route.query;
	url.value = String(q.url || "");
	text.value = [q.title, q.text].filter(Boolean).map(String).join("\n").trim();
});

async function save() {
	error.value = "";
	notice.value = "";
	saved.value = null;
	saving.value = true;
	try {
		const done = await scraperApi.saveFacebookPost(url.value, text.value);
		saved.value = done.candidate;
		notice.value = messages[done.outcome] || messages.new;
		url.value = "";
		text.value = "";
	} catch (e) {
		error.value = serverMessage(e, "That post could not be saved.");
	} finally {
		saving.value = false;
	}
}
</script>
