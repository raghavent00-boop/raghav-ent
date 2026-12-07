const TOKEN_KEY = 'token'

export const getToken = () => localStorage.getItem(TOKEN_KEY)
export const setToken = (t: string | null) =>
  t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY)

/** The server could not be reached: no internet, or the server is off. */
export class Offline extends Error {}

/** The server answered with an error; `detail` is its JSON detail (a 409 edit conflict carries `current`). */
export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(message: string, status: number, detail: unknown) {
    super(message)
    this.status = status
    this.detail = detail
  }
}

async function call(path: string, init: RequestInit): Promise<Response> {
  const token = getToken()
  let res: Response
  try {
    res = await fetch(`/api${path}`, {
      ...init,
      headers: {
        // FormData (file uploads) sets its own multipart content type
        ...(init.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...init.headers,
      },
    })
  } catch {
    throw new Offline('You are offline: this needs the internet.')
  }
  if (res.status === 401 && token) {
    setToken(null)
    location.assign('/login')
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    const message = errorText(body) ?? `Request failed (${res.status})`
    if (res.headers.get('X-Offline')) throw new Offline(message) // the service worker's answer: nothing kept for this
    throw new ApiError(message, res.status, body?.detail)
  }
  return res
}

/** Calls the Python server. Throws an Error with the server's message when a request fails. */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await call(path, init)).json()
}

/** A file the server makes, fetched with the login token. */
export const blob = async (path: string, init: RequestInit = {}) => (await call(path, init)).blob()

/** Saves a file the server makes (Excel exports); a plain link can't send the login token. */
export async function download(path: string, filename: string, init: RequestInit = {}) {
  const url = URL.createObjectURL(await blob(path, init))
  const a = Object.assign(document.createElement('a'), { href: url, download: filename })
  a.click()
  URL.revokeObjectURL(url)
}

/** A file the server makes (a PDF), as a URL this page can show; revoke it when done. */
export async function fileUrl(path: string) {
  return URL.createObjectURL(await blob(path))
}

function errorText(body: unknown): string | undefined {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && 'message' in detail) return String(detail.message)
  if (Array.isArray(detail))
    return detail.map((e: { msg?: string; loc?: unknown[] }) => `${e.loc?.at(-1) ?? ''}: ${e.msg}`).join(', ')
}
