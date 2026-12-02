<template>
	<div class="ui-error-box flex items-start gap-4" role="alert">
		<span
			class="lucide-triangle-alert icon-inherit mt-0.5 size-5 shrink-0"
			aria-hidden="true"
		/>
		<div>
			<p v-if="noAccess" data-testid="sellos-no-access-message">
				You do not have access to this. If you think you should, ask your company admin to
				check your role.
			</p>
			<p v-else>{{ message }}</p>
			<AppButton v-if="retry && !noAccess" variant="link" @click="emit('retry')"
				>Try again</AppButton
			>
		</div>
	</div>
</template>

<script setup>
import { computed } from "vue";

import { isPermissionMessage } from "../permissionError";
import AppButton from "./AppButton.vue";

// PAMAA's LoadError (SOS-UI-2B): what went wrong in plain words and a Try again link. A permission
// error is the exception: asking again cannot change the answer, so it shows a plain no access message
// and no link. Only a network or server error offers Try again.
const props = defineProps({
	message: { type: String, required: true },
	retry: { type: Boolean, default: true },
});
const emit = defineEmits(["retry"]);
const noAccess = computed(() => isPermissionMessage(props.message));
</script>
