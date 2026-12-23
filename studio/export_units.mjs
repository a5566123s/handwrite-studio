import { readFileSync, writeFileSync } from "node:fs";
import { Kage, Polygons } from "@kurgm/kage-engine";
class ProbeKage extends Kage {
    getEachStrokes(data) {
        // Use real expanded Stroke objects, including fractional coordinates.
        // Feeding expanded coordinates back as KAGE text would floor them.
        if (typeof data === "symbol" && this.fragments?.has(data)) {
            return [this.fragments.get(data)];
        }
        return super.getEachStrokes(data);
    }

    separateExpanded(strokes) {
        this.fragments = new Map(strokes.map((stroke) => [Symbol(), stroke]));
        try {
            return this.makeGlyphSeparated([...this.fragments.keys()]);
        } finally {
            this.fragments = undefined;
        }
    }
}

const skeletonSegments = {
    0: [],
    1: [["L", [0, 1]]],
    2: [["Q", [0, 1, 2]]],
    3: [["L", [0, 1]], ["L", [1, 2]]],
    4: [["L", [0, 1]], ["L", [1, 2]]],
    6: [["C", [0, 1, 2, 3]]],
    7: [["L", [0, 1]], ["Q", [1, 2, 3]]],
    8: [],
    9: [],
    12: [["Q", [0, 1, 2]], ["L", [2, 3]]],
};

function contours(polygons) {
    return polygons.array.map((polygon) => polygon.array.map(({x, y, off}) => [x, y, off]));
}

function describe(stroke, index, split, isolated) {
    const type = stroke.a1_100;
    const points = [1, 2, 3, 4].map((i) => [stroke["x" + i], stroke["y" + i]]);
    if (!(type in skeletonSegments)) throw new Error("Unexpected expanded stroke type " + type);
    const designSkeleton = skeletonSegments[type].map(([command, indices]) => ({
        command, points: indices.map((i) => points[i]),
    }));
    const outline = contours(split);
    const isolatedOutline = contours(isolated);
    const end = stroke.a3_100;
    const generatedTrajectory = [];
    if ([1, 2, 6].includes(type) && end === 4) generatedTrajectory.push("engineGeneratedHane");
    if ([2, 6].includes(type) && end === 5) generatedTrajectory.push("styleDependentTerminal");
    if ([3, 4].includes(type)) generatedTrajectory.push("engineRoundedCorner");
    return {
        expandedIndex: index + 1,
        drawingType: type + 100 * stroke.a1_opt,
        baseDrawingType: type,
        startType: stroke.a2_100 + 100 * stroke.a2_opt,
        endType: end + 100 * stroke.a3_opt,
        controlPoints: points,
        designSkeleton,
        engineTrajectoryNotes: generatedTrajectory,
        nonDrawing: !designSkeleton.length,
        changedByLaterOperation: JSON.stringify(outline) !== JSON.stringify(isolatedOutline),
        outline,
        isolatedOutline,
    };
}

function evaluate(engine, name, data) {
    const expanded = engine.getEachStrokes(data);
    const full = new Polygons();
    engine.makeGlyph(full, name);
    const isolated = engine.makeGlyph3(data);
    const separated = engine.separateExpanded(expanded);
    const units = expanded.map((stroke, index) => describe(stroke, index, separated[index], isolated[index]));
    const whole = contours(full);
    const flattened = units.flatMap((unit) => unit.outline);
    const findings = [];
    if (expanded.length !== isolated.length || expanded.length !== separated.length) findings.push("drawer-count-mismatch");
    if (!whole.length) findings.push("empty-full-outline");
    for (const [index, polygon] of whole.entries()) {
        if (polygon.length < 3 || polygon.some(([x, y, off]) => !Number.isFinite(x) || !Number.isFinite(y) || Boolean(off))) {
            findings.push("invalid-full-polygon:" + (index + 1));
        }
    }
    for (const unit of units) {
        if (unit.nonDrawing && unit.outline.length) findings.push("operator-emitted-ink:" + unit.expandedIndex);
        if (!unit.nonDrawing && !unit.outline.length) findings.push("drawing-unit-empty:" + unit.expandedIndex);
        if (!unit.designSkeleton.every(({points}) => points.flat().every(Number.isFinite))) {
            findings.push("invalid-design-skeleton:" + unit.expandedIndex);
        }
    }
    return {
        units,
        fullOutline: whole,
        check: {
            method: typeof engine.checkGlyph === "function" ? "upstream-and-probe" : "probe-equivalent",
            upstreamResult: typeof engine.checkGlyph === "function" ? engine.checkGlyph(data) : null,
            findings,
            separatedPrimitivesIdentical: JSON.stringify(whole) === JSON.stringify(flattened),
        },
    };
}


const [, , bundle, output] = process.argv;
const {root, entries} = JSON.parse(readFileSync(bundle, "utf8"));
const engine = new ProbeKage();
for (const [id, entry] of Object.entries(entries)) {
    if (entry.status === 'ok') engine.kBuhin.push(id, entry.data);
}
const data = evaluate(engine, root.id, entries[root.id].data);
writeFileSync(output, JSON.stringify({...root, ...data, humanReview: "unreviewed"}));
