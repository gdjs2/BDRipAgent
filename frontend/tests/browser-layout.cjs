// Every route, with deterministic data and no running backend required.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {mkdirSync, writeFileSync} = require('node:fs');
const {devices} = require('playwright');
const {launchBrowser} = require('./browser-engine.cjs');

(async () => {
  const base = 'http://127.0.0.1:4198';
  const output = process.env.UI_SCREENSHOT_DIR || '/tmp/browser-layout';
  mkdirSync(output, {recursive:true});
  const server = spawn('npm', ['run','preview','--','--host','127.0.0.1','--port','4198','--strictPort'], {stdio:'pipe',detached:true});
  const browser = await launchBrowser({headless:true});
  const report = [];
  const profile = {codec:'x265',encoder:'x265_10bit',bit_depth:10,preset:'slower',crf_min:0,crf_max:51};
  const policy = {strategy:'local',decoder:'cpu',count:7,representative:4,encode_challenging:3,min_spacing_seconds:30,best_count:30};
  const video = {codec:'hevc',bit_depth:10,width:1920,height:1080,fps:'24/1',duration:7200,bit_rate:24000000};
  const track = (id,kind) => ({track_id:id,kind,info:{source_order:id,extractable:true,language:'en',name:kind==='audio'?'English DTS-HD Master Audio 5.1':'English PGS',codec:kind==='audio'?'DTS-HD MA':'PGS',default:true,forced:false,hearing_impaired:false,visual_impaired:false,commentary:false}});
  const job = {id:'sdr',title:'Safari layout review',year:2026,source_path:'Incoming/Long.Movie.Title.2026.BluRay.Remux.mkv',source_size:2e10,source_mtime_ns:'1',analysis_profile:'x265-live',state:'WAITING_FOR_ENCODE_SELECTION',analysis:{video,crop:{top:0,bottom:0,left:0,right:0}},validation:{},tasks:[],tracks:[track(1,'audio'),track(2,'subtitles')],artifacts:[],screenshot_policy:policy,track_analysis_complete:true,tracks_editable:true,original_languages:[{code:'en',name:'English'}],crf:{data:{profile_snapshot:profile,samples:[{crf:13,bitrate_kbps:18000,average_qp:18},{crf:20,bitrate_kbps:7000,average_qp:26}]}}};
  const done = {...job,id:'done',state:'COMPLETE',track_selection:{audio_track_ids:[1],subtitle_track_ids:[2]},artifacts:[{id:'final',artifact_type:'FINAL_MKV',path:'Safari.Layout.Review.2026.1080p.BluRay.x265.10bit.DTS-WiKi.mkv',storage:'completed',size:4e9},{id:'release',artifact_type:'RELEASE_MEDIA',path:'Release/Safari.Layout.Review.2026.1080p.BluRay.x265.10bit.DTS-WiKi.mkv',storage:'artifacts',size:4e9}],encode_config:{data:{profile:'x265-live',codec:'x265',rate_control:'crf',crf:20,profile_snapshot:profile}}};
  const uhd = {...job,id:'uhd',analysis_profile:'x265-uhd',analysis:{...job.analysis,workflow:'uhd',hdr_label:'DV.HDR',video:{...video,width:3840,height:2160,color_transfer:'smpte2084',side_data_list:[{side_data_type:'DOVI configuration record',dv_profile:7}]}},crf:null};
  const releaseQueued = {...done,id:'release-queued',title:'Silent Friend',source_path:'Silent Friend_t00.mkv',imdb_id:'tt27811632',analysis_profile:'x264-live',state:'GENERATING_RELEASE',tasks:[{id:'generate-release',type:'generate_release',status:'QUEUED',created_at:'2026-11-27T00:00:00Z',attempt:1,progress:0,progress_detail:{}}]};
  const jobs = [job,done,uhd,releaseQueued];
  const prompts = ['subtitle_cleanup','subtitle_alignment','subtitle_discovery','subtitle_classification','track_review','screenshot_selection'].map(key=>({key,title:key.replaceAll('_',' '),description:'Review supplied movie evidence.',text:'Review supplied evidence carefully.\n保持译名一致。',default_text:'Review supplied evidence carefully.',revision:0,customized:false}));
  try {
    for(let i=0;i<100;i++){try{if((await fetch(base)).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
    const routes = [['login','/'],['dashboard','/'],['new','/new'],['incoming','/incoming'],['queue','/queue'],['agent','/agent'],['prompts','/agent/prompts'],...['','tracks','crf','encode','screenshots','release','artifacts'].map(tab=>[tab||'overview',`/jobs/${tab==='artifacts'?'done':'sdr'}/${tab}`]),['uhd','/jobs/uhd/crf'],['release-queued','/jobs/release-queued/']];
    for(const [size,options] of [['desktop',{viewport:{width:1440,height:1000}}],['tablet',{viewport:{width:834,height:1112}}],['iphone',devices['iPhone 13']],['narrow',devices['iPhone SE']]]) {
      const context = await browser.newContext({
        ...options,
        // Firefox supports the device viewport/UA but not mobile-mode emulation.
        ...(process.env.BROWSER_ENGINE === 'firefox' ? {isMobile: undefined} : {}),
        colorScheme:'light',
      });
      // Fixture event streams stay open without a real server or routing/reload races.
      await context.addInitScript(()=>{window.EventSource=class extends EventTarget {close(){}};});
      let authenticated = false;
      await context.route('**/api/**',async route=>{
        const request=route.request(), path=new URL(request.url()).pathname;
        assert.equal(request.method(),'GET',`Layout checks must not mutate data: ${path}`);
        if(!authenticated)return route.fulfill({status:401,contentType:'application/json',body:'{"detail":"Authentication required"}'});
        let body=[];
        if(path==='/api/config')body={profiles:{'x265-live':profile,'x264-live':{...profile,codec:'x264',encoder:'x264',bit_depth:8},'x265-uhd':{...profile,workflow:'uhd',preset:''}},screenshots:policy,stages:['NEW','ANALYZING_SOURCE','WAITING_FOR_ENCODE_SELECTION','ENCODING','COMPLETE']};
        else if(path==='/api/jobs')body=jobs;
        else if(path==='/api/sources')body=[{path:job.source_path,size:2e10}];
        else if(path==='/api/incoming')body={path:'',entries:[{name:'Long.Movie.Title.2026.BluRay.Remux.mkv',path:job.source_path,kind:'file',size:2e10,modified_at:1700000000,can_delete:true,jobs:[],version:'a'.repeat(64)}]};
        else if(path==='/api/queue')body={running:[],queued:[],paused:false,max_encoding_tasks:1,max_crf_tasks:1,max_other_tasks:3,effective_encoding_limit:1,effective_crf_limit:1,effective_other_limit:3,running_encoding_tasks:0,running_crf_tasks:0,running_other_tasks:0};
        else if(path==='/api/agent/prompts')body=prompts;
        else if(path==='/api/agent/history')body={events:[],cursor:0,has_more:false};
        else if(path==='/api/system/cpu')body={available:false,percent:null,cores:[],logical_cores:0};
        else if(path.endsWith('/screenshots'))body={candidates:0,shortlisted:0,recommended:0,final:0,items:[]};
        else if(path.endsWith('/encoder-info'))body={filename:'encoder.txt',text:'x265 [info]: Main 10 profile',sizes:{encoded_bytes:4e9,source_bytes:2e10,percent_of_source:20,encoding_skipped:false}};
        else if(/^\/api\/jobs\/[^/]+$/.test(path))body=jobs.find(value=>value.id===path.split('/').at(-1));
        await route.fulfill({contentType:'application/json',body:JSON.stringify(body)});
      });
      for(const [name,path] of routes) {
        // A new document avoids treating cancelled requests from the previous page
        // as WebKit CORS errors while preserving the same browser context.
        const page=await context.newPage(),errors=[];
        page.on('pageerror',error=>errors.push(error.message));
        await page.goto(base+path);
        await page.locator(name==='login'?'.login h1':'main h1').waitFor();
        if(name==='tracks')await page.getByRole('button',{name:'Details & edit',exact:true}).first().click();
        if(name==='incoming')await page.getByRole('button',{name:/^Delete .*\.mkv$/}).click();
        if(name==='new')await page.getByRole('combobox',{name:'Analysis & encode profile',exact:true}).selectOption('x265-uhd');
        if(name==='uhd')await page.getByText('Advanced encoding options',{exact:true}).click();
        if(name==='release-queued')await page.getByText('Waiting for a release-generation slot · One release at a time',{exact:true}).waitFor();
        await page.evaluate(()=>document.fonts.ready);
        const layout=await page.evaluate(()=>({
          width:document.documentElement.scrollWidth,viewport:innerWidth,
          clipped:[...document.querySelectorAll('select,input:not([type="checkbox"]):not([type="radio"]):not([type="range"]),textarea')].filter(el=>{const r=el.getBoundingClientRect();return r.width&&r.height&&(r.left<0||r.right>innerWidth+1||r.height<24);}).map(el=>el.outerHTML.slice(0,150)),
          smallControls:innerWidth<=700?[...document.querySelectorAll('input:not([type="checkbox"]):not([type="radio"]):not([type="range"]),select,textarea')].filter(el=>el.getBoundingClientRect().width&&parseFloat(getComputedStyle(el).fontSize)<16).map(el=>el.outerHTML.slice(0,150)):[],
          // A status explanation must not stretch the neighboring profile badge.
          stretchedBadges:[...document.querySelectorAll('header .job-status-badges > .badge')].filter(el=>el.getBoundingClientRect().height>document.querySelector('header .job-execution-status .badge').getBoundingClientRect().height+1).map(el=>({text:el.textContent,height:el.getBoundingClientRect().height})),
        }));
        await page.screenshot({path:`${output}/${size}-${name}.png`,fullPage:true});
        report.push({size,name,...layout,errors});
        authenticated=true;
        await page.close();
      }
      await context.close();
    }
    const failures=report.filter(item=>item.width>item.viewport||item.clipped.length||item.smallControls.length||item.stretchedBadges.length||item.errors.length);
    assert.deepEqual(failures,[]);
    console.log(`PASS: ${report.length} route/device checks, compact header badges, readable controls, no page overflow, and no script errors.`);
  } finally {
    writeFileSync(output+'/report.json',JSON.stringify(report,null,2));
    await browser.close();try{process.kill(-server.pid,'SIGTERM');}catch{}
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
