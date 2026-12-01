// Poster selection fixtures never modify production jobs or contact movie providers.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {launchBrowser} = require('./browser-engine.cjs');

(async()=>{
  const base='http://127.0.0.1:4195';
  const server=spawn('npm',['run','preview','--','--host','127.0.0.1','--port','4195','--strictPort'],{stdio:'pipe',detached:true});
  const browser=await launchBrowser({headless:true,args:['--no-sandbox']});
  try {
    for(let i=0;i<100;i++){try{if((await fetch(base)).ok)break;}catch{}await new Promise(resolve=>setTimeout(resolve,100));}
    const a='https://m.media-amazon.com/images/M/MV5B111@._V1_.jpg';
    const b='https://m.media-amazon.com/images/M/MV5B222@._V1_.jpg';
    const c='https://m.media-amazon.com/images/M/MV5B333@._V1_.jpg';
    const d='https://img9.doubanio.com/view/photo/l/public/p111.jpg';
    const e='https://img3.doubanio.com/view/photo/l/public/p222.jpg';
    const body='◎片　　名　寂静的朋友\n\n用户手工修改的简介。\n[img]https://image.tmdb.org/t/p/original/still.jpg[/img]';
    const generatedBody='◎简介\n\nFresh PT-Gen description with a Douban poster suggestion.';
    let details={chinese_name:'寂静的朋友',source:'1080p Blu-ray AVC-GROUP',tracker:'https://tracker.example/announce',movie_description:`[img]${d}[/img]\n\n${body}`,extra_description:'',upload_screenshots:false};
    const searches={imdb:0,douban:0};let saveCount=0,failedProvider='',includeMetadata=false,defaultRequests=0;
    const job=()=>({id:'movie',title:'Silent Friend',year:2025,imdb_id:'tt27811632',...(includeMetadata?{imdb_metadata:{poster_url:a}}:{}),source_path:'Movie.mkv',state:'WAITING_FOR_RELEASE_DETAILS',analysis_profile:'x264-live',analysis:{release_details:details,release_naming:{request_id:'poster-fixture',source_url:'https://movie.douban.com/subject/26967871/',poster_url:d,description:`[img]${d}[/img]\n\n${body}`}},tasks:[],tracks:[],artifacts:[],validation:{},screenshot_policy:{}});
    const page=await browser.newPage({viewport:{width:1440,height:1100}}),errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.addInitScript(()=>{window.EventSource=class extends EventTarget {close(){}};});
    await page.route('**/api/**',async route=>{
      const request=route.request(),path=new URL(request.url()).pathname;let data=[];
      if(path==='/api/release/poster-image')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="150" height="220"><rect width="150" height="220" fill="gold"/></svg>'});
      if(path==='/api/config')data={profiles:{'x264-live':{codec:'x264'}},screenshots:{},stages:[]};
      else if(path==='/api/queue')data={paused:false,running:[],queued:[],max_encoding_tasks:1,max_other_tasks:3};
      else if(path==='/api/jobs/movie')data=job();
      else if(path==='/api/release/description/status')data={available:true};
      else if(path==='/api/jobs/movie/release/movie-ids')data={imdb_id:'tt27811632',tmdb_id:'123',douban_id:'26967871'};
      else if(path==='/api/jobs/movie/release/default-poster'){defaultRequests++;data={poster_url:a,imdb_id:'tt27811632'};}
      else if(path==='/api/jobs/movie/release/description')data={description:generatedBody,poster_url:d,source_url:'https://movie.douban.com/subject/26967871/',provider:'douban'};
      else if(path==='/api/jobs/movie/release/posters'){
        const input=request.postDataJSON();searches[input.provider]++;
        if(failedProvider===input.provider)return route.fulfill({status:502,contentType:'application/json',body:JSON.stringify({detail:`${input.provider} poster provider unavailable`})});
        const posters=input.provider==='douban'?[d,e]:input.page===1?[b,c]:[a,b];
        data={posters:posters.map((url,i)=>({url,thumbnail_url:url,label:`Poster version ${i+1}`})),provider:input.provider,source_url:input.url,page:input.page,has_more:input.provider==='imdb'&&input.page===0,warnings:[]};
      }else if(path==='/api/jobs/movie/release'){saveCount++;const {shared_revision,...saved}=request.postDataJSON();details=saved;data=job();}
      await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data)});
    });
    await page.goto(base+'/jobs/movie/release');
    const text=page.getByLabel('PT-Gen description (BBCode, optional)',{exact:true});
    const imdb=page.getByRole('region',{name:'IMDb posters',exact:true});
    const douban=page.getByRole('region',{name:'Douban posters',exact:true});
    const imdbButtons=imdb.getByRole('button',{name:/Select IMDb poster/});
    const doubanButtons=douban.getByRole('button',{name:/Select Douban poster/});
    const coverUrl=async selector=>new URL(await page.locator(selector).getAttribute('src'),base).searchParams.get('url');
    const currentCover=()=>coverUrl('.poster-current img');
    const headerCover=()=>coverUrl('.film-artwork img');
    await imdbButtons.nth(1).waitFor();await doubanButtons.nth(1).waitFor();
    await page.locator('.poster-current').getByText('IMDb default',{exact:true}).waitFor();
    assert.equal(defaultRequests,1,'Picker and artwork share one default-cover request when job metadata is missing');
    includeMetadata=true;
    assert.ok(searches.imdb>0&&searches.douban>0,'Both providers load independently');
    assert.equal(await text.inputValue(),body,'Legacy poster is removed from PT-Gen prose');
    assert.equal(await imdbButtons.nth(0).getAttribute('aria-pressed'),'true','The IMDb default is selected when no override exists');
    assert.equal(await doubanButtons.nth(0).getAttribute('aria-pressed'),'false','A legacy PT-Gen cover is not an explicit Douban selection');
    assert.equal(await currentCover(),a,'Legacy and naming Douban covers never replace the IMDb default');
    assert.equal(await headerCover(),a,'System artwork uses the same IMDb default');
    assert.equal(await page.locator('.poster-current').count(),1);
    assert.ok((await douban.locator('.poster-grid img').first().getAttribute('src')).startsWith('/api/release/poster-image?'));
    await page.waitForFunction(()=>[...document.querySelectorAll('.poster-grid img')].every(image=>image.naturalWidth>0));
    assert.equal(new URL(await douban.getByRole('link',{name:'Open Douban poster 2 at full size',exact:true}).getAttribute('href'),base).searchParams.get('url'),e);
    await text.fill(body+'\nAn edit made after searching.');
    await imdbButtons.nth(1).focus();await imdbButtons.nth(1).press('Enter');
    assert.equal(await text.inputValue(),body+'\nAn edit made after searching.','Poster changes preserve prose and inline images');
    assert.equal(await imdbButtons.nth(1).getAttribute('aria-pressed'),'true');
    await imdb.getByRole('button',{name:'Load more IMDb posters',exact:true}).click();
    await imdbButtons.nth(2).waitFor();assert.equal(await imdbButtons.count(),3,'Pagination removes duplicate posters');
    await doubanButtons.nth(1).focus();await doubanButtons.nth(1).press('Enter');
    assert.equal(await currentCover(),e,'Douban replaces the default only after an explicit user choice');
    assert.equal(await text.inputValue(),body+'\nAn edit made after searching.');
    await page.getByRole('button',{name:'Save details',exact:true}).click();
    await page.getByText('Release details saved.',{exact:true}).waitFor();assert.equal(saveCount,1);
    assert.equal(details.poster_url,e);assert.equal(details.movie_description,body+'\nAn edit made after searching.');
    assert.equal(await headerCover(),e,'Saved explicit selection updates system artwork');
    await page.reload();await imdbButtons.nth(1).waitFor();
    assert.equal(await doubanButtons.nth(1).getAttribute('aria-pressed'),'true','Saved explicit Douban selection survives reload');
    assert.equal(await currentCover(),e);assert.equal(await headerCover(),e);
    assert.equal(await text.inputValue(),details.movie_description);
    await page.getByRole('button',{name:'Generate PT-Gen Description',exact:true}).click();
    await page.getByRole('button',{name:'Replace movie description',exact:true}).click();
    assert.equal(await text.inputValue(),generatedBody);
    assert.equal(await currentCover(),e,'Applying a generated Douban description never overwrites the explicit poster');
    await page.getByRole('button',{name:'Save details',exact:true}).click();
    await page.getByText('Release details saved.',{exact:true}).waitFor();assert.equal(saveCount,2);
    assert.equal(details.poster_url,e);assert.equal(await headerCover(),e);
    failedProvider='douban';
    await douban.getByRole('button',{name:'Refresh',exact:true}).click();
    await douban.getByText('douban poster provider unavailable',{exact:true}).waitFor();
    assert.equal(await imdbButtons.count(),2,'Douban failure does not remove IMDb choices');
    assert.equal(await doubanButtons.nth(1).getAttribute('aria-pressed'),'true');
    failedProvider='';
    await douban.getByRole('button',{name:'Try again',exact:true}).click();await doubanButtons.nth(1).waitFor();
    if(process.env.UI_CAPTURE_DIRECTORY){
      const {mkdir}=require('node:fs/promises');
      const directory=process.env.UI_CAPTURE_DIRECTORY;await mkdir(directory,{recursive:true});
      await page.evaluate(()=>{document.activeElement?.blur();window.scrollTo(0,0);});await page.waitForTimeout(100);
      await page.screenshot({path:`${directory}/release-desktop.png`,fullPage:true});
      await page.locator('.poster-picker').screenshot({path:`${directory}/posters-desktop.png`});
      await page.setViewportSize({width:390,height:1000});
      await page.evaluate(()=>window.scrollTo(0,0));await page.waitForTimeout(100);
      await page.screenshot({path:`${directory}/release-mobile.png`,fullPage:true});
      await page.locator('.poster-picker').screenshot({path:`${directory}/posters-mobile.png`});
    }
    await page.getByRole('button',{name:'Use IMDb default',exact:true}).click();
    assert.equal(await currentCover(),a,'Reset clears the override and restores the canonical IMDb cover');
    assert.equal(await text.inputValue(),generatedBody,'Resetting the cover preserves PT-Gen prose');
    assert.equal(await imdbButtons.nth(0).getAttribute('aria-pressed'),'true');
    assert.equal(await doubanButtons.nth(1).getAttribute('aria-pressed'),'false');
    await page.getByRole('button',{name:'Save details',exact:true}).click();
    await page.getByText('Release details saved.',{exact:true}).waitFor();assert.equal(saveCount,3);
    assert.equal(details.poster_url,'','The default is represented by an empty override');
    assert.equal(await headerCover(),a);
    await page.reload();await imdbButtons.nth(0).waitFor();
    assert.equal(await currentCover(),a);assert.equal(await headerCover(),a);
    assert.equal(defaultRequests,1,'Known metadata supplies the default without another request');
    await page.getByRole('button',{name:'Generate PT-Gen Description',exact:true}).click();
    await page.getByRole('button',{name:'Replace movie description',exact:true}).click();
    assert.equal(await currentCover(),a,'A generated Douban poster suggestion cannot replace the IMDb default');
    await text.fill('');await doubanButtons.nth(1).click();
    assert.equal(await text.inputValue(),'','Choosing a poster does not require or create description text');
    assert.equal(await doubanButtons.nth(1).getAttribute('aria-pressed'),'true');
    for(const width of [1440,800,390,320]){
      await page.setViewportSize({width,height:1000});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,`No overflow at ${width}px`);
    }
    assert.deepEqual(errors,[]);
    console.log('PASS: IMDb default across picker/system artwork, explicit Douban persistence, PT-Gen suggestion isolation, reset to IMDb, independent galleries, protected image links, keyboard selection, preserved prose, empty descriptions, pagination, provider retry and mobile layout.');
  }finally{await browser.close();try{process.kill(-server.pid,'SIGTERM');}catch{}}
})().catch(error=>{console.error(error);process.exitCode=1;});
