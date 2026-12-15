/**
 * Generic runtime type guards and readers for untrusted API JSON.
 *
 * Shared by every API client (`api/client.ts`, `api/phase2Client.ts`) and the
 * response schemas in this folder: add new generic checks here, not per client.
 * Every `read*` helper either returns a typed value or throws `ApiError`.
 */

import { ApiError } from '../api/errors'

// ─── Type guards ─────────────────────────────────────────────────────────────

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function isNonemptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0
}

export function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

export function oneOf<T extends string>(value: unknown, allowed: readonly T[]): value is T {
  return typeof value === 'string' && (allowed as readonly string[]).includes(value)
}

// ─── Readers ─────────────────────────────────────────────────────────────────

export function invalid(field: string): never {
  throw new ApiError(`The API returned an invalid ${field}.`)
}

function isMissing(value: unknown): value is null | undefined {
  return value === undefined || value === null
}

export function readEnum<T extends string>(value: unknown, allowed: readonly T[], field: string): T {
  return oneOf(value, allowed) ? value : invalid(field)
}

/** A required, non-blank string (IDs, timestamps, filenames). */
export function readId(value: unknown, field: string): string {
  return isNonemptyString(value) ? value : invalid(field)
}

/** A required string that may be empty. */
export function readText(value: unknown, field: string): string {
  return typeof value === 'string' ? value : invalid(field)
}

export function readOptionalText(value: unknown, field: string): string | null {
  return isMissing(value) ? null : readText(value, field)
}

export function readBoolean(value: unknown, field: string): boolean {
  return typeof value === 'boolean' ? value : invalid(field)
}

export function readOptionalBoolean(value: unknown, field: string): boolean | null {
  return isMissing(value) ? null : readBoolean(value, field)
}

/** A required finite number >= 0 (durations, scores). */
export function readNonNegativeNumber(value: unknown, field: string): number {
  return isFiniteNumber(value) && value >= 0 ? value : invalid(field)
}

export function readOptionalNumber(value: unknown, field: string): number | null {
  return isMissing(value) ? null : readNonNegativeNumber(value, field)
}

/** A required integer >= 0 (counts, line and version numbers). */
export function readCount(value: unknown, field: string): number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : invalid(field)
}

export function readOptionalCount(value: unknown, field: string): number | null {
  return isMissing(value) ? null : readCount(value, field)
}

/** A list of strings; missing becomes `[]`. */
export function readStringList(value: unknown, field: string): string[] {
  if (isMissing(value)) return []
  if (!Array.isArray(value) || !value.every((item) => typeof item === 'string')) invalid(field)
  return value
}

/** A list read item by item; missing becomes `[]`. */
export function readList<T>(value: unknown, field: string, readItem: (item: unknown) => T): T[] {
  if (isMissing(value)) return []
  if (!Array.isArray(value)) invalid(field)
  return value.map(readItem)
}

export function readOptional<T>(value: unknown, read: (item: unknown) => T): T | null {
  return isMissing(value) ? null : read(value)
}

export function readStringMap(value: unknown, field: string): Record<string, string> {
  if (isMissing(value)) return {}
  if (!isRecord(value) || !Object.values(value).every((item) => typeof item === 'string')) {
    invalid(field)
  }
  return value as Record<string, string>
}

export function readNumberMap(value: unknown, field: string): Record<string, number> {
  if (isMissing(value)) return {}
  if (!isRecord(value) || !Object.values(value).every(isFiniteNumber)) invalid(field)
  return value as Record<string, number>
}
