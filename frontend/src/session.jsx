import { createContext, useContext, useEffect, useMemo, useState } from 'react'
import { createApiClient, publicApi } from './api.js'

const Session = createContext(null)
const storageKey = 'twiggy.session'

export function useSession() {
  return useContext(Session)
}

export function SessionProvider({ children }) {
  const [token, setToken] = useState(() => sessionStorage.getItem(storageKey))
  const [profile, setProfile] = useState(null)
  const [expired, setExpired] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [retry, setRetry] = useState(0)

  function logout(reason = false) {
    sessionStorage.removeItem(storageKey)
    setToken(null)
    setProfile(null)
    setLoadError('')
    setExpired(reason)
  }

  // A client belongs to one session. Late requests cannot use a new account's token.
  const api = useMemo(() => createApiClient({
    getToken: () => token,
    onUnauthorized: () => {
      if (sessionStorage.getItem(storageKey) === token) logout(true)
    },
  }), [token])

  useEffect(() => {
    if (!token) return
    const controller = new AbortController()
    api.request('/api/auth/me', { signal: controller.signal })
      .then(user => { if (!controller.signal.aborted) setProfile(user) })
      .catch(error => {
        if (!controller.signal.aborted && error.status !== 401) setLoadError(error.message)
      })
    return () => controller.abort()
  }, [api, token, retry])

  useEffect(() => {
    if (!token) return
    // The server verifies the JWT. Its expiry only schedules local sign-out.
    let expiry
    try {
      const encoded = token.split('.')[1].replaceAll('-', '+').replaceAll('_', '/')
      expiry = JSON.parse(atob(encoded)).exp * 1000
    } catch {
      logout(true)
      return
    }
    const timer = setTimeout(() => logout(true), Math.max(0, expiry - Date.now()))
    return () => clearTimeout(timer)
  }, [token])

  async function login(credentials, signal) {
    const result = await publicApi.request('/api/auth/login', {
      method: 'POST', body: credentials, auth: false, signal,
    })
    if (signal.aborted) return
    if (!result?.token) throw new Error('Sign-in failed. Please try again.')
    sessionStorage.setItem(storageKey, result.token)
    setExpired(false)
    setToken(result.token)
  }

  async function updateProfile(body, signal) {
    const user = await api.request('/api/auth/me', { method: 'PATCH', body, signal })
    if (sessionStorage.getItem(storageKey) === token) {
      setProfile(user)
      return user
    }
  }

  if (token && !profile) {
    return <main className="session-loading">
      {loadError ? <>
        <p role="alert">{loadError}</p>
        <button className="primary" onClick={() => { setLoadError(''); setRetry(n => n + 1) }}>Retry</button>
        <button onClick={() => logout()}>Sign out</button>
      </> : <p role="status">Loading your profile…</p>}
    </main>
  }

  return <Session.Provider key={profile?.id ?? 'guest'}
    value={{ profile, api, expired, login, logout, updateProfile }}>
    {children}
  </Session.Provider>
}
