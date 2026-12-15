/**
 * The renderer contract every backend (WebGPU, WebGL2, Canvas2D)
 * implements and the engine holds.
 */
import type { AmbientField } from "./_field";
import type { AmbientRendererKind } from "./_themes";
export interface AmbientRenderer {
	readonly kind: AmbientRendererKind;
	/** Draw the field's current state. */
	render(field: AmbientField): void;
	destroy(): void;
}
