<template>
	<div class="max-w-3xl" data-testid="sellos-users-page">
		<h1 class="text-2xl font-semibold text-ink">Users</h1>
		<p class="mt-2 text-ink-muted">
			Invite the people who work in your company, give each one a role and the mobile number
			that click to call rings first, and deactivate people who leave. An invited person gets
			an email to set a password.
		</p>

		<form
			class="mt-4 space-y-3 rounded-input border border-line bg-surface p-4"
			data-testid="sellos-users-form"
			@submit.prevent="invite"
		>
			<input
				v-model="form.first_name"
				required
				placeholder="First name"
				class="field"
				data-testid="sellos-users-first-name"
			/>
			<input
				v-model="form.last_name"
				placeholder="Last name"
				class="field"
				data-testid="sellos-users-last-name"
			/>
			<input
				v-model="form.email"
				type="email"
				required
				placeholder="Email"
				class="field"
				data-testid="sellos-users-email"
			/>
			<input
				v-model="form.mobile"
				placeholder="Mobile number, +91 and ten digits"
				class="field"
				data-testid="sellos-users-mobile"
			/>
			<select
				v-model="form.role"
				class="field"
				aria-label="Role"
				data-testid="sellos-users-role"
			>
				<option v-for="r in roles" :key="r" :value="r">{{ ROLE_LABELS[r] || r }}</option>
			</select>
			<p
				v-if="error"
				data-testid="sellos-users-error"
				role="alert"
				class="text-sm text-accent"
			>
				{{ error }}
			</p>
			<p
				v-if="notice"
				data-testid="sellos-users-notice"
				role="status"
				class="text-sm text-ink"
			>
				{{ notice }}
			</p>
			<button type="submit" class="btn" data-testid="sellos-users-invite" :disabled="busy">
				Invite user
			</button>
		</form>

		<p
			v-if="loadError"
			data-testid="sellos-users-load-error"
			role="alert"
			class="mt-4 text-accent"
		>
			{{ loadError }}
		</p>
		<p v-else-if="loading" class="mt-4 text-ink-muted">Loading.</p>

		<ul class="mt-4 divide-y divide-line rounded-input border border-line bg-surface">
			<li v-for="u in users" :key="u.email" data-testid="sellos-users-row" class="px-4 py-3">
				<div class="flex items-start justify-between gap-3">
					<span>
						<span class="block font-medium text-ink" data-testid="sellos-users-name">
							{{ u.full_name }}
						</span>
						<span class="block text-sm text-ink-muted">
							{{ u.email }} ·
							{{ u.roles.map((r) => ROLE_LABELS[r] || r).join(", ") }}
						</span>
						<span
							class="block text-sm text-ink-muted"
							data-testid="sellos-users-number"
						>
							{{ u.mobile || "No mobile number" }}
						</span>
						<span
							v-if="!u.can_click_to_call"
							data-testid="sellos-users-no-call"
							class="block text-sm text-accent"
						>
							No mobile number: cannot use click to call.
						</span>
					</span>
					<span class="flex flex-wrap items-center justify-end gap-2">
						<span
							data-testid="sellos-users-status"
							class="rounded-input bg-brand-light px-2 py-1 text-xs text-ink"
						>
							{{ u.enabled ? "Active" : "Deactivated" }}
						</span>
						<template v-if="u.enabled">
							<button
								type="button"
								class="rounded-input px-3 py-1 text-sm text-ink-muted hover:bg-brand-light"
								data-testid="sellos-users-edit-mobile"
								@click="startEdit(u)"
							>
								Mobile number
							</button>
							<button
								v-if="!u.signed_in_before"
								type="button"
								class="rounded-input px-3 py-1 text-sm text-ink-muted hover:bg-brand-light"
								data-testid="sellos-users-resend"
								@click="resend(u)"
							>
								Send invitation again
							</button>
							<button
								v-if="!u.is_me"
								type="button"
								class="rounded-input px-3 py-1 text-sm text-ink-muted hover:bg-brand-light"
								data-testid="sellos-users-deactivate"
								@click="deactivate(u)"
							>
								Deactivate
							</button>
						</template>
						<button
							v-else
							type="button"
							class="rounded-input px-3 py-1 text-sm text-ink-muted hover:bg-brand-light"
							data-testid="sellos-users-reactivate"
							@click="reactivate(u)"
						>
							Reactivate
						</button>
					</span>
				</div>

				<form
					v-if="editing === u.email"
					class="mt-3 flex gap-2"
					data-testid="sellos-users-mobile-form"
					@submit.prevent="saveMobile(u)"
				>
					<input
						v-model="mobileDraft"
						placeholder="+91 and ten digits, or empty to clear"
						class="field"
						aria-label="Mobile number"
						data-testid="sellos-users-mobile-input"
					/>
					<button type="submit" class="btn" data-testid="sellos-users-mobile-save">
						Save
					</button>
				</form>

				<div
					v-if="handover && handover.email === u.email"
					class="mt-3 rounded-input bg-brand-light p-3 text-sm"
					data-testid="sellos-users-handover"
				>
					<p class="font-medium text-ink">
						{{ u.full_name }} can no longer sign in. Reassign their open work next.
					</p>
					<p class="mt-1 text-ink-muted" data-testid="sellos-users-handover-leads">
						Open leads: {{ handover.open_leads.length }}
					</p>
					<ul>
						<li
							v-for="l in handover.open_leads"
							:key="l.name"
							data-testid="sellos-users-handover-lead"
							class="text-ink-muted"
						>
							{{ l.lead_title || l.name }} · {{ l.stage }}
						</li>
					</ul>
					<p class="mt-1 text-ink-muted" data-testid="sellos-users-handover-tasks">
						Open tasks: {{ handover.open_tasks.length }}
					</p>
					<ul>
						<li
							v-for="t in handover.open_tasks"
							:key="t.name"
							data-testid="sellos-users-handover-task"
							class="text-ink-muted"
						>
							{{ t.title }}<span v-if="t.due_date"> · due {{ t.due_date }}</span>
						</li>
					</ul>
				</div>
			</li>
		</ul>
	</div>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";

