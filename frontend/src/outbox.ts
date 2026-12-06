import { useEffect, useState } from 'react'
import { api, ApiError, getToken, Offline } from './api'

/** A save waiting on this device: a new or changed DC, purchase bill or money entry (Phase 7). */
export type Job = {
  id: string // a new record's id, made here, so a save sent twice is kept once
  path: string
  method: 'POST' | 'PUT'
  body: Record<string, unknown>
  label: string
  version?: string // an edit: the version it started from
  status: 'waiting' | 'failed' | 'conflict'
  error?: string
  current?: Record<string, unknown> // a conflict: the record as the server has it now
  at: number
}

const KEY = 'outbox'
export const OPEN = 'outbox-open' // event: show the outbox (a conflict needs a choice)

export const jobs = (): Job[] => JSON.parse(localStorage.getItem(KEY) ?? '[]')
const write = (list: Job[]) => {
  localStorage.setItem(KEY, JSON.stringify(list))
  dispatchEvent(new Event(KEY))
}
const patch = (id: string, change: Partial<Job>) => write(jobs().map((j) => (j.id === id ? { ...j, ...change } : j)))
export const discard = (id: string) => write(jobs().filter((j) => j.id !== id))

/** crypto.randomUUID needs https or localhost; this works on a plain-http office address too. */
const uuid = () => crypto.randomUUID?.() ??
  '10000000-1000-4000-8000-100000000000'.replace(/[018]/g, (c) =>
    (Number(c) ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (Number(c) / 4)))).toString(16))

const send = <T,>(j: Job) => api<T>(j.path, {
  method: j.method,
  body: JSON.stringify(j.body),
  headers: { ...(j.method === 'POST' ? { 'X-Record-Id': j.id } : {}), ...(j.version ? { 'If-Match': j.version } : {}) },
})

const stops = (e: unknown) => e instanceof Offline || (e instanceof ApiError && e.status === 401)
const conflict = (e: unknown) =>
  e instanceof ApiError && e.status === 409 ? (e.detail as { current?: Job['current'] })?.current : undefined
const settle = (j: Job, e: unknown): Job =>
  conflict(e) ? { ...j, status: 'conflict', current: conflict(e), error: (e as Error).message }
    : { ...j, status: 'failed', error: (e as Error).message }

let running: Promise<void> | null = null

/** Sends what waits, oldest first. Offline: stops and tries again later. A save the server refuses is set aside
 *  for you to look at, and the rest still go. */
export function sync(): Promise<void> {
  if (!getToken()) return Promise.resolve()
  const run = async () => {
    for (const j of jobs()) {
      if (j.status !== 'waiting') continue
      try {
        await send(j)
        discard(j.id)
      } catch (e) {
        if (stops(e)) break
        patch(j.id, settle(j, e))
        if (conflict(e)) dispatchEvent(new Event(OPEN))
      }
    }
  }
  // one sender at a time, also across open tabs (Web Locks where the browser has them)
  return (running ??= (navigator.locks ? navigator.locks.request(KEY, run) : run()).finally(() => { running = null }))
}

/** Saves a DC, purchase bill or money entry. Online it goes straight to the server; with no internet it waits on
 *  this device and is sent, in order, when the internet is back. Returns null when it waits, or when someone
 *  changed the record meanwhile (the outbox then opens to pick a version). */
export async function save<T>(path: string, method: 'POST' | 'PUT', body: object, label: string, version?: string): Promise<T | null> {
  const job: Job = { id: uuid(), path, method, body: body as Job['body'], label, version, status: 'waiting', at: Date.now() }
  if (!jobs().some((j) => j.status === 'waiting')) { // nothing ahead of it: send now
    try {
      return await send<T>(job)
    } catch (e) {
      if (!(e instanceof Offline)) {
        if (!conflict(e)) throw e
        write([...jobs(), settle(job, e)]) // the form closes and the outbox shows both versions
        dispatchEvent(new Event(OPEN))
        return null
      }
    }
  }
  write([...jobs(), job])
  sync()
  return null
}

/** A conflict: send mine as it is (it replaces theirs). A failed save: try it again. */
export function retry(j: Job, overwrite = false) {
  patch(j.id, { status: 'waiting', error: undefined, current: undefined, ...(overwrite ? { version: undefined } : {}) })
  return sync()
}

export function useOutbox() {
  const [list, setList] = useState(jobs)
  const [online, setOnline] = useState(navigator.onLine)
  useEffect(() => {
    const update = () => setList(jobs())
    const net = () => setOnline(navigator.onLine)
    addEventListener(KEY, update)
    addEventListener('storage', update) // another tab changed it
    addEventListener('online', net)
    addEventListener('offline', net)
    return () => {
      removeEventListener(KEY, update)
      removeEventListener('storage', update)
      removeEventListener('online', net)
      removeEventListener('offline', net)
    }
  }, [])
  return { jobs: list, online }
}

addEventListener('online', () => sync())
setInterval(() => jobs().some((j) => j.status === 'waiting') && sync(), 30_000) // the online event is not always sent
sync()
