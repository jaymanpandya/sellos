<template>
	<div class="max-w-xl" data-testid="sellos-not-found">
		<EmptyState
			title="Page not found"
			text="There is no page at this address. It may have moved, or the link may be wrong."
			icon="lucide-compass"
		>
			<router-link
				to="/"
				data-testid="sellos-not-found-home"
				class="font-medium text-brand underline"
				>Go to Home</router-link
			>
		</EmptyState>
	</div>
</template>

<script setup>
// SOS-FIX-1: any path under /sellos that matches no screen.
import EmptyState from "../components/EmptyState.vue";
</script>
