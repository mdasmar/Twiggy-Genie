const configuredBase = import.meta.env?.VITE_API_BASE_URL?.trim() || ''

export class ApiError extends Error {
  constructor(message, status = 0, fields = {}, code = '') {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.fields = fields
    this.code = code
  }
}

function backendError(status, payload) {
  const detail = payload?.detail
  if (status >= 500) return new ApiError('The service is unavailable. Please try again later.', status)
  if (Array.isArray(detail)) {
    const fields = {}
    for (const issue of detail) {
      const field = issue.loc?.[1] || 'request'
      const message = issue.msg?.replace(/^Value error, /, '') || 'Invalid value'
      fields[field] = message
    }
    return new ApiError('Please check the highlighted fields.', status, fields)
  }
  if (detail?.code === 'unresolved_allergens') {
    const labels = detail.allergens || {}
    const help = []
    if (Object.values(labels).includes('ambiguous')) help.push('Specify peanuts, tree nuts or both.')
    if (Object.values(labels).includes('unsupported')) help.push('The catalogue lacks data for some allergens.')
    return new ApiError(help.join(' ') || detail.message, status, { allergens: labels }, detail.code)
  }
  return new ApiError(typeof detail === 'string' ? detail : 'The request could not be completed.', status)
}

function endpoint(base, path, query) {
  if ((!path.startsWith('/api/') && path !== '/health') || /[?#\\]/.test(path) || path.includes('..')) {
    throw new TypeError('Expected an API path.')
  }
  const params = new URLSearchParams()
  for (const [name, value] of Object.entries(query || {})) {
    for (const item of Array.isArray(value) ? value : [value]) {
      if (item !== undefined && item !== null && item !== '') params.append(name, item)
    }
  }
  return base + path + (params.size ? '?' + params : '')
}

export function createApiClient({ baseUrl = configuredBase, getToken, onUnauthorized } = {}) {
  const base = baseUrl.replace(/\/+$/, '')
  if (base && !/^https?:\/\//i.test(base)) throw new TypeError('Expected an HTTP(S) API base URL.')

  async function open(path, { method = 'GET', body, query, signal, auth = true, stream = false } = {}) {
    const url = endpoint(base, path, query)
    const token = auth && getToken?.()
    const headers = { Accept: stream ? 'text/event-stream' : 'application/json' }
    if (token) headers.Authorization = 'Bearer ' + token
    if (body !== undefined) headers['Content-Type'] = 'application/json'

    let response
    try {
      response = await fetch(url, {
        method, signal, headers, body: JSON.stringify(body),
        redirect: 'error', credentials: 'omit', cache: 'no-store',
      })
    } catch (error) {
      if (signal?.aborted || error.name === 'AbortError') throw error
      throw new ApiError('Connection lost. Check your connection and verify changes before retrying.')
    }

    if (response.status === 401 && token && getToken() === token) onUnauthorized?.()
    if (!response.ok) {
      const payload = await response.json().catch(() => null)
      throw backendError(response.status, payload)
    }
    return response
  }

  async function request(path, options) {
    const response = await open(path, options)
    if (response.status === 204) return null
    try {
      return await response.json()
    } catch (error) {
      if (options?.signal?.aborted || error.name === 'AbortError') throw error
      throw new ApiError('Unexpected server response. Verify changes before retrying.', response.status)
    }
  }

  return { request, open }
}

export const publicApi = createApiClient()
