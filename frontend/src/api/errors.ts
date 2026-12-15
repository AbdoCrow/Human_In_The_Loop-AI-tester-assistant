/** Error raised for failed, timed-out, or malformed API responses. */
export class ApiError extends Error {
  constructor(message: string, public readonly status?: number) {
    super(message)
    this.name = 'ApiError'
  }
}
