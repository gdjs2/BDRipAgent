// Isolated slow HTTP uploads and archive UI fixtures; never run against live jobs.
const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {createServer}=require('node:http');
const {mkdirSync}=require('node:fs');
const {launchBrowser}=require('./browser-engine.cjs');

(async()=>{
 const output=process.env.UI_SCREENSHOT_DIR||'/tmp/transfer-ui';mkdirSync(output,{recursive:true});
 const entries=[];let aborted=0,received=0,generateArchives=false;
 const uploads=createServer(async(request,response)=>{
  if(request.url==='/api/artifacts/zip'){response.writeHead(200,{'Content-Type':'application/zip','Content-Disposition':'attachment; filename="Movie.artifacts.zip"'});response.end(Buffer.from('504b0506000000000000000000000000000000000000','hex'));return;}
  if(!request.url.startsWith('/api/incoming/upload')){response.writeHead(404);response.end();return;}
  const filename=new URL(request.url,'http://fixture').searchParams.get('filename');
  let bytes=0;
  try{
   for await(const chunk of request){bytes+=chunk.length;await new Promise(resolve=>setTimeout(resolve,filename==='Cancel.mkv'?30:2));}
   received=bytes;entries.push({name:filename,path:filename,size:bytes,kind:'file',modified_at:1700000000,version:'a'.repeat(64),jobs:[],can_delete:true});
   await new Promise(resolve=>setTimeout(resolve,300));
   response.writeHead(201,{'Content-Type':'application/json'});response.end(JSON.stringify({path:filename,size:bytes,uploaded:true}));
  }catch{aborted++;response.destroy();}
 });
 await new Promise(resolve=>uploads.listen(8000,resolve));
 const server=spawn('npm',['run','preview','--','--host','127.0.0.1','--port','4196','--strictPort'],{stdio:'pipe',detached:true});
 const browser=await launchBrowser({headless:true,args:['--no-sandbox']});
 try{
  const base='http://127.0.0.1:4196';for(let i=0;i<100;i++){try{if((await fetch(base)).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};});
  const task={id:'archive-task',type:'archive_artifacts',lane:'artifacts',stage:'ARCHIVING_ARTIFACTS',created_at:'2026-11-28T00:00:00Z',status:'RUNNING',progress:42,progress_detail:{phase:'Preparing artifact ZIP download',completed_bytes:42000000,total_bytes:100000000},attempt:1};
  const job={id:'archive',title:'Complete release',source_path:'Movie.mkv',state:'COMPLETE',analysis_profile:'x264-live',analysis:{release_result:{bundle_path:'20261128-000000 [ART] Movie-WiKi',artifacts:[],warnings:[],task_id:'release-task'}},tracks:[],artifacts:[],tasks:[task],screenshot_policy:{},validation:{},track_analysis_complete:true};
  await page.route('**/api/**',async route=>{
   const request=route.request(),path=new URL(request.url()).pathname;let body=[];
   if(path==='/api/incoming/upload')return route.continue();
   if(path==='/api/config')body={profiles:{'x264-live':{codec:'x264'}},stages:[],screenshots:{}};
   else if(path==='/api/system/settings'){
    if(request.method()==='PATCH')generateArchives=request.postDataJSON().generate_artifact_archives;
    body={generate_artifact_archives:generateArchives};
   }
   else if(path==='/api/incoming')body={path:'',entries,upload_max_bytes:256*1024**3};
   else if(path==='/api/queue')body={paused:false,running:[],queued:[],max_encoding_tasks:1,max_other_tasks:3,effective_encoding_limit:1,effective_other_limit:3,running_encoding_tasks:0,running_other_tasks:0};
   else if(path==='/api/jobs/archive')body=job;
   else if(path==='/api/tasks/archive-task/retry'){task.status='RUNNING';task.error_message=undefined;body={};}
   else if(path==='/api/artifacts/zip')return route.continue();
   await route.fulfill({contentType:'application/json',body:JSON.stringify(body)});
  });
  await page.goto(base+'/incoming');await page.getByRole('heading',{name:'Upload videos',exact:true}).waitFor();
  const input=page.getByLabel('Video files',{exact:true});
  await input.setInputFiles({name:'NotSupported.mp4',mimeType:'video/mp4',buffer:Buffer.from('not supported')});
  assert.equal(await page.getByRole('button',{name:'Upload videos',exact:true}).isDisabled(),true);
  await input.setInputFiles({name:'Cancel.mkv',mimeType:'video/x-matroska',buffer:Buffer.alloc(32*1024*1024,1)});
  await page.getByRole('button',{name:'Upload videos',exact:true}).click();
  await page.waitForFunction(()=>{const bar=document.querySelector('progress[aria-label="Video upload progress"]');return bar&&bar.value>0&&bar.value<100;});
  assert.match(await page.locator('.transfer-stats').innerText(),/\/s/);
  await page.screenshot({path:output+'/incoming-upload-desktop.png',fullPage:true});
  await page.setViewportSize({width:390,height:1000});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await page.screenshot({path:output+'/incoming-upload-mobile.png',fullPage:true});
  await page.getByRole('button',{name:'Cancel upload',exact:true}).click();
  await page.getByText(/Upload cancelled\. Completed files remain available/).waitFor();
  assert.equal(entries.length,0);
  const data=Buffer.alloc(1024*1024,2);
  await input.setInputFiles({name:'Uploaded.mkv',mimeType:'video/x-matroska',buffer:data});
  await page.getByRole('button',{name:'Upload videos',exact:true}).click();
  await page.getByText('1 video uploaded',{exact:true}).waitFor();
  assert.equal(received,data.length);
  assert.equal(entries.length,1);
  assert.match(await page.getByRole('link',{name:'Uploaded.mkv · New movie job →',exact:true}).getAttribute('href'),/source=Uploaded.mkv/);
  await page.goto(base+'/jobs/archive/artifacts');
  await page.getByRole('heading',{name:'Download artifact directory',exact:true}).waitFor();
  await page.getByText(/Artifact ZIP generation is off/).waitFor();
  assert.equal(await page.getByRole('progressbar',{name:'Artifact archive progress'}).count(),0);
  await page.locator('.artifact-archive').getByRole('link',{name:'System settings',exact:true}).click();
  const setting=page.getByRole('checkbox',{name:'Generate artifact ZIP downloads automatically',exact:true});
  await setting.waitFor();assert.equal(await setting.isChecked(),false);
  await setting.check();await page.getByText('Automatic ZIP generation is on.',{exact:true}).waitFor();
  await page.reload();await page.getByText('Automatic ZIP generation is on.',{exact:true}).waitFor();
  assert.equal(await page.getByRole('checkbox',{name:'Generate artifact ZIP downloads automatically',exact:true}).isChecked(),true);
  for(const width of [1440,390,320]){await page.setViewportSize({width,height:1000});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);}
  await page.goto(base+'/jobs/archive/artifacts');
  assert.equal(await page.getByRole('progressbar',{name:'Artifact archive progress'}).getAttribute('value'),'42');
  task.status='FAILED';task.error_message='Not enough free artifact storage';
  await page.getByText('Not enough free artifact storage',{exact:true}).waitFor();
  await page.getByRole('button',{name:'Retry archive preparation',exact:true}).click();
  await page.getByRole('progressbar',{name:'Artifact archive progress'}).waitFor();
  task.status='SUCCEEDED';
  job.artifacts=[{id:'zip',artifact_type:'RELEASE_ARCHIVE',path:'20261128-000000 [ART] Movie-WiKi/Movie.artifacts.zip',storage:'artifacts',size:123456789,info:{}}];
  job.analysis.release_result.artifacts=[{kind:'RELEASE_ARCHIVE',path:job.artifacts[0].path,storage:'artifacts'}];
  const link=page.getByRole('link',{name:/Download artifact directory \(ZIP/});await link.waitFor();
  for(const width of [1440,390,320]){await page.setViewportSize({width,height:1000});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);await page.screenshot({path:`${output}/artifact-download-${width}.png`,fullPage:true});}
  const downloaded=page.waitForEvent('download');await link.click();assert.equal((await downloaded).suggestedFilename(),'Movie.artifacts.zip');
  await page.getByRole('link',{name:/System settings/}).first().click();
  await page.getByRole('checkbox',{name:'Generate artifact ZIP downloads automatically',exact:true}).uncheck();
  await page.getByText('Automatic ZIP generation is off.',{exact:true}).waitFor();
  await page.goto(base+'/jobs/archive/artifacts');await page.getByRole('link',{name:/Download artifact directory \(ZIP/}).waitFor();
  assert.deepEqual(errors,[]);
  console.log('PASS: upload percentage/bytes/speed, cancellation, completed sources, opt-in ZIP setting persistence, archive progress/retry/download, existing ZIPs while disabled, and desktop/mobile layouts.');
 }finally{await browser.close();try{process.kill(-server.pid,'SIGTERM');}catch{}uploads.closeAllConnections();await new Promise(resolve=>uploads.close(resolve));}
})().catch(error=>{console.error(error);process.exitCode=1;});
