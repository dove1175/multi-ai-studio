/** Mock-only real Chromium layout checks. Serves dist, never project environment files.
 * npm run build, then PLAYWRIGHT_MODULE=file:///.../playwright/index.mjs node scripts/verify-court.mjs
 */
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { readFile, mkdir, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root=fileURLToPath(new URL('../dist/',import.meta.url));
const output=process.env.COURT_SCREENSHOT_DIR || fileURLToPath(new URL('../../docs/screenshots/',import.meta.url));
await mkdir(output,{recursive:true});
const server=createServer(async(req,res)=>{
  try {
    const name=decodeURIComponent(new URL(req.url,'http://localhost').pathname);
    const file=path.resolve(root,'.'+(name==='/'?'/index.html':name));
    if(!file.startsWith(root)||!['.html','.js','.css','.svg','.ico'].includes(path.extname(file))) {res.writeHead(404).end();return;}
    res.setHeader('Content-Type',({'.html':'text/html','.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml'})[path.extname(file)]||'application/octet-stream');
    res.end(await readFile(file));
  } catch {res.writeHead(404).end();}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const base='http://127.0.0.1:'+server.address().port;
const browser=await chromium.launch({headless:true});
const ids=['yeonguijeong','jwauijeong','uuijeong','ijo','hojo','yejo','byeongjo','hyeongjo','gongjo','sagwan'];
const names=['영의정','좌의정','우의정','이조판서','호조판서','예조판서','병조판서','형조판서','공조판서','사관'];
const roomId='11111111-1111-4111-8111-111111111111';
const report=[];
try {
  for(const [width,height] of [[1920,1080],[1366,768]]) {
    const page=await browser.newPage({viewport:{width,height},reducedMotion:'reduce'});
    const errors=[];page.on('pageerror',error=>errors.push(error.message));
    let config={version:0,execution_order:[],auto_summary:false,appointments:ids.map((office_id,index)=>({office_id,provider_id:'mock',model_name:'mock-v1',system_prompt:names[index]+' test'}))};
    let blocked=[];
    const room={conversation_id:roomId,title:'Mock 배치 검증',version:0,messages:[],created_at:'2026-12-20T00:00:00Z'};
    let generationRequests=0;
    await page.route('**/*',async(route)=>{
      const url=new URL(route.request().url());
      if(url.origin!==base){await route.abort();return;}
      if(!url.pathname.startsWith('/api/')){await route.continue();return;}
      let data;
      const pathname=url.pathname.slice(4),method=route.request().method();
      if(pathname==='/health')data={status:'ok',storage:'memory'};
      else if(pathname.endsWith('/court/usage'))data={groups:[],timezone:'UTC',offices:ids.map(office_id=>({office_id,account_scope:'personal:mock:configured',block:blocked.includes(office_id)?{reason:'quota_exhausted',reset_at:null}:null,recovery_check_supported:false}))};
      else if(pathname==='/usage')data={groups:[],timezone:'UTC'};
      else if(pathname.endsWith('/court/plan'))data={config_version:config.version,ai_count:config.execution_order.length,generation_calls:config.execution_order.length,minimum_http_calls:0};
      else if(pathname.endsWith('/court')){if(method==='PUT')config={...route.request().postDataJSON(),version:config.version+1};data=config;}
      else if(pathname.includes('/return')){const returned=route.request().postDataJSON().recovery_confirmed;if(returned)blocked=[];data={returned,message:returned?'사용자 확인으로 복귀':'공식 화면에서 회복 확인 필요'};}
      else if(pathname.includes('/meetings')){generationRequests++;await route.abort();return;}
      else if(pathname==='/conversations'&&method==='GET')data={items:[{...room,message_count:0}],limit:20,offset:0};
      else data=room;
      await route.fulfill({json:data});
    });
    async function open(){await page.goto(base+'/?conversation='+roomId);await page.waitForFunction(()=>!document.querySelector('#royal-prompt')?.disabled);}
    async function geometry(label) {
      const data=await page.evaluate(()=>{
        const rect=element=>{const r=element.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom};};
        return {actors:[...document.querySelectorAll('.court-actor')].map(element=>({id:element.dataset.office,presence:element.dataset.presence,...rect(element),sprite:rect(element.querySelector('svg'))})),
          king:rect(document.querySelector('.king-seat svg')),room:rect(document.querySelector('.room-frame')),
          scroll:[document.documentElement.scrollWidth,document.documentElement.scrollHeight],
          command:rect(document.querySelector('.royal-command'))};
      });
      assert.equal(data.actors.length,10,label);
      assert.deepEqual(data.scroll,[width,height],label+' page overflow');
      for(const actor of data.actors) {
        assert.equal(actor.sprite.width,height>900?96:48,label+' official scale');
        assert.equal(actor.sprite.height,height>900?120:60,label+' official scale');
        assert(actor.x>=0&&actor.right<=width&&actor.y>=0&&actor.bottom<=data.command.y,label+' clipped '+actor.id);
      }
      const overlap=(a,b)=>Math.min(a.right,b.right)-Math.max(a.x,b.x)>.5&&Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y)>.5;
      for(let i=0;i<data.actors.length;i++)for(let j=i+1;j<data.actors.length;j++)assert(!overlap(data.actors[i],data.actors[j]),label+' overlap '+data.actors[i].id+'/'+data.actors[j].id);
      for(const actor of data.actors)assert(!overlap(actor,data.king),label+' overlaps king '+actor.id);
      assert.equal(data.king.width,height>900?96:64,'king original width');
      assert.equal(data.king.height,height>900?120:80,'king original height');
      assert(Math.abs(data.king.x+data.king.width/2-(data.room.x+data.room.width/2))<.1,'king stays centered on throne');
      report.push({width,height,label,geometry:data});
    }
    await open();await geometry('all-outside');
    await page.screenshot({path:path.join(output,`court-waiting-${width}.png`)});
    config.execution_order=[...ids];await open();await geometry('all-inside');
    await page.screenshot({path:path.join(output,`court-participation-${width}.png`)});
    config.execution_order=['yeonguijeong','gongjo'];await open();await geometry('selective');
    blocked=['yeonguijeong'];await open();await geometry('quota-departure');
    assert.equal(await page.locator('[data-office="yeonguijeong"]').getAttribute('data-presence'),'outside');
    await page.getByRole('button',{name:'영의정',exact:true}).click();
    const drawer=page.getByRole('dialog',{name:'영의정 설정'});
    await drawer.getByRole('button',{name:'직접 복귀 요청'}).click();
    assert.equal(blocked.length,1,'unconfirmed return must not clear block');
    await drawer.getByRole('checkbox',{name:'공식 화면에서 한도 회복을 확인했습니다'}).check();
    await drawer.getByRole('button',{name:'직접 복귀 요청'}).click();
    await page.waitForFunction(()=>document.querySelector('[data-office="yeonguijeong"]').dataset.presence==='inside');
    await drawer.getByRole('button',{name:'영의정 설정 닫기'}).click();
    await geometry('manual-return');
    await page.getByRole('button',{name:'사용량 관리',exact:true}).click();
    await page.getByText('기록된 실제 AI 호출이 없습니다.').waitFor();
    await page.screenshot({path:path.join(output,`court-usage-${width}.png`)});
    // Advance the browser's own RAF clock deterministically; no live backend.
    await page.emulateMedia({reducedMotion:'no-preference'});
    await page.clock.install();config.execution_order=[...ids];await open();
    let movingSamples=0;
    async function sampleMotion(){
      for(let tick=0;tick<18;tick++){
        await page.clock.runFor(100);
        const sample=await page.evaluate(()=>{
          const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,right:r.right,bottom:r.bottom};};
          const actors=[...document.querySelectorAll('.court-actor svg')].map(rect),king=rect(document.querySelector('.king-seat svg'));
          return {actors,king,moving:document.querySelectorAll('[data-travelling="true"]').length};
        });
        movingSamples+=sample.moving;
        const overlap=(a,b)=>Math.min(a.right,b.right)-Math.max(a.x,b.x)>.5&&Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y)>.5;
        for(let a=0;a<sample.actors.length;a++){
          assert(!overlap(sample.actors[a],sample.king),`moving actor ${a} overlaps king at ${width}`);
          for(let b=a+1;b<sample.actors.length;b++)assert(!overlap(sample.actors[a],sample.actors[b]),`moving actors ${a}/${b} overlap at ${width}`);
        }
      }
    }
    for(let index=0;index<ids.length;index++){
      await page.getByRole('button',{name:names[index],exact:true}).click();
      const settings=page.getByRole('dialog',{name:names[index]+' 설정'});
      blocked=[ids[index]];
      await settings.getByRole('button',{name:'저장된 한도 상태 확인'}).click();
      await page.waitForFunction(id=>document.querySelector(`[data-office="${id}"]`).dataset.presence==='outside',ids[index]);
      await settings.getByRole('button',{name:names[index]+' 설정 닫기'}).click();
      await sampleMotion();
      await page.getByRole('button',{name:names[index],exact:true}).click();
      await settings.getByRole('checkbox',{name:'공식 화면에서 한도 회복을 확인했습니다'}).check();
      await settings.getByRole('button',{name:'직접 복귀 요청'}).click();
      await page.waitForFunction(id=>document.querySelector(`[data-office="${id}"]`).dataset.presence==='inside',ids[index]);
      await settings.getByRole('button',{name:names[index]+' 설정 닫기'}).click();
      await sampleMotion();
    }
    assert(movingSamples>0,'non-reduced animation must actually move');
    report.push({width,height,label:'animated-departure-and-return',officials:10,samples:360,movingSamples});
    assert.equal(generationRequests,0,'UI management must not generate');
    assert.deepEqual(errors,[],'browser errors');
    await page.close();
  }
  await writeFile(path.join(output,'court-layout-verification.json'),JSON.stringify(report,null,2));
  console.log('PASS: 2 viewports × 5 layouts + 720 motion samples; 1.5x officials, unchanged king/throne, collision-free departure/return for all 10 officials, no AI requests.');
} finally {await browser.close();await new Promise(resolve=>server.close(resolve));}
