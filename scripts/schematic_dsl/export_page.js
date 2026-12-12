// One Circuit per generated project. Wait for all expected pages before export.
let pages = [];
const expected = new Set(expectedPageIds);
for (let i = 0; i < 40; i++) {
    const schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
    if (schematics?.length === 1) {
        const items = schematics[0].page || schematics[0].pages || [];
        const ids = new Set(items.map(p => p.uuid));
        if (items.length === expected.size && expectedPageIds.every(id => ids.has(id))) {
            pages = items;
            break;
        }
    }
    await new Promise(resolve => setTimeout(resolve, 500));
}
if (!pages.length) throw Error("Editor did not load the expected Circuit pages");
await eda.dmt_EditorControl.openDocument(pages[0].uuid);
const scope = pages.length === 1 ? 'sheet' : 'schematic';
const net = await eda.sch_ManufactureData.getNetlistFile(scope, 'Protel2');
if (!net) throw Error("Editor did not export a Protel2 netlist");
return {netlist: await net.text()};
