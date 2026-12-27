/**
 * DetailTone - 入口图标片 / 分组标题小图标片的语气（v2 纸面抽屉）
 *
 * 颜色当「路标」不当「状态」：语气名与 base.css 的 `[data-tone]` 同一套；
 * 片子底 = 语气色 12%（`--status-bg-mix`）、图形 = 语气色 62%（`--status-fg-mix`），
 * neutral 沿用 `--muted` 底块。文字、发丝线、状态徽标不跟语气走——它们仍只表达好 / 需关注 / 坏。
 */
export type DetailTone = 'brand' | 'success' | 'warning' | 'danger' | 'info' | 'neutral'
