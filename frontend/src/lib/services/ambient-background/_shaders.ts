/**
 * GPU shaders — WebGL2 GLSL + WebGPU WGSL share the scene math. The
 * packed `uSceneA..F` vec4s come from `sceneParams` (see _field.ts).
 */
import {
	SCENE_BEACON,
	SCENE_BLOB,
	SCENE_CHERENKOV,
	SCENE_DUALITY,
	SCENE_DUSK,
	SCENE_CAUSTICS,
	SCENE_FIREFLY,
	SCENE_KALEIDO,
	SCENE_MESH,
	SCENE_BIOLUME,
	SCENE_RAIN,
	SCENE_FLOW,
	SCENE_ION,
	SCENE_SPICE,
	SCENE_STARFIELD,
	SCENE_WARP,
} from "./_field";
// ── GPU shaders (WebGL2 GLSL + WebGPU WGSL share the scene math) ───
export const MAX_BLOBS = 24;
// Rainfall Glass grid constants (see the rainfall scene) — shared by
// the GLSL + WGSL shaders via template interpolation.
const RAIN_S = 9.5; // grid cells per screen-height unit
const RAIN_Y_TOP = 4.2; // droplet spawn height
const RAIN_RANGE = 9.6; // travel per cycle

export const VERT_SRC = `#version 300 es
in vec2 aPos;
void main() {
	gl_Position = vec4(aPos, 0.0, 1.0);
}`;

/**
 * GLSL scene fragment shader. Works in GL framebuffer coords (y up);
 * star positions are uploaded pre-flipped (h - y). The accretion disk's
 * FRONT half (passing over the horizon) is the displayed bottom half,
 * which is q.y <= 0 in this y-up space.
 */
