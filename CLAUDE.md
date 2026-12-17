@AGENTS.md

## Claude-specific

- Built-in browser pane: BC lives in an iframe, so use `javascript_tool` with the helper
  from `bc-ai-testing ui js` instead of `get_page_text` / `find`. Prefer the scaled screenshot
  (`scale: 0.5`) for evidence.
- Use `browser_batch` for predictable sequences (navigate → wait → read).
