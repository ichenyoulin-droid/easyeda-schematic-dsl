let pages = [];
for (let i = 0; i < 40 && !pages.length; i++) {
    const schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
    pages = (schematics || []).flatMap(s => s.page || s.pages || []);
    if (!pages.length) await new Promise(resolve => setTimeout(resolve, 500));
}
if (pages.length !== 1) throw Error("Expected one generated schematic page");
await eda.dmt_EditorControl.openDocument(pages[0].uuid);
const net = await eda.sch_ManufactureData.getNetlistFile('sheet','Protel2');
if (!net) throw Error("Editor did not export a Protel2 netlist");
return {netlist: await net.text()};