export const FRAG_SRC = `#version 300 es
precision highp float;
uniform vec2 uRes;
uniform int uCount;
uniform vec2 uPos[${MAX_BLOBS}];
uniform float uRad[${MAX_BLOBS}];
uniform vec3 uColor[${MAX_BLOBS}];
uniform float uAlpha[${MAX_BLOBS}];
uniform vec3 uTop;
uniform vec3 uMid;
uniform vec3 uBottom;
uniform float uVignette;
uniform float uSoftness;
uniform float uTime;
uniform int uScene;
uniform vec4 uSceneA;
uniform vec4 uSceneB;
uniform vec4 uSceneC;
uniform vec4 uSceneD;
uniform vec4 uSceneE;
uniform vec4 uSceneF;
out vec4 fragColor;

float sq(float x) { return x * x; }
float hash1(float n) { return fract(sin(n) * 43758.5453); }

vec3 blobScene(vec2 p, vec3 col) {
	float field = 0.0;
	vec3 tint = vec3(0.0);
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 d = p - uPos[i];
		float r = max(uRad[i], 1.0);
		float f = exp(-dot(d, d) / (r * r) * uSoftness) * uAlpha[i];
		field += f;
		tint += uColor[i] / 255.0 * f;
	}
	vec3 glow = field > 0.0001 ? tint / field : vec3(0.0);
	return col + glow * min(field, 1.0);
}

vec3 starScene(vec2 p, vec3 col) {
	// stars: sharp core + faint halo
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 d = p - uPos[i];
		float r = max(uRad[i], 1.0);
		float r2 = dot(d, d) / (r * r);
		float core = exp(-r2 * 6.0);
		float halo = exp(-r2 * 0.45);
		col += uColor[i] / 255.0 * (core * 1.1 + halo * 0.16) * uAlpha[i];
	}

	float unit = min(uRes.x, uRes.y);
	vec2 c = uRes * 0.5;
	vec2 rel = p - c;
	float dist = length(rel);
	float horizon = uSceneA.x * (1.0 + 0.02 * sin(uTime * 0.35));
	float diskOuter = uSceneA.y;
	float swirl = uSceneA.z;
	float inten = uSceneA.w;
	vec3 innerC = uSceneD.rgb / 255.0;
	vec3 outerC = uSceneE.rgb / 255.0;

	// ambient system glow
	float sysGlow = exp(-dist / (horizon * 4.5)) * 0.16 * inten;
	col += mix(outerC, innerC, 0.35) * sysGlow;

	// disk space: slow wobble rotation + vertical squash
	float rot = uTime * 0.05;
	float cs = cos(rot);
	float sn = sin(rot);
	vec2 q = vec2(cs * rel.x + sn * rel.y, -sn * rel.x + cs * rel.y);
	q.y /= 0.38;
	float rr = length(q);
	float ang = atan(q.y, q.x);

	// swirling spiral arms (two harmonics, drifting over time)
	float phase = ang * 2.0 + log(max(rr, 1.0)) * 3.0 - uTime * swirl;
	float arms = (0.55 + 0.45 * sin(phase)) * (0.72 + 0.28 * sin(phase * 0.5 + 1.7));
	float band = smoothstep(horizon * 1.05, horizon * 1.9, rr) *
	             (1.0 - smoothstep(diskOuter * 0.5, diskOuter, rr));
	vec3 diskC = mix(innerC, outerC, smoothstep(horizon * 1.4, diskOuter, rr));
	float disk = band * arms * inten;

	// core mask + front/back halves (front = displayed bottom = q.y <= 0)
	float core = 1.0 - smoothstep(horizon * 0.88, horizon * 1.02, dist);
	float front = step(q.y, 0.0);
	col += diskC * disk * (1.0 - front) * (1.0 - core);   // back half, behind the horizon
	col = mix(col, vec3(0.0), core);                      // event horizon swallows the rest
	float ring = exp(-sq((dist - horizon * 1.06) / (horizon * 0.12)));
	col += mix(innerC, vec3(1.0), 0.55) * ring * 1.15 * inten; // photon ring
	col += diskC * disk * front;                          // front half passes over
	return col;
}

vec3 spiceScene(vec2 p, vec3 col) {
	float unit = min(uRes.x, uRes.y);
	vec2 c = uRes * 0.5;
	float distC = length(p - c);
	float horizon = uSceneA.x * (1.0 + 0.02 * sin(uTime * 0.35));
	float inten = uSceneA.y;
	vec3 ringC = uSceneD.rgb / 255.0;
	vec3 coronaC = uSceneE.rgb / 255.0;

	// dust near the ring is lit by the eclipse — brightness lifts there
	float boost = 1.0 + 1.3 * exp(-sq((distC - horizon * 1.15) / (horizon * 1.1)));

	// melange dust: sharp core + wind-stretched halo (elongated along
	// the drift axis so every mote reads as wind-blown, not floating)
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 d = p - uPos[i];
		float r = max(uRad[i], 1.0);
		vec2 ds = vec2(d.x / (r * 2.6), d.y / r);
		float r2 = dot(ds, ds);
		float core = exp(-r2 * 6.0);
		float halo = exp(-r2 * 0.45);
		col += uColor[i] / 255.0 * (core * 1.1 + halo * 0.16) * uAlpha[i] * boost;
	}

	// broad desert-night glow behind the eclipse
	float sysGlow = exp(-distC / (horizon * 6.0)) * 0.14 * inten;
	col += coronaC * sysGlow;

	// slow drifting spice haze — two broad, very faint warm patches
	vec2 h1 = vec2(uRes.x * (0.22 + 0.04 * sin(uTime * 0.045)), uRes.y * 0.74);
	col += coronaC * exp(-sq(length(p - h1) / (unit * 0.42))) * 0.05;
	vec2 h2 = vec2(uRes.x * (0.8 + 0.05 * sin(uTime * 0.032 + 2.1)), uRes.y * 0.24);
	col += vec3(0.55, 0.3, 0.12) * exp(-sq(length(p - h2) / (unit * 0.5))) * 0.04;

	// hot photon ring + soft corona shell
	float ring = exp(-sq((distC - horizon * 1.07) / (horizon * 0.10)));
	col += mix(ringC, vec3(1.0), 0.42) * ring * 1.25 * inten;
	float shell = exp(-sq((distC - horizon * 1.45) / (horizon * 0.55)));
	col += coronaC * shell * 0.3 * inten;

	// the event horizon swallows everything behind it
	float coreMask = 1.0 - smoothstep(horizon * 0.92, horizon * 1.0, distC);
	col = mix(col, vec3(0.0), coreMask);
	return col;
}

vec3 warpScene(vec2 p, vec3 col) {
	float unit = min(uRes.x, uRes.y);
	float swirl = uSceneA.x;
	float scale = max(uSceneA.y, 1.0);
	float inten = uSceneA.z;
	vec3 coreC = uSceneD.rgb / 255.0;
	vec3 outerC = uSceneE.rgb / 255.0;
	vec2 c = uRes * 0.5;
	vec2 rel = p - c;
	float rr = length(rel);
	float ang = atan(rel.y, rel.x);

	// turbulent spiral filaments — the storm's arms, domain-warped
	float phase = ang * 3.0 + log(max(rr, 1.0)) * 4.5 - uTime * swirl
	            + 0.9 * sin(ang * 5.0 - uTime * 0.8) * sin(rr * 3.7 / (unit * 0.2) + uTime * 0.35);
	float arms = (0.5 + 0.5 * sin(phase)) * (0.68 + 0.32 * sin(phase * 0.37 + 1.7));
	float filaments = pow(arms, 1.7);
	float falloff = exp(-rr / scale);
	float band = clamp(rr / (unit * 0.8), 0.0, 1.0);
	col += mix(coreC, outerC, band) * filaments * falloff * 0.9 * inten;

	// the Eye — a darker maw rimmed in hot light
	float eye = 1.0 - smoothstep(unit * 0.02, unit * 0.075, rr);
	col *= 1.0 - eye * 0.55;
	float rim = exp(-sq((rr - unit * 0.075) / (unit * 0.010)));
	col += coreC * rim * 0.5 * inten;

	// drifting warp entities
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 d = p - uPos[i];
		float r = max(uRad[i], 1.0);
		float r2 = dot(d, d) / (r * r);
		col += uColor[i] / 255.0 * (exp(-r2 * 5.0) * 0.9 + exp(-r2 * 0.4) * 0.18) * uAlpha[i];
	}
	return col;
}

vec3 beaconScene(vec2 p, vec3 col) {
	float unit = min(uRes.x, uRes.y);
	float width = max(uSceneA.x, 1.0);
	float ripple = uSceneA.y;
	float inten = uSceneA.z;
	vec3 beamC = uSceneD.rgb / 255.0;
	vec3 haloC = uSceneE.rgb / 255.0;
	float cx = uRes.x * 0.5;
	float fromBase = p.y;  // GL y-up: base of the column at the screen bottom
	float baseY = 0.0;

	// the Astronomican: a colossal column of psychic light
	float flicker = 1.0 + 0.05 * sin(uTime * 1.3) + 0.03 * sin(uTime * 4.7);
	float column = exp(-sq((p.x - cx) / width));
	float rise = smoothstep(-unit * 0.1, unit * 0.55, fromBase);
	float crown = exp(-sq(fromBase / (unit * 0.5)));
	col += beamC * column * rise * crown * 0.55 * flicker * inten;
	col += beamC * exp(-sq((p.x - cx) / (width * 0.30))) * rise * 0.5 * flicker * inten;

	// psychic ripples expanding from the base
	vec2 bpos = vec2(cx, baseY);
	float db = length(p - bpos);
	for (int k = 0; k < 3; k++) {
		float rk = fract(uTime * ripple + float(k) / 3.0);
		float rring = rk * unit * 1.1;
		float ring = exp(-sq((db - rring) / (unit * 0.014))) * (1.0 - rk);
		col += haloC * ring * 0.30 * inten;
	}

	// halo wash near the base
	col += haloC * exp(-db / (unit * 0.55)) * 0.18 * inten;

	// incense dust, brighter inside the light
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 d = p - uPos[i];
		float r = max(uRad[i], 1.0);
		float r2 = dot(d, d) / (r * r);
		float lit = 0.5 + 0.5 * exp(-sq((p.x - cx) / (width * 2.2)));
		col += uColor[i] / 255.0 * (exp(-r2 * 6.0) * 0.8 + exp(-r2 * 0.5) * 0.14) * uAlpha[i] * (0.45 + 0.75 * lit);
	}
	return col;
}

vec3 flowScene(vec2 p, vec3 col) {
	// p in FIELD coords (y down)
	float unit = min(uRes.x, uRes.y);
	float coreW = max(uSceneA.y, 1.0);
	float trenchW = uSceneA.z;
	float glowW = uSceneA.w;

	// faint tron grid
	vec2 gp = mod(p, unit * 0.14) - unit * 0.07;
	float gline = 1.0 - smoothstep(0.0, unit * 0.004, min(abs(gp.x), abs(gp.y)));
	col += vec3(0.38, 0.56, 1.0) * gline * 0.035;

	// distance to the squared S (5 segments, round joins via segment SDF)
	vec2 pts[6];
	pts[0] = uSceneB.xy; pts[1] = uSceneB.zw;
	pts[2] = uSceneC.xy; pts[3] = uSceneC.zw;
	pts[4] = uSceneD.xy; pts[5] = uSceneD.zw;
	float total = 0.0;
	float segLen[5];
	for (int i = 0; i < 5; i++) {
		segLen[i] = length(pts[i + 1] - pts[i]);
		total += segLen[i];
	}
	float d = 1e9;
	float sPos = 0.0;
	float acc = 0.0;
	for (int i = 0; i < 5; i++) {
		vec2 pa = p - pts[i];
		vec2 ba = pts[i + 1] - pts[i];
		float h = clamp(dot(pa, ba) / max(dot(ba, ba), 1e-5), 0.0, 1.0);
		float dd = length(pa - ba * h);
		if (dd < d) {
			d = dd;
			sPos = (acc + h * segLen[i]) / max(total, 1e-5);
		}
		acc += segLen[i];
	}
	float sn = clamp(sPos, 0.0, 1.0);

	// trench groove + glowing walls
	float inside = 1.0 - smoothstep(trenchW * 0.5, trenchW, d);
	col *= 1.0 - inside * 0.5;
	float wall = exp(-sq((d - trenchW) / (unit * 0.005)));
	col += vec3(0.45, 0.66, 1.0) * wall * 0.14;

	// neon liquid: hue blue → red along the S, layered traveling pulses
	// (dialled down from the first pass — ambient-subtle, not a beacon)
	vec3 hue = mix(uSceneE.rgb, uSceneF.rgb, smoothstep(0.3, 0.7, sn)) / 255.0;
	float flow = 0.22;
	float p1 = fract(sn * 3.0 - uTime * uSceneA.x * 3.0);
	flow += smoothstep(0.0, 0.1, p1) * (1.0 - smoothstep(0.12, 0.4, p1)) * 0.6;
	float p2 = fract(sn - uTime * uSceneA.x);
	flow += smoothstep(0.0, 0.28, p2) * (1.0 - smoothstep(0.34, 0.78, p2)) * 0.25;
	flow *= 0.92 + 0.08 * sin(sn * 46.0 - uTime * 2.4);
	float coreG = exp(-sq(d / coreW));
	float glowG = exp(-sq(d / glowW));
	col += hue * (coreG * flow * 1.1 + glowG * flow * 0.38);

	// entry/exit nodes
	float n0 = exp(-sq(length(p - pts[0]) / (coreW * 3.0)));
	float n1 = exp(-sq(length(p - pts[5]) / (coreW * 3.0)));
	col += (uSceneE.rgb / 255.0) * n0 * 0.55 + (uSceneF.rgb / 255.0) * n1 * 0.55;
	return col;
}

// Ion Stream — three undulating plasma streams with traveling ion
// packets, ionization sparks and streaming motes. Works in GL y-up
// space (positions uploaded pre-flipped): the lane baselines are
// measured from the BOTTOM (0.72/0.50/0.28 = the field-coord
// 0.28/0.50/0.72 mirrored) and the sine flips sign vs the field
// formula — keep in sync with ION_LANE_BASE in _field.ts.
vec3 ionScene(vec2 p, vec3 col) {
	float unit = min(uRes.x, uRes.y);
	float ampPx = max(uSceneA.x, 1.0);
	float waveFreq = max(uSceneA.y, 0.0001);
	float waveDrift = uSceneA.z;
	float inten = uSceneA.w;
	float pulseSpeed = max(uSceneB.x, 0.0);
	float glowW = max(uSceneB.y, 1.0);
	float coreW = max(uSceneB.z, 0.5);
	float pulses = max(uSceneB.w, 1.0);
	vec3 laneA = uSceneD.rgb / 255.0;
	vec3 laneB = uSceneE.rgb / 255.0;
	vec3 laneC = uSceneF.rgb / 255.0;

	// ionization sparks — sparse twinkling points between the streams
	float cell = unit * 0.055;
	vec2 cid = floor(p / cell);
	float sh = hash1(cid.x * 31.7 + cid.y * 17.3);
	float son = step(0.95, sh);
	float stw = 0.5 + 0.5 * sin(uTime * (1.2 + 2.5 * sh) + sh * 40.0);
	vec2 sc = (cid + 0.5) * cell;
	col += mix(laneA, laneC, fract(sh * 7.31)) * son * stw * exp(-sq(length(p - sc) / (cell * 0.12))) * 0.5 * inten;

	// the three streams — sine streamlines, glow halo + hot core
	for (int k = 0; k < 3; k++) {
		float fk = float(k);
		vec3 laneCol = laneC;
		if (fk < 0.5) laneCol = laneA;
		else if (fk < 1.5) laneCol = laneB;
		float baseY = uRes.y * (0.72 - 0.22 * fk);
		float amp = ampPx * (1.0 + 0.25 * fk);
		float freq = waveFreq * (1.0 - 0.10 * fk);
		float th = p.x * freq + fk * 2.4 + waveDrift * uTime;
		float curveY = baseY - amp * sin(th);
		// slope-normalized distance keeps the band width true on the flanks
		float slope = amp * freq * cos(th);
		float dy = (p.y - curveY) / sqrt(1.0 + slope * slope);
		float glow = exp(-sq(dy / glowW));
		float core = exp(-sq(dy / coreW));
		// traveling ion packets — a fast bright train + a slow dim one
		float s = p.x / uRes.x;
		float p1 = fract(s * pulses - uTime * pulseSpeed + fk * 0.37);
		float p2 = fract(s - uTime * pulseSpeed * 0.45 + fk * 0.61 + 0.5);
		float pulse = exp(-sq((p1 - 0.5) / 0.13)) + 0.4 * exp(-sq((p2 - 0.5) / 0.22));
		col += laneCol * (glow * 0.42 + core * (0.30 + pulse * 1.05)) * inten;
	}

	// ion motes — short trails stretched along the flow axis
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 d = p - uPos[i];
		float r = max(uRad[i], 1.0);
		vec2 ds = vec2(d.x / (r * 3.0), d.y / r);
		float r2 = dot(ds, ds);
		col += uColor[i] / 255.0 * (exp(-r2 * 6.0) * 1.0 + exp(-r2 * 0.45) * 0.14) * uAlpha[i];
	}
	return col;
}

// Cherenkov Pond — the reactor cooling pool: a glow pool with a hot
// core, concentric ripples widening and fading as they spread from
// three emitters (the pool, a fixed drop, a drifting drop), a moving
// surface sheen and faint mist motes. Takes FIELD coords (y down);
// mote positions upload pre-flipped (y up), so un-flip per mote.
vec3 cherenkovScene(vec2 p, vec3 col) {
	float unit = min(uRes.x, uRes.y);
	float poolR = max(uSceneA.x, 1.0);
	float speed = max(uSceneA.y, 0.001);
	float ringW = max(uSceneA.z, 0.5);
	float inten = uSceneA.w;
	float maxR = max(uSceneB.x, 1.0);
	float sheen = uSceneB.y;
	vec3 coreC = uSceneD.rgb / 255.0;
	vec3 ringC = uSceneE.rgb / 255.0;

	// emitters: the pool center, a fixed drop, a drifting drop
	vec2 e0 = vec2(uRes.x * 0.5, uRes.y * 0.52);
	vec2 e1 = vec2(uRes.x * uSceneC.x, uRes.y * uSceneC.y);
	vec2 e2 = vec2(
		uRes.x * (0.72 + 0.10 * sin(uTime * 0.055)),
		uRes.y * (0.68 + 0.08 * sin(uTime * 0.045 + 2.1)));

	// watery surface — three crossing sine trains. Their sum warps the
	// sample point so the pool light and ripple radii shimmer as if
	// refracted through moving water; sharp crests catch the light.
	float w1 = sin(p.x * 0.030 + p.y * 0.018 - uTime * 0.55);
	float w2 = sin(p.x * -0.024 + p.y * 0.032 - uTime * 0.4 + 1.7);
	float w3 = sin(p.x * 0.045 + p.y * -0.037 - uTime * 0.75 + 4.2);
	float waveAmp = uSceneB.z;
	vec2 pw = p + vec2(w2 * 0.6 + w3 * 0.4, w1 * 0.5 + w3 * 0.3) * waveAmp;

	// ripples — measured on the warped surface
	for (int k = 0; k < 3; k++) {
		float fk = float(k);
		float r0 = fract(uTime * speed + fk / 3.0);
		float r1 = fract(uTime * speed * 0.8 + fk / 3.0 + 0.15);
		float r2 = fract(uTime * speed * 1.25 + fk / 3.0 + 0.55);
		float w0 = ringW * (1.0 + r0 * 2.5);
		float w1 = ringW * (1.0 + r1 * 2.5);
		float w2 = ringW * (1.0 + r2 * 2.5);
		float a0 = (1.0 - r0) * (1.0 - r0) * smoothstep(0.0, 0.12, r0);
		float a1 = (1.0 - r1) * (1.0 - r1) * smoothstep(0.0, 0.12, r1);
		float a2 = (1.0 - r2) * (1.0 - r2) * smoothstep(0.0, 0.12, r2);
		col += ringC * exp(-sq((length(pw - e0) - r0 * maxR) / w0)) * a0 * 0.65 * inten;
		col += ringC * exp(-sq((length(pw - e1) - r1 * maxR) / w1)) * a1 * 0.52 * inten;
		col += ringC * exp(-sq((length(pw - e2) - r2 * maxR) / w2)) * a2 * 0.45 * inten;
	}

	// the Cherenkov glow pool — wide halo + hot core, plus two minor pools,
	// all seen through the warped (watery) surface
	float d0 = length(pw - e0);
	float d1 = length(pw - e1);
	float d2 = length(pw - e2);
	float poolGlow = exp(-sq(d0 / (poolR * 1.6)));
	col += ringC * exp(-sq(d0 / poolR)) * 0.42 * inten;
	col += coreC * exp(-sq(d0 / (poolR * 0.34))) * 0.70 * inten;
	col += ringC * exp(-sq(d1 / (poolR * 0.50))) * 0.20 * inten;
	col += ringC * exp(-sq(d2 / (poolR * 0.42))) * 0.18 * inten;

	// surface sheen — drifting sine interference, brightest where the
	// pool light reaches
	float s1 = sin(p.x * 0.045 + uTime * 0.45 + sin(p.y * 0.060 - uTime * 0.3) * 1.5);
	float s2 = sin(p.y * 0.050 - uTime * 0.35 + sin(p.x * 0.040 + uTime * 0.25) * 1.5);
	float sheenMask = 0.35 + 0.65 * poolGlow;
	col += ringC * (0.5 + 0.5 * s1) * (0.5 + 0.5 * s2) * sheen * sheenMask * inten;

	// crest highlights — the sharp tops of the wave trains catching the
	// pool light (clamped base: pow of a negative is undefined)
	float cb = clamp(0.5 + 0.5 * (w1 * 0.5 + w2 * 0.35 + w3 * 0.3), 0.0, 1.0);
	float crest = pow(cb, 6.0);
	col += coreC * crest * uSceneB.w * (0.30 + 0.70 * poolGlow) * inten;

	// mist motes — faint round glows drifting over the water
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 mp = vec2(uPos[i].x, uRes.y - uPos[i].y); // un-flip to field coords
		vec2 d = p - mp;
		float r = max(uRad[i], 1.0);
		float r2 = dot(d, d) / (r * r);
		col += uColor[i] / 255.0 * (exp(-r2 * 5.0) * 0.7 + exp(-r2 * 0.4) * 0.12) * uAlpha[i];
	}
	return col;
}

// Photon Duality — wave-particle duality: each mote draws a photon core
// (tight + bright collapsed, soft spread) with standing-wave fringes
// inside its envelope on the spread half of its cycle. The spread is
// derived from the mote radius vs the collapsed/spread radii packed in
// uSceneA — the CPU motion model writes those (stepDuality).
vec3 dualityScene(vec2 p, vec3 col) {
	float rMin = max(uSceneA.x, 0.5);
	float rMax = max(uSceneA.y, rMin + 1.0);
	float waveFreq = max(uSceneA.z, 0.0001);
	float rippleSpeed = uSceneB.x;
	float fringe = uSceneB.y;

	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 d = p - uPos[i];
		float r = max(uRad[i], 1.0);
		float dist = length(d);
		// duality: 0 = collapsed photon, 1 = spread wave packet
		float spread = clamp((r - rMin) / (rMax - rMin), 0.0, 1.0);
		// photon core — tight + bright collapsed, soft under the packet
		float coreW = r * mix(0.45, 0.9, spread);
		float core = exp(-sq(dist / coreW));
		// standing-wave fringes inside the packet envelope (crest-only:
		// the sine troughs would subtract the glow)
		float ph = hash1(float(i) * 17.31) * 6.2831;
		float env = exp(-sq(dist / (r * 1.8)));
		float fr = 0.5 + 0.5 * sin(dist * waveFreq - uTime * rippleSpeed + ph);
		// faint always-on halo
		float halo = exp(-sq(dist / (r * 2.6))) * 0.18;
		col += uColor[i] / 255.0 * (core * (1.5 + 0.7 * (1.0 - spread)) + halo + env * fr * fringe * spread * 1.2) * uAlpha[i];
	}
	return col;
}

// Eventide — the sky IS the scene: a slow dawn→noon→dusk→night cycle
// (phase = fract(uTime · uSceneA.x)) driving a dynamic day/night
// gradient, a sun and moon on their arcs (rise left, set right), and
// procedural grid-hash stars that fade out with daylight. The field's
// motes arrive as cloud puffs tinted by the time of day. Works in GL
// y-up space (mote positions pre-flipped); the sky owns the whole
// color output, so the uTop/Mid/Bottom base gradient is ignored here.
vec3 duskScene(vec2 p, float t01) {
	float unit = min(uRes.x, uRes.y);
	float rate = max(uSceneA.x, 0.0001);
	float inten = uSceneA.y;
	float cyc = fract(uTime * rate);
	// sun elevation: sin over the cycle — 0 at dawn/dusk, 1 at noon,
	// −1 at midnight. Day factor and twilight band both derive from it.
	float sunElev = sin(cyc * 6.2831853);
	float dayF = smoothstep(-0.14, 0.22, sunElev);
	float twilight = exp(-sq(sunElev / 0.28));

	vec3 dayZen = uSceneD.rgb / 255.0;
	vec3 dayHor = uSceneE.rgb / 255.0;
	vec3 duskZen = uSceneF.rgb / 255.0;
	vec3 duskHor = uSceneC.rgb / 255.0;
	vec3 nightZen = dayZen * 0.12; // derived dark zenith
	vec3 nightHor = nightZen * 1.9;

	// dynamic sky gradient — horizon band + zenith, per time of day
	vec3 horC = mix(nightHor, dayHor, dayF) + duskHor * twilight * 0.55;
	vec3 zenC = mix(nightZen, dayZen, dayF);
	vec3 col = mix(horC, zenC, smoothstep(0.0, 0.75, t01));
	// warm horizon wash toward the light at twilight
	col += duskHor * twilight * exp(-t01 * 3.2) * 0.28 * inten;

	// sun + moon on their arcs (rise left, set right, center pivot at
	// the screen bottom); each visible only on its half of the cycle
	float R = max(uSceneB.w, 0.1) * unit;
	float cx = uRes.x * 0.5;
	float sunPs = cyc / 0.5; // valid in [0,1) while cyc < 0.5
	if (cyc < 0.5) {
		float ang = 3.14159265 * (1.0 - sunPs);
		vec2 sp = vec2(cx + R * cos(ang), R * sin(ang));
		float ds = length(p - sp);
		vec3 sunC = vec3(1.0, 0.92, 0.72);
		float disc = exp(-sq(ds / (R * 0.055)));
		float glow = exp(-ds / (R * 0.30)) * 0.5;
		float lowGlow = exp(-sq((ds - R * 0.55) / (R * 0.5))) * twilight;
		col += sunC * (disc * 0.9 + glow + lowGlow * 0.4) * inten;
	}
	float moonPs = fract(cyc + 0.5) / 0.5;
	if (cyc >= 0.5) {
		float ang = 3.14159265 * (1.0 - moonPs);
		vec2 mp = vec2(cx + R * 0.9 * cos(ang), R * 0.9 * sin(ang));
		float dm = length(p - mp);
		vec3 moonC = vec3(0.89, 0.93, 1.0);
		float disc = exp(-sq(dm / (R * 0.038)));
		float glow = exp(-dm / (R * 0.22)) * 0.28;
		// crescent bite — offset dark disc carves the terminator
		float bite = exp(-sq(length(p - (mp + vec2(R * 0.020, R * 0.012))) / (R * 0.030)));
		col += moonC * max(disc - bite * 0.85, 0.0) * (1.0 - dayF) * inten;
		col += moonC * glow * (1.0 - dayF) * inten;
	}

	// procedural stars — grid-hash points, per-star twinkle, fading
	// with daylight (uSceneB.y density, uSceneB.z star radius fraction)
	float starA = 1.0 - dayF;
	if (starA > 0.01) {
		float cell = unit * 0.042;
		vec2 cid = floor(p / cell);
		vec2 sc = (cid + 0.5) * cell;
		float h1 = hash1(cid.x * 31.7 + cid.y * 17.3);
		if (h1 > 1.0 - uSceneB.y * 0.35) {
			float tw = 0.55 + 0.45 * sin(uTime * (0.6 + 1.8 * h1) + h1 * 40.0);
			float sr = max(uSceneB.z, 0.0004) * unit * (0.6 + 0.8 * h1);
			float d2 = dot(p - sc, p - sc) / (sr * sr);
			col += vec3(0.92, 0.95, 1.0) * exp(-d2 * 4.0) * tw * starA * inten;
		}
	}

	// clouds — the field's motes as puffs, tinted by the light: bright
	// day white, dusk-lit warm undersides, barely-there night grey
	vec3 cloudTint = mix(vec3(0.16, 0.18, 0.26), vec3(1.0), dayF);
	cloudTint += (duskHor / 255.0) * twilight * 0.35;
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 d = p - uPos[i];
		float r = max(uRad[i], 1.0);
		float f = exp(-dot(d, d) / (r * r) * uSoftness);
		col += cloudTint * f * uAlpha[i] * inten;
	}
	return col;
}

// Sunlit Shallows — caustics on a pool floor: two octaves of
// interfering sine wave nets (the refraction pattern), brightness where
// the waves cross zero, painted over a sandy-to-deep floor gradient and
// lit by a slow-drifting light column from the surface. The field's
// motes arrive as suspended particulate. Works in FIELD coords (y down,
// like cherenkovScene — mote positions upload pre-flipped, un-flip per
// mote). The pattern is a pure function of uTime.
vec3 causticsScene(vec2 p, vec3 col) {
	float unit = min(uRes.x, uRes.y);
	float inten = uSceneA.x;
	float scale = max(uSceneA.y, 0.2);
	float drift = uSceneA.z;
	vec3 tintC = uSceneD.rgb / 255.0;
	vec3 shallowC = uSceneE.rgb / 255.0;
	vec3 deepC = uSceneF.rgb / 255.0;

	// the light column anchor — drifting slowly across the surface
	vec2 lightPos = vec2(
		uRes.x * (0.5 + 0.16 * sin(uTime * 0.05 * drift * 20.0)),
		uRes.y * 0.22);
	float lightDist = length(p - lightPos);
	float lightF = exp(-lightDist / (unit * 0.55));

	// floor gradient — shallow near the light, deep away
	col = mix(col, mix(deepC, shallowC, lightF * 0.7 + 0.15), 0.55);

	// two octaves of interfering wave nets. q in periods; each wave is
	// domain-warped by the other axis so the nets wander organically.
	vec2 q = p / unit * scale;
	float t = uTime * drift;
	float w1 = sin(q.x * 1.7 + t * 0.9 + sin(q.y * 1.3 + t * 0.6) * 1.2);
	float w2 = sin(q.y * 1.9 - t * 0.7 + sin(q.x * 1.1 - t * 0.5) * 1.1);
	float net1 = pow(clamp(1.0 - abs(w1 * w2), 0.0, 1.0), 4.0);
	vec2 q2 = q * 2.3 + vec2(t * 0.35, -t * 0.22);
	float w3 = sin(q2.x * 1.4 - t * 1.1 + sin(q2.y * 1.7 + t * 0.8) * 1.4);
	float w4 = sin(q2.y * 1.2 + t * 0.9 + sin(q2.x * 1.9 - t * 0.4) * 1.0);
	float net2 = pow(clamp(1.0 - abs(w3 * w4), 0.0, 1.0), 5.0);

	// caustic light: nets brighter under the light column, faint everywhere
	float caustic = net1 * 0.75 + net2 * 0.45;
	col += tintC * caustic * (0.16 + 0.55 * lightF) * inten;

	// the light column itself — a soft surface glow feeding the pattern
	col += tintC * lightF * lightF * 0.10 * inten;

	// suspended particulate — motes as fine specks in the water column
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 mp = vec2(uPos[i].x, uRes.y - uPos[i].y); // un-flip to field coords
		vec2 d = p - mp;
		float r = max(uRad[i], 1.0);
		float r2 = dot(d, d) / (r * r);
		float lit = 0.4 + 0.6 * lightF;
		col += uColor[i] / 255.0 * (exp(-r2 * 8.0) * 0.55 + exp(-r2 * 1.6) * 0.08) * uAlpha[i] * lit;
	}
	return col;
}

// Firefly Hollow — dark forest night; each mote is a firefly with its
// blink already written into alpha by the CPU (stepFireflies). The
// renderers draw a sharp warm core + faint halo — deliberately NOT
// metaballs (nearby fireflies must stay distinct points of light).
// Orientation-independent (round motes) — same coords either space.
vec3 fireflyScene(vec2 p, vec3 col) {
	float inten = uSceneA.x;
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 d = p - uPos[i];
		float r = max(uRad[i], 1.0);
		float r2 = dot(d, d) / (r * r);
		float core = exp(-r2 * 10.0);
		float halo = exp(-r2 * 1.2) * 0.22;
		col += uColor[i] / 255.0 * (core * 1.6 + halo) * uAlpha[i] * inten;
	}
	return col;
}

// Kaleido Drift — a slow mirror kaleidoscope: polar space folded into
// mirror sectors (|ang − sector/2| mirrors each wedge), three soft
// petals orbiting at different radii/speeds, their glows additive in
// the folded space. Pure time-driven — the base gradient shows through
// between petals. Orientation-independent (radially symmetric).
vec3 kaleidoScene(vec2 p, vec3 col) {
	float unit = min(uRes.x, uRes.y);
	float inten = uSceneA.x;
	float sectors = max(uSceneA.y, 2.0);
	float rot = uSceneA.z;
	float drift = uSceneA.w;
	vec3 petalA = uSceneD.rgb / 255.0;
	vec3 petalB = uSceneE.rgb / 255.0;
	vec3 petalC = uSceneF.rgb / 255.0;

	vec2 rel = p - uRes * 0.5;
	float rr = length(rel) / unit;
	float ang = atan(rel.y, rel.x) + uTime * rot;
	float sector = 6.2831853 / sectors;
	ang = abs(mod(ang, sector) - sector * 0.5); // mirror fold

	// folded polar coords — petals defined in this mirrored space
	vec2 uv = vec2(cos(ang), sin(ang)) * rr;
	float t = uTime * 0.1 * drift;

	// three petals orbiting at their own radii and phases
	vec2 pa = vec2(0.32 * cos(t * 0.7), 0.32 * sin(t * 0.7)) + vec2(0.10, -0.04);
	vec2 pb = vec2(0.22 * cos(-t * 0.43 + 2.1), 0.22 * sin(-t * 0.43 + 2.1));
	vec2 pc = vec2(0.42 * cos(t * 0.31 + 4.0), 0.42 * sin(t * 0.31 + 4.0));
	float ga = exp(-dot(uv - pa, uv - pa) * 26.0);
	float gb = exp(-dot(uv - pb, uv - pb) * 34.0);
	float gc = exp(-dot(uv - pc, uv - pc) * 20.0);

	// soft ring accent so the fold geometry reads even between petals
	float ring = exp(-sq((rr - 0.34) / 0.05)) * 0.4;

	// the base gradient shows through — petals ADD over it
	col += petalA * ga * 0.9 * inten;
	col += petalB * gb * 0.75 * inten;
	col += petalC * gc * 0.65 * inten;
	col += mix(petalA, petalC, 0.5) * ring * inten;
	return col;
}
// Silk Mesh — Stripe/Linear-style soft mesh gradient: the motes are
// color anchors, blended by inverse-distance weighting. Distances are
// normalized by the unit axis (raw pixel-space IDW makes every weight
// ~1e-5 and the field collapses to black past the wsum threshold) and
// the reach scales with uSceneA.y in unit-lengths. Painted
// SOURCE-OVER over the base gradient — color fields, never additive
// glow. Orientation-independent; positions uploaded pre-flipped.
vec3 meshScene(vec2 p, vec3 col) {
	float unit = min(uRes.x, uRes.y);
	float inten = clamp(uSceneA.x, 0.0, 1.0);
	float reach = max(uSceneA.y, 0.05) * unit;
	float wsum = 0.0;
	vec3 tint = vec3(0.0);
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 d = p - uPos[i];
		float w = uAlpha[i] / (dot(d, d) / (reach * reach) + 1.0);
		wsum += w;
		tint += uColor[i] / 255.0 * w;
	}
	vec3 meshC = wsum > 0.0001 ? tint / wsum : vec3(0.0);
	return mix(col, meshC, inten);
}

// Abyssal Glow — bioluminescence UNDERWATER: a depth gradient from a
// faint surface teal to abyssal black, god-rays slanting down from
// the surface (slow sweep + flicker), a shimmer band at the waterline,
// large jellyfish glows breathing at their depths, and the motes as
// plankton pulsing softly (alpha pre-written by stepBiolume). FIELD
// coords (y down — surface is low y); motes upload pre-flipped, un-
// flip per mote (the cherenkovScene convention).
vec3 biolumeScene(vec2 p, vec3 col) {
	float unit = min(uRes.x, uRes.y);
	float inten = uSceneA.x;
	vec3 glowC = uSceneD.rgb / 255.0;
	vec3 deepC = uSceneE.rgb / 255.0;

	float depth = p.y / uRes.y;

	// depth gradient — faint surface teal fading to the abyssal deep
	vec3 surfaceC = mix(deepC, vec3(0.03, 0.16, 0.18), 0.35);
	col = mix(surfaceC, deepC, smoothstep(0.0, 0.9, depth));

	// god-rays: slanted beams from the surface, sweeping + flickering
	float rayA = 1.0 - smoothstep(0.0, 0.75, depth);
	if (rayA > 0.01) {
		for (int k = 0; k < 3; k++) {
			float fk = float(k);
			float bx = uRes.x * (0.22 + 0.28 * fk + 0.10 * sin(uTime * 0.05 + fk * 2.3));
			float dx = abs(p.x - bx - (p.y - uRes.y * 0.1) * 0.22);
			float beam = exp(-sq(dx / (unit * (0.05 + 0.02 * fk))));
			float flick = 0.7 + 0.3 * sin(uTime * (0.3 + 0.07 * fk) + fk * 1.9);
			col += glowC * beam * rayA * flick * 0.06 * inten;
		}
	}

	// surface shimmer — a bright wavering band at the waterline
	float shimmer = exp(-sq((p.y - unit * 0.03) / (unit * 0.02)))
		* (0.5 + 0.5 * sin(p.x * 0.05 + uTime * 0.8));
	col += mix(glowC, vec3(1.0), 0.4) * shimmer * 0.12 * inten;

	// jellyfish glows — three big slow-breathing bells at their depths
	for (int k = 0; k < 3; k++) {
		float fk = float(k);
		float jx = uRes.x * (0.24 + 0.26 * fk + 0.05 * sin(uTime * 0.04 + fk * 2.7));
		float jy = uRes.y * (0.3 + 0.22 * fk) + unit * 0.03 * sin(uTime * 0.12 + fk * 1.4);
		float breathe = 0.5 + 0.5 * sin(uTime * (0.16 + 0.05 * fk) + fk * 2.1);
		vec3 jellyC = mix(glowC, vec3(0.45, 0.75, 1.0), fract(fk * 0.5));
		float d = length((p - vec2(jx, jy)) * vec2(1.0, 1.25));
		col += jellyC * (exp(-d / (unit * 0.085)) * 0.55 + exp(-d / (unit * 0.3)) * 0.1) * breathe * inten;
	}

	// plankton — the motes, breathing (alpha pre-written by stepBiolume)
	for (int i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= uCount) break;
		vec2 mp = vec2(uPos[i].x, uRes.y - uPos[i].y);
		vec2 d = p - mp;
		float r = max(uRad[i], 1.0);
		float r2 = dot(d, d) / (r * r);
		col += uColor[i] / 255.0 * (exp(-r2 * 5.0) * 0.9 + exp(-r2 * 0.9) * 0.2) * uAlpha[i] * inten;
	}
	return col;
}

// ── Rainfall Glass (ported from the cozy-rain-glass reference) ──────
// A window pane in a neon night. The droplets are spherical-cap lenses
// that REFRACT the procedural backdrop (inverted, magnified, with a
// chromatic split), carry contact shadows, dual speculars and a
// caustic; drops live on a hashed column grid, hanging at spawn,
// falling with mid-fall holds. Works in GL y-up space (p = raw
// gl_FragCoord); grid constants S/Y_TOP/RANGE are hardcoded here and
// in the WGSL mirror — keep in sync.

vec2 rainHash22(vec2 p) {
	vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
	p3 += dot(p3, p3.yzx + 33.33);
	return fract((p3.xx + p3.yz) * p3.zy);
}

float rainVnoise(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	float a = hash1(i.x + i.y * 57.0);
	float b = hash1(i.x + 1.0 + i.y * 57.0);
	float c = hash1(i.x + (i.y + 1.0) * 57.0);
	float d = hash1(i.x + 1.0 + (i.y + 1.0) * 57.0);
	return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

// the dark neon night seen THROUGH the glass
vec3 rainBackdrop(vec2 uv, float t) {
	float asp = uRes.x / uRes.y;
	vec3 col = mix(vec3(0.016, 0.020, 0.034), vec3(0.005, 0.007, 0.012), smoothstep(-0.55, 0.45, uv.y));
	// roaming neon light (blue-white, small and subtle)
	vec2 lp = vec2(0.20 * sin(t * 0.13 + 1.7) * asp, 0.16 * sin(t * 0.09 + 0.6));
	vec2 dl2 = (uv - lp) * vec2(1.0, 1.35);
	float dl = dot(dl2, dl2);
	float flick = 0.92 + 0.05 * sin(t * 2.3) + 0.03 * sin(t * 5.1 + 1.7);
	col += vec3(0.25, 0.55, 1.00) * 0.16 * flick * exp(-dl * 9.0);
	col += vec3(0.45, 0.70, 1.00) * 0.10 * flick * exp(-dl * 22.0);
	// second faint roaming glow, opposite phase
	vec2 lp2 = vec2(-0.25 * sin(t * 0.07 + 0.4) * asp, -0.22 * sin(t * 0.11 + 2.1));
	vec2 dq = (uv - lp2) * vec2(1.0, 1.3);
	col += vec3(0.30, 0.60, 1.00) * 0.06 * exp(-dot(dq, dq) * 12.0);
	return col;
}

// one droplet: spherical-cap lens refraction of the backdrop
void rainDroplet(inout vec3 col, vec2 g, vec2 c, float R, float H, float strength) {
	vec2 q = (g - c) / R;
	float r2 = dot(q, q);
	float r = sqrt(r2);
	// contact shadow just outside the droplet
	float ring = smoothstep(1.0, 1.10, r) * (1.0 - smoothstep(1.10, 1.45, r));
	col *= 1.0 - 0.15 * ring;
	float m = 1.0 - smoothstep(0.94, 1.06, r);
	if (m <= 0.004) return;
	// spherical-cap normal
	float s = sqrt(max(0.0, 1.0 - r2));
	vec3 n = normalize(vec3(q * (H / R) / max(s, 0.22), 1.0));
	// refracted backdrop: inverted + magnified, chromatic split
	vec2 cs = c / ${RAIN_S};
	vec2 Rs = vec2(R / ${RAIN_S});
	vec2 base = cs - q * Rs * 1.18;
	vec2 off = n.xy * Rs * strength;
	vec3 refr;
	refr.r = rainBackdrop(base + off * 0.94, uTime).r;
	refr.g = rainBackdrop(base + off, uTime).g;
	refr.b = rainBackdrop(base + off * 1.06, uTime).b;
	refr += vec3(0.006, 0.008, 0.012);
	// lighting: warm key lower-left, cool rim right
	vec3 L = normalize(vec3(-0.45, -0.25, 0.72));
	vec3 Hh = normalize(L + vec3(0.0, 0.0, 1.0));
	float ndh = max(dot(n, Hh), 0.0);
	float spec = pow(ndh, 60.0) * 1.30 + pow(ndh, 8.0) * 0.12;
	vec2 qn = q / max(r, 1e-4);
	float lightSide = 0.30 + 0.70 * max(dot(qn, normalize(L.xy)), 0.0);
	float rimThin = smoothstep(0.80, 0.96, r) * (1.0 - smoothstep(0.96, 1.01, r));
	vec3 L2 = normalize(vec3(0.50, 0.30, 0.80));
	float spec2 = pow(max(dot(n, normalize(L2 + vec3(0.0, 0.0, 1.0))), 0.0), 120.0) * 0.40;
	vec2 cc = vec2(0.33, 0.44);
	float caus = exp(-pow(length(q - cc) / 0.38, 2.0)) * 0.26;
	vec3 dcol = refr * 1.30
		+ vec3(0.92, 0.96, 1.00) * spec
		+ vec3(0.95, 0.97, 1.00) * spec2
		+ vec3(0.62, 0.72, 1.00) * rimThin * 0.40
		+ vec3(0.70, 0.85, 1.00) * caus * (0.5 + 0.5 * lightSide);
	dcol = dcol / (1.0 + dcol * 0.40);
	dcol *= 1.0 - 0.28 * smoothstep(0.90, 1.0, r);
	col = mix(col, dcol, m);
}

// the full scene — owns the whole color output (like the dusk sky)
vec3 rainScene(vec2 p) {
	float inten = uSceneA.x;
	float density = clamp(uSceneA.y, 0.02, 0.9);
	float speed = max(uSceneA.z, 0.05);
	float dropScale = max(uSceneA.w, 0.2);
	vec2 suv = (p - 0.5 * uRes) / uRes.y;
	float t = uTime;

	// fogged glass
	vec3 col = rainBackdrop(suv, t);
	float fog = rainVnoise(suv * 2.2 + vec2(t * 0.008, 0.0)) * 0.6
		+ rainVnoise(suv * 5.5 - vec2(0.0, t * 0.006)) * 0.4;
	col *= 0.86 + 0.14 * fog;

	// square droplet grid; 5 slots per column, each falls full-height
	vec2 g = suv * ${RAIN_S};
	for (int i = -1; i <= 1; i++) {
		float cx = floor(g.x) + float(i);
		for (int k = 0; k < 5; k++) {
			float fk = float(k);
			float hex = hash1(cx * 1.13 + fk * 7.7 + 3.1);
			if (hex < 1.0 - density) continue;
			vec2 hp = rainHash22(vec2(cx * 5.1 + fk * 3.7, 8.3));
			float x0 = cx + 0.18 + 0.64 * hp.x;
			float spd = (0.14 + 0.22 * hash1(cx * 2.17 + fk * 1.3 + 5.6)) * speed;
			float off = hash1(cx * 3.71 + fk * 9.9 + 2.4) * ${RAIN_RANGE};
			float pr = fract((t * spd + off) / ${RAIN_RANGE});
			// formation: hangs at spawn, small, for the first part
			float pForm = 0.16 + 0.10 * hash1(cx * 0.5 + fk * 6.1 + 9.2);
			float q = max(0.0, (pr - pForm) / (1.0 - pForm));
			// some hold still briefly mid-fall (monotonic — never rises)
			float hH = hash1(cx * 0.9 + fk * 4.2 + 7.7);
			float holdF = 0.16 * step(0.45, hH) * (0.5 + 0.5 * hash1(cx * 1.7 + fk * 2.6 + 4.9));
			float b1 = 0.30 + 0.35 * hash1(cx * 2.9 + fk * 5.4 + 1.8);
			float w = smoothstep(b1, b1 + max(holdF, 0.001) * 1.5, q);
			float f = (q - holdF * w) / (1.0 - holdF);
			float y = ${RAIN_Y_TOP} - f * ${RAIN_RANGE};
			if (abs(y - g.y) < 1.6) {
				float env = smoothstep(0.0, pForm + 0.06, pr) * (1.0 - smoothstep(0.80, 0.99, pr));
				float big = step(0.88, hash1(cx * 0.61 + fk * 3.3 + 6.8));
				float rb = mix(0.057 + 0.044 * hash1(cx * 4.7 + fk * 8.1 + 7.2),
					0.190 + 0.114 * hash1(cx * 5.9 + fk * 2.8 + 9.4), big) * dropScale;
				float r = rb * (0.35 + 0.65 * env);
				rainDroplet(col, g, vec2(x0, y), r, r * 1.05, 0.9);
			}
		}
	}

	// vignette
	vec2 c = uRes * 0.5;
	float vig = 1.0 - 0.30 * pow(max(dot(suv, suv) * 1.25, 0.0), 1.5);
	col *= vig;
	return col * inten;
}

// Petal / snowfall: soft glows stretched along the fall axis. MIX
// compositing (not additive) so the petals read on BOTH the dark snow
// night and the light sakura paper sky.
void main() {
	vec2 p = gl_FragCoord.xy;
	float t = p.y / uRes.y;
	// base vertical gradient
	vec3 col = mix(uBottom, uMid, smoothstep(0.0, 0.55, t));
	col = mix(col, uTop, smoothstep(0.55, 1.0, t));

	if (uScene == ${SCENE_STARFIELD}) {
		col = starScene(p, col);
	} else if (uScene == ${SCENE_FLOW}) {
		col = flowScene(vec2(p.x, uRes.y - p.y), col); // GL y-up → field y-down
	} else if (uScene == ${SCENE_SPICE}) {
		col = spiceScene(p, col);
	} else if (uScene == ${SCENE_WARP}) {
		col = warpScene(p, col);
	} else if (uScene == ${SCENE_BEACON}) {
		col = beaconScene(p, col);
	} else if (uScene == ${SCENE_ION}) {
		col = ionScene(p, col); // y-up native — no coord flip needed
	} else if (uScene == ${SCENE_CHERENKOV}) {
		col = cherenkovScene(vec2(p.x, uRes.y - p.y), col); // GL y-up → field y-down
	} else if (uScene == ${SCENE_DUALITY}) {
		col = dualityScene(p, col); // orientation-independent (round motes)
	} else if (uScene == ${SCENE_DUSK}) {
		// the sky owns the whole color — GL y-up: t01 = p.y/uRes.y
		col = duskScene(p, p.y / uRes.y);
	} else if (uScene == ${SCENE_CAUSTICS}) {
		col = causticsScene(vec2(p.x, uRes.y - p.y), col); // GL y-up → field y-down
	} else if (uScene == ${SCENE_FIREFLY}) {
		col = fireflyScene(p, col); // orientation-independent (round motes)
	} else if (uScene == ${SCENE_KALEIDO}) {
		col = kaleidoScene(vec2(p.x, uRes.y - p.y), col); // GL y-up → field y-down
	} else if (uScene == ${SCENE_MESH}) {
		col = meshScene(p, col); // orientation-independent (radial weights)
	} else if (uScene == ${SCENE_BIOLUME}) {
		col = biolumeScene(vec2(p.x, uRes.y - p.y), col); // GL y-up → field y-down
	} else if (uScene == ${SCENE_RAIN}) {
		col = rainScene(p); // y-up native — owns the whole color
	} else if (uScene == ${SCENE_BLOB}) {
		col = blobScene(p, col);
	}

	// corner vignette for depth
	vec2 c = uRes * 0.5;
	float vig = smoothstep(0.36, 0.72, length((p - c) / uRes.y));
	col = mix(col, vec3(0.008, 0.016, 0.04), vig * uVignette);

	// cheap dither — the analytic gradients used to be smoothed (and
	// de-banded) by the compositor blur; without it, add ±1 LSB noise
	float dither = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453);
	col += (dither - 0.5) * (2.0 / 255.0);

	fragColor = vec4(col, 1.0);
}`;

