import { useEffect, useRef } from 'react'
import type { AssistantMessage } from '../types'
import { EmptyState } from './EmptyState'
import { Icon } from './Icon'

interface AssistantResponseProps {
  messages: AssistantMessage[]
  isSending?: boolean
}

const messageLabels: Record<AssistantMessage['role'], string> = {
  user: 'You',
  assistant: 'Assistant',
  unknown: 'Message',
}

export function AssistantResponse({
  messages,
  isSending = false,
}: AssistantResponseProps) {
  const conversationRef = useRef<HTMLDivElement>(null)
  const latestReply = messages.slice().reverse().find(
    (message) => message.role === 'assistant',
  )
  const usage = latestReply?.usage
  const referencedElementIds = latestReply?.selected_element_ids ?? []
  const hasUsage = usage && (
    Boolean(usage.model) ||
    usage.total_tokens !== null ||
    usage.response_time_ms !== null
  )

  useEffect(() => {
    const conversation = conversationRef.current

    if (conversation) {
      conversation.scrollTop = conversation.scrollHeight
    }
  }, [messages.length, isSending])

  return (
    <>
      <div
        className="assistant-conversation"
        ref={conversationRef}
        role="log"
        aria-label="Assistant conversation"
        aria-live="polite"
        aria-relevant="additions text"
        tabIndex={0}
      >
        {messages.length === 0 && !isSending && (
          <EmptyState
            icon="assistant"
            title="No assistant response yet"
            description="Submit a testing goal to begin."
          />
        )}
        {messages.map((message, index) => (
          <article
            className={`conversation-message message-${message.role} ${
              message.needs_clarification ? 'needs-clarification' : ''
            }`}
            key={index}
            aria-label={
              message.needs_clarification ? 'Clarification requested' : undefined
            }
          >
            <div className="message-heading">
              <strong>
                {message.status === 'CODE_REVIEW_REQUIRED' ? 'Code review required'
                  : message.status === 'CODE_GENERATED' ? 'Playwright draft'
                    : messageLabels[message.role]}
              </strong>
              {message.needs_clarification && <Icon name="info" size={18} />}
            </div>
            {message.status === 'CODE_GENERATED' || message.status === 'CODE_REVIEW_REQUIRED' ? (
              message.text && <pre className="assistant-code"><code>{message.text}</code></pre>
            ) : (
              <p>{message.text}</p>
            )}
            {Boolean(message.validation_errors?.length) && (
              <ul className="assistant-validation-errors" aria-label="Validation errors">
                {message.validation_errors?.map((error, index) => <li key={index}>{error}</li>)}
              </ul>
            )}
          </article>
        ))}
        {isSending && (
          <div className="assistant-waiting" role="status">
            <span className="loading-spinner" aria-hidden="true" />
            Waiting for assistant…
          </div>
        )}
      </div>

      {referencedElementIds.length > 0 && (
        <div className="response-context">
          <span>Based on</span>
          {referencedElementIds.map((id, index) => (
            <span className="element-id" key={`${id}-${index}`}>
              {id}
            </span>
          ))}
        </div>
      )}

      {hasUsage && (
        <dl className="assistant-usage">
          {usage.model && (
            <div>
              <dt>Model</dt>
              <dd>{usage.model}</dd>
            </div>
          )}
          {usage.response_time_ms !== null && (
            <div>
              <dt>Response time</dt>
              <dd>{usage.response_time_ms.toLocaleString()} ms</dd>
            </div>
          )}
          {usage.total_tokens !== null && (
            <div>
              <dt>Tokens{usage.tokens_estimated === true ? ' (estimated)' : ''}</dt>
              <dd>{usage.total_tokens.toLocaleString()}</dd>
            </div>
          )}
        </dl>
      )}
    </>
  )
}
