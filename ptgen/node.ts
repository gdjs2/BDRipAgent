/** Node entry for the pinned upstream app, with live browser-cookie handoff. */
import {readFileSync} from 'node:fs'
import {serve} from '@hono/node-server'
import {app} from './app'
import {createFsCacheBackend} from './lib/fs-cache'
import {registerFsCacheBackend} from './lib/persistent-cache'
import {authMiddleware, rateLimitMiddleware} from './middleware'
import {sendSuccess} from './lib/response'
import {ApiError} from './lib/errors'
import {movieIdentities, posterGallery, PosterError} from './poster-gallery.mjs'

registerFsCacheBackend(createFsCacheBackend())

// Keep this extension behind the same private API credential as movie metadata.
app.get('/poster-gallery/:provider/:id', authMiddleware, rateLimitMiddleware, async (c) => {
    try {
        const page = Number(c.req.query('page') || '0')
        const data = await posterGallery(c.req.param('provider'), c.req.param('id'), page, c.get('config'))
        return sendSuccess(data, {requestId: c.get('requestId'), startedAt: c.get('startedAt')}, {cache: 'bypass'})
    } catch (error) {
        if (error instanceof PosterError) throw new ApiError(error.code, error.message)
        throw new ApiError('UPSTREAM_ERROR', 'The poster gallery could not be loaded')
    }
})

app.get('/movie-identities/imdb/:id', authMiddleware, rateLimitMiddleware, async (c) => {
    try {
        const data = await movieIdentities(c.req.param('id'), c.get('config'))
        return sendSuccess(data, {requestId: c.get('requestId'), startedAt: c.get('startedAt')}, {cache: 'bypass'})
    } catch (error) {
        if (error instanceof PosterError) throw new ApiError(error.code, error.message)
        throw new ApiError('UPSTREAM_ERROR', 'Movie cross-references could not be loaded')
    }
})

function syncBrowserCookie() {
    try {
        const saved = JSON.parse(readFileSync(process.env.DOUBAN_SESSION_FILE || '/session/douban.json', 'utf8'))
        if (saved.version === 1 && typeof saved.header === 'string' &&
            saved.header.length <= 65536 && !/[\r\n\0]/.test(saved.header)) {
            // An explicitly empty saved session disables an old environment cookie after disconnect.
            process.env.DOUBAN_COOKIE = saved.header
        }
    } catch {
        // Until a browser session is saved, retain the optional environment configuration.
    }
}

const server = serve({
    port: Number(process.env.PORT || 3000), hostname: '0.0.0.0',
    fetch(request) {
        syncBrowserCookie()
        return app.fetch(request)
    },
})
function shutdown() {
    server.close(() => process.exit(0))
    setTimeout(() => process.exit(0), 10000).unref()
}
process.on('SIGTERM', shutdown)
process.on('SIGINT', shutdown)
