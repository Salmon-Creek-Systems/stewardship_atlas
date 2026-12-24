// EXE=chromium node map_page_probe.cjs PWCORE BASE OUTDIR page... : load each page (local copy at BASE), report layers/sources with features, errors; screenshot
const [,, pw, base, out, ...pages]=process.argv; const {chromium}=require(pw);
(async()=>{const b=await chromium.launch({executablePath:process.env.EXE,args:['--use-gl=swiftshader','--enable-webgl','--ignore-gpu-blocklist']});
await Promise.all(pages.map(async p=>{const pg=await b.newPage({viewport:{width:1300,height:900}});const errs=[],bad=[];
pg.on('pageerror',e=>errs.push(e.message.slice(0,150)));pg.on('response',r=>{if(r.status()>=400&&r.url().includes('localhost'))bad.push(r.status()+' '+r.url().replace(base,''))});
await pg.goto(base+p,{waitUntil:'domcontentloaded',timeout:30000});
let ready=true;await pg.waitForFunction(()=>window.atlasMapReady,null,{timeout:40000}).catch(()=>ready=false);await pg.waitForTimeout(3000);
const r=await pg.evaluate(()=>{const m=(typeof map!=="undefined"&&map.getStyle?map:window.atlasMap);if(!m||!m.getStyle)return 'no map handle';const c={};for(const f of m.queryRenderedFeatures())c[f.source]=(c[f.source]||0)+1;return{zoom:m.getZoom(),rendered:c,sources:Object.keys(m.getStyle().sources)}}).catch(e=>'eval '+e.message.slice(0,100));
await pg.screenshot({path:`${out}/${p.replace(/\W+/g,'_')}.png`});console.log(p,'ready',ready,JSON.stringify(r),'errors',errs,'bad',bad)}));await b.close()})();
