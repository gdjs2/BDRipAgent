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
    const body='\n\n◎片　　名　寂静的朋友\n\n用户手工修改的简介。\n[img]https://image.tmdb.org/t/p/original/still.jpg[/img]';
    let details={chinese_name:'寂静的朋友',source:'1080p Blu-ray AVC-GROUP',tracker:'https://tracker.example/announce',movie_description:`[img]https://img9.doubanio.com/view/photo/l/public/p111.jpg[/img]${body}`,extra_description:'',upload_screenshots:false};
    let searches=0,saveCount=0,fail=false,delayed=false,finish;
    const job=()=>({id:'movie',title:'Silent Friend',year:2025,imdb_id:'tt27811632',source_path:'Movie.mkv',state:'WAITING_FOR_RELEASE_DETAILS',analysis_profile:'x264-live',analysis:{release_details:details,release_naming:{request_id:'poster-fixture',source_url:'https://movie.douban.com/subject/26967871/',description:`[img]${a}[/img]${body}`}},tasks:[],tracks:[],artifacts:[],validation:{},screenshot_policy:{}});
    const page=await browser.newPage({viewport:{width:1440,height:1100}}),errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.addInitScript(()=>{window.EventSource=class extends EventTarget {close(){}};});
    await page.route('https://*.doubanio.com/**',route=>route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="150" height="220"><rect width="150" height="220" fill="gold"/></svg>'}));
    await page.route('**/api/**',async route=>{
      const request=route.request(),path=new URL(request.url()).pathname;let data=[];
      if(path==='/api/release/poster-image')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="150" height="220"><rect width="150" height="220" fill="gold"/></svg>'});
      if(path==='/api/config')data={profiles:{'x264-live':{codec:'x264'}},screenshots:{},stages:[]};
      else if(path==='/api/queue')data={paused:false,running:[],queued:[],max_encoding_tasks:1,max_other_tasks:3};
      else if(path==='/api/jobs/movie')data=job();
      else if(path==='/api/release/description/status')data={available:true};
      else if(path==='/api/jobs/movie/release/posters'){
        searches++;const input=request.postDataJSON();
        if(delayed)await new Promise(resolve=>{finish=resolve;});
        if(fail)return route.fulfill({status:502,contentType:'application/json',body:JSON.stringify({detail:'Poster provider unavailable'})});
        const posters=input.page===1?[b,c]:input.url.endsWith('/234/')?[c]:[a,b];
        data={posters:posters.map((url,i)=>({url,thumbnail_url:url,label:`Poster version ${i+1}`})),provider:'imdb',source_url:input.url,page:input.page,has_more:input.page===0&&!input.url.endsWith('/234/'),warnings:[]};
      }else if(path==='/api/jobs/movie/release'){saveCount++;const {shared_revision,...saved}=request.postDataJSON();details=saved;data=job();}
      await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data)});
    });
    await page.goto(base+'/jobs/movie/release'); await page.getByText('Movie information & poster', {exact:true}).click();
    const text=page.getByLabel('Movie description (BBCode, optional)');
    const url=page.getByLabel('Movie information URL',{exact:true});
    await text.waitFor();assert.equal(searches,0,'Gallery loading is on demand');
    assert.equal(await page.locator('.poster-current').count(),0,'Legacy Douban cover is not shown as the release poster');
    assert.equal(await url.inputValue(),'https://movie.douban.com/subject/26967871/');
    await page.getByRole('button',{name:'Choose poster',exact:true}).click();
    const buttons=page.getByRole('button',{name:/Select poster/});
    await buttons.nth(1).waitFor();assert.equal(await buttons.nth(0).getAttribute('aria-pressed'),'true');
    assert.ok((await page.locator('.poster-grid img').first().getAttribute('src')).startsWith('/api/release/poster-image?'));
    await page.waitForFunction(()=>document.querySelector('.poster-grid img')?.naturalWidth>0);
    await text.fill((await text.inputValue())+'\nAn edit made after searching.');
    await buttons.nth(1).focus();await buttons.nth(1).press('Enter');
    assert.equal(await text.inputValue(),`[img]${b}[/img]${body}\nAn edit made after searching.`);
    assert.equal(await buttons.nth(1).getAttribute('aria-pressed'),'true');
    assert.equal(new URL(await page.getByRole('link',{name:'Open poster 2 at full size',exact:true}).getAttribute('href'),base).searchParams.get('url'),b);
    await page.getByRole('button',{name:'Load more posters',exact:true}).click();
    await buttons.nth(2).waitFor();assert.equal(await buttons.count(),3,'Pagination removes duplicate posters');
    await page.getByRole('button',{name:'Save details',exact:true}).click();
    await page.getByText('Release details saved.',{exact:true}).waitFor();assert.equal(saveCount,1);
    await page.reload(); await page.getByText('Movie information & poster', {exact:true}).click();await text.waitFor();assert.ok((await text.inputValue()).startsWith(`[img]${b}[/img]`));
    await page.getByRole('button',{name:'Choose poster',exact:true}).click();await buttons.nth(1).waitFor();
    assert.equal(await buttons.nth(1).getAttribute('aria-pressed'),'true','Saved selection survives reload');
    delayed=true;
    await page.getByRole('button',{name:'Find IMDb posters',exact:true}).click();
    while(!finish)await page.waitForTimeout(20);
    await url.fill('https://movie.douban.com/subject/234/');finish();
    await page.waitForTimeout(200);assert.equal(await buttons.count(),0,'Responses for an old movie URL are ignored');
    delayed=false;fail=true;
    await page.getByRole('button',{name:'Find IMDb posters',exact:true}).click();
    await page.getByText('Poster provider unavailable',{exact:true}).waitFor();
    assert.ok((await text.inputValue()).startsWith(`[img]${b}[/img]`),'A failed gallery never changes the selected poster');
    fail=false;
    await page.getByRole('button',{name:'Find IMDb posters',exact:true}).click();await buttons.nth(0).waitFor();
    for(const width of [1440,390,320]){
      await page.setViewportSize({width,height:1000});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    }
    assert.deepEqual(errors,[]);
    console.log('PASS: poster previews, keyboard selection, preserved edits and inline images, saved selection, pagination, stale responses, provider failure and mobile layout.');
  }finally{await browser.close();try{process.kill(-server.pid,'SIGTERM');}catch{}}
})().catch(error=>{console.error(error);process.exitCode=1;});
