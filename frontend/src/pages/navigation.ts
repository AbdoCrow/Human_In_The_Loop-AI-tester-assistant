/** Every page the workspace can show. `goal` is the Design / test cases step. */
export type Page = 'overview' | 'inspect' | 'goal' | 'code' | 'runs' | 'maintain' | 'history'

export type NavigateTo = (page: Page) => void
