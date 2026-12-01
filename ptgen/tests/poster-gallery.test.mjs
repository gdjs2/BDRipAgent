import test from 'node:test'
import assert from 'node:assert/strict'
import {movieIdentities, posterGallery, parseDoubanPosters} from '../poster-gallery.mjs'

const html = `<ul class="poster-col3 clearfix">
<li><div class="cover"><a><img src="https://img9.doubanio.com/view/photo/m/public/p111.jpg"></a></div><div class="name">正式海报 中国大陆 <a>17回应</a></div></li>
<li><div class="cover"><img src="https://img3.doubanio.com/view/photo/m/public/p111.jpg"></div></li>
<li><div class="cover"><img src="https://evil.example/view/photo/m/public/p222.jpg"></div></li>
</ul><span class="next"><a href="?start=30">后页</a></span><img src="https://img9.doubanio.com/view/photo/m/public/p333.jpg">`

test('Douban gallery keeps only poster cards, deduplicates images and preserves pagination', () => {
    const result = parseDoubanPosters(html)
    assert.deepEqual(result, {posters:[{url:'https://img9.doubanio.com/view/photo/l_ratio_poster/public/p111.jpg', thumbnail_url:'https://img9.doubanio.com/view/photo/m/public/p111.jpg',label:'正式海报 中国大陆'}],has_more:true})
})

test('gallery requests use the exact movie and poster category with private credentials', async () => {
    const result = await posterGallery('douban','26967871',1,{doubanCookie:'test-cookie'},async (url,options) => {
        assert.equal(url,'https://movie.douban.com/subject/26967871/photos?type=R&start=30')
        assert.equal(options.headers.cookie,'test-cookie')
        assert.equal(options.redirect,'manual')
        return new Response(html)
    })
    assert.equal(result.posters.length,1)
    assert.equal(JSON.stringify(result).includes('test-cookie'),false)
})

test('TMDB reads posters rather than backdrops and keeps API tokens private', async () => {
    const result = await posterGallery('tmdb','550',0,{tmdbApiKey:'eyJ-test-token'},async (url,options) => {
        assert.equal(url,'https://api.themoviedb.org/3/movie/550/images')
        assert.equal(options.headers.authorization,'Bearer eyJ-test-token')
        return Response.json({posters:[{file_path:'/a.jpg',iso_639_1:'zh',width:800,height:1200},{file_path:'https://evil.example/a.jpg'}],backdrops:[{file_path:'/b.jpg'}]})
    })
    assert.equal(result.posters[0].url,'https://image.tmdb.org/t/p/original/a.jpg')
    assert.equal(result.posters.length,1)
    assert.equal(JSON.stringify(result).includes('eyJ-test-token'),false)
})

test('invalid identifiers, verification pages, redirects and oversized responses fail safely', async () => {
    const fail = () => {throw new Error('Unexpected request')}
    for (const [provider,id,page] of [['douban','../admin',0],['unknown','1',0],['douban','1',-1]]) await assert.rejects(posterGallery(provider,id,page,{},fail), /Invalid movie/)
    await assert.rejects(posterGallery('tmdb','1',0,{},fail),/Configure/)
    await assert.rejects(posterGallery('douban','1',0,{},async()=>new Response('Please login')),/verification/)
    await assert.rejects(posterGallery('douban','1',0,{},async()=>new Response('',{status:302})),/verification/)
    await assert.rejects(posterGallery('douban','1',0,{},async()=>new Response('x'.repeat(2*1024*1024+1))),/too large/)
})

test('TMDB movie IDs are resolved by IMDb external ID and ambiguous matches remain unknown', async () => {
    const result = await movieIdentities('tt0133093', {tmdbApiKey: 'eyJ-test-token'}, async (url, options) => {
        assert.equal(url, 'https://api.themoviedb.org/3/find/tt0133093?external_source=imdb_id')
        assert.equal(options.headers.authorization, 'Bearer eyJ-test-token')
        return Response.json({movie_results: [{id: 603}], tv_results: [{id: 99}]})
    })
    assert.deepEqual(result, {imdb_id:'tt0133093', tmdb_id:'603'})
    const ambiguous = await movieIdentities('tt0133093', {tmdbApiKey:'key'}, async () => Response.json({movie_results:[{id:1},{id:2}]}))
    assert.equal(ambiguous.tmdb_id, null)
    assert.equal((await movieIdentities('tt0133093', {})).tmdb_id, null)
})
