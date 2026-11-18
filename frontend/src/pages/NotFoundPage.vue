<template>
	<div
		class="max-w-xl rounded-card border border-line bg-surface p-6"
		data-testid="sellos-not-found"
	>
		<h1 class="text-xl font-semibold text-ink">Page not found</h1>
		<p class="mt-2 text-ink-muted">There is no page at this address.</p>
		<router-link
			to="/"
			class="mt-4 inline-block text-ink underline"
			data-testid="sellos-not-found-home"
		>
			Go to Home
		</router-link>
	</div>
</template>
