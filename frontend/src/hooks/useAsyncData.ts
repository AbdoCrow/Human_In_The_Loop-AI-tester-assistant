import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage, isAbortError } from '../utils/phase2Format'

interface AsyncData<T> {
  data: T | null
  error: string | null
  isLoading: boolean
  reload: () => void
}

/**
 * Loads data with `loader` whenever `key` changes (and on `reload()`), cancelling
 * the previous request. A `null` key means "nothing to load yet".
 */
export function useAsyncData<T>(
  key: string | null,
  loader: (signal: AbortSignal) => Promise<T>,
): AsyncData<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [isLoading, setIsLoading] = useState(false)
  const [reloadCount, setReloadCount] = useState(0)
  const loaderRef = useRef(loader)
  loaderRef.current = loader

  useEffect(() => {
    if (key === null) {
      setData(null)
      setError(null)
      setIsLoading(false)
      return
    }

    const controller = new AbortController()
    setIsLoading(true)
    setError(null)

    loaderRef.current(controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setData(result)
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted && !isAbortError(caught)) setError(errorMessage(caught))
      })
      .finally(() => {
        if (!controller.signal.aborted) setIsLoading(false)
      })

    return () => controller.abort()
  }, [key, reloadCount])

  const reload = useCallback(() => setReloadCount((count) => count + 1), [])
  return { data, error, isLoading, reload }
}
