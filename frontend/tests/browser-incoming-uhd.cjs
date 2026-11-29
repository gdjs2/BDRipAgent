// Fixture-backed browser checks; native metadata checks live in pytest.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {launchBrowser} = require('./browser-engine.cjs');
(async () => {
  const base = 'http://127.0.0.1:4183';
  const server = spawn('npm', ['run','preview','--','--host','127.0.0.1','--port','4183','--strictPort'], {stdio:'pipe',detached:true});
  const browser = await launchBrowser({headless:true,args:['--no-sandbox']});
  try {
    for(let i=0;i<100;i++){try{if((await fetch(base)).ok)break;}catch{} await new Promise(r=>setTimeout(r,100));}
    const page = await browser.newPage({viewport:{width:1360,height:1000}});
    const errors=[]; page.on('pageerror',e=>errors.push(e.message));
    const file=(name,used=false)=>({name,path:name,kind:'file',size:1000,modified_at:1700000000,version:'a'.repeat(64),can_delete:!used,reason:used?'Used by retained jobs.':null,jobs:used?[{id:'uhd',title:'UHD example',state:'COMPLETE'}]:[]});
    let entries=[file('Unused.mkv'),file('Protected.mkv',true),{...file('Nested folder'),kind:'directory',can_delete:false}];
    const job={id:'uhd',title:'UHD example',year:2026,source_path:'Protected.mkv',analysis_profile:'x265-uhd',state:'WAITING_FOR_ENCODE_SELECTION',analysis:{workflow:'uhd',video:{width:3840,height:2160,side_data_list:[{side_data_type:'DOVI configuration record',dv_profile:7}]}},tasks:[],tracks:[],artifacts:[],validation:{},screenshot_policy:{},encode_config:null};
    let submitted, deleted;
    await page.route('**/api/**',async route=>{
      const request=route.request(), url=new URL(request.url()), path=url.pathname;
      let body=[];
      if(path.endsWith('/events')||path.endsWith('/agent-events')) return route.fulfill({status:200,contentType:'text/event-stream',body:': fixture\n\n'});
      if(path==='/api/config') body={profiles:{'x265-uhd':{workflow:'uhd',codec:'x265',encoder:'x265_10bit',bit_depth:10,preset:''}},screenshots:{},stages:[]};
      else if(path==='/api/incoming') body={path:url.searchParams.get('path')||'',entries:url.searchParams.get('path')?[]:entries};
      else if(path==='/api/incoming/files') {
        deleted=request.postDataJSON(); entries=entries.filter(e=>e.path!==deleted.path); body={deleted:true,path:deleted.path};
      }
      else if(path==='/api/jobs/uhd/uhd-encode-selection') {
        submitted=request.postDataJSON(); job.encode_config={data:{...submitted,profile_snapshot:{preset:submitted.preset}}};job.state='ENCODING'; body=job;
      }
      else if(path==='/api/jobs/uhd') body=job;
      else if(path==='/api/queue') body={paused:false,running:[],queued:[],max_encoding_tasks:1,max_other_tasks:3,running_encoding_tasks:0,running_other_tasks:0,effective_encoding_limit:1,effective_other_limit:3};
      return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(body)});
    });
    await page.goto(base+'/incoming');
    await page.getByRole('heading',{name:'Incoming directory',exact:true}).waitFor();
    assert.equal(await page.getByRole('button',{name:'Delete Protected.mkv',exact:true}).isDisabled(),true);
    await page.getByRole('button',{name:'Delete Unused.mkv',exact:true}).click();
    await page.getByRole('dialog').waitFor();
    await page.getByRole('button',{name:'Keep file',exact:true}).click();
    assert.equal(deleted,undefined);
    await page.getByRole('button',{name:'Delete Unused.mkv',exact:true}).click();
    await page.getByRole('button',{name:'Delete permanently',exact:true}).click();
    await page.getByRole('button',{name:'Delete Unused.mkv',exact:true}).waitFor({state:'hidden'});
    assert.deepEqual(deleted,{path:'Unused.mkv',version:'a'.repeat(64),confirm:'Unused.mkv'});
    await page.getByRole('button',{name:/Nested folder/}).click();
    await page.getByRole('heading',{name:'No files here'}).waitFor();
    await page.locator('.incoming-breadcrumbs').getByRole('button',{name:'Incoming',exact:true}).click();
    await page.setViewportSize({width:390,height:844});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await page.goto(base+'/jobs/uhd/crf');
    await page.getByRole('heading',{name:'4K encoding settings',exact:true}).waitFor();
    assert.equal(await page.getByLabel('UHD encoder preset').inputValue(),'');
    assert.equal(await page.getByLabel('UHD encoding target').inputValue(),'');
    const confirm=page.getByRole('button',{name:'Confirm UHD settings & queue encode',exact:true});
    await page.getByLabel('UHD encoder preset').selectOption('slow');
    await page.getByLabel('UHD encoding target').fill('21.5');
    assert.equal(await confirm.isDisabled(),true);
    await page.getByRole('checkbox',{name:'Use Profile 8.1 base-layer output for this job',exact:true}).check();
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await confirm.click();
    await page.getByText('Encoding settings saved.',{exact:false}).waitFor();
    assert.deepEqual(submitted,{preset:'slow',tune:null,extra_options:'',rate_control:'crf',crf:21.5,dolby_vision_policy:'profile_81_base_layer'});
    assert.deepEqual(errors,[]);
    console.log('PASS: incoming browse, protected files, confirmed deletion, UHD explicit settings, Profile 7 consent, mobile layout.');
  } finally {await browser.close();try{process.kill(-server.pid,'SIGTERM');}catch{}}
})().catch(error=>{console.error(error);process.exitCode=1;});
