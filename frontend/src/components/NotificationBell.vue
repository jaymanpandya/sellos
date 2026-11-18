<template>
	<div class="relative" data-testid="sellos-bell-wrap">
		<button
			type="button"
			class="relative rounded-input px-3 py-2 text-sm text-ink hover:bg-brand-light"
			aria-label="Notifications"
			:aria-expanded="open"
			data-testid="sellos-bell"
			@click="toggle"
		>
			Notifications
			<span
				v-if="unread > 0"
				class="ml-1 rounded-badge bg-accent px-2 py-0.5 text-xs font-medium text-ink"
				data-testid="sellos-bell-count"
				>{{ unread }}</span
			>
		</button>
		<div
			v-if="open"
			class="absolute top-full z-30 mt-1 w-80 max-w-[90vw] rounded-card border border-line bg-surface p-2 shadow-lg"
			:class="align === 'right' ? 'right-0' : 'left-0'"
			data-testid="sellos-bell-panel"
		>
			<div class="flex items-center justify-between px-2 py-1">
				<h2 class="font-medium text-ink">Notifications</h2>
				<button
					type="button"
					class="text-sm text-brand"
					:disabled="unread === 0"
					data-testid="sellos-bell-mark-all"
					@click="markAll"
				>
					Mark all read
				</button>
			</div>
			<p
				v-if="!items.length"
				class="px-2 py-3 text-sm text-ink-muted"
				data-testid="sellos-bell-empty"
			>
				Nothing needs you right now.
			</p>
			<ul v-else class="max-h-96 overflow-y-auto">
				<li v-for="item in items" :key="item.name">
					<button
						type="button"
						class="block w-full rounded-input px-2 py-2 text-left text-sm hover:bg-brand-light"
						:class="item.is_read ? 'text-ink-muted' : 'font-medium text-ink'"
						:data-read="item.is_read ? 'yes' : 'no'"
						data-testid="sellos-notification"
						@click="openItem(item)"
					>
						<span class="block text-xs text-ink-muted">{{ item.kind }}</span>
						{{ item.title }}
					</button>
				</li>
			</ul>
		</div>
	</div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useRouter } from "vue-router";

import { logRequestError } from "../api";
import { notificationsApi } from "../crm/notificationsApi";
import { session } from "../session";
import { personaFor } from "../personas";

defineProps({ align: { type: String, default: "left" } });

const REFRESH_MS = 60000;
const router = useRouter();
const open = ref(false);
const items = ref([]);
const unread = ref(0);
let timer = null;

const leadRoute = computed(() =>
	personaFor(session.roles)?.key === "channel_partner" ? "partner-lead" : "lead"
);

async function refresh() {
	try {
		const result = await notificationsApi.list();
		items.value = result.items;
		unread.value = result.unread;
	} catch (error) {
		logRequestError("Could not load notifications", error);
	}
}

async function toggle() {
	open.value = !open.value;
	if (open.value) await refresh();
}

async function openItem(item) {
	open.value = false;
	try {
		if (!item.is_read) await notificationsApi.markRead(item.name);
	} catch (error) {
		logRequestError("Could not mark the notification read", error);
	}
	if (item.lead) await router.push({ name: leadRoute.value, params: { name: item.lead } });
	await refresh();
}

async function markAll() {
	try {
		await notificationsApi.markAllRead();
	} catch (error) {
		logRequestError("Could not mark the notifications read", error);
	}
	await refresh();
}

onMounted(() => {
	refresh();
	timer = setInterval(refresh, REFRESH_MS);
});
onBeforeUnmount(() => clearInterval(timer));
</script>
