// Deterministic audio-upload UI regression; raw bytes go through real HTTP.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {createServer} = require('node:http');
const {mkdirSync} = require('node:fs');
const {launchBrowser} = require('./browser-engine.cjs');

(async () => {
  const base = 'http://127.0.0.1:4197';
  const output = process.env.UI_SCREENSHOT_DIR || '/tmp/audio-upload-ui';
  mkdirSync(output, {recursive:true});
  const flags = {default:false,forced:false,hearing_impaired:false,visual_impaired:false,commentary:false};
  const track = (id,language,extra={}) => ({track_id:id,kind:'audio',info:{...flags,codec:'FLAC',codec_id:'A_FLAC',language,name:'',suggested_name:language==='ja'?'Japanese FLAC 1.0':'Undetermined FLAC 1.0',channels:1,extractable:true,track_review:{schema_version:1,description:'Local evidence supports a commentary role.',confidence:'high',flag_explanation:'Reviewed local speech samples.'},...extra}});
  let job = {id:'fixture',title:'External audio review',source_path:'Movie.mkv',state:'ENCODING',analysis_profile:'x264-live',analysis:{track_review_version:1},track_analysis_complete:true,tracks_editable:true,tracks:[track(4,'en')],audio_uploads:[],tasks:[],artifacts:[],validation:{},screenshot_policy:{}};
  const received = [];
  const uploads = createServer(async (request,response) => {
    const chunks=[];
    for await(const chunk of request) chunks.push(chunk);
    const body=Buffer.concat(chunks);
    const filename=new URL(request.url,base).searchParams.get('filename');
    received.push({filename,body});
    const id=`upload-${received.length}`;
    job={...job,audio_uploads:[...job.audio_uploads,{id,filename,status:'UPLOADED',task_id:null}]};
    response.writeHead(201,{'Content-Type':'application/json'});
    response.end(JSON.stringify({upload_id:id,duplicate:false}));
  });
  await new Promise(resolve=>uploads.listen(8000,resolve));
  const server=spawn('npm',['run','preview','--','--host','127.0.0.1','--port','4197','--strictPort'],{stdio:'pipe',detached:true});
  const browser=await launchBrowser({headless:true,args:['--no-sandbox']});
  try {
    for(let i=0;i<100;i++){try{if((await fetch(base)).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
    const page=await browser.newPage({viewport:{width:1440,height:1000}}), errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};});
    let batches=0,selection;
    await page.route('**/api/**',async route=>{
      const request=route.request(),path=new URL(request.url()).pathname;
      let body=[];
      if(path==='/api/config')body={profiles:{'x264-live':{codec:'x264'}},stages:[],screenshots:{}};
      else if(path==='/api/queue')body={paused:false,running:[],queued:[],max_encoding_tasks:1,max_other_tasks:3,effective_encoding_limit:1,effective_other_limit:3,running_encoding_tasks:0,running_other_tasks:0};
      else if(path.endsWith('/audio/uploads')&&request.method()==='POST')return route.continue();
      else if(path.endsWith('/audio/review')){
        batches++;assert.equal(job.audio_uploads.length,2);
        job={...job,audio_uploads:job.audio_uploads.map(item=>({...item,status:'QUEUED',task_id:'review-1'}))};body={queued:true,task_id:'review-1'};
      } else if(path.endsWith('/cancel')){
        job={...job,audio_uploads:job.audio_uploads.map(item=>({...item,status:'CANCELLED'}))};body={};
      } else if(path.endsWith('/retry')){
        job={...job,audio_uploads:job.audio_uploads.map(item=>({...item,status:'RUNNING',task_id:'review-2'}))};body={};
      } else if(path.endsWith('/language'))body={code:'ja',language_name:'Japanese',track_name:'Japanese FLAC 1.0',base_name:'Japanese FLAC 1.0'};
      else if(path.endsWith('/tracks/selection')){
        selection=request.postDataJSON();
        job={...job,track_selection:{audio_track_ids:selection.audio_track_ids,subtitle_track_ids:[]},tracks:job.tracks.map(t=>({...t,info:{...t.info,...(selection.track_languages[t.track_id]?{language:selection.track_languages[t.track_id],language_override:selection.track_languages[t.track_id]}:{})}}))};body=job;
      } else if(path.endsWith('/audio/uploads/upload-1')&&request.method()==='DELETE'){
        job={...job,audio_uploads:job.audio_uploads.filter(item=>item.id!=='upload-1'),tracks:job.tracks.filter(t=>t.track_id!==1000000),track_selection:{audio_track_ids:[1000001],subtitle_track_ids:[]}};body=job;
      } else if(path==='/api/jobs/fixture')body=job;
      await route.fulfill({contentType:'application/json',body:JSON.stringify(body)});
    });
    await page.goto(base+'/jobs/fixture/tracks');
    await page.getByRole('heading',{name:'Choose your tracks'}).waitFor();
    await page.getByText('Add audio from files',{exact:false}).click();
    const input=page.getByLabel(/^Audio files/);
    await input.setInputFiles({name:'invalid.txt',mimeType:'text/plain',buffer:Buffer.from('invalid')});
    assert.equal(await page.getByRole('button',{name:'Upload & review audio',exact:true}).isDisabled(),true);
    const files=[{name:'Japanese.commentary.'+'long-title.'.repeat(8)+'wav',mimeType:'audio/wav',buffer:Buffer.from('RIFF audio fixture one')},{name:'Unknown-language.flac',mimeType:'audio/flac',buffer:Buffer.from('fLaC audio fixture two')}];
    await input.setInputFiles(files);
    await page.getByRole('button',{name:'Upload & review audio',exact:true}).click();
    await page.locator('.audio-upload').getByText('QUEUED',{exact:true}).first().waitFor();
    assert.equal(batches,1);
    assert.equal(received.length,2);
    files.forEach((file,index)=>{assert.equal(received[index].filename,file.name);assert.deepEqual(received[index].body,file.buffer);});
    assert.equal(await page.locator('.track-row').count(),1,'Audio stays quarantined until review succeeds');
    assert.equal(await page.locator('#include-track-4').isDisabled(),true);
    await page.getByRole('button',{name:'Cancel audio review',exact:true}).first().click();
    await page.locator('.audio-upload').getByText('CANCELLED',{exact:true}).first().waitFor();
    await page.getByRole('button',{name:'Retry audio review',exact:true}).first().click();
    await page.locator('.audio-upload').getByText('RUNNING',{exact:true}).first().waitFor();
    job={...job,audio_uploads:job.audio_uploads.map(item=>({...item,status:'SUCCEEDED'})),tracks:[...job.tracks,track(1000000,'ja',{origin:'upload',original_filename:files[0].name,audio_language_confident:true,commentary:true}),track(1000001,'und',{origin:'upload',original_filename:files[1].name,audio_language_confident:false,commentary:true})]};
    await page.locator('#include-track-1000000').waitFor();
    assert.equal(await page.locator('#include-track-1000000').isChecked(),false);
    await page.locator('#include-track-1000000').check();
    await page.locator('#include-track-1000001').check();
    assert.equal(await page.getByRole('button',{name:'Confirm tracks →',exact:true}).isDisabled(),true);
    await page.locator('#track-language-1000001').fill('jpn');
    await page.locator('#track-details-1000001').getByRole('button',{name:'Verify',exact:true}).click();
    await page.getByText('Verified: ja · Japanese',{exact:true}).waitFor();
    await page.getByRole('button',{name:'Confirm tracks →',exact:true}).click();
    await page.getByRole('button',{name:'Update track choices',exact:true}).waitFor();
    assert.deepEqual(selection.audio_track_ids,[1000000,1000001]);
    assert.equal(selection.track_flags['1000000'].commentary,true);
    assert.equal(selection.track_languages['1000001'],'ja');
    for(const width of [1440,390,320]){
      await page.setViewportSize({width,height:1000});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,`No overflow at ${width}px`);
      await page.screenshot({path:`${output}/audio-upload-${width}.png`,fullPage:true});
    }
    await page.getByRole('button',{name:'Remove audio upload',exact:true}).first().click();
    await page.getByRole('button',{name:'Confirm removal',exact:true}).click();
    await page.locator('#include-track-1000000').waitFor({state:'detached'});
    assert.equal(await page.locator('#include-track-1000001').isChecked(),true);
    assert.deepEqual(errors,[]);
    console.log('PASS: multiple raw audio uploads, agent quarantine, cancel/retry, reviewed flags, unknown language verification, selection, removal and desktop/mobile layout.');
  } finally {
    await browser.close();try{process.kill(-server.pid,'SIGTERM');}catch{}
    await new Promise(resolve=>uploads.close(resolve));
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
