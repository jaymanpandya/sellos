<template>
	<div class="flow-canvas-wrap" data-testid="sellos-flow-canvas">
		<div class="flow-toolbar" data-testid="sellos-flow-toolbar">
			<template v-if="!readOnly">
				<AppButton
					v-for="item in palette"
					:key="item.type"
					type="button"
					draggable="true"
					:data-testid="`sellos-flow-palette-${item.type}`"
					@dragstart="onDragStart($event, item.type)"
					@click="emit('add', item.type)"
				>
					<template #prefix
						><span class="lucide-plus icon-inherit size-4" aria-hidden="true"
					/></template>
					{{ item.label }}
				</AppButton>
			</template>
			<span class="flow-toolbar-gap" />
			<AppButton type="button" data-testid="sellos-flow-zoom-in" @click="zoomIn()">
				Zoom in
			</AppButton>
			<AppButton type="button" data-testid="sellos-flow-zoom-out" @click="zoomOut()">
				Zoom out
			</AppButton>
			<AppButton type="button" data-testid="sellos-flow-fit" @click="fit">Fit</AppButton>
		</div>
		<div class="flow-surface" @drop.prevent="onDrop" @dragover.prevent>
			<VueFlow
				:id="id"
				:nodes="nodes"
				:edges="edges"
				:nodes-draggable="!readOnly"
				:nodes-connectable="!readOnly"
				:edges-updatable="false"
				:delete-key-code="null"
				:min-zoom="0.3"
				:max-zoom="1.5"
				:default-viewport="{ x: 0, y: 0, zoom: 1 }"
				fit-view-on-init
				@node-drag-stop="onDragStop"
				@node-click="({ node }) => emit('select', node.id)"
				@pane-click="emit('select', null)"
				@edge-click="onEdgeClick"
				@connect="onConnect"
			>
				<template #node-step="{ data }">
					<FlowStepNode v-bind="data" />
				</template>
			</VueFlow>
		</div>
	</div>
</template>

<script setup>
// The flow canvas (SOS-WA-4): Vue Flow with the SellOS step node. It draws the graph it is given and says what
// the person did (add, move, connect, cut a connection, select); the page changes the graph. A read only canvas
// can be moved around and zoomed but changes nothing.
import { computed } from "vue";
import { VueFlow, useVueFlow } from "@vue-flow/core";

import { edgesOf, outputsOf, stepProblems, summaryOf } from "../whatsapp/flowGraph";
import AppButton from "./AppButton.vue";
import FlowStepNode from "./FlowStepNode.vue";

import "@vue-flow/core/dist/style.css";

const props = defineProps({
	graph: { type: Object, required: true },
	schemas: { type: Object, required: true },
	palette: { type: Array, default: () => [] },
	issues: { type: Object, default: () => ({}) },
	selected: { type: String, default: null },
	readOnly: { type: Boolean, default: false },
	// The step the test panel's conversation is at, and the steps it has been through (SOS-WA-6).
	highlight: { type: Object, default: () => ({ current: null, path: [] }) },
	id: { type: String, default: "sellos-flow" },
});
const emit = defineEmits(["add", "move", "connect", "disconnect", "select"]);

const { zoomIn, zoomOut, fitView, screenToFlowCoordinate } = useVueFlow(props.id);

const nodes = computed(() =>
	props.graph.steps.map((step, n) => ({
		id: step.id,
		type: "step",
		position: step.position || { x: 80 + (n % 4) * 280, y: 80 + Math.floor(n / 4) * 200 },
		selected: step.id === props.selected,
		data: {
			step,
			title: step.label || props.schemas.steps[step.type]?.label || step.type,
			summary: summaryOf(step),
			outputs: outputsOf(step, props.schemas),
			problems: Object.keys(stepProblems(step, props.schemas)).length,
			issues: props.issues[step.id] || [],
			selected: step.id === props.selected,
			current: step.id === props.highlight.current,
			visited: props.highlight.path.includes(step.id),
		},
	}))
);
const edges = computed(() => edgesOf(props.graph, props.schemas));

const fit = () => fitView({ padding: 0.2 });
const onDragStop = ({ node }) => {
	if (!props.readOnly) emit("move", node.id, node.position);
};
const onConnect = (c) => {
	if (!props.readOnly && c.sourceHandle) emit("connect", c.source, c.sourceHandle, c.target);
};
const onEdgeClick = ({ edge }) => {
	if (!props.readOnly) emit("disconnect", edge.source, edge.sourceHandle);
};
const onDragStart = (event, type) => {
	event.dataTransfer.setData("application/sellos-step", type);
	event.dataTransfer.effectAllowed = "move";
};
const onDrop = (event) => {
	const type = event.dataTransfer?.getData("application/sellos-step");
	if (!type || props.readOnly) return;
	emit("add", type, screenToFlowCoordinate({ x: event.clientX, y: event.clientY }));
};
</script>

<style scoped>
.flow-canvas-wrap {
	display: flex;
	flex-direction: column;
	background: var(--ui-white);
	border: 1px solid var(--ui-line);
	border-radius: 14px;
	overflow: hidden;
}
.flow-toolbar {
	display: flex;
	flex-wrap: wrap;
	gap: 8px;
	padding: 12px;
	border-bottom: 1px solid var(--ui-line-soft);
}
.flow-toolbar-gap {
	flex: 1;
}
.flow-surface {
	height: 28rem;
	background: var(--ui-faint);
}
@media (min-width: 1024px) {
	.flow-surface {
		height: 34rem;
	}
}
.flow-surface :deep(.vue-flow__edge-path) {
	stroke: var(--sos-brand);
	stroke-width: 2;
}
</style>
