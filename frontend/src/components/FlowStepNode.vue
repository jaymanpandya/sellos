<template>
	<div
		class="flow-node"
		:class="{
			'flow-node-selected': selected,
			'flow-node-current': current,
			'flow-node-visited': visited && !current,
			'flow-node-problem': problems || issues.some((i) => i.severity === 'error'),
		}"
		:data-testid="`sellos-flow-node`"
		:data-step-id="step.id"
		:data-step-type="step.type"
		:data-test-state="current ? 'current' : visited ? 'visited' : null"
	>
		<Handle
			v-if="step.type !== 'trigger'"
			id="in"
			type="target"
			:position="Position.Left"
			:data-testid="`sellos-flow-in-${step.id}`"
		/>
		<p class="ui-text-strong">{{ title }}</p>
		<p v-if="summary" class="ui-text-small flow-node-summary">{{ summary }}</p>
		<p v-if="problems" class="ui-text-error" :data-testid="`sellos-flow-problem-${step.id}`">
			{{ problems }} to fix
		</p>
		<ul
			v-if="issues.length"
			class="flow-node-issues"
			:data-testid="`sellos-flow-issues-${step.id}`"
		>
			<li
				v-for="(issue, n) in issues"
				:key="`${issue.kind}-${n}`"
				:class="issue.severity === 'error' ? 'ui-text-error' : 'ui-text-warning'"
				data-testid="sellos-flow-issue"
				:data-kind="issue.kind"
				:data-severity="issue.severity"
			>
				<span class="ui-text-strong"
					>{{ issue.severity === "error" ? "Error" : "Warning" }}:</span
				>
				{{ issue.text }}
				<span class="ui-text-small">Fix: {{ issue.fix }}</span>
			</li>
		</ul>
		<ul class="flow-node-outs">
			<li v-for="out in outputs" :key="out.id" class="flow-node-out">
				<span class="ui-text-small">{{ out.label }}</span>
				<Handle
					:id="out.id"
					type="source"
					:position="Position.Right"
					:data-testid="`sellos-flow-out-${step.id}-${out.id}`"
				/>
			</li>
		</ul>
	</div>
</template>

<script setup>
// One step on the canvas (SOS-WA-4): its name, a line of what it says, how many fields need fixing, the
// validator's errors and warnings for this step with their fix (SOS-WA-5), one way in
// and one way out for each of its exits. Connecting is done on the handles, as Vue Flow does it.
import { Handle, Position } from "@vue-flow/core";

defineProps({
	step: { type: Object, required: true },
	title: { type: String, required: true },
	summary: { type: String, default: "" },
	outputs: { type: Array, default: () => [] },
	problems: { type: Number, default: 0 },
	issues: { type: Array, default: () => [] },
	selected: { type: Boolean, default: false },
	// The test panel's run (SOS-WA-6): the step the conversation is at, and the steps it went through.
	current: { type: Boolean, default: false },
	visited: { type: Boolean, default: false },
});
</script>

<style scoped>
.flow-node {
	min-width: 12rem;
	max-width: 16rem;
	padding: var(--ui-card-pad);
	background: var(--ui-white);
	border: 1px solid var(--ui-line);
	border-radius: 14px;
}
.flow-node-selected {
	border-color: var(--sos-brand);
}
.flow-node-visited {
	background: var(--ui-faint);
	border-color: var(--sos-brand);
}
.flow-node-current {
	outline: 3px solid var(--sos-brand);
	outline-offset: 2px;
}
.flow-node-problem {
	border-color: var(--ui-danger-line);
}
.flow-node-summary {
	overflow-wrap: anywhere;
}
.flow-node-issues {
	margin-top: 8px;
	list-style: none;
	overflow-wrap: anywhere;
}
.flow-node-outs {
	margin-top: 8px;
	list-style: none;
}
.flow-node-out {
	position: relative;
	display: flex;
	justify-content: flex-end;
	min-height: 24px;
	align-items: center;
}
.flow-node :deep(.vue-flow__handle) {
	width: 14px;
	height: 14px;
	background: var(--ui-white);
	border: 2px solid var(--sos-brand);
}
</style>
