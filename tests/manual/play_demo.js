// Plays docs/demo.html from start to finish in Chromium and saves screenshots to tests/manual/out/.
// Setup: npm install --no-save playwright && npx playwright install chromium
// Usage: node tests/manual/play_demo.js NAME DEVICES(yes/no) FINDINGS(yes/no) HITS_PER_SECOND_AT_BOSS [SHOTS_PER_LEVEL 3-15]
//   e.g. node tests/manual/play_demo.js idle no no 0     nobody defends: must end with lives 0
//        node tests/manual/play_demo.js fast yes yes 6   active player: must end with hp 0
const {chromium}=require('playwright');const [,,name,dev,find,hps,shots=7]=process.argv,path=require('path'),OUT=path.join(__dirname,'out');require('fs').mkdirSync(OUT,{recursive:true});const S=path.join(OUT,name+'-');
(async()=>{const b=await chromium.launch(),g=await b.newPage({viewport:{width:1100,height:760},locale:'cs'});g.on('pageerror',e=>console.log(name,'PAGEERR',e.message));
await g.goto(require('url').pathToFileURL(path.join(__dirname,'../../docs/demo.html')).href);await g.waitForSelector('#consent:not([hidden])');
await g.evaluate(([dev,find])=>{window.calls=[];const o=api;api=(a,d)=>{calls.push(a+(d&&d.id?':'+d.id:''));return o(a,d)};if(dev==='no')DEMO.discover.plan=[];if(find==='no')for(const k in DEMO.shots)DEMO.shots[k].result.verdict='blocked'},[dev,find]);
await g.evaluate(n=>{document.querySelector('#shots').value=n;pickShots()},shots);await g.screenshot({path:S+'intro.png',fullPage:true});await g.check('#own');await g.click('#start');await g.click('#accgo:not([disabled])');await g.waitForSelector('#game:not([hidden])');
const seen={};let tb=0,t0=Date.now();const snap=async k=>{if(!seen[k]){seen[k]=1;await g.screenshot({path:S+k+'.png'})}};
while(Date.now()-t0<200000&&!(await g.isVisible('#report'))){
 const s=await g.evaluate(()=>({l:level,b:banner&&banner.age,end:banner&&banner.end,boss:boss&&boss.stage,tr:training,x:shot&&shot.x,ic:shown&&shown.icon,atk:boss&&boss.atk&&boss.atk.age,n:boss&&boss.n,mx:!!document.querySelector('#matrix')}));
 if(s.l===5&&s.b>.6&&!s.end)await snap('banner');if(s.end&&s.b>.6)await snap('end');if(s.mx)for(const[k,w]of[['mx1',500],['mx2',700],['mx3',2000]]){if(!seen[k]){await g.waitForTimeout(w);await snap(k)}}if(s.tr&&s.x>500)await snap('train-'+s.ic);if(s.atk>.3&&s.atk<.5||s.atk>.65)await snap('atk'+s.n+(s.atk>.6));
 if(await g.evaluate(()=>!document.querySelector('#choice').hidden))await snap('choice');const fight=s.boss==='fight'&&!s.b;if(fight&&!tb)tb=Date.now();
 if(!fight){await g.keyboard.press('Enter');await g.waitForTimeout(40)}else if(+hps){await g.keyboard.press('Enter');await g.waitForTimeout(Math.max(5,1000/hps-25))}else await g.waitForTimeout(60)}
console.log(name,'fight+end s',((Date.now()-tb)/1000).toFixed(1),JSON.stringify(await g.evaluate(()=>({lives:boss.lives,hp:boss.hp,stars,training,score:report.score,shoots:calls.filter(x=>x.startsWith('shoot')).length,virt:calls.filter(x=>x.includes('train')).length,done:done.length}))));
await g.screenshot({path:S+'report.png'});
if(name==='idle'){await g.click('text=Znovu jen bosse >> nth=0');await g.waitForTimeout(700);console.log('boss again',await g.evaluate(()=>[phase,boss.stage,boss.lives]))}
await b.close()})();
