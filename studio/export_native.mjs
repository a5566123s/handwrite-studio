import fs from "node:fs";
import assert from "node:assert/strict";
import { Kage, KShotai, Polygons } from "@kurgm/kage-engine";

const [, , y, t, output, variant, graph, units, shotai = "0"] = process.argv;
class ExpandedKage extends Kage {
    getEachStrokes(data) {
        return this.expanded?.has(data) ? [this.expanded.get(data)] : super.getEachStrokes(data);
    }

    separated(strokes) {
        this.expanded = new Map(strokes.map(stroke => [Symbol(), stroke]));
        try {
            return this.makeGlyphSeparated([...this.expanded.keys()]);
        } finally {
            this.expanded = undefined;
        }
    }
}

function exportGlyph() {
    const {root, entries} = JSON.parse(fs.readFileSync(graph, "utf8"));
    const stock = JSON.parse(fs.readFileSync(units, "utf8"));
    const engine = new ExpandedKage();
    if (Number(shotai) === KShotai.kGothic) {
        engine.kShotai = KShotai.kGothic;
        engine.kFont.kWidth = Number(y);
    } else {
        Object.assign(engine.kFont, {kMinWidthY: Number(y), kMinWidthT: Number(t)});
    }
    for (const [id, entry] of Object.entries(entries)) {
        if (entry.status === "ok") engine.kBuhin.push(id, entry.data);
    }
    const contours = (drawing) => drawing.array.map(poly => poly.array.map(p => [p.x, p.y, p.off]));
    const full = new Polygons();
    engine.makeGlyph(full, root.id);
    const parts = engine.separated(engine.getEachStrokes(engine.kBuhin.search(root.id))).map(contours);
    const fullOutline = contours(full);
    assert.equal(parts.length, stock.units.length, root.id + " expanded count");
    assert.deepEqual(parts.flat(), fullOutline, root.id + " native separation");
    const gothicUnits = stock.units.map((unit, i) => {
        assert.equal(Boolean(parts[i].length), !unit.nonDrawing, root.id + " unit " + (i + 1));
        return {...unit, outline: parts[i]};
    });
    const value = Number(shotai) === KShotai.kGothic
        ? {...stock, fullOutline, units: gothicUnits}
        : {rendered: {[variant]: {[root.id]: {fullOutline, units: parts}}}};
    fs.writeFileSync(output, JSON.stringify(value));
}


exportGlyph();
