/** Bounded, read-only galleries for the exact movie selected in PT-Gen. */
import {parseDocument} from 'htmlparser2'
import {findAll, getAttributeValue, textContent} from 'domutils'

export class PosterError extends Error {
    constructor(code, message) { super(message); this.code = code }
}

const PAGE_SIZE = 30
const hasClass = (node, name) => (getAttributeValue(node, 'class') || '').split(/\s+/).includes(name)
const elements = (nodes, predicate) => findAll(node => node.type === 'tag' && predicate(node), nodes)

export function parseDoubanPosters(html) {
    const document = parseDocument(html)
    const galleries = elements(document.children, node => hasClass(node, 'poster-col3'))
    const posters = [], seen = new Set()
    for (const item of elements(galleries, node => node.name === 'li')) {
        const cover = elements(item.children, node => hasClass(node, 'cover'))
        const img = elements(cover, node => node.name === 'img')[0]
        const raw = img && (getAttributeValue(img, 'src') || getAttributeValue(img, 'data-src'))
        let parsed
        try { parsed = new URL(raw) } catch { continue }
        const match = parsed.pathname.match(/^\/view\/photo\/[^/]+\/public\/(p\d+\.(?:jpg|png|webp))$/)
        if (parsed.protocol !== 'https:' || !/^img\d+\.doubanio\.com$/.test(parsed.hostname) || !match || seen.has(match[1])) continue
        seen.add(match[1])
        const title = elements(item.children, node => hasClass(node, 'name'))[0]
        const label = title ? textContent(title).replace(/\d+回应/g, '').replace(/\s+/g, ' ').trim() : ''
        // Keep Douban's gallery-provided thumbnail and use the supported poster
        // rendition. The API image proxy supplies Referer and CDN fallbacks.
        posters.push({url: `${parsed.origin}/view/photo/l_ratio_poster/public/${match[1]}`, thumbnail_url: parsed.href, label: label.slice(0, 120) || 'Douban poster'})
    }
    const next = elements(document.children, node => hasClass(node, 'next')).some(node => elements(node.children, child => child.name === 'a').length)
    return {posters: posters.slice(0, PAGE_SIZE), has_more: next}
}

async function read(url, headers, fetcher) {
    let response
    try { response = await fetcher(url, {headers, redirect: 'manual', signal: AbortSignal.timeout(25000)}) }
    catch { throw new PosterError('UPSTREAM_ERROR', 'The poster provider is unavailable or timed out') }
    if ([301, 302, 303, 307, 308, 403, 429].includes(response.status)) throw new PosterError('UPSTREAM_BLOCKED', 'The poster provider requires verification. Reconnect Douban or try again later.')
    if (!response.ok) throw new PosterError('UPSTREAM_ERROR', 'The poster provider could not return this gallery')
    const reader = response.body.getReader(), chunks = []
    let size = 0
    try {
        while (true) {
            const {done, value} = await reader.read()
            if (done) break
            size += value.length
            if (size > 2 * 1024 * 1024) throw new PosterError('UPSTREAM_ERROR', 'The poster gallery is too large')
            chunks.push(value)
        }
        const bytes = new Uint8Array(size)
        let offset = 0
        for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length }
        return new TextDecoder().decode(bytes)
    } catch (error) {
        if (error instanceof PosterError) throw error
        throw new PosterError('UPSTREAM_ERROR', 'The poster gallery could not be read')
    } finally { await reader.cancel().catch(() => {}) }
}

export async function posterGallery(provider, id, page, config, fetcher = fetch) {
    if (!['douban', 'tmdb'].includes(provider) || !/^\d{1,12}$/.test(id) || !Number.isInteger(page) || page < 0 || page > 999) throw new PosterError('BAD_REQUEST', 'Invalid movie poster gallery')
    if (provider === 'douban') {
        const source_url = `https://movie.douban.com/subject/${id}/`
        const html = await read(`${source_url}photos?type=R&start=${page * PAGE_SIZE}`, {
            'user-agent': 'Mozilla/5.0', referer: source_url, ...(config.doubanCookie ? {cookie: config.doubanCookie} : {}),
        }, fetcher)
        if (/检测到有异常请求|请输入验证码|sec\.douban\.com\/|Please login|登录豆瓣/.test(html) && !html.includes('poster-col3')) throw new PosterError('UPSTREAM_BLOCKED', 'Douban requires verification. Reconnect Douban in System settings.')
        return {...parseDoubanPosters(html), source_url, provider, page}
    }
    const key = config.tmdbApiKey?.trim()
    if (!key) throw new PosterError('CONFIG_REQUIRED', 'Configure a TMDB API key or read token to browse TMDB posters')
    const target = new URL(`https://api.themoviedb.org/3/movie/${id}/images`)
    const headers = key.startsWith('eyJ') ? {authorization: `Bearer ${key}`} : {}
    if (!key.startsWith('eyJ')) target.searchParams.set('api_key', key)
    let data
    try { data = JSON.parse(await read(target.href, headers, fetcher)) }
    catch (error) { if (error instanceof PosterError) throw error; throw new PosterError('UPSTREAM_ERROR', 'TMDB returned an invalid gallery') }
    const images = Array.isArray(data.posters) ? data.posters : []
    const posters = images.filter(item => typeof item?.file_path === 'string' && /^\/[\w.-]+\.(jpg|png|webp)$/.test(item.file_path)).map(item => ({
        url: `https://image.tmdb.org/t/p/original${item.file_path}`, thumbnail_url: `https://image.tmdb.org/t/p/w185${item.file_path}`,
        label: [item.iso_639_1 || 'No text', item.width && item.height ? `${item.width} × ${item.height}` : ''].filter(Boolean).join(' · '),
    }))
    return {posters: posters.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE), has_more: posters.length > (page + 1) * PAGE_SIZE, source_url: `https://www.themoviedb.org/movie/${id}`, provider, page}
}

export async function movieIdentities(imdbId, config, fetcher = fetch) {
    if (!/^tt\d{7,10}$/.test(imdbId)) throw new PosterError('BAD_REQUEST', 'Invalid IMDb identifier')
    const key = config.tmdbApiKey?.trim()
    if (!key) return {imdb_id: imdbId, tmdb_id: null}
    const target = new URL(`https://api.themoviedb.org/3/find/${imdbId}`)
    target.searchParams.set('external_source', 'imdb_id')
    const headers = key.startsWith('eyJ') ? {authorization: `Bearer ${key}`} : {}
    if (!key.startsWith('eyJ')) target.searchParams.set('api_key', key)
    let data
    try { data = JSON.parse(await read(target.href, headers, fetcher)) }
    catch (error) { if (error instanceof PosterError) throw error; throw new PosterError('UPSTREAM_ERROR', 'TMDB returned invalid cross-references') }
    const results = Array.isArray(data.movie_results) ? data.movie_results : []
    const ids = [...new Set(results.map(item => item?.id).filter(id => Number.isSafeInteger(id) && id > 0))]
    return {imdb_id: imdbId, tmdb_id: ids.length === 1 ? String(ids[0]) : null}
}
