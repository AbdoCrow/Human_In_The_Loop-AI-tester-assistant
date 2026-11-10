import { useState } from 'react'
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

export function UrlInput() {
  const [url, setUrl] = useState('')
  const [hasBlurred, setHasBlurred] = useState(false)

  const validationError = validatePageUrl(url)
  const showValidationError = hasBlurred && validationError.length > 0
  const inputDescription = showValidationError
    ? 'url-error inspection-availability'
    : 'inspection-availability'

  function clearUrl() {
    setUrl('')
    setHasBlurred(false)
  }

  return (
    <div className="url-section">
      <label htmlFor="page-url" className="field-label">
        Page URL
      </label>

      <div className="url-form">
        <div className={`url-input-wrap ${showValidationError ? 'has-error' : ''}`}>
          <Icon name="link" size={22} />
          <input
            id="page-url"
            type="url"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            onBlur={() => setHasBlurred(true)}
            placeholder="Enter page URL"
            autoComplete="url"
            spellCheck={false}
            aria-invalid={showValidationError}
            aria-describedby={inputDescription}
          />
          {url && (
            <button
              className="clear-input"
              type="button"
              aria-label="Clear page URL"
              onClick={clearUrl}
            >
              ×
            </button>
          )}
        </div>

        <button
          className="button button-primary inspect-button"
          disabled
          aria-describedby="inspection-availability"
        >
          <Icon name="search" size={21} />
          Inspect page
        </button>
      </div>

      {showValidationError && (
        <p id="url-error" className="field-error" role="alert">
          {validationError}
        </p>
      )}

      <div className="url-helper">
        <span id="inspection-availability">Inspection unavailable.</span>
      </div>
    </div>
  )
}
