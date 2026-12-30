const fs=require('node:fs');
process.chdir(__dirname);
const read=p=>fs.readFileSync(p,'utf8');
const js=['plan.js','reader.js','ui.js'].map(read).join('\n');
new Function(js);
const page=read('page.html').replace('/*STYLES*/',()=>read('style.css')).replace('/*CODE*/',()=>js);
if(page.includes('\ufffd')||page.includes('/*CODE*/')||page.includes('/*STYLES*/')) throw Error('invalid build');
fs.writeFileSync('index.html',page);
console.log('Self-contained demo built',Buffer.byteLength(page),'bytes');