/** WGSL mirror of FRAG_SRC. Works directly in field coords (WebGPU
 *  framebuffer y is down, matching the field); gradient t is flipped and
 *  the accretion disk's FRONT half is q.y >= 0. */
export const WGSL_SRC = `
fn sq(x: f32) -> f32 { return x * x; }
fn hash1(n: f32) -> f32 { return fract(sin(n) * 43758.5453); }

struct Uniforms {
	res: vec4f,       // xy resolution, z blob count, w scene id
	params: vec4f,    // x time, y vignette, z softness
	top: vec4f,
	mid: vec4f,
	bottom: vec4f,
	sceneA: vec4f,
	sceneB: vec4f,
	sceneC: vec4f,
	sceneD: vec4f,
	sceneE: vec4f,
	sceneF: vec4f,
	pos: array<vec4f, ${MAX_BLOBS}>,  // xy position, z radius, w alpha
	col: array<vec4f, ${MAX_BLOBS}>,  // rgb 0-255
};

@group(0) @binding(0) var<uniform> u: Uniforms;

@vertex
fn vs(@builtin(vertex_index) vi: u32) -> @builtin(position) vec4f {
	var p = array<vec2f, 3>(vec2f(-1.0, -1.0), vec2f(3.0, -1.0), vec2f(-1.0, 3.0));
	return vec4f(p[vi], 0.0, 1.0);
}

fn blobScene(p: vec2f, base: vec3f) -> vec3f {
	let n = i32(u.res.z);
	var field = 0.0;
	var tint = vec3f(0.0);
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let f = exp(-dot(d, d) / (r * r) * u.params.z) * u.pos[i].w;
		field += f;
		tint += u.col[i].rgb / 255.0 * f;
	}
	let glow = select(vec3f(0.0), tint / field, field > 0.0001);
	return base + glow * min(field, 1.0);
}

fn starScene(p: vec2f, base: vec3f) -> vec3f {
	let n = i32(u.res.z);
	var col = base;
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let r2 = dot(d, d) / (r * r);
		let core = exp(-r2 * 6.0);
		let halo = exp(-r2 * 0.45);
		col += u.col[i].rgb / 255.0 * (core * 1.1 + halo * 0.16) * u.pos[i].w;
	}

	let unit = min(u.res.x, u.res.y);
	let c = u.res.xy * 0.5;
	let rel = p - c;
	let dist = length(rel);
	let horizon = u.sceneA.x * (1.0 + 0.02 * sin(u.params.x * 0.35));
	let diskOuter = u.sceneA.y;
	let swirl = u.sceneA.z;
	let inten = u.sceneA.w;
	let innerC = u.sceneD.rgb / 255.0;
	let outerC = u.sceneE.rgb / 255.0;

	let sysGlow = exp(-dist / (horizon * 4.5)) * 0.16 * inten;
	col += mix(outerC, innerC, 0.35) * sysGlow;

	let rot = u.params.x * 0.05;
	let cs = cos(rot);
	let sn = sin(rot);
	var q = vec2f(cs * rel.x + sn * rel.y, -sn * rel.x + cs * rel.y);
	q.y = q.y / 0.38;
	let rr = length(q);
	let ang = atan2(q.y, q.x);

	let phase = ang * 2.0 + log(max(rr, 1.0)) * 3.0 - u.params.x * swirl;
	let arms = (0.55 + 0.45 * sin(phase)) * (0.72 + 0.28 * sin(phase * 0.5 + 1.7));
	let band = smoothstep(horizon * 1.05, horizon * 1.9, rr) *
	           (1.0 - smoothstep(diskOuter * 0.5, diskOuter, rr));
	let diskC = mix(innerC, outerC, smoothstep(horizon * 1.4, diskOuter, rr));
	let disk = band * arms * inten;

	let core = 1.0 - smoothstep(horizon * 0.88, horizon * 1.02, dist);
	let front = step(0.0, q.y);  // field y-down: q.y >= 0 is the front half
	col += diskC * disk * (1.0 - front) * (1.0 - core);
	col = mix(col, vec3f(0.0), core);
	let ring = exp(-sq((dist - horizon * 1.06) / (horizon * 0.12)));
	col += mix(innerC, vec3f(1.0), 0.55) * ring * 1.15 * inten;
	col += diskC * disk * front;
	return col;
}

fn spiceScene(p: vec2f, base: vec3f) -> vec3f {
	let unit = min(u.res.x, u.res.y);
	let c = u.res.xy * 0.5;
	let distC = length(p - c);
	let horizon = u.sceneA.x * (1.0 + 0.02 * sin(u.params.x * 0.35));
	let inten = u.sceneA.y;
	let ringC = u.sceneD.rgb / 255.0;
	let coronaC = u.sceneE.rgb / 255.0;

	var col = base;

	// dust near the ring is lit by the eclipse — brightness lifts there
	let boost = 1.0 + 1.3 * exp(-sq((distC - horizon * 1.15) / (horizon * 1.1)));

	// melange dust: sharp core + wind-stretched halo (elongated along
	// the drift axis so every mote reads as wind-blown, not floating)
	let n = i32(u.res.z);
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let ds = vec2f(d.x / (r * 2.6), d.y / r);
		let r2 = dot(ds, ds);
		let core = exp(-r2 * 6.0);
		let halo = exp(-r2 * 0.45);
		col += u.col[i].rgb / 255.0 * (core * 1.1 + halo * 0.16) * u.pos[i].w * boost;
	}

	// broad desert-night glow behind the eclipse
	let sysGlow = exp(-distC / (horizon * 6.0)) * 0.14 * inten;
	col += coronaC * sysGlow;

	// slow drifting spice haze — two broad, very faint warm patches
	let h1 = vec2f(u.res.x * (0.22 + 0.04 * sin(u.params.x * 0.045)), u.res.y * 0.74);
	col += coronaC * exp(-sq(length(p - h1) / (unit * 0.42))) * 0.05;
	let h2 = vec2f(u.res.x * (0.8 + 0.05 * sin(u.params.x * 0.032 + 2.1)), u.res.y * 0.24);
	col += vec3f(0.55, 0.3, 0.12) * exp(-sq(length(p - h2) / (unit * 0.5))) * 0.04;

	// hot photon ring + soft corona shell
	let ring = exp(-sq((distC - horizon * 1.07) / (horizon * 0.10)));
	col += mix(ringC, vec3f(1.0), 0.42) * ring * 1.25 * inten;
	let shell = exp(-sq((distC - horizon * 1.45) / (horizon * 0.55)));
	col += coronaC * shell * 0.3 * inten;

	// the event horizon swallows everything behind it
	let coreMask = 1.0 - smoothstep(horizon * 0.92, horizon * 1.0, distC);
	col = mix(col, vec3f(0.0), coreMask);
	return col;
}

fn warpScene(p: vec2f, base: vec3f) -> vec3f {
	let unit = min(u.res.x, u.res.y);
	let swirl = u.sceneA.x;
	let scale = max(u.sceneA.y, 1.0);
	let inten = u.sceneA.z;
	let coreC = u.sceneD.rgb / 255.0;
	let outerC = u.sceneE.rgb / 255.0;
	let c = u.res.xy * 0.5;
	let rel = p - c;
	let rr = length(rel);
	let ang = atan2(rel.y, rel.x);

	var col = base;

	// turbulent spiral filaments — the storm's arms, domain-warped
	let phase = ang * 3.0 + log(max(rr, 1.0)) * 4.5 - u.params.x * swirl
	          + 0.9 * sin(ang * 5.0 - u.params.x * 0.8) * sin(rr * 3.7 / (unit * 0.2) + u.params.x * 0.35);
	let arms = (0.5 + 0.5 * sin(phase)) * (0.68 + 0.32 * sin(phase * 0.37 + 1.7));
	let filaments = pow(arms, 1.7);
	let falloff = exp(-rr / scale);
	let band = clamp(rr / (unit * 0.8), 0.0, 1.0);
	col += mix(coreC, outerC, band) * filaments * falloff * 0.9 * inten;

	// the Eye — a darker maw rimmed in hot light
	let eye = 1.0 - smoothstep(unit * 0.02, unit * 0.075, rr);
	col = col * (1.0 - eye * 0.55);
	let rim = exp(-sq((rr - unit * 0.075) / (unit * 0.010)));
	col += coreC * rim * 0.5 * inten;

	// drifting warp entities
	let n = i32(u.res.z);
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let r2 = dot(d, d) / (r * r);
		col += u.col[i].rgb / 255.0 * (exp(-r2 * 5.0) * 0.9 + exp(-r2 * 0.4) * 0.18) * u.pos[i].w;
	}
	return col;
}

fn beaconScene(p: vec2f, base: vec3f) -> vec3f {
	let unit = min(u.res.x, u.res.y);
	let width = max(u.sceneA.x, 1.0);
	let ripple = u.sceneA.y;
	let inten = u.sceneA.z;
	let beamC = u.sceneD.rgb / 255.0;
	let haloC = u.sceneE.rgb / 255.0;
	let cx = u.res.x * 0.5;
	let fromBase = u.res.y - p.y; // WGSL y-down: base at the screen bottom
	let baseY = u.res.y;

	var col = base;

	// the Astronomican: a colossal column of psychic light
	let flicker = 1.0 + 0.05 * sin(u.params.x * 1.3) + 0.03 * sin(u.params.x * 4.7);
	let column = exp(-sq((p.x - cx) / width));
	let rise = smoothstep(-unit * 0.1, unit * 0.55, fromBase);
	let crown = exp(-sq(fromBase / (unit * 0.5)));
	col += beamC * column * rise * crown * 0.55 * flicker * inten;
	col += beamC * exp(-sq((p.x - cx) / (width * 0.30))) * rise * 0.5 * flicker * inten;

	// psychic ripples expanding from the base
	let bpos = vec2f(cx, baseY);
	let db = length(p - bpos);
	for (var k = 0; k < 3; k++) {
		let rk = fract(u.params.x * ripple + f32(k) / 3.0);
		let rring = rk * unit * 1.1;
		let ring = exp(-sq((db - rring) / (unit * 0.014))) * (1.0 - rk);
		col += haloC * ring * 0.30 * inten;
	}

	// halo wash near the base
	col += haloC * exp(-db / (unit * 0.55)) * 0.18 * inten;

	// incense dust, brighter inside the light
	let n = i32(u.res.z);
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let r2 = dot(d, d) / (r * r);
		let lit = 0.5 + 0.5 * exp(-sq((p.x - cx) / (width * 2.2)));
		col += u.col[i].rgb / 255.0 * (exp(-r2 * 6.0) * 0.8 + exp(-r2 * 0.5) * 0.14) * u.pos[i].w * (0.45 + 0.75 * lit);
	}
	return col;
}

fn flowScene(p: vec2f, base: vec3f) -> vec3f {
	let unit = min(u.res.x, u.res.y);
	let coreW = max(u.sceneA.y, 1.0);
	let trenchW = u.sceneA.z;
	let glowW = u.sceneA.w;
	var col = base;

	let gp = fract(p / (unit * 0.14)) * (unit * 0.14) - unit * 0.07;
	let gline = 1.0 - smoothstep(0.0, unit * 0.004, min(abs(gp.x), abs(gp.y)));
	col += vec3f(0.38, 0.56, 1.0) * gline * 0.035;

	var pts: array<vec2f, 6>;
	pts[0] = u.sceneB.xy; pts[1] = u.sceneB.zw;
	pts[2] = u.sceneC.xy; pts[3] = u.sceneC.zw;
	pts[4] = u.sceneD.xy; pts[5] = u.sceneD.zw;
	var total = 0.0;
	var segLen: array<f32, 5>;
	for (var i = 0; i < 5; i++) {
		segLen[i] = length(pts[i + 1] - pts[i]);
		total += segLen[i];
	}
	var d = 1e9;
	var sPos = 0.0;
	var acc = 0.0;
	for (var i = 0; i < 5; i++) {
		let pa = p - pts[i];
		let ba = pts[i + 1] - pts[i];
		let h = clamp(dot(pa, ba) / max(dot(ba, ba), 1e-5), 0.0, 1.0);
		let dd = length(pa - ba * h);
		if (dd < d) {
			d = dd;
			sPos = (acc + h * segLen[i]) / max(total, 1e-5);
		}
		acc += segLen[i];
	}
	let sn2 = clamp(sPos, 0.0, 1.0);

	let inside = 1.0 - smoothstep(trenchW * 0.5, trenchW, d);
	col = col * (1.0 - inside * 0.5);
	let wall = exp(-sq((d - trenchW) / (unit * 0.005)));
	col += vec3f(0.45, 0.66, 1.0) * wall * 0.14;

	// neon liquid: hue blue → red along the S, layered traveling pulses
	// (dialled down from the first pass — ambient-subtle, not a beacon)
	let hue = mix(u.sceneE.rgb, u.sceneF.rgb, smoothstep(0.3, 0.7, sn2)) / 255.0;
	var flow = 0.22;
	let p1 = fract(sn2 * 3.0 - u.params.x * u.sceneA.x * 3.0);
	flow += smoothstep(0.0, 0.1, p1) * (1.0 - smoothstep(0.12, 0.4, p1)) * 0.6;
	let p2 = fract(sn2 - u.params.x * u.sceneA.x);
	flow += smoothstep(0.0, 0.28, p2) * (1.0 - smoothstep(0.34, 0.78, p2)) * 0.25;
	flow *= 0.92 + 0.08 * sin(sn2 * 46.0 - u.params.x * 2.4);
	let coreG = exp(-sq(d / coreW));
	let glowG = exp(-sq(d / glowW));
	col += hue * (coreG * flow * 1.1 + glowG * flow * 0.38);

	let n0 = exp(-sq(length(p - pts[0]) / (coreW * 3.0)));
	let n1 = exp(-sq(length(p - pts[5]) / (coreW * 3.0)));
	col += (u.sceneE.rgb / 255.0) * n0 * 0.55 + (u.sceneF.rgb / 255.0) * n1 * 0.55;
	return col;
}

// Ion Stream — the WGSL mirror of the GLSL ionScene, in field coords
// (y down) with positions as uploaded: lane baselines from the TOP
// (ION_LANE_BASE), sine sign as-is. Keep in sync with _field.ts.
fn ionScene(p: vec2f, base: vec3f) -> vec3f {
	let unit = min(u.res.x, u.res.y);
	let ampPx = max(u.sceneA.x, 1.0);
	let waveFreq = max(u.sceneA.y, 0.0001);
	let waveDrift = u.sceneA.z;
	let inten = u.sceneA.w;
	let pulseSpeed = max(u.sceneB.x, 0.0);
	let glowW = max(u.sceneB.y, 1.0);
	let coreW = max(u.sceneB.z, 0.5);
	let pulses = max(u.sceneB.w, 1.0);
	let laneA = u.sceneD.rgb / 255.0;
	let laneB = u.sceneE.rgb / 255.0;
	let laneC = u.sceneF.rgb / 255.0;
	var col = base;

	// ionization sparks — sparse twinkling points between the streams
	let cell = unit * 0.055;
	let cid = floor(p / cell);
	let sh = hash1(cid.x * 31.7 + cid.y * 17.3);
	let son = step(0.95, sh);
	let stw = 0.5 + 0.5 * sin(u.params.x * (1.2 + 2.5 * sh) + sh * 40.0);
	let sc = (cid + vec2f(0.5)) * cell;
	col += mix(laneA, laneC, fract(sh * 7.31)) * son * stw * exp(-sq(length(p - sc) / (cell * 0.12))) * 0.5 * inten;

	// the three streams — sine streamlines, glow halo + hot core
	for (var k = 0; k < 3; k++) {
		let fk = f32(k);
		var laneCol = laneC;
		if (fk < 0.5) {
			laneCol = laneA;
		} else if (fk < 1.5) {
			laneCol = laneB;
		}
		let baseY = u.res.y * (0.28 + 0.22 * fk);
		let amp = ampPx * (1.0 + 0.25 * fk);
		let freq = waveFreq * (1.0 - 0.10 * fk);
		let th = p.x * freq + fk * 2.4 + waveDrift * u.params.x;
		let curveY = baseY + amp * sin(th);
		// slope-normalized distance keeps the band width true on the flanks
		let slope = amp * freq * cos(th);
		let dy = (p.y - curveY) / sqrt(1.0 + slope * slope);
		let glow = exp(-sq(dy / glowW));
		let core = exp(-sq(dy / coreW));
		// traveling ion packets — a fast bright train + a slow dim one
		let s = p.x / u.res.x;
		let p1 = fract(s * pulses - u.params.x * pulseSpeed + fk * 0.37);
		let p2 = fract(s - u.params.x * pulseSpeed * 0.45 + fk * 0.61 + 0.5);
		let pulse = exp(-sq((p1 - 0.5) / 0.13)) + 0.4 * exp(-sq((p2 - 0.5) / 0.22));
		col += laneCol * (glow * 0.42 + core * (0.30 + pulse * 1.05)) * inten;
	}

	// ion motes — short trails stretched along the flow axis
	let n = i32(u.res.z);
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let ds = vec2f(d.x / (r * 3.0), d.y / r);
		let r2 = dot(ds, ds);
		col += u.col[i].rgb / 255.0 * (exp(-r2 * 6.0) * 1.0 + exp(-r2 * 0.45) * 0.14) * u.pos[i].w;
	}
	return col;
}

// Cherenkov Pond — the WGSL mirror of the GLSL cherenkovScene, in
// field coords (y down) with mote positions as uploaded.
fn cherenkovScene(p: vec2f, base: vec3f) -> vec3f {
	let unit = min(u.res.x, u.res.y);
	let poolR = max(u.sceneA.x, 1.0);
	let speed = max(u.sceneA.y, 0.001);
	let ringW = max(u.sceneA.z, 0.5);
	let inten = u.sceneA.w;
	let maxR = max(u.sceneB.x, 1.0);
	let sheen = u.sceneB.y;
	let coreC = u.sceneD.rgb / 255.0;
	let ringC = u.sceneE.rgb / 255.0;
	var col = base;

	// emitters: the pool center, a fixed drop, a drifting drop
	let e0 = vec2f(u.res.x * 0.5, u.res.y * 0.52);
	let e1 = vec2f(u.res.x * u.sceneC.x, u.res.y * u.sceneC.y);
	let e2 = vec2f(
		u.res.x * (0.72 + 0.10 * sin(u.params.x * 0.055)),
		u.res.y * (0.68 + 0.08 * sin(u.params.x * 0.045 + 2.1)));

	// watery surface — three crossing sine trains. Their sum warps the
	// sample point so the pool light and ripple radii shimmer as if
	// refracted through moving water; sharp crests catch the light.
	let w1 = sin(p.x * 0.030 + p.y * 0.018 - u.params.x * 0.55);
	let w2 = sin(p.x * -0.024 + p.y * 0.032 - u.params.x * 0.4 + 1.7);
	let w3 = sin(p.x * 0.045 + p.y * -0.037 - u.params.x * 0.75 + 4.2);
	let waveAmp = u.sceneB.z;
	let pw = p + vec2f(w2 * 0.6 + w3 * 0.4, w1 * 0.5 + w3 * 0.3) * waveAmp;

	// ripples — measured on the warped surface
	for (var k = 0; k < 3; k++) {
		let fk = f32(k);
		let r0 = fract(u.params.x * speed + fk / 3.0);
		let r1 = fract(u.params.x * speed * 0.8 + fk / 3.0 + 0.15);
		let r2 = fract(u.params.x * speed * 1.25 + fk / 3.0 + 0.55);
		let w0 = ringW * (1.0 + r0 * 2.5);
		let w1 = ringW * (1.0 + r1 * 2.5);
		let w2 = ringW * (1.0 + r2 * 2.5);
		let a0 = (1.0 - r0) * (1.0 - r0);
		let a1 = (1.0 - r1) * (1.0 - r1);
		let a2 = (1.0 - r2) * (1.0 - r2);
		col += ringC * exp(-sq((length(pw - e0) - r0 * maxR) / w0)) * a0 * 0.65 * inten;
		col += ringC * exp(-sq((length(pw - e1) - r1 * maxR) / w1)) * a1 * 0.52 * inten;
		col += ringC * exp(-sq((length(pw - e2) - r2 * maxR) / w2)) * a2 * 0.45 * inten;
	}

	// the Cherenkov glow pool — wide halo + hot core, plus two minor pools,
	// all seen through the warped (watery) surface
	let d0 = length(pw - e0);
	let d1 = length(pw - e1);
	let d2 = length(pw - e2);
	let poolGlow = exp(-sq(d0 / (poolR * 1.6)));
	col += ringC * exp(-sq(d0 / poolR)) * 0.42 * inten;
	col += coreC * exp(-sq(d0 / (poolR * 0.34))) * 0.70 * inten;
	col += ringC * exp(-sq(d1 / (poolR * 0.50))) * 0.20 * inten;
	col += ringC * exp(-sq(d2 / (poolR * 0.42))) * 0.18 * inten;

	// surface sheen — drifting sine interference, brightest where the
	// pool light reaches
	let s1 = sin(p.x * 0.045 + u.params.x * 0.45 + sin(p.y * 0.060 - u.params.x * 0.3) * 1.5);
	let s2 = sin(p.y * 0.050 - u.params.x * 0.35 + sin(p.x * 0.040 + u.params.x * 0.25) * 1.5);
	let sheenMask = 0.35 + 0.65 * poolGlow;
	col += ringC * (0.5 + 0.5 * s1) * (0.5 + 0.5 * s2) * sheen * sheenMask * inten;

	// crest highlights — the sharp tops of the wave trains catching the
	// pool light (clamped base: pow of a negative is undefined)
	let cb = clamp(0.5 + 0.5 * (w1 * 0.5 + w2 * 0.35 + w3 * 0.3), 0.0, 1.0);
	let crest = pow(cb, 6.0);
	col += coreC * crest * u.sceneB.w * (0.30 + 0.70 * poolGlow) * inten;

	// mist motes — faint round glows drifting over the water
	let n = i32(u.res.z);
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let r2 = dot(d, d) / (r * r);
		col += u.col[i].rgb / 255.0 * (exp(-r2 * 5.0) * 0.7 + exp(-r2 * 0.4) * 0.12) * u.pos[i].w;
	}
	return col;
}

// Photon Duality — the WGSL mirror of the GLSL dualityScene.
fn dualityScene(p: vec2f, base: vec3f) -> vec3f {
	let rMin = max(u.sceneA.x, 0.5);
	let rMax = max(u.sceneA.y, rMin + 1.0);
	let waveFreq = max(u.sceneA.z, 0.0001);
	let rippleSpeed = u.sceneB.x;
	let fringe = u.sceneB.y;
	let n = i32(u.res.z);
	var col = base;

	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let dist = length(d);
		// duality: 0 = collapsed photon, 1 = spread wave packet
		let spread = clamp((r - rMin) / (rMax - rMin), 0.0, 1.0);
		// photon core — tight + bright collapsed, soft under the packet
		let coreW = r * mix(0.45, 0.9, spread);
		let core = exp(-sq(dist / coreW));
		// standing-wave fringes inside the packet envelope (crest-only:
		// the sine troughs would subtract the glow)
		let ph = hash1(f32(i) * 17.31) * 6.2831;
		let env = exp(-sq(dist / (r * 1.8)));
		let fr = 0.5 + 0.5 * sin(dist * waveFreq - u.params.x * rippleSpeed + ph);
		// faint always-on halo
		let halo = exp(-sq(dist / (r * 2.6))) * 0.18;
		col += u.col[i].rgb / 255.0 * (core * (1.5 + 0.7 * (1.0 - spread)) + halo + env * fr * fringe * spread * 1.2) * u.pos[i].w;
	}
	return col;
}

// Eventide — the WGSL mirror of the GLSL duskScene. Field coords are
// y-down: sky height t01 = 1 − p.y/u.res.y, and the sun/moon arc math
// runs in a y-up conversion (pyUp = u.res.y − p.y). The sky owns the
// whole color output — the base gradient is ignored here.
fn duskScene(p: vec2f) -> vec3f {
	let unit = min(u.res.x, u.res.y);
	let rate = max(u.sceneA.x, 0.0001);
	let inten = u.sceneA.y;
	let cyc = fract(u.params.x * rate);
	// sun elevation: 0 at dawn/dusk, 1 at noon, −1 at midnight
	let sunElev = sin(cyc * 6.2831853);
	let dayF = smoothstep(-0.14, 0.22, sunElev);
	let twilight = exp(-sq(sunElev / 0.28));

	let dayZen = u.sceneD.rgb / 255.0;
	let dayHor = u.sceneE.rgb / 255.0;
	let duskZen = u.sceneF.rgb / 255.0;
	let duskHor = u.sceneC.rgb / 255.0;
	let nightZen = dayZen * 0.12; // derived dark zenith
	let nightHor = nightZen * 1.9;

	let horC = mix(nightHor, dayHor, dayF) + duskHor * twilight * 0.55;
	let zenC = mix(nightZen, dayZen, dayF);
	let t01 = 1.0 - p.y / u.res.y;
	var col = mix(horC, zenC, smoothstep(0.0, 0.75, t01));
	col += duskHor * twilight * exp(-t01 * 3.2) * 0.28 * inten;

	let R = max(u.sceneB.w, 0.1) * unit;
	let cx = u.res.x * 0.5;
	let pyUp = u.res.y - p.y; // y-up conversion for the arc math
	if (cyc < 0.5) {
		let sunPs = cyc / 0.5;
		let ang = 3.14159265 * (1.0 - sunPs);
		let sp = vec2f(cx + R * cos(ang), R * sin(ang));
		let ds = length(vec2f(p.x, pyUp) - sp);
		let sunC = vec3f(1.0, 0.92, 0.72);
		let disc = exp(-sq(ds / (R * 0.055)));
		let glow = exp(-ds / (R * 0.30)) * 0.5;
		let lowGlow = exp(-sq((ds - R * 0.55) / (R * 0.5))) * twilight;
		col += sunC * (disc * 0.9 + glow + lowGlow * 0.4) * inten;
	}
	if (cyc >= 0.5) {
		let moonPs = fract(cyc + 0.5) / 0.5;
		let ang = 3.14159265 * (1.0 - moonPs);
		let mp = vec2f(cx + R * 0.9 * cos(ang), R * 0.9 * sin(ang));
		let dm = length(vec2f(p.x, pyUp) - mp);
		let moonC = vec3f(0.89, 0.93, 1.0);
		let disc = exp(-sq(dm / (R * 0.038)));
		let glow = exp(-dm / (R * 0.22)) * 0.28;
		// crescent bite — offset dark disc carves the terminator
		let bite = exp(-sq(length(vec2f(p.x, pyUp) - (mp + vec2f(R * 0.020, R * 0.012))) / (R * 0.030)));
		col += moonC * max(disc - bite * 0.85, 0.0) * (1.0 - dayF) * inten;
		col += moonC * glow * (1.0 - dayF) * inten;
	}

	// procedural stars — grid-hash points, twinkle, daylight fade
	let starA = 1.0 - dayF;
	if (starA > 0.01) {
		let cell = unit * 0.042;
		let cid = floor(p / cell);
		let sc = (cid + vec2f(0.5)) * cell;
		let h1 = hash1(cid.x * 31.7 + cid.y * 17.3);
		if (h1 > 1.0 - u.sceneB.y * 0.35) {
			let tw = 0.55 + 0.45 * sin(u.params.x * (0.6 + 1.8 * h1) + h1 * 40.0);
			let sr = max(u.sceneB.z, 0.0004) * unit * (0.6 + 0.8 * h1);
			let d2 = dot(p - sc, p - sc) / (sr * sr);
			col += vec3f(0.92, 0.95, 1.0) * exp(-d2 * 4.0) * tw * starA * inten;
		}
	}

	// clouds — motes as puffs tinted by the time of day
	var cloudTint = mix(vec3f(0.16, 0.18, 0.26), vec3f(1.0), dayF);
	cloudTint += (duskHor / 255.0) * twilight * 0.35;
	let n = i32(u.res.z);
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let f = exp(-dot(d, d) / (r * r) * u.params.z);
		col += cloudTint * f * u.pos[i].w * inten;
	}
	return col;
}

// Sunlit Shallows — the WGSL mirror of the GLSL causticsScene, in
// field coords (y down) with mote positions as uploaded.
fn causticsScene(p: vec2f, base: vec3f) -> vec3f {
	let unit = min(u.res.x, u.res.y);
	let inten = u.sceneA.x;
	let scale = max(u.sceneA.y, 0.2);
	let drift = u.sceneA.z;
	let tintC = u.sceneD.rgb / 255.0;
	let shallowC = u.sceneE.rgb / 255.0;
	let deepC = u.sceneF.rgb / 255.0;
	var col = base;

	// the light column anchor — drifting slowly across the surface
	let lightPos = vec2f(
		u.res.x * (0.5 + 0.16 * sin(u.params.x * 0.05 * drift * 20.0)),
		u.res.y * 0.22);
	let lightDist = length(p - lightPos);
	let lightF = exp(-lightDist / (unit * 0.55));

	// floor gradient — shallow near the light, deep away
	col = mix(col, mix(deepC, shallowC, lightF * 0.7 + 0.15), 0.55);

	// two octaves of interfering wave nets
	let q = p / unit * scale;
	let t = u.params.x * drift;
	let w1 = sin(q.x * 1.7 + t * 0.9 + sin(q.y * 1.3 + t * 0.6) * 1.2);
	let w2 = sin(q.y * 1.9 - t * 0.7 + sin(q.x * 1.1 - t * 0.5) * 1.1);
	let net1 = pow(clamp(1.0 - abs(w1 * w2), 0.0, 1.0), 4.0);
	let q2 = q * 2.3 + vec2f(t * 0.35, -t * 0.22);
	let w3 = sin(q2.x * 1.4 - t * 1.1 + sin(q2.y * 1.7 + t * 0.8) * 1.4);
	let w4 = sin(q2.y * 1.2 + t * 0.9 + sin(q2.x * 1.9 - t * 0.4) * 1.0);
	let net2 = pow(clamp(1.0 - abs(w3 * w4), 0.0, 1.0), 5.0);

	// caustic light: nets brighter under the light column
	let caustic = net1 * 0.75 + net2 * 0.45;
	col += tintC * caustic * (0.16 + 0.55 * lightF) * inten;

	// the light column itself
	col += tintC * lightF * lightF * 0.10 * inten;

	// suspended particulate
	let n = i32(u.res.z);
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let r2 = dot(d, d) / (r * r);
		let lit = 0.4 + 0.6 * lightF;
		col += u.col[i].rgb / 255.0 * (exp(-r2 * 8.0) * 0.55 + exp(-r2 * 1.6) * 0.08) * u.pos[i].w * lit;
	}
	return col;
}

// Firefly Hollow — the WGSL mirror of the GLSL fireflyScene: sharp
// warm core + faint halo per firefly, blink already in alpha.
fn fireflyScene(p: vec2f, base: vec3f) -> vec3f {
	let inten = u.sceneA.x;
	let n = i32(u.res.z);
	var col = base;
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let r2 = dot(d, d) / (r * r);
		let core = exp(-r2 * 10.0);
		let halo = exp(-r2 * 1.2) * 0.22;
		col += u.col[i].rgb / 255.0 * (core * 1.6 + halo) * u.pos[i].w * inten;
	}
	return col;
}

// Kaleido Drift — the WGSL mirror of the GLSL kaleidoScene.
fn kaleidoScene(p: vec2f, base: vec3f) -> vec3f {
	let unit = min(u.res.x, u.res.y);
	let inten = u.sceneA.x;
	let sectors = max(u.sceneA.y, 2.0);
	let rot = u.sceneA.z;
	let drift = u.sceneA.w;
	let petalA = u.sceneD.rgb / 255.0;
	let petalB = u.sceneE.rgb / 255.0;
	let petalC = u.sceneF.rgb / 255.0;
	var col = base;

	let rel = p - u.res.xy * 0.5;
	let rr = length(rel) / unit;
	let ang0 = atan2(rel.y, rel.x) + u.params.x * rot;
	let sector = 6.2831853 / sectors;
	let ang = abs(fract(ang0 / sector) * sector - sector * 0.5); // mirror fold

	let uv = vec2f(cos(ang), sin(ang)) * rr;
	let t = u.params.x * 0.1 * drift;

	let pa = vec2f(0.32 * cos(t * 0.7), 0.32 * sin(t * 0.7)) + vec2f(0.10, -0.04);
	let pb = vec2f(0.22 * cos(-t * 0.43 + 2.1), 0.22 * sin(-t * 0.43 + 2.1));
	let pc = vec2f(0.42 * cos(t * 0.31 + 4.0), 0.42 * sin(t * 0.31 + 4.0));
	let ga = exp(-dot(uv - pa, uv - pa) * 26.0);
	let gb = exp(-dot(uv - pb, uv - pb) * 34.0);
	let gc = exp(-dot(uv - pc, uv - pc) * 20.0);

	let ring = exp(-sq((rr - 0.34) / 0.05)) * 0.4;

	col += petalA * ga * 0.9 * inten;
	col += petalB * gb * 0.75 * inten;
	col += petalC * gc * 0.65 * inten;
	col += mix(petalA, petalC, 0.5) * ring * inten;
	return col;
}

// Silk Mesh — the WGSL mirror of the GLSL meshScene (IDW blend,
// unit-normalized distances, reach in unit-lengths).
fn meshScene(p: vec2f, base: vec3f) -> vec3f {
	let unit = min(u.res.x, u.res.y);
	let inten = clamp(u.sceneA.x, 0.0, 1.0);
	let reach = max(u.sceneA.y, 0.05) * unit;
	let n = i32(u.res.z);
	var wsum = 0.0;
	var tint = vec3f(0.0);
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let w = u.pos[i].w / (dot(d, d) / (reach * reach) + 1.0);
		wsum += w;
		tint += u.col[i].rgb / 255.0 * w;
	}
	let meshC = select(vec3f(0.0), tint / wsum, wsum > 0.0001);
	return mix(base, meshC, inten);
}

// Abyssal Glow — the WGSL mirror of the GLSL biolumeScene, field
// coords (y down), mote positions as uploaded.
fn biolumeScene(p: vec2f, base: vec3f) -> vec3f {
	let unit = min(u.res.x, u.res.y);
	let inten = u.sceneA.x;
	let glowC = u.sceneD.rgb / 255.0;
	let deepC = u.sceneE.rgb / 255.0;
	var col = base;

	let depth = p.y / u.res.y;

	// depth gradient — faint surface teal fading to the abyssal deep
	let surfaceC = mix(deepC, vec3f(0.03, 0.16, 0.18), 0.35);
	col = mix(surfaceC, deepC, smoothstep(0.0, 0.9, depth));

	// god-rays: slanted beams from the surface, sweeping + flickering
	let rayA = 1.0 - smoothstep(0.0, 0.75, depth);
	if (rayA > 0.01) {
		for (var k = 0; k < 3; k++) {
			let fk = f32(k);
			let bx = u.res.x * (0.22 + 0.28 * fk + 0.10 * sin(u.params.x * 0.05 + fk * 2.3));
			let dx = abs(p.x - bx - (p.y - u.res.y * 0.1) * 0.22);
			let beam = exp(-sq(dx / (unit * (0.05 + 0.02 * fk))));
			let flick = 0.7 + 0.3 * sin(u.params.x * (0.3 + 0.07 * fk) + fk * 1.9);
			col += glowC * beam * rayA * flick * 0.06 * inten;
		}
	}

	// surface shimmer — a bright wavering band at the waterline
	let shimmer = exp(-sq((p.y - unit * 0.03) / (unit * 0.02)))
		* (0.5 + 0.5 * sin(p.x * 0.05 + u.params.x * 0.8));
	col += mix(glowC, vec3f(1.0), 0.4) * shimmer * 0.12 * inten;

	// jellyfish glows — three big slow-breathing bells at their depths
	for (var k = 0; k < 3; k++) {
		let fk = f32(k);
		let jx = u.res.x * (0.24 + 0.26 * fk + 0.05 * sin(u.params.x * 0.04 + fk * 2.7));
		let jy = u.res.y * (0.3 + 0.22 * fk) + unit * 0.03 * sin(u.params.x * 0.12 + fk * 1.4);
		let breathe = 0.5 + 0.5 * sin(u.params.x * (0.16 + 0.05 * fk) + fk * 2.1);
		let jellyC = mix(glowC, vec3f(0.45, 0.75, 1.0), fract(fk * 0.5));
		let d = length((p - vec2f(jx, jy)) * vec2f(1.0, 1.25));
		col += jellyC * (exp(-d / (unit * 0.085)) * 0.55 + exp(-d / (unit * 0.3)) * 0.1) * breathe * inten;
	}

	// plankton — the motes, breathing
	let n = i32(u.res.z);
	for (var i = 0; i < ${MAX_BLOBS}; i++) {
		if (i >= n) { break; }
		let d = p - u.pos[i].xy;
		let r = max(u.pos[i].z, 1.0);
		let r2 = dot(d, d) / (r * r);
		col += u.col[i].rgb / 255.0 * (exp(-r2 * 5.0) * 0.9 + exp(-r2 * 0.9) * 0.2) * u.pos[i].w * inten;
	}
	return col;
}

// ── Rainfall Glass — the WGSL mirror of the GLSL rain scene ─────────
// Field coords are y-down; the reference math is y-up, so the scene
// converts once (pUp) and shares the constants (RAIN_S/Y_TOP/RANGE —
// keep in sync with the GLSL section).

fn rainHash22(p: vec2f) -> vec2f {
	let p3 = fract(vec3f(p.xyx) * vec3f(0.1031, 0.1030, 0.0973));
	let a = p3 + dot(p3, p3.yzx + 33.33);
	return fract((a.xx + a.yz) * a.zy);
}

fn rainVnoise(p: vec2f) -> f32 {
	let i = floor(p);
	let f = fract(p);
	let f2 = f * f * (3.0 - 2.0 * f);
	let a = hash1(i.x + i.y * 57.0);
	let b = hash1(i.x + 1.0 + i.y * 57.0);
	let c = hash1(i.x + (i.y + 1.0) * 57.0);
	let d = hash1(i.x + 1.0 + (i.y + 1.0) * 57.0);
	return mix(mix(a, b, f2.x), mix(c, d, f2.x), f2.y);
}

fn rainBackdrop(uv: vec2f, t: f32) -> vec3f {
	let asp = u.res.x / u.res.y;
	var col = mix(vec3f(0.016, 0.020, 0.034), vec3f(0.005, 0.007, 0.012), smoothstep(-0.55, 0.45, uv.y));
	let lp = vec2f(0.20 * sin(t * 0.13 + 1.7) * asp, 0.16 * sin(t * 0.09 + 0.6));
	let dl2 = (uv - lp) * vec2f(1.0, 1.35);
	let dl = dot(dl2, dl2);
	let flick = 0.92 + 0.05 * sin(t * 2.3) + 0.03 * sin(t * 5.1 + 1.7);
	col += vec3f(0.25, 0.55, 1.00) * 0.16 * flick * exp(-dl * 9.0);
	col += vec3f(0.45, 0.70, 1.00) * 0.10 * flick * exp(-dl * 22.0);
	let lp2 = vec2f(-0.25 * sin(t * 0.07 + 0.4) * asp, -0.22 * sin(t * 0.11 + 2.1));
	let dq = (uv - lp2) * vec2f(1.0, 1.3);
	col += vec3f(0.30, 0.60, 1.00) * 0.06 * exp(-dot(dq, dq) * 12.0);
	return col;
}

fn rainDroplet(col: ptr<function, vec3f>, g: vec2f, c: vec2f, R: f32, H: f32, strength: f32) {
	let q = (g - c) / R;
	let r2 = dot(q, q);
	let r = sqrt(r2);
	let ring = smoothstep(1.0, 1.10, r) * (1.0 - smoothstep(1.10, 1.45, r));
	*col *= 1.0 - 0.15 * ring;
	let m = 1.0 - smoothstep(0.94, 1.06, r);
	if (m <= 0.004) { return; }
	let s = sqrt(max(0.0, 1.0 - r2));
	let n = normalize(vec3f(q * (H / R) / max(s, 0.22), 1.0));
	let cs = c / ${RAIN_S};
	let Rs = vec2f(R / ${RAIN_S});
	let base = cs - q * Rs * 1.18;
	let off = n.xy * Rs * strength;
	var refr = vec3f(
		rainBackdrop(base + off * 0.94, u.params.x).r,
		rainBackdrop(base + off, u.params.x).g,
		rainBackdrop(base + off * 1.06, u.params.x).b);
	refr += vec3f(0.006, 0.008, 0.012);
	let L = normalize(vec3f(-0.45, -0.25, 0.72));
	let Hh = normalize(L + vec3f(0.0, 0.0, 1.0));
	let ndh = max(dot(n, Hh), 0.0);
	let spec = pow(ndh, 60.0) * 1.30 + pow(ndh, 8.0) * 0.12;
	let qn = q / max(r, 1e-4);
	let lightSide = 0.30 + 0.70 * max(dot(qn, normalize(L.xy)), 0.0);
	let rimThin = smoothstep(0.80, 0.96, r) * (1.0 - smoothstep(0.96, 1.01, r));
	let L2 = normalize(vec3f(0.50, 0.30, 0.80));
	let spec2 = pow(max(dot(n, normalize(L2 + vec3f(0.0, 0.0, 1.0))), 0.0), 120.0) * 0.40;
	let cc = vec2f(0.33, 0.44);
	let caus = exp(-pow(length(q - cc) / 0.38, 2.0)) * 0.26;
	var dcol = refr * 1.30
		+ vec3f(0.92, 0.96, 1.00) * spec
		+ vec3f(0.95, 0.97, 1.00) * spec2
		+ vec3f(0.62, 0.72, 1.00) * rimThin * 0.40
		+ vec3f(0.70, 0.85, 1.00) * caus * (0.5 + 0.5 * lightSide);
	dcol = dcol / (1.0 + dcol * 0.40);
	dcol *= 1.0 - 0.28 * smoothstep(0.90, 1.0, r);
	*col = mix(*col, dcol, m);
}

fn rainScene(p: vec2f) -> vec3f {
	let inten = u.sceneA.x;
	let density = clamp(u.sceneA.y, 0.02, 0.9);
	let speed = max(u.sceneA.z, 0.05);
	let dropScale = max(u.sceneA.w, 0.2);
	let pUp = vec2f(p.x, u.res.y - p.y); // field y-down → reference y-up
	let suv = (pUp - 0.5 * u.res.xy) / u.res.y;
	let t = u.params.x;

	var col = rainBackdrop(suv, t);
	let fog = rainVnoise(suv * 2.2 + vec2f(t * 0.008, 0.0)) * 0.6
		+ rainVnoise(suv * 5.5 - vec2f(0.0, t * 0.006)) * 0.4;
	col *= 0.86 + 0.14 * fog;

	let g = suv * ${RAIN_S};
	for (var i = -1; i <= 1; i++) {
		let cx = floor(g.x) + f32(i);
		for (var k = 0; k < 5; k++) {
			let fk = f32(k);
			let hex = hash1(cx * 1.13 + fk * 7.7 + 3.1);
			if (hex < 1.0 - density) { continue; }
			let hp = rainHash22(vec2f(cx * 5.1 + fk * 3.7, 8.3));
			let x0 = cx + 0.18 + 0.64 * hp.x;
			let spd = (0.14 + 0.22 * hash1(cx * 2.17 + fk * 1.3 + 5.6)) * speed;
			let off = hash1(cx * 3.71 + fk * 9.9 + 2.4) * ${RAIN_RANGE};
			let pr = fract((t * spd + off) / ${RAIN_RANGE});
			let pForm = 0.16 + 0.10 * hash1(cx * 0.5 + fk * 6.1 + 9.2);
			let q = max(0.0, (pr - pForm) / (1.0 - pForm));
			let hH = hash1(cx * 0.9 + fk * 4.2 + 7.7);
			let holdF = 0.16 * step(0.45, hH) * (0.5 + 0.5 * hash1(cx * 1.7 + fk * 2.6 + 4.9));
			let b1 = 0.30 + 0.35 * hash1(cx * 2.9 + fk * 5.4 + 1.8);
			let w = smoothstep(b1, b1 + max(holdF, 0.001) * 1.5, q);
			let f = (q - holdF * w) / (1.0 - holdF);
			let y = ${RAIN_Y_TOP} - f * ${RAIN_RANGE};
			if (abs(y - g.y) < 1.6) {
				let env = smoothstep(0.0, pForm + 0.06, pr) * (1.0 - smoothstep(0.80, 0.99, pr));
				let big = step(0.88, hash1(cx * 0.61 + fk * 3.3 + 6.8));
				let rb = mix(0.057 + 0.044 * hash1(cx * 4.7 + fk * 8.1 + 7.2),
					0.190 + 0.114 * hash1(cx * 5.9 + fk * 2.8 + 9.4), big) * dropScale;
				let r = rb * (0.35 + 0.65 * env);
				rainDroplet(&col, g, vec2f(x0, y), r, r * 1.05, 0.9);
			}
		}
	}

	let c = u.res.xy * 0.5;
	let vig = 1.0 - 0.30 * pow(max(dot(suv, suv) * 1.25, 0.0), 1.5);
	col *= vig;
	return col * inten;
}

@fragment
fn fs(@builtin(position) fragCoord: vec4f) -> @location(0) vec4f {
	let p = fragCoord.xy;
	let t = 1.0 - p.y / u.res.y;  // WGSL y is down; uTop sits at the top
	var col = mix(u.bottom.rgb, u.mid.rgb, smoothstep(0.0, 0.55, t));
	col = mix(col, u.top.rgb, smoothstep(0.55, 1.0, t));

	let scene = i32(u.res.w);
	if (scene == ${SCENE_STARFIELD}) {
		col = starScene(p, col);
	} else if (scene == ${SCENE_FLOW}) {
		col = flowScene(p, col);
	} else if (scene == ${SCENE_SPICE}) {
		col = spiceScene(p, col);
	} else if (scene == ${SCENE_WARP}) {
		col = warpScene(p, col);
	} else if (scene == ${SCENE_BEACON}) {
		col = beaconScene(p, col);
	} else if (scene == ${SCENE_ION}) {
		col = ionScene(p, col);
	} else if (scene == ${SCENE_CHERENKOV}) {
		col = cherenkovScene(p, col);
	} else if (scene == ${SCENE_DUALITY}) {
		col = dualityScene(p, col);
	} else if (scene == ${SCENE_DUSK}) {
		// the sky owns the whole color — field y-down coords
		col = duskScene(p);
	} else if (scene == ${SCENE_CAUSTICS}) {
		col = causticsScene(p, col);
	} else if (scene == ${SCENE_FIREFLY}) {
		col = fireflyScene(p, col);
	} else if (scene == ${SCENE_KALEIDO}) {
		col = kaleidoScene(p, col);
	} else if (scene == ${SCENE_MESH}) {
		col = meshScene(p, col);
	} else if (scene == ${SCENE_BIOLUME}) {
		col = biolumeScene(p, col);
	} else if (scene == ${SCENE_RAIN}) {
		col = rainScene(p);
	} else if (scene == ${SCENE_BLOB}) {
		col = blobScene(p, col);
	}

	let c = u.res.xy * 0.5;
	let vig = smoothstep(0.36, 0.72, length((p - c) / u.res.y));
	col = mix(col, vec3f(0.008, 0.016, 0.04), vig * u.params.y);

	// cheap dither — the analytic gradients used to be smoothed (and
	// de-banded) by the compositor blur; without it, add ±1 LSB noise
	let dither = fract(sin(dot(fragCoord.xy, vec2f(12.9898, 78.233))) * 43758.5453);
	col += (dither - 0.5) * (2.0 / 255.0);

	return vec4f(col, 1.0);
};
`;

// ── Capability probes ──────────────────────────────────────────────
