<template>
	<Dialog
		:model-value="Boolean(modelValue)"
		:options="{ title: modelValue?.title || 'Are you sure?', size: 'md' }"
		@update:model-value="(open) => !open && cancel()"
	>
		<template #body-content>
			<div class="space-y-ui-sm" data-testid="sellos-confirm">
				<p class="ui-text-secondary" data-testid="sellos-confirm-text">
					{{ modelValue?.text }}
				</p>
				<div class="flex justify-end gap-ui-sm">
					<AppButton type="button" data-testid="sellos-confirm-cancel" @click="cancel">
						Cancel
					</AppButton>
					<AppButton
						type="button"
						:variant="modelValue?.danger === false ? 'primary' : 'danger'"
						data-testid="sellos-confirm-go"
						@click="go"
					>
						{{ modelValue?.confirmLabel || "Yes, do it" }}
					</AppButton>
				</div>
			</div>
		</template>
	</Dialog>
</template>

<script setup>
// One small confirm dialog for a step that is hard to undo (F-B1): it says what will happen, and nothing is done
// until the person presses the confirm button. The page keeps a ref of { title, text, confirmLabel, run } (or
// null) and passes it as v-model; this runs `run` once on confirm and closes.
import { Dialog } from "frappe-ui";

import AppButton from "./AppButton.vue";

const props = defineProps({ modelValue: { type: Object, default: null } });
const emit = defineEmits(["update:modelValue"]);

function cancel() {
	emit("update:modelValue", null);
}
async function go() {
	const run = props.modelValue?.run;
	emit("update:modelValue", null);
	if (run) await run();
}
</script>
