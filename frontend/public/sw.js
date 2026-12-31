// 缓存版本随策略变更递增: 激活时清旧缓存, 防存量用户吃旧包(2026-12-31 v4)
const CACHE = 'supplykit-v4'
// 不预缓存 '/': index 是版本指针, 缓存它等于把用户钉在旧 bundle 上
const PRECACHE = ['/manifest.json', '/icon.svg']

// 安装时预缓存关键资源
self.addEventListener('install', e => {
  e.waitUntil(
    caches
      .open(CACHE)
      .then(c => c.addAll(PRECACHE))
      .then(() => self.skipWaiting()),
  )
})

// 激活时清理旧缓存 + 立即接管控制权(部署后新版本生效, 防旧 SW/旧代码永驻)
self.addEventListener('activate', e => {
  e.waitUntil(
    caches
      .keys()
      .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim()),
  )
})

// 网络优先，缓存兜底
self.addEventListener('fetch', e => {
  // API 请求不做缓存，保证数据实时性
  if (e.request.url.includes('/api/')) {
    e.respondWith(
      fetch(e.request).catch(
        () =>
          new Response(JSON.stringify({ ok: false, error: 'offline' }), {
            headers: { 'Content-Type': 'application/json' },
          }),
      ),
    )
    return
  }
  // 静态资源：网络优先，离线时用缓存。HTML/导航不入缓存(index 认网络最新版,
  // 离线无缓存时如实失败, 不拿旧 index 冒充当前版本); 带 hash 的 assets 不可变可缓存。
  const isHtml = e.request.mode === 'navigate' || e.request.destination === 'document'
  e.respondWith(
    fetch(e.request)
      .then(r => {
        if (!isHtml && r.ok) {
          const clone = r.clone()
          caches.open(CACHE).then(c => c.put(e.request, clone))
        }
        return r
      })
      .catch(() => (isHtml ? Response.error() : caches.match(e.request))),
  )
})
