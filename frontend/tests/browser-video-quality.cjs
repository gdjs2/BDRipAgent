// Real browser coverage with isolated API fixtures; no production jobs are changed.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {mkdirSync} = require('node:fs');
const {launchBrowser} = require('./browser-engine.cjs');
(async () => {
  const base = 'http://127.0.0.1:4192';
  const server = spawn('npm', ['run','preview','--','--host','127.0.0.1','--port','4192','--strictPort'], {stdio:'pipe',detached:true});
  const browser = await launchBrowser({headless:true,args:['--no-sandbox']});
  const output = process.env.UI_SCREENSHOT_DIR || '/tmp/video-quality-ui'; mkdirSync(output,{recursive:true});
  try {
    for(let i=0;i<100;i++){try{if((await fetch(base)).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
    const task = {id:'quality-task',type:'measure_quality',lane:'quality',stage:'MEASURING_QUALITY',status:'QUEUED',progress:0,progress_detail:{},created_at:'2026-09-25T09:00:00Z',command_json:[]};
    const profile={codec:'x265',encoder:'x265_10bit',bit_depth:10,preset:'slower',tune:'',crf_min:10,crf_max:26,extra_options:''};
    const job={id:'movie',title:'The Night Train',year:2026,source_path:'The.Night.Train.mkv',state:'COMPLETE',analysis_profile:'x265-live',analysis:{},validation:{valid:true,metrics:{}},artifacts:[],tasks:[{...task,id:'encode',type:'encode',status:'SUCCEEDED',created_at:'2026-09-24T09:00:00Z'}],tracks:[],screenshot_policy:{},quality:{available:true,task:null,result:null},encode_config:{data:{codec:'x265',profile:'x265-live',rate_control:'crf',crf:18,profile_snapshot:profile}}};
    let requests=0;
    const page=await browser.newPage({viewport:{width:1360,height:1100}}),errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.route('**/api/**',async route=>{
      const path=new URL(route.request().url()).pathname;
      if(path.endsWith('/events')) return route.fulfill({status:200,contentType:'text/event-stream',body:':fixture\n\n'});
      let body=[];
      if(path==='/api/config') body={profiles:{'x265-live':profile},screenshots:{},stages:[]};
      if(path==='/api/queue') body={running:[],queued:[],paused:false,max_encoding_tasks:1,max_crf_tasks:1,max_other_tasks:3};
      if(path==='/api/jobs/movie') body=job;
      if(path==='/api/jobs/movie/encoder-info') body={filename:'Movie.encoder.txt',text:'x265 [info]: frame I: Avg QP: 18.3',sizes:{encoded_bytes:4e9,source_bytes:2e10,percent_of_source:20,encoding_skipped:false}};
      if(path==='/api/jobs/movie/quality') {requests++;job.quality.task=task;body=task;}
      if(path==='/api/system/cpu') body={available:false,percent:null,cores:[],logical_cores:0};
      return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(body)});
    });
    await page.goto(base+'/jobs/movie/encode');
    const panel=page.getByRole('region',{name:'Video quality metrics'});
    await panel.getByRole('button',{name:'Measure quality',exact:true}).click();
    await panel.getByText(/Quality measurement queued/).waitFor(); assert.equal(requests,1);
    task.status='RUNNING';task.progress=42;task.progress_detail={phase:'Measuring VMAF and XPSNR',measured_frames:420,total_frames:1000};
    await page.reload();await panel.getByRole('progressbar').waitFor();
    assert.equal(await panel.getByRole('progressbar').getAttribute('value'),'42');
    await panel.getByText('420 / 1,000 frames',{exact:true}).waitFor();
    task.status='FAILED';task.error_message='Quality tool was interrupted';
    await page.reload();await panel.getByRole('button',{name:'Retry quality measurement'}).waitFor();
    await panel.getByText(/Your encode is retained/).waitFor();
    task.status='SUCCEEDED';task.progress=100;
    job.quality.result={frames:172800,width:1920,height:800,pixel_format:'yuv420p10le',model:'vmaf_v0.6.1',ffmpeg:'FFmpeg 8.0.1 · libvmaf 3.0.0',vmaf:{mean:96.82,p5:93.65,minimum:81.24},xpsnr:{minimum:43.72,channels:{y:43.72,u:46.12,v:'inf'}}};
    await page.reload();await panel.getByText('96.82',{exact:true}).waitFor();
    await panel.getByText('∞ dB',{exact:true}).waitFor();
    await panel.scrollIntoViewIfNeeded();
    await page.screenshot({path:output+'/quality-desktop.png',fullPage:true});
    await page.setViewportSize({width:390,height:844});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await page.screenshot({path:output+'/quality-mobile.png',fullPage:true});
    job.quality.result.warning="VMAF's standard model is trained for SDR. This HDR score is informational; no tone mapping was applied.";
    await page.reload();await panel.getByText(/This HDR score is informational/).waitFor();
    assert.deepEqual(errors,[]);
    console.log('PASS: quality queue, frame progress, failure retry, VMAF/XPSNR scores, infinity, HDR context and mobile layout.');
  } finally {await browser.close();try{process.kill(-server.pid,'SIGTERM');}catch{}}
})().catch(error=>{console.error(error);process.exitCode=1;});
