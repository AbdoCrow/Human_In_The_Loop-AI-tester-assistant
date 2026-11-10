import { useState, type FormEvent } from 'react'
import type { InspectionRequestStatus } from '../types'
import { Icon } from './Icon'

function validatePageUrl(value: string): string {
  const trimmedUrl = value.trim()

  if (!trimmedUrl) {
    return ''
  }

  try {
    const parsedUrl = new URL(trimmedUrl)
    const isHttpUrl = ['https:', 'http:'].includes(parsedUrl.protocol)

    if (!isHttpUrl || !parsedUrl.hostname) {
      return 'Use a complete URL beginning with http:// or https://.'
    }
  } catch {
    return 'Enter a valid page URL beginning with http:// or https://.'
  }

  return ''
}

interface UrlInputProps {
  url: string
  status: InspectionRequestStatus
  onUrlChange: (value: string) => void
  onInspect: (url: string) => Promise<void>
  disabled?: boolean
}

const requestLabels: Record<InspectionRequestStatus, string> = {
  idle: 'Inspect page',
  'loading-session': 'Loading session…',
  'creating-session': 'Creating session…',
  inspecting: 'Inspecting…',
}

export function UrlInput({
  url,
  status,
  onUrlChange,
  onInspect,
  disabled = false,
}: UrlInputProps) {
  const [hasBlurred, setHasBlurred] = useState(false)

  const validationError = validatePageUrl(url)
  const showValidationError = hasBlurred && validationError.length > 0
  const isBusy = status !== 'idle'
  const isBlocked = isBusy || disabled
  const canInspect = Boolean(url.trim()) && !validationError && !isBlocked

  function clearUrl() {
    onUrlChange('')
    setHasBlurred(false)
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setHasBlurred(true)

    if (canInspect) {
      void onInspect(url.trim())
    }
  }

  return (
    <div className="url-section">
      <label htmlFor="page-url" className="field-label">
        Page URL
      </label>

      <form className="url-form" onSubmit={handleSubmit} noValidate>
        <div className={`url-input-wrap ${showValidationError ? 'has-error' : ''}`}>
          <Icon name="link" size={22} />
          <input
            id="page-url"
            type="url"
            value={url}
            onChange={(event) => onUrlChange(event.target.value)}
            onBlur={() => setHasBlurred(true)}
            placeholder="Enter page URL"
            autoComplete="url"
            spellCheck={false}
            disabled={isBlocked}
            aria-invalid={showValidationError}
            aria-describedby={showValidationError ? 'url-error' : undefined}
          />
          {url && (
            <button
              className="clear-input"
              type="button"
              aria-label="Clear page URL"
              onClick={clearUrl}
              disabled={isBlocked}
            >
              ×
            </button>
          )}
        </div>

        <button
          className="button button-primary inspect-button"
          type="submit"
          disabled={!canInspect}
          aria-busy={isBusy}
        >
          {isBusy ? (
            <span className="loading-spinner" aria-hidden="true" />
          ) : (
            <Icon name="search" size={21} />
          )}
          {requestLabels[status]}
        </button>
      </form>

      {showValidationError && (
        <p id="url-error" className="field-error" role="alert">
          {validationError}
        </p>
      )}

    </div>
  )
}
