import { useCallback, useSyncExternalStore } from 'react'

// Page state that must survive switching pages (pages unmount). Lives until reload.
const store = new Map<string, unknown>()
const listeners = new Set<() => void>()

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

/**
 * Like `useState`, but kept under `key`. A request that finishes after its page
 * was left still saves its result. `initial` must be a stable reference.
 */
export function useStoredState<T>(key: string, initial: T) {
  const read = () => (store.has(key) ? store.get(key) as T : initial)
  const value = useSyncExternalStore(subscribe, read)
  const setValue = useCallback((next: T | ((current: T) => T)) => {
    const current = store.has(key) ? store.get(key) as T : initial
    store.set(key, typeof next === 'function' ? (next as (current: T) => T)(current) : next)
    listeners.forEach((listener) => listener())
  }, [key, initial])
  return [value, setValue] as const
}