import { serverMessage } from "../crm/crmApi";
import { logRequestError } from "../api";
import { ROLE_LABELS, usersApi } from "../users/usersApi";

const users = ref([]);
const roles = ref([]);
const loading = ref(true);
const loadError = ref("");
const error = ref("");
const notice = ref("");
const busy = ref(false);
const editing = ref(null);
const mobileDraft = ref("");
const handover = ref(null);
const form = reactive({ first_name: "", last_name: "", email: "", mobile: "", role: "" });

function apply(state) {
	users.value = state.users;
	roles.value = state.invitable_roles;
	if (!form.role) form.role = state.invitable_roles[state.invitable_roles.length - 1];
}

async function load() {
	loadError.value = "";
	try {
		apply(await usersApi.list());
	} catch (e) {
		loadError.value = serverMessage(e, "Users could not be loaded.");
		logRequestError("users failed", e);
	} finally {
		loading.value = false;
	}
}

// Run one action, show its refusal in words, and never leave the buttons stuck.
async function act(failure, fn) {
	error.value = "";
	notice.value = "";
	busy.value = true;
	try {
		await fn();
	} catch (e) {
		error.value = serverMessage(e, failure);
	} finally {
		busy.value = false;
	}
}

const invite = () =>
	act("The invitation could not be sent.", async () => {
		const result = await usersApi.invite({ ...form });
		apply(result);
		notice.value = result.invited
			? `Invitation sent to ${form.email}.`
			: `${form.email} was added, but no email could be sent. Send the invitation again when your company's email is set up.`;
		Object.assign(form, { first_name: "", last_name: "", email: "", mobile: "" });
	});

const resend = (u) =>
	act("The invitation could not be sent.", async () => {
		const result = await usersApi.resend(u.email);
		notice.value = result.invited
			? `Invitation sent again to ${u.email}.`
			: `No email could be sent to ${u.email}.`;
	});

function startEdit(u) {
	editing.value = editing.value === u.email ? null : u.email;
	mobileDraft.value = u.mobile;
}

const saveMobile = (u) =>
	act("The mobile number could not be saved.", async () => {
		await usersApi.setMobile(u.email, mobileDraft.value);
		editing.value = null;
		apply(await usersApi.list());
	});

const deactivate = (u) =>
	act("The user could not be deactivated.", async () => {
		handover.value = await usersApi.deactivate(u.email);
		apply(await usersApi.list());
	});

const reactivate = (u) =>
	act("The user could not be reactivated.", async () => {
		await usersApi.reactivate(u.email);
		if (handover.value?.email === u.email) handover.value = null;
		apply(await usersApi.list());
	});

onMounted(load);
</script>
